from cyrite.library.soc import BF, Reg as _Reg


class Reg(_Reg):
	pass

class _BF(BF):
	def extract(self, s):
		if isinstance(s, int):
			return self.extract_from(s)
		else:
			return s[self.as_slice()]

