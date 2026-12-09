"""
isa_sim.py - small functional simulator for the 16-bit ISA, used to check
generated code against a reference interpreter.

Model (assumptions are marked):
  * 8 x 32-bit registers, flags Z and LT; ALU ops (incl. MOVR, CMP and the
    immediate forms) set them, MOV/LDR/LOAD/STORE do not.   [MOVR: assumption]
  * Harvard: code is a list of 16-bit words addressed in words; data memory is
    a dict of 32-bit words.
  * PC-relative displacements are in words, relative to the next instruction.
  * LDR reads a 32-bit literal, low half first.
  * Stack: SP counts 32-bit slots, PUSH pre-decrements, CALL pushes PC+1,
    RET pops it. MOVSP rd, imm: rd = SP + imm. ADDSP: SP += signed imm.
  * LOAD/STORE address = rs + signed offset, in the same slot units.
"""

from .isa_asm import (Opcodes, SIGNED_IMM, SIGNED_OFFSET, _field_for,
                     _sext, Disassembler)

MASK = 0xFFFFFFFF


def _signed(v):
    return v - (1 << 32) if v >> 31 else v


class SimError(Exception):
    pass


class Sim:
    def __init__(self, words, base=0, sp=0x10000):
        self.words, self.base = list(words), base
        self.r = [0] * 8
        self.pc, self.sp, self.mem = base, sp, {}
        self.z = self.lt = False
        self.halted = False
        self.steps = 0
        self.max_depth_sp = sp

    # -- helpers ---------------------------------------------------------------
    def _flags(self, result):
        self.z = (result & MASK) == 0
        self.lt = _signed(result & MASK) < 0

    def _fields(self, word, mnem):
        spec = Opcodes.OPCODES[mnem]
        fmt = Opcodes.OPCODE_MAP[spec["format"]]
        out = {}
        for name in spec["operands"]:
            bf = fmt.bfmap[_field_for(spec["format"], fmt, name)]
            v = bf.extract_from(word)
            if name[:4] == "disp":
                v = _sext(v, bf.size())
            elif name[:3] == "imm" and mnem in SIGNED_IMM:
                v = _sext(v, bf.size())
            elif name == "offset" and SIGNED_OFFSET:
                v = _sext(v, bf.size())
            out[name] = v
        return out

    def _push(self, v):
        self.sp -= 1
        self.max_depth_sp = min(self.max_depth_sp, self.sp)
        self.mem[self.sp] = v & MASK

    def _pop(self):
        v = self.mem.get(self.sp, 0)
        self.sp += 1
        return v

    # -- execution -----------------------------------------------------------------
    def step(self):
        idx = self.pc - self.base
        if not 0 <= idx < len(self.words):
            raise SimError(f"PC out of program: {self.pc:#x}")
        word = self.words[idx]
        m = Disassembler.decode(word)
        if m is None:
            raise SimError(f"illegal instruction {word:#06x} at {self.pc:#x}")
        f = self._fields(word, m)
        r = self.r
        nxt = self.pc + 1
        rd, rs = f.get("rd"), f.get("rs")
        if m == "CALL":              # operand is named "rs" but lives in SYS_R's rd field
            rd = rs

        if m in ("ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR", "ASR", "MOVR"):
            a, b = r[rd], r[rs]
            res = {"ADD": lambda: a + b, "SUB": lambda: a - b, "AND": lambda: a & b,
                   "OR": lambda: a | b, "XOR": lambda: a ^ b,
                   "SHL": lambda: a << (b & 31), "SHR": lambda: a >> (b & 31),
                   "ASR": lambda: _signed(a) >> (b & 31), "MOVR": lambda: b}[m]() & MASK
            r[rd] = res
            self._flags(res)
        elif m == "CMP":
            self.z = r[rd] == r[rs]
            self.lt = _signed(r[rd]) < _signed(r[rs])
        elif m in ("ADDI", "SUBI", "ANDI", "ORI", "XORI"):
            a, i = r[rd], f["imm7"]
            res = {"ADDI": a + i, "SUBI": a - i, "ANDI": a & i, "ORI": a | i,
                   "XORI": a ^ i}[m] & MASK
            r[rd] = res
            self._flags(res)
        elif m == "CMPI":
            self.z = _signed(r[rd]) == f["imm7"]
            self.lt = _signed(r[rd]) < f["imm7"]
        elif m == "MOV":
            r[rd] = f["imm10"] & MASK
        elif m == "LDR":
            a = nxt + f["disp9"] - self.base
            lo, hi = self.words[a], self.words[a + 1]
            r[rd] = (hi << 16) | lo
        elif m == "LOAD":
            r[rd] = self.mem.get((r[rs] + f["offset"]) & MASK, 0)
        elif m == "STORE":
            self.mem[(r[rs] + f["offset"]) & MASK] = r[rd]
        elif m in ("JLT", "JLE", "JGT", "JGE", "JZ", "JNZ", "JMP"):
            take = {"JLT": self.lt, "JLE": self.lt or self.z,
                    "JGT": not (self.lt or self.z), "JGE": not self.lt,
                    "JZ": self.z, "JNZ": not self.z, "JMP": True}[m]
            if take:
                nxt += f["disp10"]
        elif m == "PUSH":
            self._push(r[rd])
        elif m == "POP":
            r[rd] = self._pop()
        elif m == "ADDSP":
            self.sp += f["imm8"]
        elif m == "MOVSP":
            r[rd] = (self.sp + f["imm5"]) & MASK
        elif m == "CALL":
            self._push(nxt)
            nxt = r[rd]
        elif m == "RET":
            nxt = self._pop()
        elif m == "EVENT":
            self.halted = True
        elif m == "NOP":
            pass
        else:
            raise SimError(f"unimplemented {m}")
        self.pc = nxt
        self.steps += 1

    def run(self, max_steps=500000):
        while not self.halted:
            if self.steps >= max_steps:
                raise SimError("step limit exceeded")
            self.step()
        return self

    def reg_signed(self, n):
        return _signed(self.r[n])
