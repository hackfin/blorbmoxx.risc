# Testing the MOXX processor
#

from cyhdl import *

from blorb.moxx import  CPUFactory, XPort
from blorb.asm_context import AssemblyContext, rtl_function as _rtl_asm_, \
    asm_factory
from blorb.isa_asm import AsmError, assemble_text
from blorb.mock_kernel import Variable, ConstInt


def V(*names):
    return [Variable(n) for n in names]


class Program(AssemblyContext):
    @cyrite_method.sequence
    def _inc(self, a):
        a.next = a + 1

    inc = _inc

    @asm_factory.program
    def application(self):

        v, i, a, z = V("v", "i", "a", "z")

        @self.sequence
        def main():
            "The assembly 'main'"

            a.next = 2
            v.next = 14
            if a == 1:
                v.next = 12
            else:
                v.next = -12

            assert v == -12, "Failed test 1"
            for i in range(5):
                v.next = v + i

            assert v == -2, "Failed test 2"
            self.inc(a) # this is unrolled like a macro
            for i in range(6):
                if i < 3:
                    v.next = v + 2
                else:
                    v.next = v - 1

            assert v == 1, "Failed test 3"
            self.inc(a)
            z.next = 0
            while z < 6:
                self.inc(z)
                self.inc(a)

            assert z == 6, "Failed z"
            assert a == 10, "Failed a"

        return main



class Setup(CPUFactory):
    def assemble(self, func = None):
        if func is None:
            ctx = Program("main")
            app = ctx.application()
            return ctx.build(app)

        ctx = AssemblyContext("main")
        stmts = func(ctx)
        ctx.Stmts(stmts)
        p = ctx.get_program()
        print(p.listing())
        return ctx.get_program().words


    @cyrite_factory.testbench("ns")
    def testbench(self, program):
        clk   = self.ClkSignal()
        reset = self.ResetSignal(0, 1)
        halt  = self.Signal(bool())
        xport = XPort(self)

        # Here, we instance a hardware design
        uut = self.cpu(clk, reset, halt, xport, program)

        # From here, we run co-routines in native Python
        @self.always(delay(5))
        def clkgen():
            clk.next = ~clk
        
        @self.always(clk.posedge)
        def check():
            if xport.we:
                print("WRITE", xport.data)
                assert xport.addr == 0x3f, f"Expected 0x3f, got bad address {hex(int(xport.addr))}"
        
        @self.sequence
        def main():
            # Reset
            reset.next = True
            yield clk.negedge
            yield 4 * (clk.posedge,)
            yield clk.negedge
            reset.next = False

            print("Reset release")
            
            # Run until HALT
            yield 600 * (clk.posedge,)
            yield delay(1)
            
            assert halt == True and xport.event == 0, "CPU Test failed"
            print("PASS: Literal pool load and XPort store successful")
            
            raise StopSimulation
        
        return instances() 





def test_processor():
    def build_user_example(ctx):
        v, i, a, z = V("v", "i", "a", "z")

        @_rtl_asm_
        def inc(rtl, a):
            "Inlined assembly function"
            yield [a.set(a + 1)]

        return [
            a.set(2), v.set(14),
            ctx.If(a == 1).Then(v.set(12)).Else(v.set(-12)),
            ctx._assert(v == -12, 1),
            ctx.For(i, range(5))(v.set(v + i)),
            ctx._assert(v == -2, 2),
            inc(a), # this is unrolled like a macro
            ctx.For(i, range(6))(
                ctx.If(i < 3).Then(
                    v.set(v + 2))
                .Else(v.set(v - 1))
            ),
            ctx._assert(v == 1, 3),
            inc(a), # this is unrolled like a macro
            # If this condition is not met, we will halt the CPU
            # with an event code 4
            z.set(0),
            ctx.While(z < 6)(inc(z), inc(a)),
            ctx._assert(z == 6, 4),
            ctx._assert(a == 10, 5),
        ]



    from yosys.simulator import CXXRTL, CXXRTLVerilog
    m = Setup("tinyrisc_v3", CXXRTLVerilog)

    program = m.assemble()

    tb_inst = m.testbench(program)
    tb_inst.run(-1, debug=True, wavetrace="/tmp/blorbmoxx.vcd", recompile=False)



if __name__ == "__main__":
    test_processor()
