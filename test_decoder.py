# Test the opcode decoder for the various opcode sets


from cyrite.netpp_soc.library import opcode_decoder
from cyhdl import *
from moxx.opcodes import OPCODE_MAP, OPCODES
from cyrite.netpp_soc.mmr import MMRSignal, BF, Reg
from myirl.kernel import sensitivity

OPERAND_SIZES = {
    "rd": 3,      # 8 registers
    "rs": 3,      # 8 registers
    "imm10": 10,  # immediate
    "imm7": 4,  # immediate
    "imm8": 8,  # immediate
    "imm5": 5,  # immediate
    "disp": 8,    # displacement
    "offset": 5,  # memory offset
}


class BitTree(opcode_decoder.BitTree):
    pass

class OpcodeDecoder(opcode_decoder.OpcodeDecoder):
    keyword = "_op_"

    @block_component
    def op_decoder(self, clk : ClkSignal, reset : ResetSignal,
        cmd : Signal, mmr : MMRSignal, bt : PassThrough(BitTree)):

        @sensitivity.process(clk, EDGE = clk.POS)
        def worker(logic):
            logic += self.create_default(mmr)
            bt.run(logic, mmr, cmd)

            drv = {}
            logic.get_drivers(drv)

        return instances()


from blorb.decoder import _Decoder, Device as ODevice

class RelaxedDecoderDevice(ODevice):
    _sanity_check = False   


class Device(_Decoder, cyrite_factory.Module):
    _sanity_check = False   
    width = 16

    def __init__(self, name, target):
        super().__init__(name, target)

    def generate(self, opcodes, is_async = False):
        clk = ClkSignal() if is_async == False else None
        reset = ResetSignal(False, True)
        cmd = Signal(intbv()[self.width:])
        logic = self.gen_decoder(clk, reset, cmd, opcodes)
        return logic

    def decoder_map(self, isa):
        "Create an opcode table compatible to the decoder map generator"
        print("OPCODE MAP", isa.opcode_map)
        def create(x, m): 
            _type = x["format"]
            entry = isa.opcode_map[_type]
            bits = [ BF(name, high, low) for name, high, low in entry["fields"] ]
            r = Reg(entry["width"], bits, flags = Reg.VOLATILE)
            ret = r.compose(_op_ = x["opcode"]).evaluate()
            m[_type] = r
            return ret, r


        opcodes = {}
        opcode_map = {}
        for k, i in isa.emitted_opcodes.items():
            a, b = create(i, opcode_map)
            _key = (a, None)
            if _key in opcodes:
                raise KeyError(f"Already registered: {k} : {a} (prev: {opcodes[_key]}")
            opcodes[_key] = (k, b)

        return opcodes, opcode_map, isa.emitted_opcodes

def test_opcode_moxx():
    from cyrite.simulation import ghdl
    d = RelaxedDecoderDevice("sm", ghdl.GHDL)

    opcodes = (OPCODE_MAP, OPCODES)
 
    b = d.generate(opcodes)
    b[0].elab(targets.VHDL, outpath = "/tmp/")

def test_opcode_alternate():
    from cyrite.simulation import ghdl
    # from generated_isa import OPCODE_MAP, EMITTED_OPCODES

    from huffmoxx.opcodemapper import AutoGroupedISABuilder, \
        LayoutGroupedISABuilder

    from huffmoxx.isamapper import HybridGroupedISABuilder

    opcodes = { k : i for k, i in OPCODES.items() }

    FREQS = { k: 4 for k in opcodes.keys() }


    # 3. Frequencies
    FREQS.update({
        "MOV": 150, "ADD": 120, "LOAD": 110, "ADDI": 90, 
        "JLT": 12, "JLE" : 12, "JGT" : 12, "JGE" : 12,
        "JZ" : 12, "JNZ" : 12, "SUBI" : 12,
        "LDR" : 25,
        "SUB": 80,  "STORE": 70, "PUSH": 40, "JMP": 30, 
        "NOP": 20,  "HALT": 5
    })


    ISA = LayoutGroupedISABuilder
    # ISA = HybridGroupedISABuilder

    isa = ISA(opcodes, OPERAND_SIZES, \
        instruction_width = 16, frequencies = FREQS)

    d = Device("sm", ghdl.GHDL)

    isa.report()
    isa.dump_to_file("/tmp/gen_opcodes.py")

    b = d.generate(isa)
    b[0].elab(targets.VHDL, outpath = "/tmp/")


def test_opcode_format():
    from huffmoxx.isamapper import ISAMapper
    from cyrite.simulation import ghdl

    d = Device("sm", ghdl.GHDL)

    OPCODES = {
        "ADD":   {"format": "A", "operands": ["rd", "rs"]},  # Forced into "A"
        "SUB":   {"format": "A", "operands": ["rd", "rs"]},  # Forced into "A"
        "XOR":   {"operands": ["rd", "rs"]},                 # Free: Huffman decides
        "JMP":   {"operands": ["disp"]},         # Forced into "J"
        "JLT":   {"operands": ["disp"]},                     # Free: Huffman decides
        "ANDI": {"operands": ["rd", "imm7"]},

    }


    FREQS = {
        # Hot path: very frequent, will get the shortest opcodes (length 2-3)
        "MOV":  100,
        "ADD":  100,
        "SUB":  100,
        
        # Warm path: moderately frequent (length 3-4)
        "LOAD":  50,
        "STORE": 50,
        "ADDI":  50,
        
        # Control flow: less frequent (length 4-5)
        "JMP":  25,
        "JLT":  25,
        
        # Cold path: rare, will get the longest opcodes (length 5-6)
        "XOR":  12,
        "PUSH": 12,
        "NOP":   6,
        "HALT":  6
    }


    sizes = {
        "rd": (3, 0), "rs": (6, 3), "disp": 8, "imm7" : 7
    }


    isa = ISAMapper(OPCODES, sizes, instruction_width=16, \
        frequencies=FREQS)
    isa.report()
    
    b = d.generate(isa)

    b[0].elab(targets.VHDL, outpath = "/tmp/")

def test_aligned():
    from blorb.decoder import Device as Dev
    from cyrite.simulation import ghdl
    d = Dev("sm", ghdl.GHDL)
    from blorb.opcodes_aligned import OPCODE_MAP, OPCODES

    b = d.generate((OPCODE_MAP, OPCODES), is_async = True)
    b[0].elab(targets.VHDL, outpath = "/tmp/")

from huffmoxx.isamapper import ISAMapper

class CustomISAMapper(ISAMapper):
    # These are the customized instruction group hints
    OPERANDS_TO_LETTER = {
        ("rd", "rs"): "ALU_R",         # ALU Register
        ("rd", "rs", "offset"): "M",   # Memory
        ("disp",): "J",                # Jump/Branch
        ("rd", "imm"): "I",            # Immediate
        ("rd",): "R",                  # System Register
        ("imm",): "S",                 # System Immediate
        ("rd", "disp"): "L",           # PC-relative Load
        (): "C",                       # Control
    }



def test_locked():

    OPCODES = {
        "ADD":   {"format": "ALU_R", "operands": ["rd", "rs"]},
        "SUB":   {"format": "ALU_R", "operands": ["rd", "rs"]},
        "LOAD":  {"operands": ["rd", "rs", "offset"]},
        "STORE": {"operands": ["rd", "rs", "offset"]},
        "JMP":   {"operands": ["disp"]},
        "JLT":   {"operands": ["disp"]},
        "MOV":   {"operands": ["rd", "imm"]},
    }

    OPERAND_SIZES = {
        "rd": (3, 0),         # Locked
        "rs": (6, 3),         # Locked
        "imm": 5,             # Unlocked
        "disp": 8,       # Locked: bits [7:0]
        "offset": 4,     # Locked: bits [7:3]
    }

    FREQS = {
        k : 10 for k in OPCODES.keys()
    }
    
    FREQS["STORE"] += 10

    isa = CustomISAMapper(
        OPCODES, OPERAND_SIZES, 
        instruction_width=16, 
        frequencies=FREQS
    )
    
    isa.report()
    isa.dump_to_file("locked_isa.py")

    from blorb.decoder import Device as Dev
    from cyrite.simulation import ghdl
    d = Device("sm", ghdl.GHDL)

    b = d.generate(isa, is_async = True)
    b[0].elab(targets.VHDL, outpath = "/tmp/")
