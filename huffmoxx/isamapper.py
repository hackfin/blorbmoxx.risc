from .opcodemapper import AutoGroupedISABuilder, ISABuilder

from collections import defaultdict


class HybridGroupedISABuilder(AutoGroupedISABuilder):
	"""
	Hybrid grouping: if 'format' is specified, force that instruction into
	the named group (error if incompatible). If not specified, let Huffman
	logic freely create groups.
	"""

	LETTER_POOL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

	SIGNATURE_ALIASES = {("rs",): ("rd",)}
	VOLATILE_SIGNATURES = {("rd", "rs"), ("rd", "imm")}

	def __init__(self, *args, **kwargs):
		self.groups = {}
		self._letter_of = {}
		self._forced_groups = {}
		super().__init__(*args, **kwargs)

	def _resolve_frequencies(self):
		if self.frequencies:
			return {m: self.frequencies.get(m, 1) for m in self.opcodes}
		payloads = {m: self._calculate_payload(i["operands"])
					for m, i in self.opcodes.items()}
		hi = max(payloads.values(), default=0)
		return {m: (hi - p + 1) * 10 for m, p in payloads.items()}

	def _canonical_signature(self, operands):
		sig = tuple(operands)
		return self.SIGNATURE_ALIASES.get(sig, sig)

	def _layout_key(self, mnemonic, op_len):
		sig = self._canonical_signature(self.opcodes[mnemonic]["operands"])
		sizes = tuple(self.operand_sizes[o] for o in sig)
		return (op_len, sig, sizes)

	def _calculate_bitfields(self, opcode_len, operands):
		sig = self._canonical_signature(operands)
		return super()._calculate_bitfields(opcode_len, list(sig))

	def _equalize_code_lengths(self, code_lengths, freqs):
		"""
		Ensure all instructions with the same frequency get the same code length.
		This prevents layout fragmentation within forced groups.
		"""
		# Group mnemonics by frequency
		freq_to_mnemonics = defaultdict(list)
		for m, freq in freqs.items():
			freq_to_mnemonics[freq].append(m)
		
		# For each frequency group, find the max code length and equalize
		equalized = {}
		for freq, mnemonics in freq_to_mnemonics.items():
			max_len = max(code_lengths[m] for m in mnemonics)
			for m in mnemonics:
				equalized[m] = max_len
		
		return equalized

	def _build(self):
		# --- pass 1: compute codes and equalize by frequency -----------------
		freqs = self._resolve_frequencies()
		if len(self.opcodes) == 1:
			lengths = {next(iter(self.opcodes)): 1}
		else:
			lengths = self._build_huffman_tree(freqs)
			lengths = self._equalize_code_lengths(lengths, freqs)
		
		codes = self._generate_canonical_codes(lengths)

		forced = defaultdict(list)
		free = []

		for m in self.opcodes:
			fmt = self.opcodes[m].get("format")
			if fmt:
				forced[fmt].append(m)
			else:
				_, op_len = codes[m]
				key = self._layout_key(m, op_len)
				free.append((key, m))

		# --- validate forced groups ------------------------------------------
		for letter, members in forced.items():
			layouts = set()
			for m in members:
				_, op_len = codes[m]
				sig = self._canonical_signature(self.opcodes[m]["operands"])
				sizes = tuple(self.operand_sizes[o] for o in sig)
				layouts.add((op_len, sig, sizes))

			if len(layouts) > 1:
				raise ValueError(
					f"Format '{letter}' has incompatible members: {members}\n"
					f"Layouts found: {layouts}"
				)

			layout_key = next(iter(layouts))
			self._forced_groups[letter] = {
				"layout_key": layout_key,
				"members": members
			}

		# --- bucket free instructions by layout ------------------------------
		free_buckets = defaultdict(list)
		for key, m in free:
			free_buckets[key].append(m)

		# --- assign letters to free groups -----------------------------------
		by_sig = defaultdict(list)
		for key in free_buckets:
			by_sig[key[1]].append(key)

		reserved = {self.OPERANDS_TO_LETTER[s]
					for s in by_sig if s in self.OPERANDS_TO_LETTER}
		used = set(self._forced_groups.keys())
		letters = {}

		def pick(prefer=None):
			if prefer and prefer not in used:
				return prefer
			for c in self.LETTER_POOL:
				if c not in used and (c not in reserved or c == prefer):
					return c
			raise RuntimeError("single-character identifier pool exhausted")

		for sig, keys in by_sig.items():
			variants = sorted(keys, key=lambda k: (-sum(freqs[m] for m in free_buckets[k]), k[0]))
			prefer = self.OPERANDS_TO_LETTER.get(sig)
			for i, key in enumerate(variants):
				letter = pick(prefer if i == 0 else None)
				used.add(letter)
				letters[key] = letter

		# --- check for conflicts between forced and free ---------------------
		for letter, info in self._forced_groups.items():
			layout_key = info["layout_key"]
			if layout_key in letters:
				raise ValueError(
					f"Format '{letter}' conflicts with auto-generated group. "
					f"Layout {layout_key} is already assigned to letter '{letters[layout_key]}'."
				)

		# --- inject formats --------------------------------------------------
		for letter, info in self._forced_groups.items():
			for m in info["members"]:
				self.opcodes[m]["format"] = letter
				self._letter_of[m] = letter

		for key, letter in letters.items():
			for m in free_buckets[key]:
				self.opcodes[m]["format"] = letter
				self._letter_of[m] = letter

		# --- run base emitter ------------------------------------------------
		self.frequencies = freqs
		ISABuilder._build(self)

		# --- metadata + flag repair -----------------------------------------
		for letter, info in self._forced_groups.items():
			layout_key = info["layout_key"]
			op_len, sig, _ = layout_key
			entry = self.opcode_map[letter]
			entry["op_len"] = op_len
			entry["operands"] = list(sig)
			entry["members"] = sorted(info["members"])
			if sig in self.VOLATILE_SIGNATURES:
				entry["flags"] = "Reg.VOLATILE"
			self.groups[letter] = entry

		for key, letter in letters.items():
			op_len, sig = key
			entry = self.opcode_map[letter]
			entry["op_len"] = op_len
			entry["operands"] = list(sig)
			entry["members"] = sorted(free_buckets[key])
			if sig in self.VOLATILE_SIGNATURES:
				entry["flags"] = "Reg.VOLATILE"
			self.groups[letter] = entry

		for m, info in self.emitted_opcodes.items():
			info["opcode_len"] = lengths[m]

		self._validate(codes)

	def _validate(self, codes):
		for m in self.opcodes:
			letter = self._letter_of[m]
			group = self.groups[letter]
			assert codes[m][1] == group["op_len"], f"{m}: opcode length drifted"
			assert self._canonical_signature(self.opcodes[m]["operands"]) == tuple(group["operands"])

	def report(self):
		print(f"{'ID':<3} {'op':<3} {'payload':<8} {'slack':<6} {'forced':<7} operands / members")
		for letter, g in sorted(self.groups.items(), key=lambda kv: (kv[1]["op_len"], kv[0])):
			payload = sum(self.operand_sizes[o] for o in g["operands"])
			slack = self.width - g["op_len"] - payload
			forced = "YES" if letter in self._forced_groups else "no"
			print(f"{letter:<3} {g['op_len']:<3} {payload:<8} {slack:<6} {forced:<7} "
				  f"{g['operands']}  {', '.join(g['members'])}")


class LockedOperandISABuilder(HybridGroupedISABuilder):
    """
    Extends HybridGroupedISABuilder to support locked operand positions.
    
    OPERAND_SIZES format:
        "rd": 3              # Unlocked: size 3, packed dynamically
        "disp": (8, 0)       # Locked: size 8, pinned to bits [7:0]
    """

    def _get_operand_spec(self, op_name):
        """Returns (size, is_locked, low_bit) for an operand."""
        spec = self.operand_sizes[op_name]
        if isinstance(spec, tuple):
            size, low_bit = spec
            return size, True, low_bit
        else:
            return spec, False, None

    def _calculate_bitfields(self, opcode_len, operands):
        """
        Places locked operands first, then packs unlocked operands
        into remaining gaps from MSB downward.
        """
        width = self.width
        bits = [None] * width  # Track occupied bits
        
        # 1. Place opcode at MSB
        op_high = width - 1
        op_low = width - opcode_len
        for i in range(op_low, op_high + 1):
            bits[i] = '_op_'
        
        fields = [("_op_", op_high, op_low)]
        
        # 2. Place locked operands
        for op_name in operands:
            size, is_locked, low_bit = self._get_operand_spec(op_name)
            if is_locked:
                high_bit = low_bit + size - 1
                # Bounds check
                if high_bit >= width:
                    raise ValueError(
                        f"Operand '{op_name}' locked to bits [{high_bit}:{low_bit}] "
                        f"exceeds instruction width {width}"
                    )
                # Overlap check
                for i in range(low_bit, high_bit + 1):
                    if bits[i] is not None:
                        raise ValueError(
                            f"Operand '{op_name}' at bits [{high_bit}:{low_bit}] "
                            f"overlaps with '{bits[i]}'"
                        )
                    bits[i] = op_name
                fields.append((op_name, high_bit, low_bit))
        
        # 3. Pack unlocked operands from MSB downward
        unlocked_ops = [op for op in operands 
                        if not self._get_operand_spec(op)[1]]
        current_bit = op_low - 1
        
        for op_name in unlocked_ops:
            size, _, _ = self._get_operand_spec(op_name)
            placed = False
            
            while current_bit >= size - 1:
                low_bit = current_bit - size + 1
                # Check if region is free
                if all(bits[i] is None for i in range(low_bit, current_bit + 1)):
                    # Place it
                    for i in range(low_bit, current_bit + 1):
                        bits[i] = op_name
                    fields.append((op_name, current_bit, low_bit))
                    current_bit = low_bit - 1
                    placed = True
                    break
                else:
                    current_bit -= 1
            
            if not placed:
                raise ValueError(
                    f"Cannot place unlocked operand '{op_name}' (size {size}): "
                    f"insufficient contiguous space"
                )
        
        # 4. Fill remaining gaps with "reserved"
        i = width - 1
        while i >= 0:
            if bits[i] is None:
                j = i
                while j >= 0 and bits[j] is None:
                    j -= 1
                fields.append(("reserved", i, j + 1))
                i = j
            else:
                i -= 1
        
        # Sort by high bit (descending)
        fields.sort(key=lambda x: -x[1])
        return fields

    def _layout_key(self, mnemonic, op_len):
        """
        Layout key now includes locked positions, so instructions with
        different pinning don't get grouped together.
        """
        sig = self._canonical_signature(self.opcodes[mnemonic]["operands"])
        # Build detailed signature: (op_name, spec) for each operand
        detailed_sig = tuple((op, self.operand_sizes[op]) for op in sig)
        return (op_len, detailed_sig)

    def _calculate_payload(self, operands):
        """Payload is just the sum of operand sizes (locked or not)."""
        return sum(self._get_operand_spec(op)[0] for op in operands)

    def _build(self):
        # --- pass 1: compute codes and equalize by frequency -----------------
        freqs = self._resolve_frequencies()
        if len(self.opcodes) == 1:
            lengths = {next(iter(self.opcodes)): 1}
        else:
            lengths = self._build_huffman_tree(freqs)
            lengths = self._equalize_code_lengths(lengths, freqs)
        
        codes = self._generate_canonical_codes(lengths)

        forced = defaultdict(list)
        free = []

        for m in self.opcodes:
            fmt = self.opcodes[m].get("format")
            if fmt:
                forced[fmt].append(m)
            else:
                _, op_len = codes[m]
                key = self._layout_key(m, op_len)
                free.append((key, m))

        # --- validate forced groups ------------------------------------------
        for letter, members in forced.items():
            layouts = set()
            for m in members:
                _, op_len = codes[m]
                key = self._layout_key(m, op_len)
                layouts.add(key)

            if len(layouts) > 1:
                raise ValueError(
                    f"Format '{letter}' has incompatible members: {members}\n"
                    f"Layouts found: {layouts}"
                )

            layout_key = next(iter(layouts))
            self._forced_groups[letter] = {
                "layout_key": layout_key,
                "members": members
            }

        # --- bucket free instructions by layout ------------------------------
        free_buckets = defaultdict(list)
        for key, m in free:
            free_buckets[key].append(m)

        # --- assign letters to free groups -----------------------------------
        by_sig = defaultdict(list)
        for key in free_buckets:
            op_len, detailed_sig = key
            sig = tuple(op for op, spec in detailed_sig)
            by_sig[sig].append(key)

        reserved = {self.OPERANDS_TO_LETTER[s]
                    for s in by_sig if s in self.OPERANDS_TO_LETTER}
        used = set(self._forced_groups.keys())
        letters = {}

        def pick(prefer=None):
            if prefer and prefer not in used:
                return prefer
            for c in self.LETTER_POOL:
                if c not in used and (c not in reserved or c == prefer):
                    return c
            raise RuntimeError("single-character identifier pool exhausted")

        for sig, keys in by_sig.items():
            variants = sorted(keys, key=lambda k: (-sum(freqs[m] for m in free_buckets[k]), k[0]))
            prefer = self.OPERANDS_TO_LETTER.get(sig)
            for i, key in enumerate(variants):
                letter = pick(prefer if i == 0 else None)
                used.add(letter)
                letters[key] = letter

        # --- check for conflicts between forced and free ---------------------
        for letter, info in self._forced_groups.items():
            layout_key = info["layout_key"]
            if layout_key in letters:
                raise ValueError(
                    f"Format '{letter}' conflicts with auto-generated group. "
                    f"Layout {layout_key} is already assigned to letter '{letters[layout_key]}'."
                )

        # --- inject formats --------------------------------------------------
        for letter, info in self._forced_groups.items():
            for m in info["members"]:
                self.opcodes[m]["format"] = letter
                self._letter_of[m] = letter

        for key, letter in letters.items():
            for m in free_buckets[key]:
                self.opcodes[m]["format"] = letter
                self._letter_of[m] = letter

        # --- run base emitter ------------------------------------------------
        self.frequencies = freqs
        ISABuilder._build(self)

        # --- metadata + flag repair -----------------------------------------
        for letter, info in self._forced_groups.items():
            layout_key = info["layout_key"]
            op_len, detailed_sig = layout_key
            sig = tuple(op for op, spec in detailed_sig)
            entry = self.opcode_map[letter]
            entry["op_len"] = op_len
            entry["operands"] = list(sig)
            entry["detailed_sig"] = detailed_sig
            entry["members"] = sorted(info["members"])
            if sig in self.VOLATILE_SIGNATURES:
                entry["flags"] = "Reg.VOLATILE"
            self.groups[letter] = entry

        for key, letter in letters.items():
            op_len, detailed_sig = key
            sig = tuple(op for op, spec in detailed_sig)
            entry = self.opcode_map[letter]
            entry["op_len"] = op_len
            entry["operands"] = list(sig)
            entry["detailed_sig"] = detailed_sig
            entry["members"] = sorted(free_buckets[key])
            if sig in self.VOLATILE_SIGNATURES:
                entry["flags"] = "Reg.VOLATILE"
            self.groups[letter] = entry

        for m, info in self.emitted_opcodes.items():
            info["opcode_len"] = lengths[m]

        self._validate(codes)

    def _validate(self, codes):
        for m in self.opcodes:
            letter = self._letter_of[m]
            group = self.groups[letter]
            assert codes[m][1] == group["op_len"], f"{m}: opcode length drifted"
            sig = tuple(op for op, spec in group["detailed_sig"])
            assert self._canonical_signature(self.opcodes[m]["operands"]) == sig

    def report(self):
        print(f"{'ID':<3} {'op':<3} {'payload':<8} {'slack':<6} {'forced':<7} operands / members")
        for letter, g in sorted(self.groups.items(), key=lambda kv: (kv[1]["op_len"], kv[0])):
            # Calculate payload from detailed_sig
            payload = sum(self._get_operand_spec(op)[0] for op, spec in g["detailed_sig"])
            slack = self.width - g["op_len"] - payload
            forced = "YES" if letter in self._forced_groups else "no"
            
            # Format operand display with lock info
            op_display = []
            for op, spec in g["detailed_sig"]:
                if isinstance(spec, tuple):
                    size, low_bit = spec
                    op_display.append(f"{op}[{low_bit+size-1}:{low_bit}]")
                else:
                    op_display.append(op)
            
            print(f"{letter:<3} {g['op_len']:<3} {payload:<8} {slack:<6} {forced:<7} "
                  f"{op_display}  {', '.join(g['members'])}")


class ISAMapper(LockedOperandISABuilder):
	def decoder_map(self):
		"Create an opcode table compatible to the decoder map generator"
		def create(x): 
			_type = x["format"]
			entry = isa.opcode_map[_type]
			bits = [ BF(name, high, low) for name, high, low in entry["fields"] ]
			r = Reg(entry["width"], bits, flags = Reg.VOLATILE)
			ret = r.compose(_op_ = x["opcode"]).evaluate()
			return ret, r


		opcodes = {}
		for k, i in isa.emitted_opcodes.items():
			a, b = create(i)
			_key = (a, None)
			if _key in opcodes:
				raise KeyError(f"Already registered: {k} : {a} (prev: {opcodes[_key]}")
			opcodes[_key] = (k, b)

		return opcodes

