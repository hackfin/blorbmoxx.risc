"""
isa_asm.py - table-driven assembler / disassembler core for the 16-bit,
variable-length-opcode ISA (8 x 32-bit registers).

Contents
  * ISA tables (OPCODE_MAP / OPCODES), checked at import by validate_isa():
    every format covers all 16 bits without overlap, every operand resolves
    to a field, and the opcode prefixes are unambiguous (nested-mux decodable).
  * An item based assembler: Instr / Label / Pool items -> 16-bit words, with
    literal-pool layout for `LDR rd, =value` (dedupe, alignment, reach checks,
    automatic mid-function pools behind a guard JMP).
  * A prefix-tree disassembler and a small text front end (parse).

Confirmed ISA semantics baked in
  * ADDI/SUBI/CMPI immediates are sign-extended; ANDI/ORI/XORI are not.
  * Branch and LDR displacements are signed, counted in 16-bit words and
    relative to the *next* instruction.
  * LOAD/STORE: rd is the data register, rs is the address base.
  * Only ALU ops set Z/LT (MOV and LDR do not).

ASSUMPTIONS (open questions - change the constants in the config block)
  * LOAD/STORE offset is signed (SIGNED_OFFSET).
  * ADDSP imm is signed (SIGNED_IMM).
  * A 32-bit literal is two 16-bit words, low half first (LITERAL_ORDER),
    and a pool is aligned to two words (LITERAL_ALIGN).
  * `LDR rd, =label` loads the label's 16-bit word address (SYMBOL_SCALE).

Bit-field layer: _BF / Reg below are stand-ins that expose only what this
file uses (bfmap, name, msb, lsb, size(), as_mask(), extract_from()).  Delete
them and import the project's own classes to use those instead.
"""

import re
from dataclasses import dataclass, field
from typing import Optional, Union



class AsmError(Exception):
    """Any assembly-time error (bad operand, out-of-range field, ...)."""

# ---------------------------------------------------------------------------
# Config / assumptions
# ---------------------------------------------------------------------------
WORD_BITS = 16
LITERAL_BITS = 32
LIT_WORDS = LITERAL_BITS // WORD_BITS

SIGNED_IMM = {"ADDI", "SUBI", "CMPI", "MOV", "ADDSP"}   # ADDSP: assumption
UNSIGNED_IMM = {"ANDI", "ORI", "XORI"}
SIGNED_OFFSET = True            # LOAD/STORE offset: assumption
NO_FALLTHROUGH = {"JMP", "RET", "EVENT"}
LITERAL_ALIGN = 2               # words: assumption
LITERAL_ORDER = "lo_first"      # or "hi_first": assumption
SYMBOL_SCALE = 1                # label word address -> value for =label


# ---------------------------------------------------------------------------
# Helpers over the tables
# ---------------------------------------------------------------------------
def _field_for(fmt_name, fmt, operand):
    """Map an operand name of OPCODES to the bit-field of its format."""
    if operand in fmt.bfmap:
        return operand
    if operand in ("rd", "rs"):
        regs = [n for n in ("rd", "rs") if n in fmt.bfmap]
        if len(regs) == 1:
            return regs[0]
    raise AsmError(f"format {fmt_name} has no field for operand {operand!r}")


def _opcode_entries(omap, ops):
    for mnem, spec in ops.items():
        w = omap[spec["format"]].bfmap["_op_"].size()
        yield mnem, w, spec["opcode"]


def validate_isa(omap, ops):
    for fname, fmt in omap.items():
        if "_op_" not in fmt.bfmap:
            raise AsmError(f"format {fname} has no _op_ field")
        covered = 0
        for bf in fmt.bfmap.values():
            if covered & bf.as_mask():
                raise AsmError(f"format {fname}: field {bf.name} overlaps")
            covered |= bf.as_mask()
        if covered != (1 << fmt.size()) - 1:
            raise AsmError(f"format {fname} does not cover all {fmt.size()} bits")
    seen = []
    for mnem, w, v in _opcode_entries(omap, ops):
        if not 0 <= v < (1 << w):
            raise AsmError(f"{mnem}: opcode {v:#b} does not fit {w} bits")
        for m2, w2, v2 in seen:
            k = min(w, w2)
            if (v >> (w - k)) == (v2 >> (w2 - k)):
                raise AsmError(f"opcode prefix clash: {mnem} vs {m2}")
        seen.append((mnem, w, v))
    for mnem, spec in ops.items():
        fmt = omap[spec["format"]]
        for op in spec["operands"]:
            _field_for(spec["format"], fmt, op)


def _fit(what, v, bits, signed):
    if signed:
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    else:
        lo, hi = 0, (1 << bits) - 1
    if not lo <= v <= hi:
        raise AsmError(
            f"{what}={v} out of range [{lo}, {hi}] "
            f"({bits}-bit {'signed' if signed else 'unsigned'})")
    return v & ((1 << bits) - 1)


def _sext(v, bits):
    return v - (1 << bits) if v >> (bits - 1) else v


def _pack(fmt, fields):
    word = 0
    for name, v in fields.items():
        bf = fmt.bfmap[name]
        word |= (v << bf.lsb) & bf.as_mask()
    return word


def _ordered_unique(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out




# ---------------------------------------------------------------------------
# Operands and items
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RegRef:
    n: int

    def __post_init__(self):
        if not 0 <= self.n <= 7:
            raise AsmError(f"no such register R{self.n}")

    def __repr__(self):
        return f"R{self.n}"


def R(n):
    return RegRef(n)


@dataclass(frozen=True)
class Sym:
    """Reference to a label."""
    name: str


@dataclass(frozen=True)
class Lit:
    """`=value` literal-pool operand of LDR; value is an int or a Sym."""
    value: Union[int, Sym]


@dataclass
class Label:
    name: str


@dataclass
class Pool:
    """`.ltorg`: place the pending literal pool here."""


@dataclass
class Instr:
    mnem: str
    ops: tuple = ()


@dataclass
class Placed:
    kind: str                     # 'insn' | 'guard' | 'pad' | 'lit'
    addr: int
    item: Optional[Instr] = None
    lit: Optional[tuple] = None   # literal key for 'lit'
    target: Optional[int] = None  # LDR: literal address; guard: end of pool


@dataclass
class Program:
    base: int
    words: list
    placed: list
    symbols: dict
    warnings: list = field(default_factory=list)
    literal_order: str = LITERAL_ORDER

    def word_at(self, addr):
        return self.words[addr - self.base]

    def literal_at(self, addr):
        a, b = self.word_at(addr), self.word_at(addr + 1)
        lo, hi = (a, b) if self.literal_order == "lo_first" else (b, a)
        return (hi << 16) | lo

    def listing(self):
        disassemble = Disassembler.disassemble
        names = {}
        for n, a in self.symbols.items():
            names.setdefault(a, []).append(n)
        out = []
        for p in self.placed:
            for n in names.pop(p.addr, []):
                out.append(f"{n}:")
            w = self.word_at(p.addr)
            if p.kind == "lit":
                out.append(f"{p.addr:04x}  {w:04x} {self.word_at(p.addr + 1):04x}"
                           f"  .lit 0x{self.literal_at(p.addr):08x}")
            elif p.kind == "pad":
                out.append(f"{p.addr:04x}  {w:04x}       (pad)")
            else:
                tag = "(pool guard) " if p.kind == "guard" else ""
                out.append(f"{p.addr:04x}  {w:04x}       {tag}{disassemble(w, p.addr)}")
        for a in sorted(names):
            for n in names[a]:
                out.append(f"{n}:")
        return "\n".join(out)


def _lit_key(lit):
    v = lit.value
    if isinstance(v, Sym):
        return ("sym", v.name)
    if not -(1 << (LITERAL_BITS - 1)) <= v < (1 << LITERAL_BITS):
        raise AsmError(f"literal {v} does not fit {LITERAL_BITS} bits")
    return ("int", v & ((1 << LITERAL_BITS) - 1))


def _lookup(labels, name):
    try:
        return labels[name]
    except KeyError:
        raise AsmError(f"undefined label {name!r}") from None

class Opcodes:
    from .opcodes_aligned import OPCODE_MAP, OPCODES, OP_NOP, \
        PARAMETER_CLASS, SUM_VALID_OPCODES, EXAMPLE_ENCODINGS, \
        test_local_opcodes

    validate_isa(OPCODE_MAP, OPCODES)


class Disassembler(Opcodes):
    # Disassembler: decode by opcode prefix, like the nested multiplexers
    # ---------------------------------------------------------------------------
    _DECODE = {(w, v): m for m, w, v in \
        _opcode_entries(Opcodes.OPCODE_MAP, Opcodes.OPCODES)}
    _WIDTHS = sorted({w for w, _ in _DECODE})


    @classmethod
    def decode(cls, word):
        """Mnemonic of a 16-bit word, or None for an unassigned opcode."""
        for w in cls._WIDTHS:
            m = cls._DECODE.get((w, word >> (WORD_BITS - w)))
            if m is not None:
                return m
        return None


    @classmethod
    def disassemble(cls, word, addr=None):
        mnem = cls.decode(word)
        if mnem is None:
            return f"???  ; 0x{word:04x}"
        spec = cls.OPCODES[mnem]
        fmt = cls.OPCODE_MAP[spec["format"]]
        ops, note = [], ""
        for name in spec["operands"]:
            bf = fmt.bfmap[_field_for(spec["format"], fmt, name)]
            v = bf.extract_from(word)
            if name in ("rd", "rs"):
                ops.append(f"R{v}")
            elif name[:4] == "disp":
                d = _sext(v, bf.size())
                ops.append(str(d))
                if addr is not None:
                    note = f"  ; -> 0x{addr + 1 + d:04x}"
            elif name[:3] == "imm":
                ops.append(str(_sext(v, bf.size()) if mnem in SIGNED_IMM else v))
            elif name == "offset":
                ops.append(str(_sext(v, bf.size()) if SIGNED_OFFSET else v))
            elif name == "code":
                ops.append(str(v))
        return (mnem + " " + ", ".join(ops)).rstrip() + note




# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------
class Assembler(Opcodes):

    def __init__(self, base=0, literal_align=LITERAL_ALIGN, literal_order=LITERAL_ORDER):
        if literal_order not in ("lo_first", "hi_first"):
            raise ValueError("literal_order must be 'lo_first' or 'hi_first'")
        if literal_align < 1:
            raise ValueError("literal_align must be >= 1")
        self.base = base
        self.literal_align = literal_align
        self.literal_order = literal_order
        self.ldr_max = (1 << (self.OPCODE_MAP["LDR"].bfmap["disp9"].size() - 1)) - 1

    # -- pass 1: layout ------------------------------------------------------
    def _layout(self, items):
        base = self.base
        placed, labels, warnings = [], {}, []
        pending = []            # (Placed LDR, literal key) waiting for a pool
        pending_labels = []     # labels bind to the next instruction placed
        addr = base
        prev_falls = False

        def bind(name, at):
            if name in labels:
                raise AsmError(f"duplicate label {name!r}")
            labels[name] = at

        def align_up(a):
            while (a - base) % self.literal_align:
                a += 1
            return a

        def too_far(entries, here, falls_after):
            # Would a pool flushed right after the instruction at `here`
            # leave some pending LDR out of reach?
            keys = _ordered_unique(k for _, k in entries)
            p = align_up(here + 1 + (1 if falls_after else 0))
            for ldr_addr, k in entries:
                if p + LIT_WORDS * keys.index(k) - (ldr_addr + 1) > self.ldr_max:
                    return True
            return False

        def flush(guard):
            nonlocal addr
            if not pending:
                return
            keys = _ordered_unique(k for _, k in pending)
            g = None
            if guard:                      # code would fall into the pool
                g = Placed("guard", addr)
                placed.append(g)
                addr += 1
            while (addr - base) % self.literal_align:
                placed.append(Placed("pad", addr))
                addr += 1
            where = {}
            for k in keys:
                placed.append(Placed("lit", addr, lit=k))
                where[k] = addr
                addr += LIT_WORDS
            if g is not None:
                g.target = addr
            for ldr, k in pending:
                ldr.target = where[k]
            pending.clear()

        for it in items:
            if isinstance(it, Label):
                pending_labels.append(it.name)
            elif isinstance(it, Pool):
                flush(guard=prev_falls)
                prev_falls = True
            elif isinstance(it, Instr):
                spec = self.OPCODES.get(it.mnem)
                if spec is None:
                    raise AsmError(f"unknown mnemonic {it.mnem!r}")
                if len(it.ops) != len(spec["operands"]):
                    raise AsmError(
                        f"{it.mnem} takes {len(spec['operands'])} operand(s), "
                        f"got {len(it.ops)}")
                lit_key = None
                if it.mnem == "LDR" and isinstance(it.ops[-1], Lit):
                    lit_key = _lit_key(it.ops[-1])
                falls = it.mnem not in NO_FALLTHROUGH
                entries = [(pl.addr, k) for pl, k in pending]
                if lit_key is not None:
                    entries.append((addr, lit_key))
                if entries and too_far(entries, addr, falls):
                    flush(guard=prev_falls)
                for n in pending_labels:
                    bind(n, addr)
                pending_labels.clear()
                pl = Placed("insn", addr, item=it)
                placed.append(pl)
                addr += 1
                if lit_key is not None:
                    pending.append((pl, lit_key))
                prev_falls = falls
            else:
                raise AsmError(f"unsupported item {it!r}")

        for n in pending_labels:
            bind(n, addr)
        if pending:
            if prev_falls:
                warnings.append("code falls through into the literal pool; "
                                "end the function with JMP/RET/EVENT")
            flush(guard=False)
        return placed, labels, warnings

    # -- pass 2: encoding ----------------------------------------------------
    def _encode(self, ins, addr, labels, lit_target):
        spec = self.OPCODES[ins.mnem]
        fmt = self.OPCODE_MAP[spec["format"]]
        fields = {"_op_": spec["opcode"]}
        for name, val in zip(spec["operands"], ins.ops):
            fname = _field_for(spec["format"], fmt, name)
            bits = fmt.bfmap[fname].size()
            what = f"{ins.mnem} {name}"
            if name in ("rd", "rs"):
                if not isinstance(val, RegRef):
                    raise AsmError(f"{what}: expected a register, got {val!r}")
                fields[fname] = val.n
            elif name[:4] == "disp":
                if isinstance(val, Lit):
                    if ins.mnem != "LDR":
                        raise AsmError(f"{ins.mnem}: =literal only valid for LDR")
                    disp = lit_target - (addr + 1)
                elif isinstance(val, Sym):
                    disp = _lookup(labels, val.name) - (addr + 1)
                elif isinstance(val, int):
                    disp = val
                else:
                    raise AsmError(f"{what}: bad operand {val!r}")
                fields[fname] = _fit(f"{what} (at {addr:#06x})", disp, bits, True)
            elif name[:3] == "imm":
                if not isinstance(val, int) or isinstance(val, bool):
                    raise AsmError(f"{what}: expected an integer, got {val!r}")
                fields[fname] = _fit(what, val, bits, ins.mnem in SIGNED_IMM)
            elif name == "offset":
                if not isinstance(val, int) or isinstance(val, bool):
                    raise AsmError(f"{what}: expected an integer, got {val!r}")
                fields[fname] = _fit(what, val, bits, SIGNED_OFFSET)
            elif name == "code":
                if not isinstance(val, int) or isinstance(val, bool):
                    raise AsmError(f"{what}: expected an integer, got {val!r}")
                fields[fname] = _fit(what, val, bits, ins.mnem in SIGNED_IMM)

            else:
                raise AsmError(f"unhandled operand kind {name!r}")
        return _pack(fmt, fields)

    def assemble(self, items):
        placed, labels, warnings = self._layout(items)
        mask32 = (1 << LITERAL_BITS) - 1
        words = []
        nop = _pack(self.OPCODE_MAP["SYS"], {"_op_": self.OP_NOP})
        for p in placed:
            if p.kind == "insn":
                words.append(self._encode(p.item, p.addr, labels, p.target))
            elif p.kind == "guard":
                jmp = Instr("JMP", (p.target - (p.addr + 1),))
                words.append(self._encode(jmp, p.addr, labels, None))
            elif p.kind == "pad":
                words.append(nop)
            elif p.kind == "lit":
                kind, v = p.lit
                if kind == "sym":
                    v = (_lookup(labels, v) * SYMBOL_SCALE) & mask32
                lo, hi = v & 0xFFFF, (v >> 16) & 0xFFFF
                words.extend((lo, hi) if self.literal_order == "lo_first" else (hi, lo))
        assert len(words) == (placed[-1].addr + (LIT_WORDS if placed[-1].kind == "lit" else 1)
                              - self.base) if placed else not words
        return Program(self.base, words, placed, labels, warnings, self.literal_order)

    # ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Text front end
# ---------------------------------------------------------------------------
_LABEL_RE = re.compile(r"^\s*([A-Za-z_.][\w.$]*)\s*:\s*(.*)$")
_REG_RE = re.compile(r"[Rr](\d+)$")


def _parse_value(s):
    try:
        return int(s, 0)
    except ValueError:
        return Sym(s)


def _parse_operand(s):
    m = _REG_RE.match(s)
    if m:
        return RegRef(int(m.group(1)))
    if s.startswith("="):
        return Lit(_parse_value(s[1:].strip()))
    return _parse_value(s)


def parse(text):
    """Assembly text -> list of items.  `;` starts a comment, `name:` is a
    label, `.ltorg` flushes the literal pool, `LDR Rn, =value` pools a literal.
    A bare integer branch/LDR operand is a raw displacement."""
    items = []
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        m = _LABEL_RE.match(line)
        while m:
            items.append(Label(m.group(1)))
            line = m.group(2).strip()
            m = _LABEL_RE.match(line)
        if not line:
            continue
        if line.lower() == ".ltorg":
            items.append(Pool())
            continue
        parts = line.split(None, 1)
        ops = ()
        if len(parts) > 1:
            ops = tuple(_parse_operand(s.strip()) for s in parts[1].split(","))
        items.append(Instr(parts[0].upper(), ops))
    return items


def assemble_text(text, **kw):
    return Assembler(**kw).assemble(parse(text))
