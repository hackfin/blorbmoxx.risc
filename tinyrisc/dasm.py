import re
from contextlib import contextmanager

from .assembler import ExtendedAssembler, OPCODES, MACROS, AssemblerError
from .opcodes import OPCODE_MAP

class AssemblerError(Exception):
	pass


def format_snippet(lines, lineno, msg, token=None, col=None, context=2, origin=None):
	"""Render an error with source context and a caret under the offending token.

	lines  : list of source lines (0-based index, lineno is 1-based)
	token  : substring to point at (searched after the mnemonic)
	col    : explicit 0-based column, overrides token search
	origin : optional list of (lineno, text) macro-expansion frames
	"""
	idx = lineno - 1
	if not (0 <= idx < len(lines)):
		return f"error: {msg}"

	text = lines[idx].expandtabs(8)
	lo = max(0, idx - context)
	hi = min(len(lines), idx + context + 1)
	gutter = len(str(hi))

	out = [f"error: {msg}", f"	--> line {lineno}"]
	for n in range(lo, hi):
		raw = lines[n].expandtabs(8)
		mark = ">" if n == idx else " "
		out.append(f"{mark} {n + 1:>{gutter}} | {raw}")
		if n != idx:
			continue

		if col is None and token is not None:
			# skip the mnemonic so we do not underline e.g. "MOV" in "MOV R9"
			start = 0
			m = re.match(r"\s*\S+", raw)
			if m:
				start = m.end()
			hit = re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", raw[start:])
			col = start + hit.start() if hit else None
		if col is None:
			stripped = raw.lstrip()
			col = len(raw) - len(stripped)

		out.append(f"  {' ' * gutter} | {' ' * col}{'^' * max(1, len(token or ''))}")

	if origin:
		for oline, otext in origin:
			out.append(f"  note: expanded from line {oline}: {otext.strip()}")
	return "\n".join(out)


def explain_keyerror(exc, fmt=None, reg=None):
	"""Turn a bare KeyError('imm9') into something actionable."""
	key = exc.args[0] if exc.args else "?"
	msg = f"unknown field {key!r}"
	if fmt is not None:
		msg += f" for format {fmt!r}"
	if reg is not None and hasattr(reg, "bfmap"):
		msg += f"; available fields: {', '.join(sorted(reg.bfmap))}"
	return msg


@contextmanager
def guarded(lines, lineno, token=None, col=None, origin=None, hint=None):
	"""Wrap any exception raised inside into an AssemblerError with a snippet."""
	try:
		yield
	except AssemblerError as exc:
		if getattr(exc, "_annotated", False):
			raise
		text = format_snippet(lines, lineno, str(exc), token, col, origin=origin)
		err = AssemblerError(text + (f"\n  hint: {hint}" if hint else ""))
		err._annotated = True
		raise err from exc
	except Exception as exc:
		msg = f"{type(exc).__name__}: {exc}"
		text = format_snippet(lines, lineno, msg, token, col, origin=origin)
		err = AssemblerError(text + (f"\n  hint: {hint}" if hint else ""))
		err._annotated = True
		raise err from exc


def show_error(exc):
	"""Print an assembler diagnostic (annotated or plain)."""
	print(str(exc))


class DiagnosticAssembler(ExtendedAssembler):
	"""Adds source snippets to every assembler diagnostic.

	Overrides only assemble() (to capture the source and build a pc -> line
	index) and _encode() (to attach the snippet and improve two messages).
	"""

	def assemble(self, source):
		self._raw_lines = source.splitlines()
		self._origin = self._index_source(source)
		with guarded(self._raw_lines, 1, hint="assembly aborted"):
			return super().assemble(source)

	# ---- pc -> (lineno, text, macro frames) -------------------------------
	def _index_source(self, source):
		"""Mirror the base class pc accounting so errors can point at a line.

		Caveat: this duplicates the counting rules of the base pass 1. If the
		base gains a directive with a non-unit size, this must follow.
		"""
		origin = {}
		pc = 0
		frames = []			 # active macro expansion frames
		for lineno, raw in enumerate(source.splitlines(), 1):
			line = self._strip_comment(raw)
			if not line:
				continue
			if line.endswith(":"):
				continue

			parts = line.split()
			mn = parts[0].upper()

			if mn in getattr(self, "macros", {}):
				body = self.macros[mn]
				for sub in body:
					sub = self._strip_comment(sub)
					if not sub or sub.endswith(":"):
						continue
					origin[pc] = (lineno, sub, [(lineno, raw)])
					pc += self._stmt_size(sub)
				continue

			origin[pc] = (lineno, line, list(frames))
			pc += self._stmt_size(line)
		return origin

	@staticmethod
	def _stmt_size(line):
		mn = line.split()[0].upper()
		if mn == ".WORD":
			return 2
		return 1		# .byte and every instruction

	def _lookup(self, pc, ctx):
		if pc in getattr(self, "_origin", {}):
			return self._origin[pc]
		# fall back to the "line N (MN)" string the base class builds
		m = re.match(r"line (\d+)", ctx or "")
		n = int(m.group(1)) if m else 1
		lines = getattr(self, "_raw_lines", [""])
		text = lines[n - 1] if 0 <= n - 1 < len(lines) else ""
		return (n, text, [])

	# ---- encoding with diagnostics ---------------------------------------
	def _encode(self, mnemonic, operands, pc, labels, ctx):
		lineno, text, origin = self._lookup(pc, ctx)
		spec = self.opcodes.get(mnemonic)

		# clearer message than "expected immediate, got 'loop'"
		if spec:
			for op_type, tok in zip(spec["operands"], operands):
				if op_type in ("label", "literal") and re.match(r"^[A-Za-z_.]\w*$", tok):
					if tok not in labels:
						with guarded(self._raw_lines, lineno, token=tok, origin=origin):
							raise AssemblerError(
								f"undefined label {tok!r}"
								+ (f"; known labels: {', '.join(sorted(labels))}" if labels else "")
							)

		fmt = spec["format"] if spec else None
		reg = OPCODE_MAP.get(fmt) if fmt else None

		with guarded(self._raw_lines, lineno, origin=origin):
			try:
				return super()._encode(mnemonic, operands, pc, labels, ctx)
			except KeyError as exc:
				raise AssemblerError(explain_keyerror(exc, fmt, reg)) from exc
