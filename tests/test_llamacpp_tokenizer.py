"""
tests/test_llamacpp_tokenizer.py -- Tokenizer-Gegenprobe
(llamacpp/pruefen/tokenizer.py) ohne Modell und ohne Bibliothek: die
nachgebaute Trennregel und der Vergleich gegen eine Attrappe.
"""
import json
import os
import tempfile
import unittest

from tests import _laden

tok = _laden("llamacpp_tokenizer", "llamacpp", "pruefen", "tokenizer.py")


class TestTrennregel(unittest.TestCase):
    def test_stuecke(self):
        for text, soll in (
            ("Hello world's", ["Hello", " world", "'s"]),
            ("  x", [" ", " x"]),
            ("12", ["1", "2"]),
            ("a\n\nb", ["a", "\n\n", "b"]),
            ("foo!!\n", ["foo", "!!\n"]),
            ("Grüße", ["Grüße"]),
            ("x  ", ["x", "  "]),
        ):
            self.assertEqual(tok.stuecke(text), soll, repr(text))

    def test_bytes_zuordnung_ist_umkehrbar(self):
        z = tok.bytes_zu_unicode()
        self.assertEqual(len(z), 256)
        self.assertEqual(sorted(z.values()), list(range(256)))
        self.assertEqual(z["\u0120"], 0x20)  # GPT-2-Zeichen fuer das Leerzeichen


class TestVergleich(unittest.TestCase):
    def _datei(self, vocab):
        d = tempfile.mkdtemp()
        pfad = os.path.join(d, "tokenizer.json")
        with open(pfad, "w", encoding="utf-8") as f:
            json.dump({"model": {"vocab": vocab}}, f)
        return pfad

    def test_zaehlt_abweichungen_nur_bei_ein_stueck_vokabeln(self):
        vocab = {"\u0120world": 5, "Hello": 6, "a\u0120b": 7}  # "a b" sind zwei Stuecke
        soll = {" world": [5], "Hello": [9, 9]}
        geprueft, abw = tok.vergleichen(self._datei(vocab), lambda t: soll[t])
        self.assertEqual(geprueft, 2)
        self.assertEqual(abw, {"Hello": (6, [9, 9])})


if __name__ == "__main__":
    unittest.main()
