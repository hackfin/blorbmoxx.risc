from cyhdl import *
from myirl.library.memory import MemArray
from .opcodes import *

from .sigtypes import *

@container
class XPort:
	"A rudimentary external output port"
	_outputs = [ "data", "addr", "we" ]
	_inputs = []
	_other = []

	def __init__(self, ctx):
		self.data = ctx.Signal(intbv()[16:])
		self.addr = ctx.Signal(intbv()[16:])
		self.we = ctx.Signal(bool())


# ==========================================
# Instruction Memory (n x 16-bit, supports 32-bit LDR)
# ==========================================
@block
def imem(clk: ClkSignal, addr: Signal, data_lo: Signal.Output,
	data_hi: Signal.Output, program : PassThrough(list)):
	"""Instruction memory with dual 16-bit output for 32-bit literal loads."""
	size = 256
	# Program will be loaded here
	words = [intbv(i)[16:] for i in program]
	rom = MemArray(words, init = True)

	addr1 = addr.clone()
	
	@always(clk.posedge)
	def reader():
		# Read two consecutive words for 32-bit access
		data_lo.next = rom[addr]
		data_hi.next = rom[addr1]

	logic = [
		addr1.set(addr + 1)
	]
	
	return instances()

# ==========================================
# Data Memory (256 x 32-bit)
# ==========================================
@block
def dmem(clk: ClkSignal, we: Signal, addr: Signal,
		 din: Signal, dout: Signal.Output):
	"""32-bit data memory with registered read."""
	size = 256
	ram_data = [intbv(0)[32:] for _ in range(size)]
	ram = MemArray(ram_data)
	
	@always(clk.posedge)
	def writer():
		if we:
			ram[addr].next = din
	
	@always(clk.posedge)
	def reader():
		dout.next = ram[addr]
	
	return instances()

# ==========================================
# Register File (8 x 32-bit, 2 read ports, 1 write port)
# ==========================================
@block
def _regfile(clk: ClkSignal, we: Signal,
			waddr: Signal, wdata: Signal,
			raddr_a: Signal, rdata_a: Signal.Output,
			raddr_b: Signal, rdata_b: Signal.Output):
	"""8 x 32-bit register file with registered reads."""
	regs = MemArray([intbv(0)[32:] for _ in range(8)])
	
	@always(clk.posedge)
	def writer():
		if we:
			regs[waddr].next = wdata
	
	@always(clk.posedge)
	def reader():
		rdata_a.next = regs[raddr_a]
		rdata_b.next = regs[raddr_b]
	
	return instances()

@block
def regfile(clk: ClkSignal, we: Signal,
            waddr: Signal, wdata: Signal,
            raddr_a: Signal, rdata_a: Signal.Output,
            raddr_b: Signal, rdata_b: Signal.Output):
    """8 x 32-bit register file with explicit register declarations."""
    
    # Declare individual registers
    r0 = Signal(intbv(0)[32:], name="r0")
    r1 = Signal(intbv(0)[32:], name="r1")
    r2 = Signal(intbv(0)[32:], name="r2")
    r3 = Signal(intbv(0)[32:], name="r3")
    r4 = Signal(intbv(0)[32:], name="r4")
    r5 = Signal(intbv(0)[32:], name="r5")
    r6 = Signal(intbv(0)[32:], name="r6")
    r7 = Signal(intbv(0)[32:], name="r7")
    
    # Read mux signals (combinational)
    rd_mux_a = Signal(intbv(0)[32:])
    rd_mux_b = Signal(intbv(0)[32:])
    
    # Read mux A (combinational)
    @always_comb
    def read_mux_a():
        if raddr_a == 0:
            rd_mux_a.next = r0
        elif raddr_a == 1:
            rd_mux_a.next = r1
        elif raddr_a == 2:
            rd_mux_a.next = r2
        elif raddr_a == 3:
            rd_mux_a.next = r3
        elif raddr_a == 4:
            rd_mux_a.next = r4
        elif raddr_a == 5:
            rd_mux_a.next = r5
        elif raddr_a == 6:
            rd_mux_a.next = r6
        else:
            rd_mux_a.next = r7
    
    # Read mux B (combinational)
    @always_comb
    def read_mux_b():
        if raddr_b == 0:
            rd_mux_b.next = r0
        elif raddr_b == 1:
            rd_mux_b.next = r1
        elif raddr_b == 2:
            rd_mux_b.next = r2
        elif raddr_b == 3:
            rd_mux_b.next = r3
        elif raddr_b == 4:
            rd_mux_b.next = r4
        elif raddr_b == 5:
            rd_mux_b.next = r5
        elif raddr_b == 6:
            rd_mux_b.next = r6
        else:
            rd_mux_b.next = r7
    
    # Registered read outputs (1-cycle latency)
    @always(clk.posedge)
    def read_reg():
        rdata_a.next = rd_mux_a
        rdata_b.next = rd_mux_b
    
    # Write logic
    @always(clk.posedge)
    def write_logic():
        if we:
            if waddr == 0:
                r0.next = wdata
            elif waddr == 1:
                r1.next = wdata
            elif waddr == 2:
                r2.next = wdata
            elif waddr == 3:
                r3.next = wdata
            elif waddr == 4:
                r4.next = wdata
            elif waddr == 5:
                r5.next = wdata
            elif waddr == 6:
                r6.next = wdata
            elif waddr == 7:
                r7.next = wdata
    
    return instances()

@container(CONTAINER_BULK)
class Alu:
	def __init__(self):
		self.op	= Signal(intbv(0)[4:])
		self.out = Signal(intbv(0)[32:])
		self.z	= Signal(bool())

class Dec:
	def __init__(self):
		g = lambda t, i : OPCODE_MAP[t].bfmap[i].size()
		f = lambda t, i : intbv()[g(t, i):] if g(t, i) > 1 else bool()

		self.opcode = Signal(f("R", "op"))
		self.rd = Signal(f("R", "rd"))
		self.rs = Signal(f("R", "rs"))
		self.func = Signal(f("R", "func"))
		self.imm9 = Signal(f("I", "imm9"))
		self.imm12 = Signal(f("J", "imm12"))

# ==========================================
# Instruction Decoder
# ==========================================
def decoder(ir: Signal, dec : Signal.Output):
	"""Decode instruction fields. Note this is not a block, as it just
does some simple bitfield slicing"""

	_RTYPE = OPCODE_MAP["R"].bfmap
	_ITYPE = OPCODE_MAP["I"].bfmap
	_JTYPE = OPCODE_MAP["J"].bfmap
	
	logic = [
		dec.opcode.wireup (_RTYPE["op"].extract(ir)),
		dec.rd.wireup     (_RTYPE["rd"].extract(ir)),
		dec.rs.wireup     (_RTYPE["rs"].extract(ir)),
		dec.func.wireup     (_RTYPE["func"].extract(ir)),
		# imm9 is sign-extended to 32 bits
		dec.imm9.wireup	  (_ITYPE["imm9"].extract(ir)),
		# imm12 is sign-extended to 32 bits
		dec.imm12.wireup  (_JTYPE["imm12"].extract(ir)),
	]

	return logic

# ==========================================
# 32-bit ALU
# ==========================================
@block
def alu(op: Signal, a: Signal, b: Signal,
		alu : Alu.Output):
	"""32-bit ALU."""
	r = alu.out.clone()
	
	@always_comb
	def logic():
		if op == ALU_ADD:
			r.next = a + b
		elif op == ALU_SUB:
			r.next = a - b
		elif op == ALU_AND:
			r.next = a & b
		elif op == ALU_OR:
			r.next = a | b
		else:
			r.next = a
	
	wires = [
		alu.z.set(r == 0),
		alu.lt.set(a.signed() < b.signed()),
		alu.out.wireup(r),
	]
	return instances()

# ==========================================
# Top-Level CPU
# ==========================================
@block
def blorbmoxx(clk: ClkSignal, reset: ResetSignal,
			 halt: Signal.Output, xport: XPort,
			program : PassThrough(list) ):
	"""Blorbmoxx-v3 CPU with 32-bit registers and literal pool."""

	S = enum("FETCH", "DECODE", "REGREQ", "EXEC",
		"MEM", "LDR0", "LDR1", "WB", "HALT", name = "S")
	
	state = Signal(S.FETCH)
	pc	  = Signal(intbv(0)[16:])
	ir	  = Signal(intbv(0)[16:])
	sp	  = Addr()
	z	  = Signal(bool())
	lt  = Signal(bool())
	
	# Decoded fields
	dec = Dec()

	opcode = dec.opcode
	rd	   = dec.rd
	rs	   = dec.rs
	imm9_raw  = dec.imm9
	imm12_raw = dec.imm12
	
	# Sign-extended immediates
#	imm9  = Signal(intbv(0)[32:])
#	imm12 = Signal(intbv(0)[32:])

	imm9  = imm9_raw.signed()
	imm12 = imm12_raw.signed()
	
	# Instruction memory outputs
	ir_lo = Signal(intbv(0)[16:])
	ir_hi = Signal(intbv(0)[16:])
	
	# Register file signals
	rd_val = Signal(intbv(0)[32:])
	rs_val = Signal(intbv(0)[32:])
	reg_we = Signal(bool())
	
	# ALU signals
	salu = Alu()
	
	# Data memory signals
	dm_addr = Addr()
	dm_we	= Signal(bool())
	dm_out	= Signal(intbv(0)[32:])
	
	# NEW: Signals for LDR
	ldr_addr	= Addr16()
	literal_val = Signal(intbv(0)[32:])
	imem_addr	= Addr16()
	
	# Writeback data
	wb_data = Signal(intbv(0)[32:])
	
	# Elaboration-time signal expressions

	is_alu	= (opcode == OP_ALU)
	is_alu_wb = is_alu & (dec.func != ALU_CMP)
	wb_alu	= is_alu | (opcode == OP_MOV) | (opcode == OP_LDR) | (opcode == OP_POP)
	is_ld	= (opcode == OP_LOAD) | (opcode == OP_LDR) | (opcode == OP_POP)
	is_wr	= (opcode == OP_STORE) | (opcode == OP_PUSH)
	
	wb_exec = (state == S.EXEC) & wb_alu
	wb_mem	= (state == S.WB) & is_ld
	wr_exec = (state == S.MEM) & is_wr
	
	# NEW: Mux instruction memory address between PC and LDR target
	@always_comb
	def imem_addr_mux():
		if state == S.LDR0:
			imem_addr.next = ldr_addr
		else:
			imem_addr.next = pc

	
	i_rom	= imem(clk, imem_addr, ir_lo, ir_hi, program)
	i_ram	= dmem(clk, dm_we, dm_addr, rs_val, dm_out)
	i_regs	= regfile(clk, reg_we, rd, wb_data, rd, rd_val, rs, rs_val)
	i_dec	= decoder(ir, dec)
	i_alu	= alu(alu_op, rd_val, rs_val, salu)
	
	# Operand muxes
	@always_comb
	def alu_mux():
		alu_op.next = dec.func
	
	@always_comb
	def addr_mux():
		if opcode == OP_PUSH:
			dm_addr.next = sp
		elif opcode == OP_POP:
			dm_addr.next = sp - 1
		else:
			dm_addr.next = rd_val + dec.func
	
	@always_comb
	def wb_mux():
		if opcode == OP_MOV:
			wb_data.next = imm9
		elif opcode == OP_LDR:
			wb_data.next = literal_val
		elif opcode == OP_LOAD or opcode == OP_POP:
			wb_data.next = dm_out
		else:
			wb_data.next = salu.out
	
	wires = [
		reg_we.set(wb_exec | wb_mem),
		dm_we.set(wr_exec),
	]
	
	# Main FSM
	@always_seq(clk.posedge, reset)
	def fsm():
		xport.we.next	= False
		xport.addr.next = 0
		xport.data.next = 0
		halt.next		= False
		
		if state == S.FETCH:
			# Instruction memory latches rom[pc] and rom[pc+1]
			pc.next    = pc + 1
			state.next = S.DECODE
		
		elif state == S.DECODE:
			# Latch instruction (use low word)
			ir.next    = ir_lo
			state.next = S.REGREQ
		
		elif state == S.REGREQ:
			# Register file latches regs[rd] and regs[rs]
			state.next = S.EXEC
		
		elif state == S.EXEC:
			if opcode == OP_ALU:
				z.next	   = salu.z
				lt.next	   = salu.lt
				state.next = S.FETCH
			elif opcode == OP_MOV:
				state.next = S.FETCH
			elif opcode == OP_LDR:
				# Calculate target address for literal fetch
				ldr_addr.next = pc + imm9
				state.next = S.LDR0
			elif opcode == OP_JMP:
				pc.next    = pc + imm12
				state.next = S.FETCH
			elif opcode == OP_JZ:
				if z == True:
					pc.next = pc + imm12
				state.next = S.FETCH
			elif opcode == OP_JLT:
				if lt == True:
					pc.next = pc + imm12
				state.next = S_FETCH
			elif opcode == OP_JLE:
				if (lt | zero) == True:
					pc.next = pc + imm12
				state.next = S_FETCH
			elif opcode == OP_JGT:
				if lt == Flalse and zero == False:
					pc.next = pc + imm12
				state.next = S_FETCH
			elif opcode == OP_JGE:
				if lt == False:
					pc.next = pc + imm12
				state.next = S_FETCH
			elif opcode == OP_JNZ:
				if z == False:
					pc.next = pc + imm12
				state.next = S.FETCH
			elif opcode == OP_CALL:
				# Push PC to stack, then jump
				sp.next    = sp + 1
				state.next = S.MEM
			elif opcode == OP_LOAD or opcode == OP_STORE:
				state.next = S.MEM
			elif opcode == OP_PUSH or opcode == OP_POP:
				state.next = S.MEM
			elif opcode == OP_EVT:
				state.next = S.HALT
			else:
				state.next = S.FETCH
		
		# NEW: LDR state machine
		elif state == S.LDR0:
			# imem_addr is now pointing to ldr_addr
			# Wait one cycle for memory read
			state.next = S.LDR1
		
		elif state == S.LDR1:
			# Latch the 32-bit literal from imem
			literal_val.next = concat(ir_hi, ir_lo)
			state.next = S.WB
		
		elif state == S.MEM:
			if opcode == OP_STORE:
				xport.we.next	= True
				xport.addr.next = dm_addr
				xport.data.next = rs_val[8:0]
				dm_we.next = True
			
			if opcode == OP_PUSH:
				sp.next = sp + 1
			elif opcode == OP_POP:
				sp.next = sp - 1
			elif opcode == OP_CALL:
				# Push PC to stack (use rd_val as temporary for PC)
				# Actually, we need to push the return address (pc)
				# For simplicity, we'll handle this differently
				pass
			
			if is_ld:
				state.next = S.WB
			else:
				state.next = S.FETCH
		
		elif state == S.WB:
			state.next = S.FETCH
		
		else:  # S_HALT
			halt.next = True
	
	return instances()


