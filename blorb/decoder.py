# Autogenerating decoder framework
#


from cyrite.netpp_soc.library.opcode_decoder import Node, Leaf, BitTree, \
    OpcodeDecoder

from cyhdl import *
from myirl.kernel import sensitivity
from myirl.kernel._types import Comment

from cyrite.netpp_soc.mmr import MMRSignal, Reg, BF



class GroupNode(Node):
    def __init__(self, bitfield, group):
        super().__init__(bitfield)
        self.groups = {group}      # every group seen under this node
        self.group  = None         # finalized: single group iff pure entry node

class GroupLeaf(Leaf):
    def __init__(self, bitfield, group):
        super().__init__(bitfield)
        self.group = group

def check_alignment(regmap, ignore='_'):
    """Rule 1: every non-ignored bitfield name must have one (msb,lsb)
    across all Regs. Returns (ok, offenders, table)."""
    table = {}
    for gid, reg in regmap.items():
        for name, bf in reg.bfmap.items():
            if name.startswith(ignore):
                continue
            table.setdefault(name, {}).setdefault((bf.msb, bf.lsb), []).append(gid)
    offenders = {n: pos for n, pos in table.items() if len(pos) > 1}
    return (not offenders), offenders, table

def check_prefix_code(entries):
    """entries: [(name, value, width)] MSB-anchored. Detects duplicates
    and any opcode that is a strict prefix of another."""
    bad = []
    for i,(na,va,wa) in enumerate(entries):
        assert va < (1 << wa), f"{na}: value exceeds width"
        for j,(nb,vb,wb) in enumerate(entries):
            if i == j: continue
            if wa == wb and va == vb:
                bad.append((na, nb, "duplicate"))
            elif wa < wb and (vb >> (wb - wa)) == va:
                bad.append((na, nb, "prefix"))
    return bad


class FieldOpcodeDecoder(OpcodeDecoder):
    keyword = '_op_'                      # match the map, not '_OPCODE_'

    # ---- rule 1+2a/b: split fields into aligned vs conflicting ----------
    def collect_fields(self, formats):
        """formats: {fmt_name: Reg}.
        Returns (aligned, conflicting):
          aligned    : {name: BF}            same (msb,lsb) everywhere -> slice outside tree
          conflicting: {name: {fmt: BF}}     same name, different position -> assigned in tree
        """
        seen = {}
        for fname, reg in formats.items():
            for name, bf in reg.bfmap.items():
                if name.startswith('_'):          # rule 2: ignore '_'-concealed
                    continue
                seen.setdefault(name, {})[fname] = bf

        aligned, conflicting = {}, {}
        for name, by_fmt in seen.items():
            positions = {(bf.msb, bf.lsb) for bf in by_fmt.values()}
            if len(positions) == 1:
                aligned[name] = next(iter(by_fmt.values()))
            else:
                conflicting[name] = by_fmt
        return aligned, conflicting

    # ---- one signal per bitfield definition + one select per opcode ----
    def create_signals(self, aligned, conflicting, opcode_names):
        signals = {}
        fmt_conflicts = {}                        # fmt -> [(signame, BF)]

        # aligned / single-group fields: one unconditional signal each
        for name, bf in aligned.items():
            signals[name] = Signal(intbv(0)[bf.size():])

        # conflicting fields: assigned inside the tree
        for name, by_fmt in conflicting.items():
            sizes = {bf.size() for bf in by_fmt.values()}
            if len(sizes) == 1:                   # same size -> share one signal
                size = sizes.pop()
                signals[name] = Signal(intbv(0)[size:])
                for fname, bf in by_fmt.items():
                    fmt_conflicts.setdefault(fname, []).append((name, bf))
            else:                                 # different size -> group prefix
                for fname, bf in by_fmt.items():
                    sig = f"{fname}_{name}"       # e.g. "BRANCH_imm"
                    sz = bf.size()
                    if sz == 1:
                        signals[sig] = Signal(bool())
                    else:
                        signals[sig] = Signal(intbv(0)[sz:])
                    fmt_conflicts.setdefault(fname, []).append((sig, bf))

        # one-hot selects
        for op in opcode_names:
            signals[f"is_{op}"] = Signal(bool())

        return signals, fmt_conflicts

@container(CONTAINER_BULK)
class DecoderPort:
    def __init__(self, data):
        self.__dict__.update(data)


class FieldBitTree(BitTree):
    """Opcode bit-tree with:
       - one-hot opcode selects:  is_<opcode>
       - group selects:           is_<OPCODE_MAP key>
       - aligned fields extracted outside the tree
       - conflicting fields assigned inside the tree

       Destination signals are accessed exclusively via getsignal(name),
       so a container can be substituted for a plain dictionary.
    """

    def __init__(self,
                 regmap,
                 keyword,
                 opcode_map,
                 opcodes,
                 aligned,
                 fmt_conflicts,
                 signals=None,
                 width=16):

        self.node         = None
        self.width        = width
        self.regmap       = regmap
        self.keyword      = keyword

        self.opcode_map   = opcode_map
        self.opcodes      = opcodes
        self.aligned      = aligned
        self.fmt_conflicts = fmt_conflicts

        # Optional when using a container-backed getsignal() override.
        self.signals      = signals

        self.group_names  = list(opcode_map.keys())
        self.opcode_names = list(opcodes.keys())

        self.select_names = (
            [self.group_sig_name(g)  for g in self.group_names] +
            [self.opcode_sig_name(o) for o in self.opcode_names]
        )

        self._init_lut()

    def getsignal(self, name):
        return getattr(self.signals, name)

    def add_custom_signals(self, signals):
        for gname in self.group_names:
            signals[f"is_group_{gname}"] = Signal(bool())

    def add_resets(self):
        return [ self.getsignal(f"is_group_{g}").set(False) for g in self.group_names ]


    # ------------------------------------------------------------------
    # Signal-name policy
    # ------------------------------------------------------------------
    def group_sig_name(self, group):
        return f"is_group_{group}"

    def opcode_sig_name(self, opcode):
        return f"is_{opcode}"

    # Insert with group tracking
    # ------------------------------------------------------------------
    def insert(self, entry):
        _id, op, val = entry
        group = self.opcodes[_id]["format"]
        self.node = self._insert(self.node, op, val, group, _id)

    def _insert(self, node, op, val, group, _id):
        leaf = GroupLeaf(BF(_id, op.msb, op.lsb), group)

        if node is None:
            n = GroupNode(op, group)
            y = (val & op.as_mask()) >> op.lsb
            n.children[y] = leaf
            return n

        if isinstance(node, GroupLeaf):
            raise ValueError(f"opcode conflict at '{node.name}' vs '{_id}'")

        node.groups.add(group)
        top = node.bf
        x = (val & top.as_mask()) >> top.lsb
        child = node.children[x]

        if op.lsb == top.lsb:
            if child is None:
                node.children[x] = leaf
            else:
                raise ValueError(f"duplicate/prefix conflict: {_id}")

        elif op.lsb < top.lsb:
            if child is None:
                nmsb = top.lsb - 1

                # Encode the group into the new node's bitfield name.
                nbf = BF(f"{group}@{nmsb}", nmsb, op.lsb)

                sub = GroupNode(nbf, group)
                i = (val & nbf.as_mask()) >> nbf.lsb
                sub.children[i] = leaf
                node.children[x] = sub
            else:
                node.children[x] = self._insert(child, op, val, group, _id)
        else:
            raise ValueError(f"prefix conflict: {_id} over existing subtree")

        return node

    # ------------------------------------------------------------------
    # Group finalization
    # ------------------------------------------------------------------
    def finalize_groups(self):
        def walk(node, parent):
            if not isinstance(node, GroupNode):
                return

            pure  = len(node.groups) == 1
            entry = pure and (parent is None or len(parent.groups) > 1)

            node.group = next(iter(node.groups)) if entry else None

            for c in node.children:
                if c is not None:
                    walk(c, node)

        walk(self.node, None)

    def build(self, bulk):
        self.signals = bulk
        for entry in self.process():
            self.insert(entry)
        self.finalize_groups()

    # ------------------------------------------------------------------
    # Emission helpers
    # ------------------------------------------------------------------
    def emit_defaults(self, logic):
        """All group and opcode selects default to False."""
        logic += [
            self.getsignal(name).set(False)
            for name in self.select_names
        ]

    def emit_aligned(self, logic, ir):
        """Aligned/single-group fields are unconditional slices of ir."""
        logic += [
            self.getsignal(name).set(ir[bf.as_slice()])
            for name, bf in self.aligned.items()
        ]

    def leaf_assigns(self, opcode, opname, emitted):
        stmts = []
        group = self.opcodes[opname]["format"]

        # Leaf-level group fallback, e.g. MEMORY/MOV that resolve directly
        # as leaves under the root node.
        if group not in emitted:
            stmts.append(self.getsignal(self.group_sig_name(group)).set(True))

        # One-hot opcode select.
        stmts.append(self.getsignal(self.opcode_sig_name(opname)).set(True))

        # Conflicting fields assigned per group.
        for signame, bf in self.fmt_conflicts.get(group, []):
            s = self.getsignal(signame)
            stmts.append(s.set(opcode[bf.as_slice()]))

        return stmts

    def recurse(self, logic, node, opcode, emitted=frozenset()):
        # Group driver at the first pure node for this group.
        if isinstance(node, GroupNode) and node.group and node.group not in emitted:
            logic += [
                self.getsignal(self.group_sig_name(node.group)).set(True)
            ]
            emitted = emitted | {node.group}

        bf = node.bf
        sl = bf.as_slice()

        _l = logic.If
        chain = None
        none = []

        for i, e in enumerate(node.children):
            if isinstance(e, GroupLeaf):
                _l = _l(opcode[sl] == i).Then(
                    *self.leaf_assigns(opcode, e.name, emitted)
                )
                chain = _l
                _l = chain.Elif

            elif isinstance(e, GroupNode):
                sub = sensitivity.LogicContext()
                sub.If = logic.If
                self.recurse(sub, e, opcode, emitted)

                _l = _l(opcode[sl] == i).Then(
                    Comment(f"group[{i}]"),
                    *sub.body
                )
                chain = _l
                _l = chain.Elif
            else:
                none.append(i)

        if none:
            _l = chain.Else(Comment(f"undef {none}"))
        else:
            _l = chain

        logic.append(_l)

    def emit(self, logic, opcode):
        return self.recurse(logic, self.node, opcode)

class _Decoder(FieldOpcodeDecoder):
    _sanity_check = True
    def decoder_map(self, isa):
        "Create an opcode table compatible to the decoder map generator"
        opcode_map, ops = isa

        def create(x): 
            _type = x["format"]
            r = opcode_map[_type]
            ret = r.compose(_op_ = x["opcode"]).evaluate()
            return ret, r

        opcodes = {}
        for k, i in ops.items():
            a, b = create(i)
            _key = (a, None)
            if _key in opcodes:
                raise KeyError(f"Already registered: {k} : {a} (prev: {opcodes[_key]}")
            opcodes[_key] = (k, b)

        return opcodes, opcode_map, ops

    def gen_decoder(self, clk, reset, ir, opcode_def):
        # opcodes: {(value, None): (name, Reg)}
        opcodes, op_map, ops = self.decoder_map(opcode_def)

        formats, fmt_of_opcode, opcode_names = {}, {}, []
        for name, entry in ops.items():
            opcode_names.append(name)
            fmt = entry["format"]
            reg = op_map.get(fmt)
            fmt_of_opcode[name] = fmt
            if fmt is None:
                print(f"Format for opcode `{name}` not defined")
            elif fmt not in formats:
                formats[fmt] = reg

        assert len(formats) > 0

        # --- sanity gate ---
        if self._sanity_check:
            ok, offenders, _ = check_alignment(formats)
            if not ok:
                raise ValueError(f"unaligned bitfields: {offenders}")

        aligned, conflicting = self.collect_fields(formats)
        signals, fmt_conflicts = self.create_signals(aligned, conflicting, opcode_names)


        bt = FieldBitTree(opcodes, self.keyword,
                            op_map, ops,
                          fmt_of_opcode, fmt_conflicts,
                            width=ir.size())

       
        bt.add_custom_signals(signals)
        # Create a bulk port from the signals dict:
        bulk = DecoderPort(signals)


        inst = self.field_op_decoder(clk, reset, ir, bulk, aligned, bt)
        return inst, bulk

    @block_component
    def field_op_decoder(self, clk : ClkSignal,
        reset : ResetSignal, ir : Signal,
                         dec: DecoderPort.Output,
                         #signals: PassThrough(dict),
                         aligned: PassThrough(dict),
                         bt: PassThrough(BitTree)):
        # NB: skeleton form is clocked; see timing note below.

        # We must pass the signal from the interface:
        bt.build(dec)

        # If we pass clk as None, we're building an async circuit
        if clk is None:
            proc = sensitivity.process(ir)
        else:
            if reset is None:
                proc = sensitivity.process(clk, EDGE=clk.POS)
            else:
                proc = sensitivity.process(clk, EDGE=clk.POS, RESET=reset)

        @proc
        def worker(logic):
            logic += [ s.set(False) for n, s in dec.members().items() if n.startswith("is_") ]
            logic += [ bt.getsignal(n).set(ir[bf.as_slice()]) for n, bf in aligned.items() ]
            logic += [ Comment("Bit tree emit") ]

            logic += bt.add_resets()
            bt.emit(logic, ir)


            # Void:
            # drv = {}
            # logic.get_drivers(drv)
        return instances()

class Device(_Decoder, cyrite_factory.Module):
    width = 16
    def generate(self, opcodes, is_async = False):
        if is_async:
            clk, reset = None, None
        else:
            clk = ClkSignal()
            reset = ResetSignal(False, True)
        cmd = Signal(intbv()[self.width:])
        logic = self.gen_decoder(clk, reset, cmd, opcodes)
        return logic

Decoder = _Decoder
