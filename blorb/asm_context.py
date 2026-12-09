"""
asm_context.py - AssemblyContext: lowers the context-sensitive If / For /
assignment IR to the Blorbmoxx ISA (isa_asm.py).

Usage (same shape as the top-level example)::

    context = AssemblyContext("main")
    def func(context):
        yield [ a.set(2), context.If(a == 1).Then(v.set(12)).Else(v.set(-12)), ... ]
    context.Stmts(func(context))
    for line in context.get_assembly():
        print(line)

How it works
  * Statement nodes are plain data. `Stmts` materialises the generator once;
    `get_assembly()` then runs every node's `_emit(context)` TWICE per
    function: a dry "analysis" run that only records how often (and at which
    loop depth) each variable is used, then, after register allocation, the
    real run. Both runs execute the same lowering code, so they cannot diverge.
  * Allocation: R0..R5 hold variables (loop variables first, then by use
    count weighted 10**loop_depth); R6/R7 are scratch. Variables that do not
    fit live in a stack frame (ADDSP / MOVSP + LOAD/STORE).
  * Expressions are never emitted by themselves: `_emit` of a statement calls
    context helpers that dispatch on the node's `_opid` (the `classify`
    adapter below is the only place that knows the kernel's node layout).
  * Calls: call_mode="inline" expands the callee at the call site (callee
    works on the caller's variables, i.e. by reference). call_mode="call"
    emits a real function and CALL/RET with a value-result ABI:
      - up to 4 parameters, in R0..R3 (copy-in; copy-out only for parameters
        the callee assigns)
      - the callee saves/restores the registers it uses beyond its parameters
      - the caller saves R0..R(n-1) that hold other live variables
      - R6/R7 are scratch (caller never keeps values in them across a call)

Integration points with the real kernel (everything else is generic):
  1. classify():  node layout of BinOp/unary/ConstInt/Variable.
  2. Your `_Assign._emit(ctx)` must call `ctx.emit_assign(self)`.
  3. Your `MyFuncWrapper.emit(target, decl=False)` must call
     `target.declare(self)` when decl else `target.call(self)`; the wrapper
     needs `.func` and `.args` (and optionally `.translated`, the generator
     function produced by the AST translation).

ASSUMPTIONS (see also isa_asm.py)
  * After `For(i, range(n))` the variable holds start + n*step (one step past
    the last value), not Python's last value. With unroll_limit it holds the
    last value. Do not rely on the loop variable after the loop.
  * Stack slot = one 32-bit word; ADDSP/MOVSP immediates and the
    LOAD/STORE offset are in those units.
  * `size=` of a Variable is ignored (everything is 32 bit).
"""

import contextlib
import inspect
import itertools
import types
from collections import defaultdict
from dataclasses import dataclass, field

from .isa_asm import (AsmError, Assembler, Instr, Label, Lit, Opcodes,
                     RegRef, Sym)


from .irlsupply import local_factory as asm_factory, AsmFuncWrapper, \
    MyWrapper

MyWrapper.register_forwarder("asm_factory")

from myirl.kernel.loops import For as _For, Range, Iterator, LoopGen as _LoopGen
from myirl.kernel._types import LoopVariable
from myirl.kernel.sensitivity import LogicGenerator, LogicContext

from myirl.emulation.factory_wrapper import DualUseFuncWrapper

class LoopGen(_LoopGen):
    def __init__(self, var, rng, stmts):
        self.var = var
        self.range = rng
        self.stmts = stmts

    def _emit(self, ctx):
        ctx.emit_for(self.var, self.range, self.stmts)


class For(_For):
    _loopgen = LoopGen
    def __init__(self, var, rng):
        self.var = var
        self.iterator = rng

    def Do(self, *args, **kwargs):
        return self._loopgen(self.var, self.iterator, args)

    __call__ = Do


class _ForProcess:
    "Create a For loop"

    _for = For

    def __init__(self, parent):
        self.parent = parent

    def __call__(self, var, rng):
        if isinstance(rng, (range, Range)):
            loop = self._for(var, rng)
#       elif isinstance(arg, (list, tuple)):
#           it = Iterator(arg, name=n)
#           loop = self._for(it)
#       elif isinstance(arg, Iterator):
#           loop = self._for(arg)
        else:
            raise TypeError("Unsupported loop iterator", type(arg))

        # self.parent.store_loopref(n, loop)
        return loop

        

class TooComplex(AsmError):
    """An expression needs more scratch registers than the ISA setup has."""


class Map(Opcodes):
    def _width(fmt, name):
        return Opcodes.OPCODE_MAP[fmt].bfmap[name].size()

    _IMM_BITS = _width("ALU_I", "imm7")
    IMM_MIN, IMM_MAX = -(1 << (_IMM_BITS - 1)), (1 << (_IMM_BITS - 1)) - 1
    UIMM_MAX = (1 << _IMM_BITS) - 1
    _MOV_BITS = _width("MOV", "imm10")
    MOV_MIN, MOV_MAX = -(1 << (_MOV_BITS - 1)), (1 << (_MOV_BITS - 1)) - 1
    _OFF_BITS = _width("MEM", "offset")
    OFF_MAX = (1 << (_OFF_BITS - 1)) - 1          # safe under signed AND unsigned reading
    ADDSP_MAX = (1 << (_width("SYS_I", "imm8") - 1)) - 1

    SCRATCH = (7, 6)                               # taken in this order
    MAX_PARAMS = 4

    CMP_OPS = {"eq", "ne", "lt", "le", "gt", "ge"}
    ARITH_OPS = {"add", "sub", "mul", "and", "or", "xor"}
    COMMUTATIVE = {"add", "mul", "and", "or", "xor"}
    FLIP = {"eq": "eq", "ne": "ne", "lt": "gt", "le": "ge", "gt": "lt", "ge": "le"}
    INVERT = {"eq": "ne", "ne": "eq", "lt": "ge", "le": "gt", "gt": "le", "ge": "lt"}
    JUMP = {"eq": "JZ", "ne": "JNZ", "lt": "JLT", "le": "JLE", "gt": "JGT", "ge": "JGE"}
    BITWISE_MNEM = {"and": ("AND", "ANDI"), "or": ("OR", "ORI"), "xor": ("XOR", "XORI")}


class TransformContext:
    "The transformation context"
    transpile = True
    translated = False
    native = False


def R(n):
    return RegRef(n)


def _s32(c):
    c &= 0xFFFFFFFF
    return c - (1 << 32) if c >> 31 else c



# ---------------------------------------------------------------------------
# Kernel adapter
# ---------------------------------------------------------------------------
def _const_value(e):
    for attr in ("val", "value", "data"):
        v = getattr(e, attr, None)
        if isinstance(v, (int, bool)):
            return int(v)
    return int(e)


def _unary_operand(e):
    for attr in ("operand", "expr", "arg", "a", "value", "right"):
        v = getattr(e, attr, None)
        if v is not None:
            return v
    raise AsmError(f"cannot find the operand of unary node {e!r}")


def classify(e):
    """('const', int) | ('var', v) | ('bin', opid, l, r) | ('un', opid, x)"""
    if isinstance(e, bool):
        return ("const", int(e))
    if isinstance(e, int):
        return ("const", e)
    opid = getattr(e, "_opid", None)
    if opid is not None:
        if hasattr(e, "left") and hasattr(e, "right"):
            return ("bin", opid, e.left, e.right)
        return ("un", opid, _unary_operand(e))
    if type(e).__name__.startswith("Const"):
        return ("const", _const_value(e))
    if hasattr(e, "location") or hasattr(e, "identifier"):
        return ("var", e)
    raise AsmError(f"unsupported expression node {e!r}")


def _is_stmt(x):
    return callable(getattr(x, "_emit", None)) or callable(getattr(x, "emit", None))


_CMP = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b,
        "lt": lambda a, b: a < b, "le": lambda a, b: a <= b,
        "gt": lambda a, b: a > b, "ge": lambda a, b: a >= b}


def _apply(opid, x, y):
    if opid in _CMP:
        return int(_CMP[opid](x, y))
    return _s32({"add": lambda: x + y, "sub": lambda: x - y, "mul": lambda: x * y,
                 "and": lambda: x & y, "or": lambda: x | y,
                 "xor": lambda: x ^ y}[opid]())


# ---------------------------------------------------------------------------
# Statement nodes created by the context factories
# ---------------------------------------------------------------------------
class _If(LogicGenerator):
    def __init__(self, ctx, cond):
        self.ctx, self.cond, self.then_, self.else_ = ctx, cond, [], []
        super().__init__()

    def Then(self, *stmts):
        self.then_.extend(self.ctx._flatten(stmts))
        return self

    def Else(self, *stmts):
        self.else_.extend(self.ctx._flatten(stmts))
        return self

    def _emit(self, ctx):
        ctx.emit_if(self.cond, self.then_, self.else_)

    def collect_logic(self, ctx):
        pass

    def __call__(self, ctx):
        pass

class _While:
    def __init__(self, ctx, cond):
        self.ctx, self.cond = ctx, cond
        self.body = []

    def __call__(self, *stmts):
        self.body.extend(self.ctx._flatten(stmts))
        return self
        
    def _emit(self, ctx):
        ctx.emit_while(self.cond, self.body)


class _Simple:
    def __init__(self, fn):
        self._fn = fn

    def _emit(self, ctx):
        self._fn(ctx)


class CallNode:
    """What an @rtl_function call returns (mock of MyFuncWrapper)."""

    def __init__(self, wrapper):
        self.wrapper = wrapper

    def _emit(self, ctx):
        ctx.call(self)

    def emit(self, target, decl=False):
        target.declare(self) if decl else target.call(self)


def rtl_function(func):
    def _wrapper(*args, **kwargs):
        return CallNode(func, args, kwargs)
    _wrapper.__name__ = "RTL_" + func.__name__
    _wrapper.__wrapped__ = func
    return _wrapper


# ---------------------------------------------------------------------------
# Per-function state
# ---------------------------------------------------------------------------
class _Run:
    def __init__(self, analysis, alloc=None):
        self.analysis = analysis
        self.items = []
        self.alloc = alloc or {}             # id(var) -> ("reg", n) | ("stack", slot)
        self.vars = {}                       # id -> var, first-use order
        self.weight = defaultdict(float)
        self.loopvars = set()
        self.written = set()
        self.loop_depth = 0
        self.push_depth = 0
        self.busy = set()
        self.takes = []                      # (scratch reg, was_spilled) stack


@dataclass
class _Unit:
    label: str
    items: list
    written: set
    formals: list


@dataclass
class _Callee:
    label: str
    formals: list
    unit: _Unit = None
    written: set = field(default_factory=set)      # indices of written formals

from myirl.targets.common import IRTarget

class BMoxx(IRTarget):
    def __init__(self):
        pass

    # If = AsmIf
    
    comment = ";"

    def emit_print(self, *args):
        print("DEBUG PRINT IGNORED")

    def emit_var_assignment(self, ctx, name, value):
        assert not value is None

    def convert_binop(self, other):
        """This should rarely get called, because we mostly use our own
emit handlers"""
        print("DEBUG BINOP", other)
        return other

    def convert_unsigned(self, other, size):
        return other

    def convert_resize(self, expr, sz, signed = None):
        return expr

    def convert_wait_delta(self, dt, cycles):
        return "Ignored wait"

    def convert_boolop(self, expr, is_cond = False):
        print("EXPR", expr)
        return expr

    def emit_assert(self, ctx, cond, msg, level):
        pass
        # assert False

    def from_int(self, val, sz):
        return str(val)

# ---------------------------------------------------------------------------
# The context
# ---------------------------------------------------------------------------
class _AssemblyContext(Map, TransformContext):

    def __init__(self, name="main", *, call_mode="inline", unroll_limit=0,
                 num_regs=6, var_cls=None, max_inline_depth=16):
        if call_mode not in ("inline", "call"):
            raise ValueError("call_mode must be 'inline' or 'call'")
        if not 1 <= num_regs <= 6:
            raise ValueError("num_regs must be 1..6 (R6/R7 are scratch)")
        self.name = name
        self.call_mode = call_mode
        self.unroll_limit = unroll_limit
        self.num_regs = num_regs
        self.max_inline_depth = max_inline_depth
        if var_cls is None:
            from .mock_kernel import Variable as var_cls
        self.var_cls = var_cls
        self._stmts = []
        self._pending_decls = []
        self._compiled = None
        self._run = None

        # `For` loop variable referencing:
        self._lvar = {}
        self.For = _ForProcess(self)
        self.target_class = BMoxx

        # Instead of messages, we can only emit a code
        self.assert_messages = {}
        self.assert_counter = 1 # 0 is no error

    # -- statement factories ---------------------------------------------
    def If(self, cond):
        return _If(self, cond)


#    Different For(i, iterator) scheme
#
#    def store_loopref(self, name, el):
#        self._lvar[name] = el
#
#    def lref(self, name):
#        v = self._lvar[name]
#        if isinstance(v.iterator, Iterator):
#            return v.iterator
#        else:
#            return v.var


    def While(self, cond):
        return _While(self, cond)

    def Assert(self, cond, msg):
        code = self.assert_counter
        self.assert_messages[code] = msg
        self.assert_counter += 1
        return _Simple(lambda ctx: ctx.emit_assert(cond, code))

    _assert = Assert

    def stop(self, code = 0):
        return _Simple(lambda ctx: ctx._ins("EVENT", code))

    def delay(self, n=1):          # timing is ignored in assembly
        return _Simple(lambda ctx: None)

    step = delay

    def _flatten(self, x):
        """Important function: Flattens the statements"""
        if x is None:
            return
        if isinstance(x, DualUseFuncWrapper):
            # Mangle into call node
            yield CallNode(x)
        elif _is_stmt(x):
            yield x
        elif isinstance(x, (list, tuple, types.GeneratorType)):
            for y in x:
                yield from self._flatten(y)
        elif isinstance(x, str):
            print(f"Debug: comment `{x}` ignored")
        else:
            raise AsmError(f"not a statement: {x!r}")



    def Stmts(self, gen):
        self._stmts.extend(self._flatten(gen))
        self._compiled = None

    # -- output --------------------------------------------------------------
    def _compile(self):
        if self._compiled is None:
            self._label_n = itertools.count()
            self._callees, self._unit_order, self._inline_depth = {}, [], 0
            main = self._compile_unit(self.name, self._stmts, [], True)
            for node in self._pending_decls:
                self._callee(node)
            items = list(main.items)
            for u in self._unit_order:
                items.extend(u.items)
            self._compiled = items
        return self._compiled

    def get_items(self):
        return list(self._compile())

    def get_assembly(self):
        return [_fmt(it) for it in self._compile()]

    def get_program(self, **kw):
        return Assembler(**kw).assemble(self._compile())

    # -- units: analysis, allocation, final emission --------------------------
    def _compile_unit(self, label, stmts, formals, is_main):
        outer, outer_depth = self._run, getattr(self, "_inline_depth", 0)
        try:
            self._inline_depth = 0
            ana = self._run = _Run(analysis=True)
            for f in formals:
                self._touch(f)
            self._emit_block(stmts)
            alloc, nslots, saved = self._allocate(ana, formals, is_main)

            fin = self._run = _Run(analysis=False, alloc=alloc)
            for key, loc in alloc.items():
                var = ana.vars[key]
                try:
                    var.location = f"R{loc[1]}" if loc[0] == "reg" else f"[SP+{loc[1]}]"
                except AttributeError:
                    pass
            self._place(label)
            for r in saved:
                self._push(R(r))
            fin.push_depth = 0
            if nslots:
                self._ins("ADDSP", -nslots)
            self._emit_block(stmts)
            if is_main:
                # Always emit a HALT event when main exits
                self._ins("EVENT", 0)
            else:
                if nslots:
                    self._ins("ADDSP", nslots)
                for r in reversed(saved):
                    self._ins("POP", R(r))
                self._ins("RET")
            return _Unit(label, fin.items, ana.written, formals)
        finally:
            self._run, self._inline_depth = outer, outer_depth

    def _allocate(self, ana, formals, is_main):
        alloc, taken = {}, set()
        for i, f in enumerate(formals):      # ABI registers, whatever num_regs says
            alloc[id(f)] = ("reg", i)
            taken.add(i)
        free = [r for r in range(self.num_regs) if r not in taken]
        order = sorted(
            (k for k in ana.vars if k not in alloc),
            key=lambda k: (0 if k in ana.loopvars else 1, -ana.weight[k],
                           list(ana.vars).index(k)))
        slots, saved = 0, []
        for k in order:
            if free:
                r = free.pop(0)
                alloc[k] = ("reg", r)
                if not is_main:
                    saved.append(r)
            else:
                alloc[k] = ("stack", slots)
                slots += 1
        if slots > min(self.OFF_MAX, self.ADDSP_MAX):
            raise AsmError(f"too many spilled variables ({slots})")
        return alloc, slots, sorted(saved)

    # -- low level emission helpers -----------------------------------------
    def _ins(self, mnem, *ops):
        self._run.items.append(Instr(mnem, tuple(ops)))

    def _place(self, name):
        self._run.items.append(Label(name))

    def _label(self, hint):
        if self._run.analysis:
            return f".{hint}"
        return f".{hint}{next(self._label_n)}"

    def _push(self, reg):
        self._ins("PUSH", reg)
        self._run.push_depth += 1

    def _pop(self, reg):
        self._ins("POP", reg)
        self._run.push_depth -= 1

    def _take(self, avoid=()):
        """A scratch register (R7, then R6), never one in `avoid`. If both are
        in use by enclosing sub-expressions, one is pushed on the stack and
        popped again by the matching _give (takes/gives nest like brackets)."""
        run = self._run
        if run.analysis:
            return R(7)
        for n in self.SCRATCH:
            if n not in run.busy and n not in avoid:
                run.busy.add(n)
                run.takes.append((n, False))
                return R(n)
        for n in self.SCRATCH:
            if n not in avoid:
                self._push(R(n))
                run.takes.append((n, True))
                return R(n)
        raise TooComplex("no scratch register available")

    def _give(self, reg):
        run = self._run
        if reg is None or run.analysis:
            return
        n, spilled = run.takes.pop()
        if n != reg.n:
            raise AsmError("internal error: scratch registers released out of order")
        if spilled:
            self._pop(R(n))
        else:
            run.busy.discard(n)

    @contextlib.contextmanager
    def _holding(self, n):
        run = self._run
        if run.analysis:
            yield
            return
        run.busy.add(n)
        try:
            yield
        finally:
            run.busy.discard(n)

    def _emit_stmt(self, s):
        if callable(getattr(s, "_emit", None)):
            s._emit(self)
        else:
            s.emit(self)

    def _emit_block(self, stmts):
        for s in stmts:
            self._emit_stmt(s)

    # -- variables -------------------------------------------------------------
    def _touch(self, var):
        run = self._run
        if run.analysis:
            run.vars.setdefault(id(var), var)
            run.weight[id(var)] += 10 ** min(run.loop_depth, 6)

    def _peek_reg(self, var):
        run = self._run
        if run.analysis:
            return R(0)
        loc = run.alloc.get(id(var))
        if loc is None:
            raise AsmError(f"variable {var!r} was not seen during analysis")
        return R(loc[1]) if loc[0] == "reg" else None

    def _var_reg(self, var):
        self._touch(var)
        return self._peek_reg(var)

    def _slot_offset(self, var):
        off = self._run.alloc[id(var)][1] + self._run.push_depth
        if off > self.OFF_MAX:
            raise AsmError("stack frame offset out of range")
        return off

    def _load_spill(self, var, dst):
        if self._run.analysis:
            return
        self._ins("MOVSP", dst, 0)
        self._ins("LOAD", dst, dst, self._slot_offset(var))

    def _store_spill(self, var, src):
        if self._run.analysis:
            return
        a = self._take(avoid=(src.n,))
        self._ins("MOVSP", a, 0)
        self._ins("STORE", src, a, self._slot_offset(var))
        self._give(a)

    def _read_var(self, var, dst):
        r = self._var_reg(var)
        if r is None:
            self._load_spill(var, dst)
        elif r != dst:
            self._ins("MOVR", dst, r)

    def _var_update(self, var, fn):
        r = self._var_reg(var)
        if r is not None:
            fn(r)
        else:
            t = self._take()
            self._load_spill(var, t)
            fn(t)
            self._store_spill(var, t)
            self._give(t)

    def _refs_reg(self, e, reg):
        k = classify(e)
        if k[0] == "var":
            return self._peek_reg(k[1]) == reg
        if k[0] == "bin":
            return self._refs_reg(k[2], reg) or self._refs_reg(k[3], reg)
        if k[0] == "un":
            return self._refs_reg(k[2], reg)
        return False

    def _is_var_in(self, e, reg):
        k = classify(e)
        return k[0] == "var" and self._peek_reg(k[1]) == reg

    # -- constants -----------------------------------------------------------
    def _try_const(self, e):
        k = classify(e)
        if k[0] == "const":
            return _s32(k[1])
        if k[0] == "bin":
            a, b = self._try_const(k[2]), self._try_const(k[3])
            if a is not None and b is not None and k[1] in self.CMP_OPS | self.ARITH_OPS:
                return _apply(k[1], a, b)
        elif k[0] == "un":
            a = self._try_const(k[2])
            if a is not None:
                if k[1] == "neg":
                    return _s32(-a)
                if k[1] == "not":
                    return int(not a) if self._is_bool(k[2]) else _s32(~a)
        return None

    def _load_const(self, dst, c):
        c = _s32(c)
        if self.MOV_MIN <= c <= self.MOV_MAX:
            self._ins("MOV", dst, c)
        else:
            self._ins("LDR", dst, Lit(c))

    def _is_bool(self, e):
        k = classify(e)
        if k[0] == "bin":
            if k[1] in self.CMP_OPS:
                return True
            return k[1] in ("and", "or") and self._is_bool(k[2]) and self._is_bool(k[3])
        return k[0] == "un" and k[1] == "not" and self._is_bool(k[2])

    # -- expressions -----------------------------------------------------------
    def _as_reg(self, e, avoid=()):
        """(register holding e, scratch to release or None). Never modifies
        a variable's own register. `avoid`: registers that must survive."""
        k = classify(e)
        if k[0] == "var":
            r = self._var_reg(k[1])
            if r is not None:
                return r, None
        t = self._take(avoid=avoid)
        self._eval_into(e, t)
        return t, t

    def _eval_into(self, e, dst):
        c = self._try_const(e)
        if c is not None:
            return self._load_const(dst, c)
        k = classify(e)
        if k[0] == "var":
            return self._read_var(k[1], dst)
        if k[0] == "un":
            return self._eval_unary(e, k[1], k[2], dst)
        _, op, l, r = k
        if op in self.CMP_OPS or (op in ("and", "or") and self._is_bool(l) and self._is_bool(r)):
            return self._materialize_bool(e, dst)
        if op not in self.ARITH_OPS:
            raise AsmError(f"unsupported operation {op!r}")
        if op in self.COMMUTATIVE:
            if self._try_const(l) is not None and self._try_const(r) is None:
                l, r = r, l
            elif (self._refs_reg(r, dst) and not self._is_var_in(l, dst)
                  and (not self._refs_reg(l, dst) or self._is_var_in(r, dst))):
                l, r = r, l
        if self._refs_reg(r, dst) and not self._is_var_in(l, dst):
            # evaluating l into dst would destroy a value r still needs
            t = self._take(avoid=(dst.n,))
            self._eval_into(e, t)
            self._ins("MOVR", dst, t)
            self._give(t)
            return
        self._eval_into(l, dst)
        self._apply_op(op, dst, r)

    def _eval_unary(self, e, op, x, dst):
        if op == "not" and self._is_bool(x):
            return self._materialize_bool(e, dst)
        if op in ("not", "inv", "invert"):
            self._eval_into(x, dst)
            t = self._take(avoid=(dst.n,))
            self._load_const(t, -1)
            self._ins("XOR", dst, t)
            self._give(t)
        elif op in ("neg", "usub"):
            t = self._take(avoid=(dst.n,))
            self._eval_into(x, t)
            self._load_const(dst, 0)
            self._ins("SUB", dst, t)
            self._give(t)
        else:
            raise AsmError(f"unsupported unary operation {op!r}")

    @classmethod
    def _fits(cls, c):
        return cls.IMM_MIN <= c <= cls.IMM_MAX

    def _apply_op(self, op, dst, r):
        rc = self._try_const(r)
        if rc is not None:
            if op == "add" and self._fits(rc):
                return self._ins("ADDI", dst, rc)
            if op == "add" and self._fits(-rc):
                return self._ins("SUBI", dst, -rc)
            if op == "sub" and self._fits(rc):
                return self._ins("SUBI", dst, rc)
            if op == "sub" and self._fits(-rc):
                return self._ins("ADDI", dst, -rc)
            if op in self.BITWISE_MNEM and 0 <= rc <= self.UIMM_MAX:
                return self._ins(self.BITWISE_MNEM[op][1], dst, rc)
            if op == "mul":
                if rc == 0:
                    return self._load_const(dst, 0)
                if rc == 1:
                    return None
                if rc in (2, 4):                  # doubling: no scratch needed
                    for _ in range(rc.bit_length() - 1):
                        self._ins("ADD", dst, dst)
                    return None
                if rc > 0 and rc & (rc - 1) == 0:
                    t = self._take(avoid=(dst.n,))
                    self._load_const(t, rc.bit_length() - 1)
                    self._ins("SHL", dst, t)
                    return self._give(t)
                raise AsmError("no multiply instruction: only constant powers "
                               f"of two are supported (got * {rc})")
        elif op == "mul":
            raise AsmError("no multiply instruction: only constant powers "
                           "of two are supported")
        rreg, rt = self._as_reg(r, avoid=(dst.n,))
        mnem = {"add": "ADD", "sub": "SUB"}.get(op) or self.BITWISE_MNEM[op][0]
        self._ins(mnem, dst, rreg)
        self._give(rt)

    def _materialize_bool(self, e, dst):
        f, end = self._label("bf"), self._label("be")
        self._branch(e, f, False)
        self._load_const(dst, 1)
        self._ins("JMP", Sym(end))
        self._place(f)
        self._load_const(dst, 0)
        self._place(end)

    # -- conditions ---------------------------------------------------------------
    def _compare(self, l, op, r):
        """Emit CMP/CMPI; returns the relation (l OP r) the flags now encode."""
        if self._try_const(l) is not None and self._try_const(r) is None:
            l, r, op = r, l, self.FLIP[op]
        lreg, lt = self._as_reg(l)
        rc = self._try_const(r)
        if rc is not None and self._fits(rc):
            self._ins("CMPI", lreg, rc)
        else:
            rreg, rt = self._as_reg(r, avoid=(lreg.n,))
            self._ins("CMP", lreg, rreg)
            self._give(rt)
        self._give(lt)
        return op

    def _branch(self, e, target, when):
        """Jump to `target` if bool(e) == when, else fall through."""
        c = self._try_const(e)
        if c is not None:
            if bool(c) == when:
                self._ins("JMP", Sym(target))
            return
        k = classify(e)
        if k[0] == "bin" and k[1] in self.CMP_OPS:
            op = self._compare(k[2], k[1], k[3])
            return self._ins(self.JUMP[op if when else self.INVERT[op]], Sym(target))
        if k[0] == "bin" and k[1] in ("and", "or") and self._is_bool(k[2]) and self._is_bool(k[3]):
            if (k[1] == "and") == (not when):
                self._branch(k[2], target, when)
                self._branch(k[3], target, when)
            else:
                skip = self._label("skip")
                self._branch(k[2], skip, not when)
                self._branch(k[3], target, when)
                self._place(skip)
            return
        if k[0] == "un" and k[1] == "not" and self._is_bool(k[2]):
            return self._branch(k[2], target, not when)
        reg, t = self._as_reg(e)                     # plain value: test != 0
        self._ins("CMPI", reg, 0)
        self._give(t)
        self._ins("JNZ" if when else "JZ", Sym(target))

    # -- statements ------------------------------------------------------------------
    def emit_assign(self, st):
        dest, src = st.destination(), st.source()
        if classify(dest)[0] != "var":
            raise AsmError(f"cannot assign to {dest!r}")
        self._touch(dest)
        self._run.written.add(id(dest))
        r = self._peek_reg(dest)
        if r is not None:
            self._eval_into(src, r)
        else:
            t = self._take()
            self._eval_into(src, t)
            self._store_spill(dest, t)
            self._give(t)

    def emit_if(self, cond, then, els):
        k = self._try_const(cond)
        if k is not None:
            return self._emit_block(then if k else els)
        else_l, end_l = self._label("else"), self._label("end")
        self._branch(cond, else_l if els else end_l, False)
        self._emit_block(then)
        if els:
            self._ins("JMP", Sym(end_l))
            self._place(else_l)
            self._emit_block(els)
        self._place(end_l)

    def emit_while(self, cond, body):
        k = self._try_const(cond)
        while_l = self._label("while")
        if k is not None and k:
            self._place(while_l)
            self._emit_block(body)
            self._ins("JMP", Sym(while_l))
            return

        end_l = self._label("end")
        self._place(while_l)
        self._branch(cond, end_l, False)
        self._emit_block(body)
        self._ins("JMP", Sym(while_l))
        self._place(end_l)

    def emit_for(self, var, rng, body):
        if isinstance(rng, range):
            start, stop, step = rng.start, rng.stop, rng.step
        else:
            try:
                start, stop, step = rng
            except (AttributeError, TypeError, ValueError):
                raise AsmError("For needs a static range(...)") from None
        run = self._run
        values = range(start, stop, step)
        self._touch(var)
        run.loopvars.add(id(var))
        run.written.add(id(var))
        if len(values) == 0:
            return
        run.loop_depth += 1
        try:
            if self.unroll_limit and len(values) <= self.unroll_limit:
                for v in values:
                    self._var_update(var, lambda r, v=v: self._load_const(r, v))
                    self._emit_block(body)
                return
            self._var_update(var, lambda r: self._load_const(r, start))
            top = self._label("loop")
            self._place(top)
            self._emit_block(body)
            self._var_update(var, lambda r: self._apply_op("add", r, step))
            op = self._compare(var, "lt" if step > 0 else "gt", stop)
            self._ins(self.JUMP[op], Sym(top))
        finally:
            run.loop_depth -= 1

    def emit_assert(self, cond, code = 0):
        ok = self._label("ok")
        self._branch(cond, ok, True)
        self._ins("EVENT", code)
        self._place(ok)

    # -- calls -------------------------------------------------------------------------
    def declare(self, node):
        """Emit the function itself (decl=True). Called while compiling it is
        emitted right away; called beforehand it is queued."""
        if self._run is None:
            self._pending_decls.append(node)
            self._compiled = None
            return None
        return self._callee(node)

    def call(self, node):
        if self.call_mode == "inline":
            if self._inline_depth >= self.max_inline_depth:
                raise AsmError("recursive call: use call_mode='call'")
            self._inline_depth += 1
            try:
                stmts = self._flatten(self._body(node))
                self._emit_block(stmts)
            finally:
                self._inline_depth -= 1
        else:
            self._real_call(node)

    def _body(self, node):
        func = node.wrapper
        if func.gen_logic is not None:
            return func.logic.body
        else:
            func.run(self) # Run with context
            return func.logic.body

    def _callee(self, node):
        func = node.func
        info = self._callees.get(func)
        if info is not None:
            if info.unit is None:
                raise AsmError(f"recursive function {func.__name__!r} is not supported")
            return info
        params = list(inspect.signature(func).parameters.values())[1:]
        if len(params) > self.MAX_PARAMS:
            raise AsmError(f"{func.__name__}: at most {self.MAX_PARAMS} parameters")
        formals = [self.var_cls(p.name) for p in params]
        used = {c.label for c in self._callees.values()} | {self.name}
        label = func.__name__
        while label in used:
            label += "_"
        info = self._callees[func] = _Callee(label, formals)
        stmts = list(self._flatten(self._body(node, formals)))
        info.unit = self._compile_unit(label, stmts, formals, False)
        info.written = {j for j, f in enumerate(formals) if id(f) in info.unit.written}
        self._unit_order.append(info.unit)
        return info

    def _real_call(self, node):
        info = self._callee(node)
        args, run = list(node.args), self._run
        n = len(args)
        if n != len(info.formals):
            raise AsmError(f"{info.label}: expected {len(info.formals)} arguments, got {n}")
        out = sorted(info.written)
        for j in out:
            if classify(args[j])[0] != "var":
                raise AsmError(f"{info.label}: output argument {j} must be a variable")
            self._touch(args[j])
            run.written.add(id(args[j]))
        dest_ids = {id(args[j]) for j in out}
        save = []
        if not run.analysis:
            owner = {loc[1]: k for k, loc in run.alloc.items() if loc[0] == "reg"}
            save = [r for r in range(n) if r in owner and owner[r] not in dest_ids]
        for r in save:
            self._push(R(r))
        # copy-in
        if n == 1:
            self._eval_into(args[0], R(0))
        else:
            with self._holding(7):
                for a in args:
                    k = classify(a)
                    reg = self._var_reg(k[1]) if k[0] == "var" else None
                    if reg is None:
                        self._eval_into(a, R(7))
                        reg = R(7)
                    self._push(reg)
            for j in reversed(range(n)):
                self._pop(R(j))
        self._ins("LDR", R(7), Lit(Sym(info.label)))
        self._ins("CALL", R(7))
        # copy-out
        if n == 1 and out:
            reg = self._peek_reg(args[0])
            if reg is None:
                self._store_spill(args[0], R(0))
            elif reg != R(0):
                self._ins("MOVR", reg, R(0))
        elif out:
            for j in out:
                self._push(R(j))
            for j in reversed(out):
                reg = self._peek_reg(args[j])
                if reg is not None:
                    self._pop(reg)
                else:
                    self._pop(R(7))
                    self._store_spill(args[j], R(7))
        for r in reversed(save):
            self._pop(R(r))

class AssemblyContext(_AssemblyContext):

    def Instance(self, *args, **kwargs):
        print("INSTANCE", *args)

    def log(self, *args, **kwargs):
        print("LOG>", *args)

    def sequence(self, func):
        def _sequence_wrapper(*args, **kwargs):
            return AsmFuncWrapper(func, args, kwargs)

        return _sequence_wrapper

    def build(self, app):
        seq = app(self)
        stmts = [ s for s in seq ]

        self.Stmts(stmts)
        p = self.get_program()
        print(p.listing())
        return self.get_program().words


# ---------------------------------------------------------------------------
# Text output
# ---------------------------------------------------------------------------
def _fmt_op(o):
    if isinstance(o, RegRef):
        return f"R{o.n}"
    if isinstance(o, Sym):
        return o.name
    if isinstance(o, Lit):
        v = o.value
        if isinstance(v, Sym):
            return "=" + v.name
        return "=" + (hex(v & 0xFFFFFFFF) if abs(v) > 0xFFFF else str(v))
    return str(o)


def _fmt(item):
    if isinstance(item, Label):
        return f"{item.name}:"
    return (f"    {item.mnem:<5} " + ", ".join(_fmt_op(o) for o in item.ops)).rstrip()
