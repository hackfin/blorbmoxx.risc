# Passed asm test
from tinyrisc.aux import Reg, _BF

from .opcodes import *

OPCODES.update( {
    "CALL":  {"format": "SYS_RS", "opcode": OP_CALL,  "operands": ["rs"]},
    "PUSH":  {"format": "SYS_RD", "opcode": OP_PUSH,  "operands": ["rd"]},
    "POP":   {"format": "SYS_RD", "opcode": OP_POP,   "operands": ["rd"]},
})

OPCODE_MAP = {
    "ALU_R": Reg(16, [
        _BF("_op_",    15, 10),
        _BF("_reserved", 9,  6),
        _BF("rs",       5,  3),
        _BF("rd",       2,  0),
    ], flags=Reg.VOLATILE),

    "MEM": Reg(16, [
        _BF("_op_",    15, 13),
        _BF("offset",  12,  6),
        _BF("rs",       5,  3),
        _BF("rd",       2,  0),
    ]),

    "BRANCH": Reg(16, [
        _BF("_op_",    15, 10),
        _BF("disp10",     9,  0),
    ]),

    "ALU_I": Reg(16, [
        _BF("_op_",    15, 10),
        _BF("imm7",      9,  3),
        _BF("rd",       2,  0),
    ]),

    "MOV": Reg(16, [
        _BF("_op_",    15, 13),
        _BF("imm10",     12,  3),
        _BF("rd",       2,  0),
    ]),

    "LDR": Reg(16, [
        _BF("_op_",    15, 12),
        _BF("disp9",    11,  3),
        _BF("rd",       2,  0),
    ]),

    "SYS_RD": Reg(16, [
        _BF("_op_",    15,  8),
        _BF("_reserved", 7,  3),
        _BF("rd",       2,  0),
    ]),

     "SYS_RS": Reg(16, [
        _BF("_op_",     15,  8),
        _BF("_reserved", 7,  6),
        _BF("rs",        5,  3),   # real rs
        _BF("_reserved1",    2,  0),
    ]),

     "SYS_R": Reg(16, [
        _BF("_op_",    15,  8),
        _BF("_reserved", 7,  6),
        _BF("rs",       5,  3),
        _BF("rd",       2,  0),
    ]),

    "SYS_RI": Reg(16, [
        _BF("_op_",    15,  8),
        _BF("imm5",     7,  3),
        _BF("rd",       2,  0),
    ]),

    "SYS_I": Reg(16, [
        _BF("_op_",    15,  8),
        _BF("imm8",     7,  0),
    ]),

    "SYS": Reg(16, [
        _BF("_op_",    15,  8),
        _BF("code", 7,  0),
    ]),
}


# Some helpers to keep assembler opcode-agnostic as far as it goes:

PARAMETER_CLASS = {
    "LDR" : { "disp" : "disp9" },
    "BRANCH" : { "disp" : "disp10" },
}


SUM_VALID_OPCODES = 640 + 16384 + 7168 + 6144 + 8192 + 4096 + 24 + 256 + 3 + 256  + 765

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
    "JMP 3": _CODE("JMP", disp10 = 3),
    "LOAD R6, R7, 5": _CODE("LOAD", rd = 6, rs = 7, offset = 5),
    "STORE R1, R2, 3": _CODE("STORE", rd = 1, rs = 2, offset = 3),
    "LDR R0, -1": _CODE("LDR", rd = 0, disp9 = -1),
    "CALL R7": _CODE("CALL", rs = 7),
    "PUSH R3": _CODE("PUSH", rd = 3),
    "ADDSP -2": _CODE("ADDSP", imm8 = -2),
    "MOVSP R7, 3": _CODE("MOVSP", rd = 7, imm5 = 3),
    "EVENT 7": _CODE("EVENT", code = 7),
    "RET": _CODE("RET"),
    "NOP": _CODE("NOP"),
}


def test_local_opcodes():
    # Here we see the overlap on the bare opcode values.
    # Hence, we must use a prefix decoder
    assert OP_LOAD == OP_AND and OP_STORE == OP_OR and OP_MOV == OP_MOVR

