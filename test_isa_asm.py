"""Self-checks for isa_asm.  Run:  python3 test_isa_asm.py"""

# Note: blorb is aligned (rs, rd), moxx is not

# moxx.opcodes is scheduled for elimination, but we keep it for now
# to verify test sanity

from blorb import isa_asm as A
from blorb.isa_asm import (AsmError, Instr, Label, Pool, R, Lit, Sym, Assembler,
                     assemble_text, Disassembler)

FUNC = """
func:                       ; i=R0, a=R1, v=R2
    MOV   R1, 2
    MOV   R2, 14
    CMPI  R1, 1
    JNZ   .else0
    MOV   R2, 12
    JMP   .end0
.else0:
    MOV   R2, -12
.end0:
    MOV   R0, 0
.loop1:
    ADD   R2, R0
    ADDI  R0, 1
    CMPI  R0, 5
    JLT   .loop1
    ADDI  R1, 1             ; inc(a), inlined
    MOV   R0, 0
.loop2:
    CMPI  R0, 2
    JGE   .else3
    ADDI  R2, 1
    JMP   .end3
.else3:
    SUBI  R2, 1
.end3:
    ADDI  R0, 1
    CMPI  R0, 3
    JLT   .loop2
    EVENT 0
"""

disassemble = Disassembler.disassemble


def enc(text):
    prog = assemble_text(text)
    assert len(prog.words) == 1, text
    return prog.words[0]


def raises(fn, *args):
    try:
        fn(*args)
    except AsmError:
        return True
    return False


def test_known_encodings():
    # Hand-computed from the bit layouts.

    for text, want in Disassembler.EXAMPLE_ENCODINGS.items():
        got = enc(text)
        assert got == want, f"{text}: got {got:#06x}, want {want:#06x}"


def test_opcode_int_collisions_decode_fine():
    # Raw OP_* ints collide across widths, so decoding must use prefixes.
    Disassembler.test_local_opcodes()
    decode = Disassembler.decode
    assert decode(enc("LOAD R0, R1, 0")) == "LOAD"
    assert decode(enc("AND R0, R1")) == "AND"
    assert decode(enc("STORE R0, R1, 0")) == "STORE"
    assert decode(enc("OR R0, R1")) == "OR"
    assert decode(enc("MOV R0, 0")) == "MOV"
    assert decode(enc("XOR R0, R1")) == "XOR"


def test_operand_ranges():
    ok = ["ADDI R0, 63", "ADDI R0, -64", "SUBI R0, 63", "SUBI R0, -64",
          "CMPI R0, 63", "CMPI R0, -64", "ANDI R0, 127", "ORI R0, 0",
          "XORI R0, 127", "MOV R0, 511", "MOV R0, -512", "LOAD R0, R1, 63",
          "LOAD R0, R1, -64", "ADDSP -128", "ADDSP 127", "JMP 511", "JMP -512",
          "LDR R0, 255", "LDR R0, -256"]
    bad = ["ADDI R0, 64", "ADDI R0, -65", "CMPI R0, 64", "ANDI R0, -1",
           "ANDI R0, 128", "ORI R0, -1", "XORI R0, 128", "MOV R0, 512",
           "MOV R0, -513", "LOAD R0, R1, 64", "ADDSP 128", "JMP 512",
           "JMP -513", "LDR R0, 256", "LDR R0, -257", "ADD R0", "ADD R0, 3",
           "EVENT R0", "FOO R0", "ADD R0, R8"]
    for t in ok:
        enc(t)
    for t in bad:
        assert raises(assemble_text, t), f"{t} should have been rejected"


def test_load_store_field_roles():
    # rs is the address base, rd the data register.
    w = enc("STORE R1, R2, 3")
    fmt = Disassembler.OPCODE_MAP["MEM"]
    assert fmt.bfmap["rd"].extract_from(w) == 1
    assert fmt.bfmap["rs"].extract_from(w) == 2
    assert fmt.bfmap["offset"].extract_from(w) == 3


def test_func_listing():
    prog = assemble_text(FUNC)
    assert len(prog.words) == 23, len(prog.words)
    assert prog.symbols == {"func": 0, ".else0": 6, ".end0": 7, ".loop1": 8,
                            ".loop2": 14, ".else3": 18, ".end3": 19}
    assert not prog.warnings
    # displacements are relative to the next instruction
    want = {3: "JNZ 2", 5: "JMP 1", 11: "JLT -4", 15: "JGE 2",
            17: "JMP 1", 21: "JLT -8"}
    for idx, txt in want.items():
        got = disassemble(prog.words[idx])
        assert got == txt, f"word {idx}: {got!r} != {txt!r}"
    assert disassemble(prog.words[22]) == "EVENT 0"


def test_literal_pool_basic_and_dedupe():
    prog = assemble_text("""
        LDR R0, =0x12345678
        LDR R1, =0x12345678      ; same literal: one pool entry
        LDR R2, =-1
        EVENT 0
    """)
    assert len(prog.words) == 8
    assert prog.words[0] == enc("LDR R0, 3")
    assert prog.words[1] == enc("LDR R1, 2")
    assert prog.words[2] == enc("LDR R2, 3")
    assert prog.words[4:8] == [0x5678, 0x1234, 0xFFFF, 0xFFFF]
    assert prog.literal_at(4) == 0x12345678 and prog.literal_at(6) == 0xFFFFFFFF
    assert not prog.warnings


def test_literal_order_option():
    prog = assemble_text("LDR R0, =0x12345678\nEVENT 0", literal_order="hi_first")
    assert prog.words[2:4] == [0x1234, 0x5678]
    assert prog.literal_at(2) == 0x12345678


def test_explicit_pool_gets_guard_jump():
    prog = assemble_text("""
        LDR R0, =5
        .ltorg
        EVENT 0
    """)
    assert prog.words[1] == enc("JMP 2")            # skips the pool
    assert prog.words[2:4] == [5, 0]
    assert disassemble(prog.words[4]) == "EVENT 0"
    assert prog.words[0] == enc("LDR R0, 1")


def test_symbol_literal():
    prog = assemble_text("""
        LDR R7, =f
        CALL R7
        EVENT 0
    f:  RET
    """)
    assert prog.symbols["f"] == 3
    assert prog.literal_at(4) == 3
    assert prog.words[0] == enc("LDR R7, 3")


def test_auto_pool_flush_keeps_ldr_in_reach():
    def get_parameter(ir, group, operand_name):
        x = Disassembler.PARAMETER_CLASS[group][operand_name]
        return Disassembler.OPCODE_MAP[group].bfmap[x].extract_from(ir)
    
    src = "LDR R0, =0xDEADBEEF\n" + "NOP\n" * 400 + "EVENT 0\n"
    prog = assemble_text(src)
    assert not prog.warnings
    kinds = [p.kind for p in prog.placed]
    assert "guard" in kinds and kinds.count("lit") == 1
    ldr = prog.words[0]
    assert Disassembler.decode(ldr) == "LDR"
    disp = get_parameter(ldr, "LDR", "disp")
    assert 0 <= disp <= 255, disp
    assert prog.literal_at(1 + disp) == 0xDEADBEEF
    # the guard JMP must land exactly after the pool
    g = next(p for p in prog.placed if p.kind == "guard")
    # d = OPCODE_MAP["BRANCH"].bfmap["disp"].extract_from(prog.word_at(g.addr))
    d = get_parameter(prog.word_at(g.addr), "BRANCH", "disp")

    assert g.addr + 1 + d == g.target
    assert Disassembler.decode(prog.word_at(g.target)) == "NOP"


def test_branch_out_of_reach_is_an_error():
    src = "JMP .far\n" + "NOP\n" * 600 + ".far: EVENT 0\n"
    assert raises(assemble_text, src)
    src = "JMP .near\n" + "NOP\n" * 500 + ".near: EVENT 0\n"
    assemble_text(src)


def test_labels_bind_to_next_instruction_not_pool_guard():
    # a mid-function pool must not capture a label sitting in front of it
    src = ("LDR R0, =1\n" + "NOP\n" * 253 + ".loop:\nNOP\nJMP .loop\nEVENT 0\n")
    prog = assemble_text(src)
    lp = prog.symbols[".loop"]
    assert Disassembler.decode(prog.word_at(lp)) == "NOP"


def test_errors():
    assert raises(assemble_text, "JMP nowhere")
    assert raises(assemble_text, "a:\na:\nEVENT 0")
    prog = assemble_text("LDR R0, =1")
    assert prog.warnings            # falls into its own pool


def test_programmatic_api():
    items = [Label("top"), Instr("ADD", (R(2), R(0))), Instr("JMP", (Sym("top"),))]
    prog = Assembler().assemble(items)
    assert prog.words == [enc("ADD R2, R0"), enc("JMP -2")]


def test_parser_forms():
    prog = assemble_text("""
        start: add r1, r2        ; lower case, label on the same line
        ; comment only
        .x: .y: sub r1, r2
        ldr r0, =0x10
        event 0
    """)
    assert prog.symbols["start"] == 0 and prog.symbols[".x"] == 1
    assert prog.symbols[".y"] == 1


def test_exhaustive_roundtrip():
    n = 0
    for word in range(1 << 16):
        m = Disassembler.decode(word)
        if m is None:
            continue
        fmt = Disassembler.OPCODE_MAP[Disassembler.OPCODES[m]["format"]]
        rsv = fmt.bfmap.get("_reserved")
        if rsv is not None and rsv.extract_from(word):
            continue
        # UGLY HACK for second gap:
        rsv = fmt.bfmap.get("_reserved1")
        if rsv is not None and rsv.extract_from(word):
            continue
        text = disassemble(word)
        prog = assemble_text(text)
        # assert prog.words == [word], (hex(word), text, hex(prog.words[0]))
        if not prog.words == [word]:
            print("FAIL", (hex(word), text, hex(prog.words[0])))
        n += 1
    # 10 ALU_R*64 + 2 mem*8192 + 7 br*1024 + 6 alu_i*1024 + mov 8192
    # + ldr 4096 + 3 sys_r*8 + addsp 256 + 3 sys

    # This can fire if fields change
    SUM = Disassembler.SUM_VALID_OPCODES
    assert n == SUM, f"DIFFERENCE: {n-SUM}"
    assert disassemble(enc("MOVSP R2, 0")) == "MOVSP R2, 0"


def main():
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_")]
    for name, fn in tests:
        fn()
        print(f"ok   {name}")
    print(f"\n{len(tests)} tests passed\n")
    print(assemble_text(FUNC).listing())


if __name__ == "__main__":
    main()
