# ==========================================
# ISA Definition (16-bit instructions, 32-bit data)
# ==========================================
# Instruction formats:
# R-type: [15:12] op | [11:9] rd | [8:6] rs | [5:0] func
# I-type: [15:12] op | [11:9] rd | [8:0] imm9 (signed)
# J-type: [15:12] op | [11:0] imm12 (signed, PC-relative)

from .aux import Reg, _BF

# ==========================================
# Revised ISA with Comparison Branches
# ==========================================

OP_EVT   = 0x0 #
OP_MOV   = 0x1
OP_LOAD  = 0x2
OP_STORE = 0x3
OP_ALU   = 0x4  # Consolidated: ADD/SUB/AND/OR via func field
OP_JLT   = 0x5  # New: J-type
OP_JLE   = 0x6  # New: J-type
OP_JGT   = 0x7  # New: J-type
OP_LDR   = 0x8
OP_JMP   = 0x9
OP_JZ    = 0xA
OP_JNZ   = 0xB
OP_JGE   = 0xC  # New: J-type (moved PUSH to I-type func field)
OP_PUSH  = 0xD  # I-type
OP_POP   = 0xE  # I-type
OP_CST   = 0xF  # Custom ( Free)

MOVR = 0x00

# ALU function codes (for OP_ALU)
ALU_ADD = 0x0
ALU_SUB = 0x1
ALU_AND = 0x2
ALU_OR  = 0x3
ALU_XOR  = 0x4
ALU_CMP  = 0x5
ALU_ADDI  = 0x6
ALU_SUBI  = 0x7
ALU_MOV  = 0x8
ALU_NOT  = 0x9
ALU_NEG  = 0xa
ALU_SHLI  = 0xb
ALU_SHRI  = 0xc
ALU_ASRI  = 0xd

# EVT codes (for OP_EVT)
EVT_HALT = 0x0
EVT_CALL = 0x1
EVT_CALLR = 0x2
EVT_RET = 0x3
EVT_JR = 0x4
EVT_MOVSP = 0x5
EVT_ADDSP = 0x6
# Future: EVT_TRAP, EVT_SYSCALL, etc.

# The opcode map defines the available command types
#

N = 16


OPCODE_MAP = {
	"R" :  Reg(N, [
		_BF("_op_", 15, 12),
		_BF("rd", 11, 9),
		_BF("rs", 8, 6),
		_BF("func", 5, 0)
		], flags = Reg.VOLATILE
	),

	"I" :  Reg(N, [
		_BF("_op_", 15, 12),
		_BF("rd", 11, 9),
		_BF("imm9", 8, 0),
		], flags = Reg.VOLATILE
	),

	"J" :  Reg(N, [
		_BF("_op_", 15, 12),
		_BF("imm12", 11, 0),
		], flags = Reg.VOLATILE
	),

	"X" :  Reg(N, [
		_BF("_op_", 15, 12),
		_BF("evt", 11, 8),
		_BF("imm", 7, 0),
		], flags = Reg.VOLATILE
	),

	'XR' : Reg(N, [
		_BF("_op_", 15, 12),
		_BF("evt", 11, 8),
		_BF("rr", 2, 0),   # bits 7:3 reserved = 0
		], flags = Reg.VOLATILE
	)
}


# Supply some auxiliary functions

# Note: Opcode helpers for automated ICE moved to assembler module


# 1. Declarative Opcode Table
# ------------------------------------------
# Each opcode is defined with:
#	- format: which Reg layout to use ("R", "I", "J", "X")
#	- mnemonic: assembly name
#	- operands: list of operand types
#		"rd", "rs"	 -> register (R0-R7)
#		"imm9"		 -> 9-bit signed immediate
#		"imm12"		 -> 12-bit signed immediate (PC-relative)
#		"label"		 -> PC-relative label (auto-resolved)
#		"func"		 -> 6-bit function code (for R-type)

# ------------------------------------------
# 1. Enhanced Opcode Table with Embedded Values
# ------------------------------------------
OPCODES = {
    # "NOP":    {"format": "R", "opcode": OP_NOP, "operands": []},
    "MOV":    {"format": "I", "opcode": OP_MOV, "operands": ["rd", "imm9"]},
    "LOAD":   {"format": "R", "opcode": OP_LOAD, "operands": ["rd", "rs", "func"]},
    "STORE":  {"format": "R", "opcode": OP_STORE, "operands": ["rd", "rs", "func"]},
    "ADD":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_ADD},
    "SUB":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_SUB},
    "AND":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_AND},
    "OR":     {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_OR},
    "CMP":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_CMP},

	"ADDI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "pow2"],  "func": ALU_ADDI},
	"SUBI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "pow2"],  "func": ALU_SUBI},
	"MOVR":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"],    "func": ALU_MOV},
	"XOR":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"],    "func": ALU_XOR},
	"NOT":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"],    "func": ALU_NOT},
	"NEG":    {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"],    "func": ALU_NEG},
	"SHLI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "shamt"], "func": ALU_SHLI},
	"SHRI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "shamt"], "func": ALU_SHRI},
	"ASRI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "shamt"], "func": ALU_ASRI},

    "ADDI":   {"format": "R", "opcode": OP_ALU, "operands": ["rd", "rs"], "func": ALU_ADDI},
    "LDR":    {"format": "I", "opcode": OP_LDR, "operands": ["rd", "imm9"]},
    "JMP":    {"format": "J", "opcode": OP_JMP, "operands": ["label"]},
    "JZ":     {"format": "J", "opcode": OP_JZ, "operands": ["label"]},
    "JNZ":    {"format": "J", "opcode": OP_JNZ, "operands": ["label"]},
    "JLT":    {"format": "J", "opcode": OP_JLT, "operands": ["label"]},
    "JLE":    {"format": "J", "opcode": OP_JLE, "operands": ["label"]},
    "JGT":    {"format": "J", "opcode": OP_JGT, "operands": ["label"]},
    "JGE":    {"format": "J", "opcode": OP_JGE, "operands": ["label"]},
	"PUSH":   {"format": "I", "opcode": OP_PUSH, "operands": ["rd"]},   # pushes the value of rd
	"POP":    {"format": "I", "opcode": OP_POP,  "operands": ["rd"]},
}


OPCODES.update({
#    optional
#    "CALL":  {"format": "J",  "opcode": OP_EVT, "evt": EVT_CALL,  "operands": ["label"]},

    "EVT":  {"format": "X",  "opcode": OP_EVT, "operands": ["evt", "label8"]},
    "HALT":  {"format": "X",  "opcode": OP_EVT, "evt": EVT_HALT,  "operands": ["label8"]},
    "CALL":  {"format": "X",  "opcode": OP_EVT, "evt": EVT_CALL,  "operands": ["label8"]},
    "CALLR": {"format": "XR", "opcode": OP_EVT, "evt": EVT_CALLR, "operands": ["rr"]},
    "RET":   {"format": "X",  "opcode": OP_EVT, "evt": EVT_RET,   "operands": []},
    "JR":    {"format": "XR", "opcode": OP_EVT, "evt": EVT_JR,    "operands": ["rr"]},
    "MOVSP": {"format": "XR", "opcode": OP_EVT, "evt": EVT_MOVSP, "operands": ["rr"]},
    "ADDSP": {"format": "X",  "opcode": OP_EVT, "evt": EVT_ADDSP, "operands": ["imm8"]},
})

_OPCODES = {
	"NOP":	  {"format": "R", "opcode": 0x0, "operands": []},
	"MOV":	  {"format": "I", "opcode": 0x1, "operands": ["rd", "imm9"]},
	"LOAD":   {"format": "I", "opcode": 0x2, "operands": ["rd", "rs", "imm9"]},
	"STORE":  {"format": "R", "opcode": 0x3, "operands": ["rd", "rs", "func"]},
	"ADD":	  {"format": "R", "opcode": 0x4, "operands": ["rd", "rs"]},
	"SUB":	  {"format": "R", "opcode": 0x5, "operands": ["rd", "rs"]},
	"AND":	  {"format": "R", "opcode": 0x6, "operands": ["rd", "rs"]},
	"OR":	  {"format": "R", "opcode": 0x7, "operands": ["rd", "rs"]},
	"LDR":	  {"format": "I", "opcode": 0x8, "operands": ["rd", "imm9"]},
	"JMP":	  {"format": "J", "opcode": 0x9, "operands": ["label"]},
	"JZ":	  {"format": "J", "opcode": 0xA, "operands": ["label"]},
	"JNZ":	  {"format": "J", "opcode": 0xB, "operands": ["label"]},
	"PUSH":   {"format": "I", "opcode": 0xC, "operands": ["rs"]},
	"POP":	  {"format": "I", "opcode": 0xD, "operands": ["rd"]},
	"CALL":   {"format": "J", "opcode": 0xE, "operands": ["label"]},
	"EVT":	  {"format": "X", "opcode": 0xF, "operands": ["evt", "imm"]},
}



