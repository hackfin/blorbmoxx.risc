from tinyrisc.aux import Reg, _BF

# The prefix opcode map
#
# This means, that OP_OPCODE definitions can not just be changed
# randomly! It's in fact a small huffman tree.
#
# 00xxxxxx            → ALU_R        (6-bit ops, top-2 = 00)
# 01xxxxxx            → MEM          (3-bit ops, top-2 = 01)
# 100xxx              → BRANCH       (6-bit ops, top-3 = 100)
# 101xxx              → ALU_I        (6-bit ops, top-3 = 101)
# 110xxx              → MOV          (3-bit op,  top-3 = 110)
# 1110xx              → LDR          (4-bit op,  top-4 = 1110)
# 1111xxxxxxxx        → SYS          (8-bit ops, top-4 = 1111)

# ---------------------------------------------------------------------------
# ISA tables
# ---------------------------------------------------------------------------
OP_ADD = 0b000000
OP_SUB = 0b000001
OP_AND = 0b000010
OP_OR = 0b000011
OP_CMP = 0b000100
OP_XOR = 0b000101
OP_MOVR = 0b000110
OP_SHR = 0b000111
OP_SHL = 0b001000
OP_ASR = 0b001001

OP_LOAD = 0b010
OP_STORE = 0b011

OP_JLT = 0b100000
OP_JLE = 0b100001
OP_JGT = 0b100010
OP_JGE = 0b100011
OP_JZ = 0b100100
OP_JNZ = 0b100101
OP_JMP = 0b100110

OP_ADDI = 0b101000
OP_SUBI = 0b101001
OP_ANDI = 0b101010
OP_ORI = 0b101011
OP_CMPI = 0b101100
OP_XORI = 0b101101

OP_MOV = 0b110
OP_LDR = 0b1110

OP_PUSH = 0b11110000
OP_POP = 0b11110001
OP_ADDSP = 0b11110010
OP_EVENT = 0b11110011
OP_NOP = 0b11110100
OP_CALL = 0b11110101
OP_RET = 0b11110110
OP_MOVSP = 0b11110111

OPCODE_MAP = {
    "ALU_R": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("rd", 9, 7),
        _BF("rs", 6, 4),
        _BF("reserved", 3, 0),
    ], flags=Reg.VOLATILE),

    "MEM": Reg(16, [
        _BF("_op_", 15, 13),
        _BF("rd", 12, 10),
        _BF("rs", 9, 7),
        _BF("offset", 6, 0),
    ]),

    "BRANCH": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("disp10", 9, 0),
    ]),

    "ALU_I": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("rd", 9, 7),
        _BF("imm7", 6, 0),
    ]),

    "MOV": Reg(16, [
        _BF("_op_", 15, 13),
        _BF("rd", 12, 10),
        _BF("imm10", 9, 0),
    ]),

    "LDR": Reg(16, [
        _BF("_op_", 15, 12),
        _BF("rd", 11, 9),
        _BF("disp9", 8, 0),
    ]),

    "SYS_R": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("rd", 7, 5),
        _BF("reserved", 4, 0),
    ]),

    # Same layout as SYS_R, but the 5 low bits carry an immediate instead of
    # being reserved.  A separate format keeps SYS_R's reserved-bit rule intact.
    "SYS_RI": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("rd", 7, 5),
        _BF("imm5", 4, 0),
    ]),

    "SYS_I": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("imm8", 7, 0),
    ]),

    "SYS": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("reserved", 7, 0),
    ]),
}

OPCODES = {
    # Register ALU
    "ADD":   {"format": "ALU_R", "opcode": OP_ADD,  "operands": ["rd", "rs"]},
    "SUB":   {"format": "ALU_R", "opcode": OP_SUB,  "operands": ["rd", "rs"]},
    "AND":   {"format": "ALU_R", "opcode": OP_AND,  "operands": ["rd", "rs"]},
    "OR":    {"format": "ALU_R", "opcode": OP_OR,   "operands": ["rd", "rs"]},
    "CMP":   {"format": "ALU_R", "opcode": OP_CMP,  "operands": ["rd", "rs"]},
    "MOVR":  {"format": "ALU_R", "opcode": OP_MOVR, "operands": ["rd", "rs"]},
    "XOR":   {"format": "ALU_R", "opcode": OP_XOR,  "operands": ["rd", "rs"]},
    "SHR":   {"format": "ALU_R", "opcode": OP_SHR,  "operands": ["rd", "rs"]},
    "SHL":   {"format": "ALU_R", "opcode": OP_SHL,  "operands": ["rd", "rs"]},
    "ASR":   {"format": "ALU_R", "opcode": OP_ASR,  "operands": ["rd", "rs"]},

    # Memory: rd = data register, rs = address base
    "LOAD":  {"format": "MEM", "opcode": OP_LOAD,  "operands": ["rd", "rs", "offset"]},
    "STORE": {"format": "MEM", "opcode": OP_STORE, "operands": ["rd", "rs", "offset"]},

    # Branches
    "JLT": {"format": "BRANCH", "opcode": OP_JLT, "operands": ["disp10"]},
    "JLE": {"format": "BRANCH", "opcode": OP_JLE, "operands": ["disp10"]},
    "JGT": {"format": "BRANCH", "opcode": OP_JGT, "operands": ["disp10"]},
    "JGE": {"format": "BRANCH", "opcode": OP_JGE, "operands": ["disp10"]},
    "JZ":  {"format": "BRANCH", "opcode": OP_JZ,  "operands": ["disp10"]},
    "JNZ": {"format": "BRANCH", "opcode": OP_JNZ, "operands": ["disp10"]},
    "JMP": {"format": "BRANCH", "opcode": OP_JMP, "operands": ["disp10"]},

    # Immediate ALU
    "ADDI": {"format": "ALU_I", "opcode": OP_ADDI, "operands": ["rd", "imm7"]},
    "SUBI": {"format": "ALU_I", "opcode": OP_SUBI, "operands": ["rd", "imm7"]},
    "ANDI": {"format": "ALU_I", "opcode": OP_ANDI, "operands": ["rd", "imm7"]},
    "ORI":  {"format": "ALU_I", "opcode": OP_ORI,  "operands": ["rd", "imm7"]},
    "XORI": {"format": "ALU_I", "opcode": OP_XORI, "operands": ["rd", "imm7"]},
    "CMPI": {"format": "ALU_I", "opcode": OP_CMPI, "operands": ["rd", "imm7"]},

    # Immediate load
    "MOV": {"format": "MOV", "opcode": OP_MOV, "operands": ["rd", "imm10"]},

    # PC-relative load
    "LDR": {"format": "LDR", "opcode": OP_LDR, "operands": ["rd", "disp9"]},

    # System instructions
    "PUSH":  {"format": "SYS_R", "opcode": OP_PUSH,  "operands": ["rd"]},
    "POP":   {"format": "SYS_R", "opcode": OP_POP,   "operands": ["rd"]},
    # CALL names its operand "rs" but SYS_R only has an `rd` field: the
    # operand-to-field mapping (_field_for) resolves that alias.
    "CALL":  {"format": "SYS_R", "opcode": OP_CALL,  "operands": ["rs"]},
    "ADDSP": {"format": "SYS_I", "opcode": OP_ADDSP, "operands": ["imm8"]},
    # rd <- SP + imm5 (unsigned words; MOVSP rd, 0 is a plain SP read)
    "MOVSP": {"format": "SYS_RI", "opcode": OP_MOVSP, "operands": ["rd", "imm5"]},
    "EVENT": {"format": "SYS",   "opcode": OP_EVENT,  "operands": ["code"]},
    "NOP":   {"format": "SYS",   "opcode": OP_NOP,   "operands": []},
    "RET":   {"format": "SYS",   "opcode": OP_RET,   "operands": []},
}



############################################################################
