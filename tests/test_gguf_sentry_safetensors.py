"""
tests/test_gguf_sentry_safetensors.py -- der Kopf einer safetensors-Datei.
"""
import json
import struct

from tests.test_gguf_sentry import _Fall

import gguf_sentry


def baue(kopf, daten=b"", rand=b""):
    roh = kopf if isinstance(kopf, bytes) else json.dumps(kopf).encode()
    return struct.pack("<Q", len(roh + rand)) + roh + rand + daten


def t(von, bis, dtype="U8", shape=None):
    return {"dtype": dtype, "shape": [bis - von] if shape is None else shape, "data_offsets": [von, bis]}


class TestSafetensors(_Fall):
    def scan(self, inhalt, name="m.safetensors", **k):
        return gguf_sentry.scan(self.datei(name, inhalt=inhalt), **k)

    def codes(self, inhalt, name="m.safetensors"):
        return [(f.code, f.level) for f in self.scan(inhalt, name).findings]

    def test_sauber(self):
        gut = baue({"__metadata__": {"format": "pt"}, "b": t(8, 24, "F16", [2, 4]), "a": t(0, 8, "F32", [2]),
                    "leer": t(24, 24, "F32", [0]), "vier": t(24, 25, "F4", [2])}, b"x" * 25, b"   ")
        for name in ("m.safetensors", "blob"):
            r = self.scan(gut, name, deep=True)
            self.assertTrue(r.clean, r.text())
            self.assertEqual(len(r.sha256), 64)

    def test_widersprueche_sperren(self):
        kaputt = [("broken_header", "block")]
        for inhalt in (baue(b'{"a":'), baue(b'{"a":[1]}'), baue(b'{"a":{"dtype":"U8","shape":[1],"data_offsets":[0,1]},'
                                                                b'"a":{"dtype":"U8","shape":[1],"data_offsets":[0,1]}}', b"x"),
                       baue({"a": t(0, 8, "F32", [3])}, b"x" * 8), baue({"a": t(0, 8)}, b"x" * 4),
                       baue({"a": t(-1, 7)}, b"x" * 7), baue({"a": t(0, 8, "U8", [-8])}, b"x" * 8),
                       baue({"a": t(0, 1, "U8", [True])}, b"x"), baue({"__metadata__": {"a": 1}}),
                       baue(b"{}" + b"\0" * 9), baue(b'{"a":' + b"[" * 90_000), baue({"a": t(4, 8)}, b"\0" * 8),
                       baue({"a": t(0, 8)}, b"x" * 8)[:20]):
            self.assertEqual(self.codes(inhalt), kaputt, inhalt[:60])

    def test_ueberlappung_luecke_anhang(self):
        self.assertIn(("overlapping_tensors", "block"), self.codes(baue({"a": t(0, 8), "b": t(4, 12)}, b"x" * 12)))
        self.assertIn(("data_in_gap", "block"),
                      self.codes(baue({"a": t(0, 4), "b": t(100, 104)}, b"\0" * 4 + b"\x7fELF\x01\x01\x01" + b"\0" * 93)))
        self.assertEqual(self.codes(baue({"a": t(0, 4)}, b"\0" * 4 + b"MZ" + b"x" * 64)), [("data_after_tensors", "block")])
        self.assertEqual(self.codes(baue({"a": t(0, 4)}, b"\0" * 4 + b"zz")), [("data_after_tensors", "warn")])

    def test_unbekannter_datentyp_gilt_nicht_als_sauber(self):
        self.assertEqual(self.codes(baue({"a": t(0, 4, "Q9")}, b"x" * 4)), [("not_fully_checked", "warn")])

    def test_befehle_in_den_textfeldern(self):
        self.assertEqual(self.codes(baue({"__metadata__": {"tokenizer.x": "powershell -enc x"}})),
                         [("metadata_commands", "warn")])

    def test_andere_dateien(self):
        for inhalt in (b"", b"\x05", b"version https://git-lfs.github.com/spec/v1\n", b"\xff" * 64):
            with self.assertRaises(gguf_sentry.UnsupportedFormat):
                self.scan(inhalt)
        with self.assertRaises(gguf_sentry.UnsupportedFormat):
            self.scan(baue(b"{x"), "blob")
