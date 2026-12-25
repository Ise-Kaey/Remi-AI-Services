"""
tests/test_gguf_sentry_blocklist.py -- Pruefung und Abgleich der Sperrliste
(gguf-sentry/blocklist/).

Die Quellen sind hier kleine Nachbauten: geprueft wird, dass fremder Text nur
gelesen und nie ausgefuehrt wird, dass nichts Bekanntes noch einmal gemeldet
wird und dass eine umgebaute Quelle auffaellt statt "nichts Neues" zu heissen.
"""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest

from tests import WURZEL
from tests.test_laender import _laden

pruefen = _laden("blocklist_pruefen", "gguf-sentry", "blocklist", "pruefen.py")
abgleich = _laden("blocklist_abgleich", "gguf-sentry", "blocklist", "abgleich.py")

ORDNER = os.path.join(WURZEL, "gguf-sentry", "blocklist")
H = "%064x"


def _json(name):
    with open(os.path.join(ORDNER, name), encoding="utf-8") as f:
        return json.load(f)


CHECK = '''
import os
os.environ["AUSGEFUEHRT"] = "ja"
KNOWN_MALICIOUS_FILE_SHA256: Dict[str, Tuple[str, str]] = {
    "%s": ("bekannt", "KRITISCH"), "%s": ("neue Datei", "KRITISCH")}
KNOWN_CONTEXT_FILE_SHA256 = {"%s": "tor.exe"}
KNOWN_MALICIOUS_TEMPLATE_SHA256 = {}
KNOWN_MALICIOUS_REPOS = {"a/boese": "x", "Neu/Repo": "y"}
KNOWN_BENIGN_TEMPLATE_SHA256 = {}
OLLIE_BINARY_SIGNATURES: List[Tuple[bytes, str]] = [(b"bekannte-signatur", "s")]
''' % (H % 1, H % 2, H % 3)

RADAR = r'''
rule Eins {
    strings:
        $mz = { 4D 5A }
        $a = "BEKANNTES Wort" ascii nocase
        $b = "\\AppData\\neu\"x" ascii
    condition: all of them
}
'''

LISTE = {"stand": "2026-12-05", "repos": {"a/boese": "x"}, "dateien": {H % 1: "x"},
         "vorlagen": {}, "gutartige_vorlagen": {}, "signaturen": {"bekannte-signatur": "s"},
         "vorlagen_regeln": {"r": {"quelle": "q", "gruppen": [["bekanntes wort"]]}}}


class TestPruefen(unittest.TestCase):
    def test_die_eigene_liste_ist_gueltig(self):
        pruefen.pruefe_liste(_json(pruefen.LISTE))

    def test_kaputtes_faellt_durch(self):
        def mit(feld, wert):
            d = copy.deepcopy(LISTE)
            d[feld] = wert
            return d
        for name, d in {
                "leer": {}, "kein dict": [], "ohne repos": mit("repos", {}),
                "stand": mit("stand", "heute"), "hash": mit("dateien", {"abc": "x"}),
                "grosses repo": mit("repos", {"A/B": "x"}), "repo ohne /": mit("repos", {"ab": "x"}),
                # Kurze Woerter traefen fast jedes Modell -- und Treffer sind nicht freigebbar.
                "kurze signatur": mit("signaturen", {"MZ": "x"}),
                "leere gruppe": mit("vorlagen_regeln", {"r": {"quelle": "q", "gruppen": [[]]}}),
                "ohne gruppen": mit("vorlagen_regeln", {"r": {"quelle": "q", "gruppen": []}}),
                "kurzes wort": mit("vorlagen_regeln", {"r": {"quelle": "q", "gruppen": [["if"]]}}),
                "gross im wort": mit("vorlagen_regeln", {"r": {"quelle": "q", "gruppen": [["PowerShell"]]}}),
                "beschreibung": mit("repos", {"a/b": 5}), "ohne beschreibung": mit("repos", {"a/b": ""}),
                "surrogat": mit("signaturen", {"\ud800aaaaaaaa": "x"}),
                "quelle": mit("vorlagen_regeln", {"r": {"quelle": ["q"], "gruppen": [["sonderwort"]]}}),
                "allerweltswort": mit("vorlagen_regeln", {"r": {"quelle": "q", "gruppen": [["content"]]}}),
                "vorlagentext als signatur": mit("signaturen", {"<|im_start|>": "x"})}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                pruefen.pruefe_liste(d)

    def test_neuer_inhalt_braucht_neuen_stand(self):
        # Remi prueft vorhandene Modelle nur bei neuem Stand noch einmal.
        neu = copy.deepcopy(LISTE)
        neu["repos"]["c/d"] = "x"
        with self.assertRaises(ValueError):
            pruefen.pruefe_wechsel(LISTE, neu)
        neu["stand"] = "2026-12-23"
        pruefen.pruefe_wechsel(LISTE, neu)
        pruefen.pruefe_wechsel(LISTE, copy.deepcopy(LISTE))
        with self.assertRaises(ValueError):
            pruefen.pruefe_wechsel(neu, LISTE)              # nie rueckwaerts

    def test_kein_datum_in_der_zukunft(self):
        # Ein Vertipper wie 2062 sperrte jede spaetere Liste aus.
        import datetime
        heute = datetime.date(2026, 12, 22)
        pruefen.pruefe_datum(dict(LISTE, stand="2026-12-23"), heute)
        with self.assertRaises(ValueError):
            pruefen.pruefe_datum(dict(LISTE, stand="2062-12-22"), heute)

    def test_schreibt_liste_und_summe(self):
        import hashlib
        with tempfile.TemporaryDirectory() as o:
            quelle = os.path.join(o, "l.json")
            with open(quelle, "w", encoding="utf-8") as f:
                json.dump(LISTE, f)
            ziel = os.path.join(o, "dist")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pruefen.main(["--liste", quelle, "--ziel", ziel]), 0)
            with open(os.path.join(ziel, "blocklist.json"), "rb") as f:
                roh = f.read()
            with open(os.path.join(ziel, "blocklist.json.sha256"), encoding="utf-8") as f:
                self.assertEqual(f.read(), hashlib.sha256(roh).hexdigest() + "  blocklist.json\n")
            self.assertEqual(json.loads(roh), LISTE)


class TestAbgleich(unittest.TestCase):
    AUS = {"ausnahmen": [{"wert": H % 3, "quelle": "gguf-check", "grund": "echtes Tor"}],
           "regeldatei_sha256": ""}

    def neu(self, check=CHECK, radar=RADAR, liste=LISTE, aus=None):
        return abgleich.vergleichen(check, radar, liste, aus or self.AUS)

    def test_nur_was_weder_liste_noch_ausnahmen_kennen(self):
        werte = {(e["art"], e["wert"]) for e in self.neu()["neu"]}
        self.assertEqual(werte, {("dateien", H % 2), ("repos", "neu/repo"),
                                 ("regel Eins $b", '\\AppData\\neu"x')})

    def test_fremder_code_laeuft_nie(self):
        os.environ.pop("AUSGEFUEHRT", None)
        self.neu()
        self.assertNotIn("AUSGEFUEHRT", os.environ)

    def test_zurueckgenommenes_faellt_auf(self):
        weg = self.neu(check=CHECK.replace('"a/boese": "x", ', ""))["weg"]
        self.assertEqual([(e["art"], e["wert"]) for e in weg], [("repos", "a/boese")])

    def test_umgebaute_quelle_ist_ein_fehler(self):
        for check, radar in ((CHECK.replace("KNOWN_MALICIOUS_REPOS", "ANDERS"), RADAR),
                             (CHECK.replace('{"a/boese": "x", "Neu/Repo": "y"}', "lade()"), RADAR),
                             ("x = (", RADAR), (CHECK, "nichts")):
            with self.assertRaises(ValueError):
                self.neu(check, radar)

    def test_geaenderte_bedingung_faellt_auf(self):
        # Gleiche Woerter, andere Regel: das saehe der Wortvergleich nicht.
        import hashlib
        aus = dict(self.AUS, regeldatei_sha256=hashlib.sha256(RADAR.encode()).hexdigest())
        self.assertFalse(self.neu(aus=aus)["regeln_geaendert"])
        self.assertTrue(self.neu(radar=RADAR.replace("all of", "any of"), aus=aus)["regeln_geaendert"])

    def test_neue_konstante_faellt_auf(self):
        neu = self.neu(check=CHECK + 'KNOWN_MALICIOUS_DOMAINS = {"x.example"}\nNEUE_SIGNATURES = lade()\nANDERES = 1\n')["neu"]
        self.assertEqual({e["wert"] for e in neu if e["art"] == "konstante"},
                         {"KNOWN_MALICIOUS_DOMAINS", "NEUE_SIGNATURES"})

    def test_boese_statt_gutartig_faellt_auf(self):
        # Der wichtigste Fall: dort als Schadcode gefuehrt, bei uns als harmlos.
        h = H % 7
        neu = self.neu(check=CHECK.replace("KNOWN_MALICIOUS_TEMPLATE_SHA256 = {}",
                                           'KNOWN_MALICIOUS_TEMPLATE_SHA256 = {"%s": "x"}' % h),
                       liste=dict(LISTE, gutartige_vorlagen={h: "harmlos"}))["neu"]
        self.assertIn(("vorlagen", h), {(e["art"], e["wert"]) for e in neu})

    def test_gutartiges_nur_bei_widerspruch(self):
        # Ein gutartiger Eintrag schaltet die Pruefung ab -- nur melden, was wir sperren.
        check = CHECK.replace("KNOWN_BENIGN_TEMPLATE_SHA256 = {}",
                              'KNOWN_BENIGN_TEMPLATE_SHA256 = {"%s": "x", "%s": "y"}' % (H % 7, H % 8))
        neu = self.neu(check=check, liste=dict(LISTE, vorlagen={H % 7: "boese"}))["neu"]
        self.assertEqual([e["wert"] for e in neu if e["art"] == "gutartige_vorlagen"], [H % 7])

    def test_bericht_passt_in_ein_issue(self):
        text = abgleich.bericht({"neu": [{"art": "repos", "wert": "a/%05d" % i, "text": "x" * 80, "quelle": "q"}
                                         for i in range(2000)], "weg": [], "regeln_geaendert": False})
        self.assertLess(len(text), 65536)
        self.assertIn("weitere", text)

    def test_bericht_ist_reiner_text(self):
        # Fremder Text steht im Issue: kein Markdown, keine Erwaehnung, kein Zaun-Ausbruch.
        text = abgleich.bericht({"neu": [{"art": "repos", "wert": "x\n~~~~~~\n@jemand", "text": "[a](b)",
                                          "quelle": "gguf-check"}], "weg": [], "regeln_geaendert": False})
        innen = text.split("~~~~~~")
        self.assertEqual(len(innen), 3)
        self.assertIn("@jemand", innen[1])
        self.assertNotIn("@", innen[0] + innen[2])

    def test_bericht_leer_ohne_unterschied(self):
        self.assertEqual(abgleich.bericht({"neu": [], "weg": [], "regeln_geaendert": False}), "")

    def test_jede_ausnahme_hat_einen_grund(self):
        aus = _json("ausnahmen.json")
        self.assertTrue(aus["ausnahmen"])
        for e in aus["ausnahmen"]:
            self.assertTrue(e["wert"] and e["quelle"] and len(e["grund"]) > 10, e)
        self.assertRegex(aus["regeldatei_sha256"], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
