# The MOXX variant with improved opcode map


from . import opcodes_aligned # Deprecated include
from myirl.library.array import ReadOnlyIndexer, WriteOnlyIndexer
from cyhdl import *
from myirl.library.memory import MemArray

# =====================================================================
# Signal type aliases
# =====================================================================
Bool   = Signal.Type(bool)
Data16 = Signal.Type(intbv, 16)
Data32 = Signal.Type(intbv, 32)
Addr16 = Signal.Type(intbv, 16)
Ptr    = Signal.Type(intbv, 16)   # pc / sp

# =====================================================================
# Containers (per your skeleton)
# =====================================================================
@container
class XPort:
    "A rudimentary external output port"
    _outputs = [ "data", "addr", "we", "event" ]
    _inputs = []
    _other = []

    def __init__(self, ctx):
        self.data = ctx.Signal(intbv()[16:])
        self.addr = ctx.Signal(intbv()[16:])
        self.event = ctx.Signal(intbv()[8:])
        self.we = ctx.Signal(bool())


@container
class RegisterPort:
    _inputs = [ "we", "addr_a", "addr_b", "waddr", "wdata" ]
    _outputs = [ "rdata_a", "rdata_b" ]
    _other = []

    def __init__(self, AWIDTH=3, DWIDTH=32):
        self.addr_a   = Signal(intbv(0)[AWIDTH:])
        self.addr_b   = Signal(intbv(0)[AWIDTH:])
        self.waddr    = Signal(intbv(0)[AWIDTH:])
        self.wdata    = Signal(intbv(0)[DWIDTH:])
        self.rdata_a  = Signal(intbv(0)[DWIDTH:])
        self.rdata_b  = Signal(intbv(0)[DWIDTH:])
        self.we       = Signal(bool())


@container(CONTAINER_BULK)
class Alu:
    def __init__(self):
        # self.op  = Signal(intbv(0)[6:])   # widened: func codes are 6 bit
        self.out = Signal(intbv(0)[32:])
        self.z   = Signal(bool())
        self.lt  = Signal(bool())


@container
class DataMemory:
    """dmem interface, parametrized by address width."""
    _inputs  = [ "we", "addr", "din" ]
    _outputs = [ "dout" ]
    _other   = []

    def __init__(self, AWIDTH=16):
        self.we   = Signal(bool())
        self.addr = Signal(intbv(0)[AWIDTH:])
        self.din  = Signal(intbv(0)[32:])
        self.dout = Signal(intbv(0)[32:])


# from .decoder_hardcode import Dec, decoder
#

from .decoder import Decoder


# =====================================================================
# OpcodeFunctionSet — instruction semantics as rtl functions
# =====================================================================
class OpcodeFunctionSet:

    @rtl_function
    def JMP(rtl, pc, disp):
        "Currently unused"
        pc.next = pc + disp.signed()

    @rtl_function
    def BRANCH(rtl, taken, pc, disp):
        "Currently unused"
        if taken:
            pc.next = pc + disp.signed()

    @rtl_function
    def ALU(rtl, d, a, b, q):
        if d.is_ADD | d.is_ADDI:
            q.next = a + b
        elif d.is_SUB | d.is_SUBI:
            q.next = a - b
        elif d.is_CMP | d.is_CMPI:
            q.next = a - b
        elif d.is_AND | d.is_ANDI:
            q.next = a & b
        elif d.is_OR | d.is_ORI:
            q.next = a | b
        elif d.is_XOR | d.is_XORI:
            q.next = a ^ b
#        elif func == C.OP_SHL:
#            q.next = a << b[5:0]
#        elif func == C.OP_SHR:
#            q.next = a >> b[5:0]
#        elif func == C.OP_ASR:
#            q.next = a.signed() >> b[5:0]
        elif d.is_MOVR:
            q.next = b
        else:
            q.next = a


# =====================================================================
# SoC base: memories
# =====================================================================
class BaseSoC(cyrite_factory.Module):

    @cyrite_factory.block_component
    def imem(self, clk: ClkSignal, addr: Signal,
             data_lo: Signal.Output, data_hi: Signal.Output,
             program: PassThrough(list)):
        """Instruction memory, dual 16-bit output for 32-bit literal loads."""
        words = [intbv(i)[16:] for i in program]
        rom = MemArray(words, init=True)

        addr1 = addr.clone()

        @always(clk.posedge)
        def reader():
            data_lo.next = rom[addr]
            data_hi.next = rom[addr1]

        logic = [ addr1.set(addr + 1) ]

        return instances()

    @cyrite_factory.block_component
    def dmem(self, clk: ClkSignal, dm: DataMemory):
        """32-bit data memory, registered read, sync write."""
        size = 1 << dm.addr.size()
        ram = MemArray([intbv(0)[32:] for _ in range(size)])

        @always(clk.posedge)
        def access():
            if dm.we:
                ram[dm.addr].next = dm.din
            dm.dout.next = ram[dm.addr]

        return instances()

    @cyrite_factory.block_component
    def cpu(self, clk: ClkSignal, reset: ResetSignal,
            halt: Signal.Output, xport: XPort,
            program: PassThrough(list)):
        """TinyRISC datapath, aligned opcode layout, factored control."""

        S = enum("FETCH", "DECODE", "REGREQ", "EXEC",
                 "MEM", "LDR0", "LDR1", "WB", "RET1", "HALT", name="S")

        # ---- state / datapath registers ----
        state = Signal(S.FETCH)
        pc    = Ptr()
        sp    = Ptr()
        ir    = Data16()
        z     = Bool()
        lt    = Bool()

        assert False, "Not yet implemented, skeleton only"
 


# =====================================================================
# CPU factory
# =====================================================================
class CPUFactory(BaseSoC, Decoder):

    @cyrite_factory.block_component
    def regfile(self, clk: ClkSignal, reg: RegisterPort):
        """8 x 32-bit register file, explicit registers."""
        NREGS = 1 << reg.addr_a.size()
        r = [ Signal(intbv(0)[32:], name=f"r{i}") for i in range(NREGS) ]

        regfile_a = ReadOnlyIndexer(r, name="reg_a")
        regfile_b = ReadOnlyIndexer(r, name="reg_b")
        regfile_w = WriteOnlyIndexer(r, name="reg_w")

        # Make sure to instance them: visible to instances()
        ia = regfile_a[reg.addr_a]
        ib = regfile_b[reg.addr_b]

        @always(clk.posedge)
        def read_reg():
            reg.rdata_a.next = ia
            reg.rdata_b.next = ib

        @always(clk.posedge)
        def write_logic():
            if reg.we:
                regfile_w[reg.waddr].next = reg.wdata

        return instances()

    @cyrite_factory.block_component
    def cpu(self, clk: ClkSignal, reset: ResetSignal,
            halt: Signal.Output, xport: XPort,
            program: PassThrough(list)):
        """TinyRISC datapath, aligned opcode layout, factored control."""

        S = enum("FETCH", "DECODE", "REGREQ", "EXEC",
                 "MEM", "LDR0", "LDR1", "WB", "RET1", "HALT", name="S")

        # ---- state / datapath registers ----
        state = Signal(S.FETCH)
        pc    = Ptr()
        sp    = Ptr()
        ir    = Data16()
        z     = Bool()
        lt    = Bool()

        # ---- containers ----
        sreg = RegisterPort()
        salu = Alu()
        sdm  = DataMemory(16)

        # ---- instruction memory outputs ----
        ir_lo = Data16()
        ir_hi = Data16()

        rd_val = sreg.rdata_a
        rs_val = sreg.rdata_b

        # ---- literal / writeback / ALU ----
        ldr_addr     = Addr16()
        literal_val  = Data32()
        imem_addr    = Addr16()
        wb_data      = Data32()
        alu_b        = Data32()
        alu_q        = salu.out.clone()
        branch_taken = Bool()

        # ---- decoder wiring (generated later) ----
        dec_logic, dec = self.gen_decoder(None, None, ir, 
            (opcodes_aligned.OPCODE_MAP, opcodes_aligned.OPCODES))

        # ---- sign-extended immediate references ----
        imm7_s   = dec.imm7.signed()
        imm10_s  = dec.imm10.signed()
        disp10_s = dec.disp10.signed()
        disp9_s  = dec.disp9.signed()
        offset_s = dec.offset.signed()
        imm8_s   = dec.imm8.signed()

        # ================================================================
        # Control predicates: pure functions of Dec
        # ================================================================
        # register writeback, result ready in EXEC

        wb_exec_src = ((dec.is_group_ALU_R | dec.is_group_ALU_I) & \
            ~(dec.is_CMP | dec.is_CMPI)) \
                      | dec.is_MOV | dec.is_MOV
        # register writeback, result ready after a memory read (WB)
        wb_wb_src   = dec.is_LOAD | dec.is_LDR | dec.is_POP
        # data memory write
        mem_wr_src  = dec.is_STORE | dec.is_PUSH | dec.is_CALL

        # ---- commit gates ----
        wb_exec = (state == S.EXEC) & wb_exec_src
        wb_mem  = (state == S.WB)   & wb_wb_src
        wr_mem  = (state == S.MEM)  & mem_wr_src

        # ================================================================
        # sub-blocks
        # ================================================================
        @always_comb
        def imem_addr_mux():
            if state == S.LDR0:
                imem_addr.next = ldr_addr
            else:
                imem_addr.next = pc

        i_rom  = self.imem(clk, imem_addr, ir_lo, ir_hi, program)
        i_ram  = self.dmem(clk, sdm)
        i_regs = self.regfile(clk, sreg)

        # ---- register file / dmem port wiring ----
        wires = [
            sreg.addr_a.set(dec.rd),
            sreg.addr_b.set(dec.rs),
            sreg.waddr.set(dec.rd),
            sreg.wdata.set(wb_data),
            sreg.we.set(wb_exec | wb_mem),
            sdm.we.set(wr_mem),
        ]

        alu_a = rd_val

        # ---- ALU operand select ----
        @always_comb
        def operand_mux():
            if dec.is_group_ALU_I:
                alu_b.next = imm7_s
            else:
                alu_b.next = rs_val

        # ---- inlined ALU ----
        @always_comb
        def alu_eval():
            OpcodeFunctionSet.ALU(dec, alu_a, alu_b, alu_q)

        wires += [ salu.out.wireup(alu_q) ]

        # ---- flags ----
        @always_comb
        def flag_src():
            if dec.is_CMP:
                salu.z.next  = (rd_val == alu_b)
                salu.lt.next = (rd_val.signed() < alu_b.signed())
            else:
                salu.z.next  = (alu_q == 0)
                salu.lt.next = (alu_q.signed() < 0)

        C = opcodes_aligned

        # ---- branch taken condition ----
        @always_comb
        def branch_taken_logic():
            if dec.is_JMP:
                branch_taken.next = True
            elif dec.is_JZ:
                branch_taken.next = z
            elif dec.is_JNZ:
                branch_taken.next = ~z
            elif dec.is_JLT:
                branch_taken.next = lt
            elif dec.is_JLE:
                branch_taken.next = lt | z
            elif dec.is_JGT:
                branch_taken.next = ~lt & ~z
            elif dec.is_JGE:
                branch_taken.next = ~lt
            else:
                branch_taken.next = False

        # ---- data memory address ----
        @always_comb
        def dm_addr_mux():
            if dec.is_PUSH | dec.is_CALL:
                sdm.addr.next = sp
            elif dec.is_POP | dec.is_RET:
                sdm.addr.next = sp - 1
            else:
                sdm.addr.next = rd_val + offset_s

        # ---- data memory write data ----
        @always_comb
        def dm_din_mux():
            if dec.is_CALL:
                sdm.din.next = pc        # return address
            else:
                sdm.din.next = rs_val

        # ---- writeback data ----
        @always_comb
        def wb_mux():
            if dec.is_MOV:
                wb_data.next = imm10_s
            elif dec.is_LDR:
                wb_data.next = literal_val
            elif dec.is_LOAD | dec.is_POP:
                wb_data.next = sdm.dout
            elif dec.is_MOVSP:
                wb_data.next = sp + dec.imm5
            else:
                wb_data.next = salu.out


        # Truncation of PC
        _A = len(pc)

        # ================================================================
        # main FSM
        # ================================================================
        @always_seq(clk.posedge, reset)
        def fsm():
            xport.we.next   = False
            xport.addr.next = 0
            xport.data.next = 0
            halt.next       = False

            if state == S.FETCH:
                pc.next    = pc + 1
                state.next = S.DECODE

            elif state == S.DECODE:
                ir.next    = ir_lo
                state.next = S.REGREQ

            elif state == S.REGREQ:
                state.next = S.EXEC

            elif state == S.EXEC:
                if branch_taken:
                    pc.next = pc + disp10_s
                    state.next = S.FETCH

                elif (dec.is_group_ALU_R | dec.is_group_ALU_I):
                    z.next     = salu.z
                    lt.next    = salu.lt
                    state.next = S.FETCH

                elif dec.is_MOV | dec.is_MOVSP:
                    state.next = S.FETCH

                elif dec.is_ADDSP:
                    sp.next    = sp + imm8_s
                    state.next = S.FETCH

                elif dec.is_group_MEM:
                    # LOAD/STORE/PUSH/POP/CALL/RET — pc left unchanged here,
                    # so for CALL it still holds the return address
                    state.next = S.MEM

# We might want to eliminated LDR
                elif dec.is_group_LDR:
                    ldr_addr.next = pc + disp9_s
                    state.next = S.LDR0

                elif dec.is_EVENT:
                    state.next = S.HALT

                else:                       # NOP / reserved
                    state.next = S.FETCH

            elif state == S.MEM:
                if dec.is_STORE:
                    xport.we.next   = True
                    xport.addr.next = sdm.addr
                    xport.data.next = rs_val[16:0]

                if dec.is_PUSH | dec.is_CALL:
                    sp.next = sp + 1
                elif dec.is_POP | dec.is_RET:
                    sp.next = sp - 1

                if dec.is_CALL:
                    pc.next = rs_val[_A:]   # jump after pushing return addr

                if dec.is_LOAD | dec.is_POP:
                    state.next = S.WB
                elif dec.is_RET:
                    state.next = S.RET1
                else:
                    state.next = S.FETCH

            elif state == S.LDR0:
                state.next = S.LDR1

            elif state == S.LDR1:
                literal_val.next = concat(ir_hi, ir_lo)
                state.next = S.WB

            elif state == S.WB:
                state.next = S.FETCH

            elif state == S.RET1:
                pc.next    = sdm.dout[_A:]
                state.next = S.FETCH

            else:                            # S.HALT
                halt.next = True
                xport.event.next = dec.code

        return instances()
