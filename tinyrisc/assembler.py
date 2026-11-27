# ==========================================
# Declarative Assembler for TinyRISC
# ==========================================

from .opcodes import OPCODE_MAP

# ------------------------------------------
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

# Reverse lookup: opcode value -> mnemonic
OPCODE_TO_MNEMONIC = {v["opcode"]: k for k, v in OPCODES.items()}

# ------------------------------------------
# 2. Macro Definitions
# ------------------------------------------
MACROS = {
	"HALT": [ "EVT 0, 0" ],
	"PUSHALL": [
		"PUSH R0",
		"PUSH R1",
		"PUSH R2",
		"PUSH R3",
	],
	"POPALL": [
		"POP R3",
		"POP R2",
		"POP R1",
		"POP R0",
	],
}


# Register name map
REGS = {f"R{i}": i for i in range(8)}

# ------------------------------------------
# 2. Assembler Class
# ------------------------------------------
class AssemblerError(Exception):
	pass

class Assembler:
	def __init__(self):
		self.opcodes = OPCODES
	
	def _parse_reg(self, tok, ctx):
		tok = tok.upper()
		if tok not in REGS:
			raise AssemblerError(f"{ctx}: expected register, got '{tok}'")
		return REGS[tok]
	
	def _parse_imm(self, tok, ctx, bits, signed=False):
		try:
			if tok.startswith(("0x", "0X")):
				v = int(tok, 16)
			elif tok.startswith(("0b", "0B")):
				v = int(tok, 2)
			else:
				v = int(tok)
		except ValueError:
			raise AssemblerError(f"{ctx}: expected immediate, got '{tok}'")
		
		mask = (1 << bits) - 1
		if signed:
			limit = 1 << (bits - 1)
			if not (-limit <= v < limit):
				raise AssemblerError(f"{ctx}: signed {bits}-bit out of range: {v}")
			v &= mask
		else:
			if not (0 <= v <= mask):
				raise AssemblerError(f"{ctx}: unsigned {bits}-bit out of range: {v}")
		return v
	
	def _encode(self, mnemonic, operands, pc, labels, ctx):
		"""Encode a single instruction using OPCODE_MAP."""
		if mnemonic not in self.opcodes:
			raise AssemblerError(f"{ctx}: unknown mnemonic '{mnemonic}'")
		
		fmt, op_types = self.opcodes[mnemonic]
		reg = OPCODE_MAP[fmt]
		
		if len(operands) != len(op_types):
			raise AssemblerError(
				f"{ctx}: {mnemonic} expects {len(op_types)} operands, got {len(operands)}"
			)
		
		# Build the compose kwargs
		kwargs = {}
		
		# Every instruction needs an opcode. Determine which OP_* constant.
		# We reverse-lookup from the mnemonic.
		op_val = self._opcode_value(mnemonic)
		kwargs["op"] = op_val
		
		for op_type, operand in zip(op_types, operands):
			if op_type == "rd":
				kwargs["rd"] = self._parse_reg(operand, ctx)
			elif op_type == "rs":
				kwargs["rs"] = self._parse_reg(operand, ctx)
			elif op_type == "imm9":
				kwargs["imm9"] = self._parse_imm(operand, ctx, 9, signed=True)
			elif op_type == "imm12":
				kwargs["imm12"] = self._parse_imm(operand, ctx, 12, signed=True)
			elif op_type == "func":
				kwargs["func"] = self._parse_imm(operand, ctx, 6)
			elif op_type == "label":
				if operand in labels:
					# PC-relative: target - (pc + 1) because PC is incremented
					# before EXEC state
					target = labels[operand]
					offset = target - (pc + 1)
					kwargs["imm12"] = self._parse_imm(str(offset), ctx, 12, signed=True)
				else:
					# Try as numeric
					kwargs["imm12"] = self._parse_imm(operand, ctx, 12, signed=True)
			elif op_type == "evt":
				kwargs["evt"] = self._parse_imm(operand, ctx, 4)
			elif op_type == "imm":
				kwargs["imm"] = self._parse_imm(operand, ctx, 8)
		
		return reg.compose(**kwargs).evaluate()
	
	def _opcode_value(self, mnemonic):
		"""Reverse-lookup opcode value from mnemonic."""
		# This is a bit of a hack — in a real system, we'd define this
		# in the OPCODES table directly. For now, we use the module-level
		# OP_* constants.
		import sys
		caller = sys.modules[__name__]
		const_name = f"OP_{mnemonic}"
		if hasattr(caller, const_name):
			return getattr(caller, const_name)
		raise AssemblerError(f"No OP_* constant for '{mnemonic}'")
	
	def assemble(self, source):
		"""Two-pass assembler. Returns (words, labels)."""
		lines = [self._strip_comment(l) for l in source.splitlines()]
		lines = [l for l in lines if l]
		
		# Pass 1: collect labels, count instructions
		labels = {}
		pc = 0
		parsed = []
		for lineno, line in enumerate(lines, 1):
			if line.endswith(":"):
				lbl = line[:-1].strip()
				if lbl in labels:
					raise AssemblerError(f"line {lineno}: duplicate label '{lbl}'")
				labels[lbl] = pc
				continue
			parts = line.replace(",", " ").split()
			if not parts:
				continue
			mnemonic = parts[0].upper()
			parsed.append((pc, mnemonic, parts[1:], lineno))
			pc += 1
		
		# Pass 2: encode
		words = []
		for pc, mn, args, lineno in parsed:
			ctx = f"line {lineno} ({mn})"
			words.append(self._encode(mn, args, pc, labels, ctx))
		
		return words, labels
	
	def _strip_comment(self, line):
		for ch in (";", "#"):
			if ch in line:
				line = line[:line.index(ch)]
		return line.strip()

# ----------------------------------------------------------------------------

# ==========================================
# Extended Assembler with Advanced Features
# ==========================================

# ------------------------------------------
# 3. Extended Assembler Class
# ------------------------------------------
class ExtendedAssembler(Assembler):
	"""Assembler with .word/.byte directives, literal pool, macros, and disassembler."""
	
	def __init__(self):
		super().__init__()
		self.opcodes = OPCODES
		self.macros = MACROS
		self.literals = {}	# value -> pc
		self.literal_refs = []	# [(instruction_pc, value)]
	
	def assemble(self, source):
		"""Two-pass assembler with literal pool auto-generation."""
		lines = [self._strip_comment(l) for l in source.splitlines()]
		lines = [l for l in lines if l]
		
		# Expand macros first
		expanded_lines = []
		for line in lines:
			if line.endswith(":"):
				expanded_lines.append(line)
				continue
			parts = line.split()
			if parts and parts[0].upper() in self.macros:
				# Expand macro
				for macro_line in self.macros[parts[0].upper()]:
					expanded_lines.append(macro_line)
			else:
				expanded_lines.append(line)
		
		# Pass 1: collect labels, count instructions, track literals
		labels = {}
		pc = 0
		parsed = []
		self.literals = {}
		self.literal_refs = []
		
		for lineno, line in enumerate(expanded_lines, 1):
			if line.endswith(":"):
				lbl = line[:-1].strip()
				if lbl in labels:
					raise AssemblerError(f"line {lineno}: duplicate label '{lbl}'")
				labels[lbl] = pc
				continue
			
			parts = line.replace(",", " ").split()
			if not parts:
				continue
			
			mnemonic = parts[0].upper()
			
			# Handle directives
			if mnemonic == ".WORD":
				# .word emits 2 words (32-bit value)
				value = self._parse_imm(parts[1], f"line {lineno}", 32)
				parsed.append((pc, ".WORD", [value], lineno))
				pc += 2
			elif mnemonic == ".BYTE":
				# .byte emits 1 word (padded)
				value = self._parse_imm(parts[1], f"line {lineno}", 8)
				parsed.append((pc, ".BYTE", [value], lineno))
				pc += 1
			else:
				# Check for literal references (=value syntax)
				args = parts[1:]
				for i, arg in enumerate(args):
					if arg.startswith("="):
						# This is a literal reference
						lit_value = self._parse_imm(arg[1:], f"line {lineno}", 32)
						if lit_value not in self.literals:
							self.literals[lit_value] = None  # PC not known yet
						self.literal_refs.append((pc, lit_value, i))
						args[i] = f"=LITERAL_{lit_value:08X}"
				
				parsed.append((pc, mnemonic, args, lineno))
				pc += 1
		
		# Append literal pool
		literal_pool_start = pc
		for value in self.literals.keys():
			self.literals[value] = pc
			pc += 2  # Each literal is 32 bits (2 words)
		
		# Pass 2: encode
		words = []
		for pc, mn, args, lineno in parsed:
			ctx = f"line {lineno} ({mn})"
			
			if mn == ".WORD":
				# Emit 32-bit value as two 16-bit words
				value = args[0]
				words.append(value & 0xFFFF)
				words.append((value >> 16) & 0xFFFF)
			elif mn == ".BYTE":
				# Emit byte padded to word
				words.append(args[0] & 0xFF)
			else:
				# Resolve literal references
				for lit_pc, lit_value, arg_idx in self.literal_refs:
					if lit_pc == pc:
						# Compute PC-relative offset
						target_pc = self.literals[lit_value]
						offset = target_pc - (pc + 1)
						args[arg_idx] = str(offset)
				
				words.append(self._encode(mn, args, pc, labels, ctx))
		
		# Append literal pool
		for value in self.literals.keys():
			words.append(value & 0xFFFF)
			words.append((value >> 16) & 0xFFFF)
		
		return words, labels
	
	def _encode(self, mnemonic, operands, pc, labels, ctx):
		"""Encode instruction using OPCODE_MAP."""
		if mnemonic not in self.opcodes:
			raise AssemblerError(f"{ctx}: unknown mnemonic '{mnemonic}'")
		
		spec = self.opcodes[mnemonic]
		fmt = spec["format"]
		op_val = spec["opcode"]
		op_types = spec["operands"]
		reg = OPCODE_MAP[fmt]
		
		if len(operands) != len(op_types):
			raise AssemblerError(
				f"{ctx}: {mnemonic} expects {len(op_types)} operands, got {len(operands)}"
			)
		
		kwargs = {"op": op_val}
		
		for op_type, operand in zip(op_types, operands):
			if op_type == "rd":
				kwargs["rd"] = self._parse_reg(operand, ctx)
			elif op_type == "rs":
				kwargs["rs"] = self._parse_reg(operand, ctx)
			elif op_type == "imm9":
				kwargs["imm9"] = self._parse_imm(operand, ctx, 9, signed=True)
			elif op_type == "imm12":
				kwargs["imm12"] = self._parse_imm(operand, ctx, 12, signed=True)
			elif op_type == "func":
				kwargs["func"] = self._parse_imm(operand, ctx, 6)
			elif op_type == "label":
				if operand in labels:
					target = labels[operand]
					offset = target - (pc + 1)
					kwargs["imm12"] = self._parse_imm(str(offset), ctx, 12, signed=True)
				else:
					kwargs["imm12"] = self._parse_imm(operand, ctx, 12, signed=True)
			elif op_type == "literal":
				# Literal reference already resolved to offset
				kwargs["imm12"] = self._parse_imm(operand, ctx, 12, signed=True)
			elif op_type == "evt":
				kwargs["evt"] = self._parse_imm(operand, ctx, 4)
			elif op_type == "imm":
				kwargs["imm"] = self._parse_imm(operand, ctx, 8)
		
		return reg.compose(**kwargs).evaluate()
	
	def disassemble(self, word, pc=None):
		"""Disassemble a 16-bit instruction word."""
		# Extract opcode to determine format
		opcode_val = (word >> 12) & 0xF
		
		if opcode_val not in OPCODE_TO_MNEMONIC:
			return f"UNKNOWN (opcode={opcode_val})"
		
		mnemonic = OPCODE_TO_MNEMONIC[opcode_val]
		spec = self.opcodes[mnemonic]
		fmt = spec["format"]
		reg = OPCODE_MAP[fmt]
		
		# Extract all fields
		fields = {}
		for bf_name, bf in reg.bfmap.items():
			fields[bf_name] = bf.extract(word)
		
		# Format operands
		op_types = spec["operands"]
		operand_strs = []
		
		for op_type in op_types:
			if op_type == "rd":
				operand_strs.append(f"R{fields['rd']}")
			elif op_type == "rs":
				operand_strs.append(f"R{fields['rs']}")
			elif op_type == "imm9":
				operand_strs.append(str(fields["imm9"]))
			elif op_type == "imm12":
				if pc is not None:
					# Show as PC-relative target
					target = pc + 1 + fields["imm12"]
					operand_strs.append(f"0x{target:04X}")
				else:
					operand_strs.append(str(fields["imm12"]))
			elif op_type == "func":
				operand_strs.append(str(fields["func"]))
			elif op_type == "evt":
				operand_strs.append(str(fields["evt"]))
			elif op_type == "imm":
				operand_strs.append(str(fields["imm"]))
		
		return f"{mnemonic} {', '.join(operand_strs)}"
	
	def disassemble_program(self, words):
		"""Disassemble an entire program."""
		lines = []
		for pc, word in enumerate(words):
			disasm = self.disassemble(word, pc)
			lines.append(f"0x{pc:04X}: 0x{word:04X}  {disasm}")
		return "\n".join(lines)

# ------------------------------------------
# 3. Auto-generated encoder functions
# ------------------------------------------
# These are thin wrappers around the assembler, for convenience
# when building programs programmatically (without parsing text).

def enc_mov(rd, imm):
	return OPCODE_MAP["I"].compose(op=OP_MOV, rd=rd, imm9=imm).evaluate()

def enc_ldr(rd, rs, offset):
	return OPCODE_MAP["R"].compose(op=OP_LDR, rd=rd, rs=rs, func=offset).evaluate()

def enc_add(rd, rs):
	return OPCODE_MAP["R"].compose(op=OP_ADD, rd=rd, rs=rs).evaluate()

def enc_store(rd, rs, imm=0):
	return OPCODE_MAP["R"].compose(op=OP_STORE, rd=rd, rs=rs, func=imm).evaluate()

def enc_halt():
	return OPCODE_MAP["X"].compose(op=OP_EVT, evt=0, imm=0).evaluate()


