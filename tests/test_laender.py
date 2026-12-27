"""
tests/test_laender.py -- der Spiegel der Laenderdatenbank (laender/pruefen.py).

Gepruefte Eingaben, ein gz in fester Form, Pruefsumme und Stand daneben.
Kein Netz: die Proben stehen hier.
"""
import gzip
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import _laden

pruefen = _laden("laender_pruefen", "laender", "pruefen.py")

V4 = b"1.0.0.0,1.0.0.255,AU\n1.0.1.0,1.0.3.255,CN\n203.0.113.0,203.0.113.255,DE\n"
V6 = b"2001:200::,2001:200:ffff:ffff:ffff:ffff:ffff:ffff,JP\n2001:db8::,2001:db8::ffff,DE\n"


def _sha(daten: bytes, name: str) -> str:
    return "%s  %s\n" % (hashlib.sha256(daten).hexdigest(), name)


class TestPruefen(unittest.TestCase):

    def setUp(self):
        p = mock.patch.object(pruefen, "MINDEST", 1)
        p.start()
        self.addCleanup(p.stop)

    def test_gute_probe(self):
        self.assertEqual(pruefen.pruefen(V4.decode(), 4), 3)
        self.assertEqual(pruefen.pruefen(V6.decode(), 6), 2)

    def test_schlechte_zeilen(self):
        for text, version in (("1.0.0.0,1.0.0.255\n", 4),            # Spalte fehlt
                              ("1.0.0.0,1.0.0.255,de\n", 4),          # Code klein
                              ("1.0.0.0,1.0.0.255,DEU\n", 4),         # drei Buchstaben
                              ("1.0.0.9,1.0.0.1,DE\n", 4),            # Ende vor Start
                              ("2001:db8::,2001:db8::1,DE\n", 4),     # falsche Version
                              ("x,1.0.0.1,DE\n", 4),
                              ("1.0.1.0,1.0.1.9,DE\n1.0.0.0,1.0.0.9,DE\n", 4),  # unsortiert
                              ("1.0.0.0,1.0.0.9,DE\n1.0.0.5,1.0.0.20,AT\n", 4),  # ueberlappt
                              ("", 4)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                pruefen.pruefen(text, version)

    def test_zu_wenig(self):
        with mock.patch.object(pruefen, "MINDEST", 4), self.assertRaises(ValueError):
            pruefen.pruefen(V4.decode(), 4)


class TestBauen(unittest.TestCase):

    def setUp(self):
        p = mock.patch.object(pruefen, "MINDEST", 1)
        p.start()
        self.addCleanup(p.stop)
        self.o = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.o, True)

    def test_bauen(self):
        info = pruefen.bauen(V4, V6, _sha(V4, "a.csv"), _sha(V6, "b.csv"), self.o, "2026-12-21")
        self.assertEqual(info["zeilen"], {"4": 3, "6": 2})
        self.assertEqual(info["stand"], "2026-12-21")
        gz = os.path.join(self.o, "laender.csv.gz")
        with gzip.open(gz, "rb") as f:
            self.assertEqual(f.read(), V4 + V6)
        with open(gz, "rb") as f:
            roh = f.read()
        with open(gz + ".sha256", encoding="utf-8") as f:
            self.assertEqual(f.read(), "%s  laender.csv.gz\n" % hashlib.sha256(roh).hexdigest())
        with open(os.path.join(self.o, "laender.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), info)
        self.assertIn("PDDL", info["quelle"])

    def test_gleiche_eingabe_gleiches_gz(self):
        # Fester Zeitstempel im gz: ein unveraenderter Stand gibt dieselbe Summe.
        pruefen.bauen(V4, V6, _sha(V4, "a"), _sha(V6, "b"), self.o, "2026-12-21")
        with open(os.path.join(self.o, "laender.csv.gz.sha256"), encoding="utf-8") as f:
            erst = f.read()
        pruefen.bauen(V4, V6, _sha(V4, "a"), _sha(V6, "b"), self.o, "2026-12-28")
        with open(os.path.join(self.o, "laender.csv.gz.sha256"), encoding="utf-8") as f:
            self.assertEqual(f.read(), erst)

    def test_falsche_summe(self):
        with self.assertRaises(ValueError):
            pruefen.bauen(V4, V6, _sha(b"anders", "a"), _sha(V6, "b"), self.o, "2026-12-21")
        self.assertEqual(os.listdir(self.o), [])

    def test_fehlende_zeilenende(self):
        # Die letzte Zeile ohne Umbruch: im gz muessen IPv4 und IPv6 getrennt bleiben.
        info = pruefen.bauen(V4.rstrip(b"\n"), V6, _sha(V4.rstrip(b"\n"), "a"),
                             _sha(V6, "b"), self.o, "2026-12-21")
        self.assertEqual(info["zeilen"], {"4": 3, "6": 2})
        with gzip.open(os.path.join(self.o, "laender.csv.gz"), "rb") as f:
            self.assertEqual(f.read(), V4 + V6)


class TestAenderung(unittest.TestCase):
    """Zieht zwischen zwei Staenden auffaellig viel um, bleibt der alte."""

    def setUp(self):
        p = mock.patch.object(pruefen, "MINDEST", 1)
        p.start()
        self.addCleanup(p.stop)
        self.o = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.o, True)

    def _bauen(self, v4, v6=V6, **kw):
        return pruefen.bauen(v4, v6, _sha(v4, "a"), _sha(v6, "b"), self.o, "2026-12-28", **kw)

    def test_anteil_nach_adressen(self):
        alt = b"10.0.0.0,10.0.0.99,DE\n2001:db8::,2001:db8::3,DE\n"
        for v4, anteil, wohin in (
                (b"10.0.0.0,10.0.0.99,DE\n", 0.0, {}),
                (b"10.0.0.0,10.0.0.49,DE\n10.0.0.50,10.0.0.99,DE\n", 0.0, {}),   # nur geteilt
                (b"10.0.0.0,10.0.0.89,DE\n10.0.0.90,10.0.0.99,AT\n", 0.1, {("DE", "AT"): 10}),
                (b"10.0.0.0,10.0.0.79,DE\n", 0.2, {("DE", "-"): 20}),               # weggefallen
                (b"10.0.0.0,10.0.0.99,DE\n11.0.0.0,11.0.9.255,CN\n", 0.0, {})):   # nur neue
            with self.subTest(v4=v4):
                a = pruefen.aenderung(alt, v4 + b"2001:db8::,2001:db8::3,DE\n")
                self.assertAlmostEqual(a[4][0], anteil)
                self.assertEqual(a[4][1], wohin)
                self.assertEqual(a[6], (0.0, {}))

    def test_ipv6_zaehlt_fuer_sich(self):
        # Zusammengezaehlt ginge IPv4 in den vielen IPv6-Adressen unter.
        a = pruefen.aenderung(V4 + V6, V4.replace(b",CN", b",US") + V6)
        self.assertAlmostEqual(a[4][0], 0.6)
        self.assertEqual(a[6][0], 0.0)

    def test_grosse_aenderung_schreibt_nichts(self):
        with self.assertRaisesRegex(ValueError, r"IPv4.*60\.0.*CN.*US"):
            self._bauen(V4.replace(b",CN", b",US"), alt=V4 + V6)
        with self.assertRaisesRegex(ValueError, "IPv6"):
            self._bauen(V4, V6.replace(b",JP", b",US"), alt=V4 + V6)
        self.assertEqual(os.listdir(self.o), [])

    def test_von_hand_freigegeben_und_kleine_aenderung(self):
        self._bauen(V4.replace(b",CN", b",US"), alt=V4 + V6, gross_erlaubt=True)
        self.assertIn("laender.json", os.listdir(self.o))
        with mock.patch.object(pruefen, "HOECHSTENS", 0.7):
            self._bauen(V4.replace(b",CN", b",US"), alt=V4 + V6)

    def test_aufruf(self):
        def datei(name, daten):
            pfad = os.path.join(self.o, name)
            with open(pfad, "wb") as f:
                f.write(daten)
            return pfad
        neu = V4.replace(b",CN", b",US")
        ziel = os.path.join(self.o, "dist")
        ruf = ["--v4", datei("4", neu), "--v6", datei("6", V6),
               "--sha-v4", datei("s4", _sha(neu, "a").encode()), "--sha-v6", datei("s6", _sha(V6, "b").encode()),
               "--stand", "2026-12-28", "--ziel", ziel, "--alt", datei("alt.gz", gzip.compress(V4 + V6))]
        with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            self.assertEqual(pruefen.main(ruf), 1)
            self.assertFalse(os.path.exists(ziel))
            self.assertEqual(pruefen.main(ruf + ["--grosse-aenderung"]), 0)


if __name__ == "__main__":
    unittest.main()
