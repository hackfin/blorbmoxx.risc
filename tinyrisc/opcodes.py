# ==========================================
# ISA Definition (16-bit instructions, 32-bit data)
# ==========================================
# Instruction formats:
# R-type: [15:12] op | [11:9] rd | [8:6] rs | [5:0] func
# I-type: [15:12] op | [11:9] rd | [8:0] imm9 (signed)
# J-type: [15:12] op | [11:0] imm12 (signed, PC-relative)

from cyrite.library.soc import *

OP_NOP	 = 0x0
OP_MOV	 = 0x1	# I-type: rd = sign_extend(imm9)
OP_LOAD  = 0x2	# I-type: rd = DMEM[rs + imm9]
OP_STORE = 0x3	# I-type: DMEM[rd + imm9] = rs
OP_ADD	 = 0x4	# R-type: rd = rd + rs
OP_SUB	 = 0x5	# R-type: rd = rd - rs
OP_AND	 = 0x6	# R-type
OP_OR	 = 0x7	# R-type
OP_LDR	 = 0x8	# I-type: rd = IMEM[PC + imm12] (32-bit literal load)
OP_JMP	 = 0x9	# J-type: PC = PC + imm12
OP_JZ	 = 0xA	# J-type: if Z, PC = PC + imm12
OP_JNZ	 = 0xB	# J-type: if !Z, PC = PC + imm12
OP_PUSH  = 0xC	# I-type: push rs to stack
OP_POP	 = 0xD	# I-type: pop rd from stack
OP_CALL  = 0xE	# J-type: push PC, PC = PC + imm12
OP_EVT	 = 0xF


# The opcode map defines the available command types
#

class _BF(BF):
	def extract(self, s):
		if isinstance(s, int):
			return self.extract_from(s)
		else:
			return s[self.as_slice()]

OPCODE_MAP = {
	"R" :  Reg(16, [
		_BF("op", 15, 12),
		_BF("rd", 11, 9),
		_BF("rs", 8, 6),
		_BF("func", 5, 0)
		], 
	),

	"I" :  Reg(16, [
		_BF("op", 15, 12),
		_BF("rd", 11, 9),
		_BF("imm9", 8, 0),
		], 
	),

	"J" :  Reg(16, [
		_BF("op", 15, 12),
		_BF("imm12", 11, 0),
		], 
	),

	"X" :  Reg(16, [
		_BF("op", 15, 12),
		_BF("evt", 11, 8),
		_BF("imm", 7, 0),
		], 
	),

}


# Supply some auxiliary functions


def enc_mov(rd, imm):
	"""MOV Rd, imm9 - Load sign-extended 9-bit immediate"""
	return OPCODE_MAP["I"].compose(op = OP_MOV, rd = rd, imm9 = imm).evaluate()

def enc_ldr(rd, offset):
	"""LDR Rd, [PC+offset] - Load 32-bit literal from PC-relative word address"""
	return OPCODE_MAP["I"].compose(op = OP_LDR, rd = rd, imm9 = offset).evaluate()

def enc_add(rd, rs):
	"""ADD Rd, Rs - Rd = Rd + Rs (accumulate)"""
	return OPCODE_MAP["R"].compose(op = OP_ADD, rd = rd, rs = rs).evaluate()

def enc_store(rd, rs, imm=0):
	"""STORE [Rd+imm], Rs - DMEM[Rd+imm] = Rs"""
	return OPCODE_MAP["R"].compose(op = OP_STORE, rd = rd, rs = rs, func = imm).evaluate()

def enc_halt():
	"""HALT - Stop execution"""
	return OPCODE_MAP["X"].compose(op = OP_EVT, evt = 0, imm = 0).evaluate()


