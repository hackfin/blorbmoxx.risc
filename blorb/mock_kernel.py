"""
mock_kernel.py - minimal stand-ins for the myirl kernel / bmoxx types so that
asm_context.py can be developed and tested outside the real project.

Only what the context relies on is mirrored:
  * expression nodes carrying `_opid` ('add', 'sub', 'eq', ...) and
    `left` / `right`; constants are ConstInt with `.val`
  * Variable with `.set(expr)` returning an assignment with `.destination()`
    and `.source()`
  * operators build expression nodes (`a == 1` is an expression, not a bool)

`a < b` is built as Gt(b, a) on purpose: the dump of real `_opid`s showed no
'lt'/'le', so comparisons can arrive swapped, with the constant on the left.
Delete this file and import the real classes in the project.
"""

from myirl.kernel import sig as base

def _w(x):
    if isinstance(x, (Expr, base.Var)):
        return x
    if isinstance(x, bool):
        x = int(x)
    if isinstance(x, int):
        return ConstInt(x)
    raise TypeError(f"cannot use {type(x)} in an expression")


class Expr:
    __hash__ = object.__hash__          # __eq__ is overloaded below

    def __add__(s, o): return Add(s, _w(o))
    def __radd__(s, o): return Add(_w(o), s)
    def __sub__(s, o): return Sub(s, _w(o))
    def __rsub__(s, o): return Sub(_w(o), s)
    def __mul__(s, o): return Mul(s, _w(o))
    def __rmul__(s, o): return Mul(_w(o), s)
    def __and__(s, o): return And(s, _w(o))
    def __rand__(s, o): return And(_w(o), s)
    def __or__(s, o): return Or(s, _w(o))
    def __ror__(s, o): return Or(_w(o), s)
    def __xor__(s, o): return Xor(s, _w(o))
    def __rxor__(s, o): return Xor(_w(o), s)
    def __invert__(s): return Not(s)
    def __neg__(s): return Neg(s)

    def __eq__(s, o): return Eq(s, _w(o))
    def __ne__(s, o): return Neq(s, _w(o))
    def __gt__(s, o): return Gt(s, _w(o))
    def __ge__(s, o): return Ge(s, _w(o))
    def __lt__(s, o): return Gt(_w(o), s)      # swapped on purpose
    def __le__(s, o): return Ge(_w(o), s)


class ConstInt(Expr):
    def __init__(self, val):
        self.val = int(val)

    def __repr__(self):
        return f"C:{self.val}"


class BinOp(Expr):
    _opid = None

    def __init__(self, left, right):
        self.left, self.right = left, right

    def __repr__(self):
        return f"({self.left!r} {self._opid} {self.right!r})"


class UnOp(Expr):
    _opid = None

    def __init__(self, operand):
        self.operand = operand

    def __repr__(self):
        return f"({self._opid} {self.operand!r})"


def _binop(name, opid):
    return type(name, (BinOp,), {"_opid": opid})


Add = _binop("Add", "add")
Sub = _binop("Sub", "sub")
Mul = _binop("Mul", "mul")
And = _binop("And", "and")
Or = _binop("Or", "or")
Xor = _binop("Xor", "xor")
Eq = _binop("Eq", "eq")
Neq = _binop("Neq", "ne")
Gt = _binop("Gt", "gt")
Ge = _binop("Ge", "ge")
Lt = _binop("Lt", "lt")       # not produced by the operators above
Le = _binop("Le", "le")


class Not(UnOp):
    _opid = "not"


class Neg(UnOp):
    _opid = "neg"


class Assign:
    """What Variable.set() returns (VariableAssign + Statement in the real code)."""

    def __init__(self, dest, src):
        self._dest, self._src = dest, _w(src)

    def destination(self):
        return self._dest

    def source(self):
        return self._src

    def emit(self, context):
        context.emit_assign(self)

    def __repr__(self):
        return f"{self._dest!r}.set({self._src!r})"


class Variable(Expr):
    def __init__(self, name, size=32):
        self.identifier = name
        self.size = size
        self.location = None

    @property
    def name(self):
        return self.identifier

    def set(self, other):
        return Assign(self, other)

    def __repr__(self):
        return f"U:{self.name}" if self.location is None else f"{self.name}@{self.location}"
