from tinyrisc.aux import Reg, _BF

# ---------------------------------------------------------------------------
# ISA tables
# ---------------------------------------------------------------------------
OP_ADD = 0b000000
OP_SUB = 0b000001
OP_AND = 0b000010
OP_OR = 0b000011
OP_CMP = 0b000100
OP_MOVR = 0b000101
OP_XOR = 0b000110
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
OP_XORI = 0b101100
OP_CMPI = 0b101101

OP_MOV = 0b110
OP_LDR = 0b1110

OP_PUSH = 0b11110000
OP_POP = 0b11110001
OP_ADDSP = 0b11110010
OP_MOVSP = 0b11110011
# OP_RESERVED = 0b11110100
OP_CALL = 0b11110101
OP_RET = 0b11110110
OP_JR = 0b11110111
OP_HALT = 0b11111110
OP_NOP = 0b11111111

OPCODE_MAP = {
    "ALU_R": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("rd", 9, 7),
        _BF("rs", 6, 4),
        _BF("reserved", 3, 0),
    ], flags=Reg.VOLATILE),

    "MEMORY": Reg(16, [
        _BF("_op_", 15, 13),
        _BF("rd", 12, 10),
        _BF("rs", 9, 7),
        _BF("offset", 6, 0),
    ], flags = Reg.VOLATILE),

    "BRANCH": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("disp", 9, 0),
    ], flags = Reg.VOLATILE),

    "ALU_I": Reg(16, [
        _BF("_op_", 15, 10),
        _BF("rd", 9, 7),
        _BF("imm7", 6, 0),
    ], flags = Reg.VOLATILE),

    "MOV": Reg(16, [
        _BF("_op_", 15, 13),
        _BF("rd", 12, 10),
        _BF("imm10", 9, 0),
    ], flags = Reg.VOLATILE),

    "LDR": Reg(16, [
        _BF("_op_", 15, 12),
        _BF("rd", 11, 9),
        _BF("disp", 8, 0),
    ], flags = Reg.VOLATILE),

    "SYS_R": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("rd", 7, 5),
        _BF("reserved", 4, 0),
    ], flags = Reg.VOLATILE),

    "SYS_RI": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("rd", 7, 5),
        _BF("imm5", 4, 0),
    ], flags = Reg.VOLATILE),

    "SYS_I": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("imm8", 7, 0),
    ], flags = Reg.VOLATILE),

    "SYS": Reg(16, [
        _BF("_op_", 15, 8),
        _BF("reserved", 7, 0),
    ], flags = Reg.VOLATILE),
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
    "LOAD":  {"format": "MEMORY", "opcode": OP_LOAD,  "operands": ["rd", "rs", "offset"]},
    "STORE": {"format": "MEMORY", "opcode": OP_STORE, "operands": ["rd", "rs", "offset"]},

    # Branches
    "JLT": {"format": "BRANCH", "opcode": OP_JLT, "operands": ["disp"]},
    "JLE": {"format": "BRANCH", "opcode": OP_JLE, "operands": ["disp"]},
    "JGT": {"format": "BRANCH", "opcode": OP_JGT, "operands": ["disp"]},
    "JGE": {"format": "BRANCH", "opcode": OP_JGE, "operands": ["disp"]},
    "JZ":  {"format": "BRANCH", "opcode": OP_JZ,  "operands": ["disp"]},
    "JNZ": {"format": "BRANCH", "opcode": OP_JNZ, "operands": ["disp"]},
    "JMP": {"format": "BRANCH", "opcode": OP_JMP, "operands": ["disp"]},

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
    "LDR": {"format": "LDR", "opcode": OP_LDR, "operands": ["rd", "disp"]},

    # System instructions
    "PUSH":  {"format": "SYS_R", "opcode": OP_PUSH,  "operands": ["rd"]},
    "POP":   {"format": "SYS_R", "opcode": OP_POP,   "operands": ["rd"]},
    # CALL names its operand "rs" but SYS_R only has an `rd` field: the
    # operand-to-field mapping (_field_for) resolves that alias.
    "CALL":  {"format": "SYS_R", "opcode": OP_CALL,  "operands": ["rs"]},
    "JR":    {"format": "SYS_R", "opcode": OP_JR,  "operands": ["rs"]},
    "ADDSP": {"format": "SYS_I", "opcode": OP_ADDSP, "operands": ["imm8"]},
    # rd <- SP + imm5 (unsigned words; MOVSP rd, 0 is a plain SP read)
    "MOVSP": {"format": "SYS_RI", "opcode": OP_MOVSP, "operands": ["rd", "imm5"]},
    "HALT":  {"format": "SYS",   "opcode": OP_HALT,  "operands": []},
    "NOP":   {"format": "SYS",   "opcode": OP_NOP,   "operands": []},
    "RET":   {"format": "SYS",   "opcode": OP_RET,   "operands": []},
}

# Some helpers to keep assembler opcode-agnostic as far as it goes:

PARAMETER_CLASS = {
    "LDR" : { "disp" : "disp" },
    "BRANCH" : { "disp" : "disp" },
}

SUM_VALID_OPCODES = 640 + 16384 + 7168 + 6144 + 8192 + 4096 + 24 + 256 + 3 + 256 + 8

def _CODE(x, **kw):
    entry = OPCODES[x]
    reg = OPCODE_MAP[entry["format"]]
    opcode = entry["opcode"]
    kw["_op_"] = opcode
    return reg.compose(**kw).evaluate()

EXAMPLE_ENCODINGS = {
    "MOV R1, 2": _CODE("MOV", rd = 1, imm10 = 2),
    "ADD R2, R0": _CODE("ADD", rd = 2, rs = 0),
    "CMPI R1, 1": _CODE("CMPI", rd = 1, imm7 = 1),
    "ADDI R0, 1": _CODE("ADDI", rd = 0, imm7 = 1),
    "SUBI R2, 1": _CODE("SUBI", rd = 2, imm7 = 1),
    "JMP 3": _CODE("JMP", disp = 3),
    "LOAD R6, R7, 5": _CODE("LOAD", rd = 6, rs = 7, offset = 5),
    "STORE R1, R2, 3": _CODE("STORE", rd = 1, rs = 2, offset = 3),
    "LDR R0, -1": _CODE("LDR", rd = 0, disp = -1),
    "CALL R7": _CODE("CALL", rd = 7), # XXX this is actually a rs, we remapped
    "PUSH R3": _CODE("PUSH", rd = 3),
    "ADDSP -2": _CODE("ADDSP", imm8 = -2),
    "MOVSP R7, 3": _CODE("MOVSP", rd = 7, imm5 = 3),
    "HALT": _CODE("HALT"),
    "RET": _CODE("RET"),
    "NOP": _CODE("NOP"),
}


def test_local_opcodes():
    # Here we see the non smart mapping exposed:
    assert OP_LOAD == OP_AND and OP_STORE == OP_OR and OP_MOV == OP_XOR
