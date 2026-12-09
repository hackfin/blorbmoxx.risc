"""Tests for asm_context: generated code is RUN on isa_sim and compared with a
reference interpreter.  Run:  python3 test_asm_context.py"""

import random
import sys

from blorb import isa_asm
from blorb.asm_context import (AssemblyContext, TooComplex, _flatten, _s32, classify,
                         rtl_function, CallNode, _If, _For)
from blorb.isa_asm import AsmError, assemble_text
from blorb.isa_sim import Sim, _signed
from blorb.mock_kernel import Variable, ConstInt


# ---------------------------------------------------------------------------
# Reference interpreter (independent of the code generator)
# ---------------------------------------------------------------------------
def _isbool(e):
    k = classify(e)
    if k[0] == "bin":
        return k[1] in ("eq", "ne", "lt", "le", "gt", "ge") or (
            k[1] in ("and", "or") and _isbool(k[2]) and _isbool(k[3]))
    return k[0] == "un" and k[1] == "not" and _isbool(k[2])


def ev(e, env):
    k = classify(e)
    if k[0] == "const":
        return _s32(k[1])
    if k[0] == "var":
        return env[id(k[1])]
    if k[0] == "un":
        x = ev(k[2], env)
        if k[1] == "neg":
            return _s32(-x)
        return int(not x) if _isbool(k[2]) else _s32(~x)
    op, x, y = k[1], ev(k[2], env), ev(k[3], env)
    table = {"add": x + y, "sub": x - y, "mul": x * y, "and": x & y, "or": x | y,
             "xor": x ^ y, "eq": x == y, "ne": x != y, "lt": x < y, "le": x <= y,
             "gt": x > y, "ge": x >= y}
    return _s32(int(table[op]))


def interp(stmts, env, ctx):
    for s in stmts:
        if isinstance(s, _If):
            interp(s.then_ if ev(s.cond, env) else s.else_, env, ctx)
        elif isinstance(s, _For):
            vals = range(s.rng.start, s.rng.stop, s.rng.step)
            for v in vals:
                env[id(s.var)] = v
                interp(s.body, env, ctx)
            if len(vals):
                env[id(s.var)] = _s32(vals.start + len(vals) * vals.step)  # past the end
        elif isinstance(s, CallNode):
            interp(list(_flatten(s.func(ctx, *s.args))), env, ctx)
        elif hasattr(s, "destination"):
            env[id(s.destination())] = ev(s.source(), env)
        # delay/stop/assert closures: no effect in the reference


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------
def read_var(sim, var):
    loc = var.location
    if loc is None:
        return 0
    if loc.startswith("R"):
        return sim.reg_signed(int(loc[1:]))
    off = int(loc[4:-1])
    return _signed(sim.mem.get(sim.sp + off, 0))


def run(build, ref_vars=None, check=True, **kw):
    """build(ctx) -> (stmts, {name: var}). Returns (ctx, sim, values)."""
    ctx = AssemblyContext("main", **kw)
    stmts, vs = build(ctx)
    ctx.Stmts(stmts)
    prog = ctx.get_program()
    assert not prog.warnings, prog.warnings
    sim = Sim(prog.words).run()
    got = {n: read_var(sim, v) for n, v in vs.items()}
    if check:
        env = {id(v): 0 for v in vs.values()}
        interp(list(_flatten(stmts)), env, ctx)
        want = {n: env[id(v)] for n, v in vs.items()}
        names = ref_vars if ref_vars is not None else list(vs)
        for n in names:
            assert got[n] == want[n], (
                f"{n}: simulated {got[n]} != reference {want[n]}\n"
                + "\n".join(ctx.get_assembly()))
    return ctx, sim, got


def V(*names):
    return [Variable(n) for n in names]


# ---------------------------------------------------------------------------
# Directed tests
# ---------------------------------------------------------------------------
def build_user_example(ctx):
    v, i, a = V("v", "i", "a")

    @rtl_function
    def inc(rtl, a):
        yield [a.set(a + 1)]

    return [
        a.set(2), v.set(14),
        ctx.If(a == 1).Then(v.set(12)).Else(v.set(-12)),
        ctx.For(i, range(5))(v.set(v + i)),
        inc(a),
        ctx.For(i, range(3))([ctx.If(i < 2).Then(v.set(v + 1)).Else(v.set(v - 1))]),
    ], {"v": v, "a": a, "i": i}


def test_user_example_all_modes():
    for kw in [dict(), dict(num_regs=2), dict(num_regs=1), dict(unroll_limit=8),
               dict(call_mode="call"), dict(call_mode="call", num_regs=2)]:
        ctx, sim, got = run(build_user_example, ref_vars=["v", "a"], **kw)
        assert (got["v"], got["a"]) == (-1, 3), (kw, got)
    ctx, *_ = run(build_user_example, ref_vars=["v", "a"])
    assert sum(1 for l in ctx.get_assembly() if not l.endswith(":")) == 23


def test_text_matches_items():
    ctx = AssemblyContext("main")
    stmts, _ = build_user_example(ctx)
    ctx.Stmts(stmts)
    from_text = assemble_text("\n".join(ctx.get_assembly()))
    assert from_text.words == ctx.get_program().words


def test_loop_vars_get_registers_first():
    ctx = AssemblyContext("main", num_regs=2)
    a, b, c, i = V("a", "b", "c", "i")
    ctx.Stmts([a.set(1), b.set(2), c.set(3),
               ctx.For(i, range(3))(a.set(a + i), b.set(b + 1))])
    ctx.get_assembly()
    assert i.location == "R0"                 # loop variable first
    assert a.location == "R1"                 # then by weight
    assert b.location.startswith("[SP") and c.location.startswith("[SP")


def test_constants_and_literals():
    def build(ctx):
        a, b, c = V("a", "b", "c")
        return [a.set(70000), b.set(-70000), c.set(0x7FFFFFFF), a.set(a + 100000),
                b.set(b - 0x7FFFFFFF), c.set(c + c), a.set(a & 0xFF), b.set(b | 127),
                c.set(c ^ -1), a.set(a + 64), b.set(b - 64), a.set(a + 63),
                b.set(b + (-64)), c.set(c - (-64)), a.set(a - 65)], {"a": a, "b": b, "c": c}
    run(build)


def test_expression_shapes():
    def build(ctx):
        a, b, c, d = V("a", "b", "c", "d")
        return [
            a.set(5), b.set(9), c.set(-3), d.set(0),
            a.set(b - a),                    # hazard: dst referenced on the right
            b.set(a - b),
            c.set(c - (c + 1)),
            d.set(5 - a),                    # constant on the left
            d.set(7 + d),
            a.set((b + c) - (a + d)),
            b.set(-b),
            c.set(~c),
            d.set(a * 8),
            a.set(4 * a),
            b.set(b ^ b),
            c.set((a + 1) & (b | 3)),
            d.set(a - (b - (c + 1))),        # right-nested, two scratch registers
        ], {"a": a, "b": b, "c": c, "d": d}
    run(build)
    try:
        run(build, num_regs=2)               # spilled operands need extra scratch
    except TooComplex:
        pass


def test_deep_expressions_spill_scratch_registers():
    # a - (b - (c - d)) needs three scratch registers: one is pushed/popped
    def build(ctx):
        a, b, c, d = V("a", "b", "c", "d")
        return [a.set(1), b.set(2), c.set(3), d.set(4),
                d.set(a - (b - (c - d))),
                a.set((a + 100000) - ((b ^ 70000) - ((c & 5) - (d | -9)))),
                b.set(-(c - (d - (a - (b + 1000)))))], {"a": a, "b": b, "c": c, "d": d}
    for kw in [dict(), dict(num_regs=1), dict(num_regs=2)]:
        ctx, sim, got = run(build, **kw)
        assert sim.sp == 0x10000 - (4 - kw.get("num_regs", 6) if kw.get("num_regs", 6) < 4 else 0)
    ctx, *_ = run(build)
    assert any(l.strip().startswith("PUSH") for l in ctx.get_assembly())


def test_conditions():
    def build(ctx):
        a, b, c, r = V("a", "b", "c", "r")
        s = [a.set(3), b.set(-4), c.set(100000), r.set(0)]
        conds = [a == 3, a != 3, a < b, a <= 3, a > b, b >= -4, c > 70000,
                 (a == 3) & (b < 0), (a == 4) | (b == -4), ~(a == 3), ~((a == 3) & (b == -4)),
                 (a < 5) & ((b < -9) | (c > 1)), 5 < a, 3 >= a, ConstInt(1) == 1,
                 ConstInt(2) < 1, a, b - b]
        for n, cnd in enumerate(conds):
            s.append(ctx.If(cnd).Then(r.set(r + (1 << n) % 997)))
        s.append(r.set(r))
        return s, {"a": a, "b": b, "c": c, "r": r}
    for kw in [dict(), dict(num_regs=1)]:
        run(build, **kw)


def test_bool_values():
    def build(ctx):
        a, b, c = V("a", "b", "c")
        return [a.set(3), b.set(4), c.set(a < b), a.set(a == 3), b.set(~(b == 4)),
                c.set(c + (a != 0))], {"a": a, "b": b, "c": c}
    run(build)


def test_nested_loops_and_ranges():
    def build(ctx):
        a, b, i, j, k = V("a", "b", "i", "j", "k")
        return [a.set(0), b.set(1),
                ctx.For(i, range(3))(
                    ctx.For(j, range(i.val if False else 4))(a.set(a + j)),
                    ctx.For(k, range(10, 0, -3))(b.set(b + k)),
                    ctx.For(j, range(5, 5))(a.set(a + 1000)),
                    ctx.For(j, range(0, 100, 40))(a.set(a + 1)),
                    ctx.For(j, range(-3, 3, 2))(b.set(b - j))),
                ], {"a": a, "b": b}
    for kw in [dict(), dict(unroll_limit=5), dict(num_regs=2)]:
        run(build, **kw)


def test_unroll_changes_loop_exit_value():
    i, a = V("i", "a")
    for lim, want in [(0, 3), (8, 2)]:
        ctx = AssemblyContext("main", unroll_limit=lim)
        ctx.Stmts([ctx.For(i, range(3))(a.set(a + 1))])
        ctx.get_assembly()
        sim = Sim(ctx.get_program().words).run()
        assert read_var(sim, i) == want, (lim, read_var(sim, i))


def test_spilled_loop_variable_and_stack_offsets():
    def build(ctx):
        vs = V("a", "b", "c", "d", "i")
        a, b, c, d, i = vs
        return [a.set(1), b.set(2), c.set(3), d.set(4),
                ctx.For(i, range(4))(a.set(a + b * 2), b.set(b + c), c.set(c - d), d.set(d + i))
                ], dict(zip("abcdi", vs))
    run(build, ref_vars=list("abcd"), num_regs=1)
    run(build, ref_vars=list("abcd"), num_regs=3)


def test_errors():
    a, b = V("a", "b")
    for stmts in ([a.set(a * b)], [a.set(a * 3)], [a.set(a * -2)]):
        ctx = AssemblyContext("main")
        ctx.Stmts(stmts)
        try:
            ctx.get_assembly()
        except AsmError:
            pass
        else:
            raise AssertionError(f"expected AsmError for {stmts}")
    ctx = AssemblyContext("main")
    ctx.Stmts([ctx.For(a, range(b.val if hasattr(b, "val") else 3))(a.set(1))]) \
        if False else None


def test_assert_macro_and_stop():
    a, b = V("a", "b")
    ctx = AssemblyContext("main")
    ctx.Stmts([a.set(2), ctx.Assert(a == 2), ctx.delay(3), b.set(7)])
    sim = Sim(ctx.get_program().words).run()
    assert read_var(sim, b) == 7
    ctx = AssemblyContext("main")
    ctx.Stmts([a.set(2), ctx.Assert(a == 3), b.set(7)])
    sim = Sim(ctx.get_program().words).run()
    assert read_var(sim, b) == 0                    # HALTed at the failing assert
    ctx = AssemblyContext("main")
    ctx.Stmts([a.set(1), ctx.stop(), a.set(2)])
    sim = Sim(ctx.get_program().words).run()
    assert read_var(sim, a) == 1


# --- calls -------------------------------------------------------------------
_t, _li = Variable("t"), Variable("li")


@rtl_function
def f_inc(rtl, x):
    yield [x.set(x + 1)]


@rtl_function
def f_mix(rtl, x, y):
    yield [_t.set(y + 3),
           rtl.If(x > _t).Then(x.set(x - _t)).Else(x.set(x + y))]


@rtl_function
def f_loop(rtl, x, y, z):
    yield [rtl.For(_li, range(3))(x.set(x + _li), z.set(z + y)), y.set(y - 1)]


def build_calls(ctx):
    a, b, c, d = V("a", "b", "c", "d")
    return [a.set(5), b.set(-2), c.set(7), d.set(1),
            f_inc(a), f_mix(b, a + 1), f_mix(c, d), f_loop(a, c, d),
            f_inc(d), f_mix(d, 4), f_inc(c), a.set(a + b + c + d),
            ctx.For(Variable("n"), range(0))(f_inc(a)),
            ], {"a": a, "b": b, "c": c, "d": d}


def test_calls_inline_and_real():
    for kw in [dict(), dict(call_mode="call"), dict(call_mode="call", num_regs=3),
               dict(call_mode="call", num_regs=1), dict(call_mode="call", num_regs=2)]:
        try:
            run(build_calls, **kw)
        except AsmError as e:
            raise AssertionError(f"{kw}: {e}") from e


def test_call_mode_emits_functions_and_uses_call_ret():
    ctx = AssemblyContext("main", call_mode="call")
    stmts, _ = build_calls(ctx)
    ctx.Stmts(stmts)
    text = ctx.get_assembly()
    print("DEBUG PROGRAM", "\n".join(text))
    for needle in ("f_inc:", "f_mix:", "f_loop:", "    RET"):
        assert needle in text, needle
    assert any(l.strip().startswith("CALL") for l in text)
    assert text.index("    EVENT 0") < text.index("f_inc:")


def test_call_preserves_caller_registers_and_stack():
    def build(ctx):
        a, b, c, d, e = V("a", "b", "c", "d", "e")
        return [a.set(1), b.set(2), c.set(3), d.set(4), e.set(5),
                f_mix(d, e), f_inc(a), f_loop(b, c, e), a.set(a + b + c + d + e)
                ], dict(zip("abcde", (a, b, c, d, e)))
    ctx, sim, got = run(build, call_mode="call")
    assert sim.sp == 0x10000                        # stack balanced


def test_recursive_call_rejected():
    @rtl_function
    def rec(rtl, x):
        yield [x.set(x + 1), rec(x)]
    x = Variable("x")
    ctx = AssemblyContext("main")
    ctx.Stmts([rec(x)])
    try:
        ctx.get_assembly()
    except AsmError:
        pass
    else:
        raise AssertionError("inline recursion must be rejected")
    ctx = AssemblyContext("main", call_mode="call")
    ctx.Stmts([rec(x)])
    try:
        ctx.get_assembly()
    except AsmError:
        pass
    else:
        raise AssertionError("recursive function must be rejected")


def test_declare_emits_function_without_call():
    ctx = AssemblyContext("main")
    ctx.Stmts([Variable("q").set(1)])
    f_inc(Variable("z")).emit(ctx, decl=True)
    assert "f_inc:" in ctx.get_assembly()


# ---------------------------------------------------------------------------
# Random differential testing
# ---------------------------------------------------------------------------
class Gen:
    def __init__(self, rng, ctx, plain, loops, calls):
        self.rng, self.ctx, self.plain, self.loops, self.calls = rng, ctx, plain, loops, calls
        self.fix = rng.random() < 0.5

    def const(self):
        r = self.rng.random()
        if r < 0.65:
            return self.rng.randint(-70, 70)
        if r < 0.85:
            return self.rng.choice([127, 128, -64, 63, 64, -65, 100, 255, 8, 16])
        return self.rng.choice([70000, -70000, 2 ** 31 - 1, -2 ** 31, 0x12345678, 1000, -1000, 512, -513])

    def expr(self, scope, depth):
        rng = self.rng
        if depth == 0 or rng.random() < 0.3:
            return rng.choice(scope) if rng.random() < 0.7 else ConstInt(self.const())
        op = rng.choice(["add", "sub", "and", "or", "xor", "mul", "neg", "inv", "add", "sub"])
        if op == "neg":
            return -self.expr(scope, depth - 1)
        if op == "inv":
            return ~self.expr(scope, depth - 1)
        l = self.expr(scope, depth - 1)
        if op == "mul":
            k = 2 ** rng.randint(0, 4)
            return l * k if rng.random() < 0.5 else k * l
        r = self.expr(scope, depth - 1)
        return {"add": l + r, "sub": l - r, "and": l & r, "or": l | r, "xor": l ^ r}[op]

    def cmp(self, scope):
        l, r = self.expr(scope, 1), self.expr(scope, 1)
        if not hasattr(l, "left") and not hasattr(l, "location"):
            l = ConstInt(0) + l
        return self.rng.choice([lambda: l == r, lambda: l != r, lambda: l < r,
                                lambda: l <= r, lambda: l > r, lambda: l >= r])()

    def cond(self, scope, depth=1):
        rng = self.rng
        k = rng.random()
        if depth == 0 or k < 0.6:
            return self.cmp(scope)
        a, b = self.cond(scope, depth - 1), self.cond(scope, depth - 1)
        return a & b if k < 0.75 else (a | b if k < 0.9 else ~a)

    def block(self, scope, loops_free, depth, n):
        return [self.stmt(scope, loops_free, depth) for _ in range(n)]

    def stmt(self, scope, loops_free, depth):
        rng = self.rng
        k = rng.random()
        if k < 0.45 or depth == 0:
            dest = rng.choice(self.plain)
            if rng.random() < 0.1:
                return dest.set(self.cond(scope, 0))
            return dest.set(self.expr(scope, 2))
        if k < 0.65:
            s = self.ctx.If(self.cond(scope)).Then(*self.block(scope, loops_free, depth - 1, rng.randint(1, 2)))
            if rng.random() < 0.6:
                s = s.Else(*self.block(scope, loops_free, depth - 1, rng.randint(1, 2)))
            return s
        if k < 0.85 and loops_free:
            lv = loops_free[0]
            start = rng.randint(-3, 3)
            step = rng.choice([1, 1, 2, -1, -2])
            stop = start + rng.randint(0, 4) * (1 if step > 0 else -1)
            body = self.block(scope + [lv], loops_free[1:], depth - 1, rng.randint(1, 3))
            return self.ctx.For(lv, range(start, stop, step))(*body)
        if self.calls:
            x, y, z = rng.sample(self.plain, 3)
            kind = rng.choice(["inc", "mix", "loop"])
            if kind == "inc":
                return f_inc(x)
            if kind == "mix":
                arg = y + rng.randint(-3, 3) if rng.random() < 0.5 else y
                return f_mix(x, arg)
            return f_loop(x, y, z)
        return rng.choice(self.plain).set(self.expr(scope, 1))


def random_program(seed, **kw):
    rng = random.Random(seed)
    a, b, c, d, i, j = V("a", "b", "c", "d", "i", "j")
    ctx = AssemblyContext("main", **kw)
    g = Gen(rng, ctx, [a, b, c, d], [i, j], calls=True)
    init = [v.set(g.const()) for v in (a, b, c, d)]
    body = g.block([a, b, c, d], [i, j], 3, rng.randint(2, 6))
    return ctx, init + body, {"a": a, "b": b, "c": c, "d": d}


CONFIGS = [dict(), dict(num_regs=2), dict(unroll_limit=4), dict(call_mode="call"),
           dict(call_mode="call", num_regs=3), dict(num_regs=1, unroll_limit=3)]


def test_random_programs(n=250):
    skipped = compiled = 0
    for cfg_n, kw in enumerate(CONFIGS):
        for seed in range(n):
            ctx, stmts, vs = random_program(seed * 7 + cfg_n, **kw)
            ctx.Stmts(stmts)
            try:
                prog = ctx.get_program()
            except TooComplex:
                skipped += 1
                continue
            except AsmError as e:
                raise AssertionError(f"seed={seed*7+cfg_n} cfg={kw}: {e}") from e
            sim = Sim(prog.words).run()
            env = {id(v): 0 for v in list(vs.values())}
            interp(list(_flatten(stmts)), env, ctx)
            for name, v in vs.items():
                got = read_var(sim, v)
                assert got == env[id(v)], (
                    f"seed={seed*7+cfg_n} cfg={kw} var {name}: sim {got} != ref {env[id(v)]}\n"
                    + "\n".join(ctx.get_assembly()))
            assert sim.sp == 0x10000 - _frame(ctx), "stack imbalance"
            compiled += 1
    total = n * len(CONFIGS)
    assert compiled >= 0.9 * total, f"too many TooComplex skips: {skipped}/{total}"
    return compiled, skipped


def _frame(ctx):
    # main's spill frame size = number of stack slots in the main unit
    for it in ctx.get_items():
        if getattr(it, "mnem", None) == "ADDSP":
            return -it.ops[0]
        if getattr(it, "mnem", None) not in (None, "PUSH"):
            break
    return 0


def main():
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith("test_") and k != "test_random_programs"]
    for name, fn in tests:
        fn()
        print(f"ok   {name}")
    compiled, skipped = test_random_programs()
    print(f"ok   test_random_programs ({compiled} programs run, {skipped} skipped as too complex)")
    print(f"\n{len(tests) + 1} tests passed")


if __name__ == "__main__":
    main()
