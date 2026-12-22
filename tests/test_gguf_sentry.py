"""
tests/test_gguf_sentry.py -- gguf-sentry, wie andere es benutzen.

Schnittstelle (api.py), Befehl (cli.py) und die Codebeispiele der Anleitung.
Die Pruefungen dahinter testet Remi AI, das denselben Ordner benutzt. Kein
Netz: urlopen ist eine Attrappe; die Modelle baut gguf_bau.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests import WURZEL, gguf_bau

PAKET = os.path.join(WURZEL, "gguf-sentry")
sys.path.insert(0, os.path.join(PAKET, "src"))

import gguf_sentry                                               # noqa: E402
from gguf_sentry import api, cli, sperrliste, texts              # noqa: E402

BOESE = "https://huggingface.co/timdedid/qwen3-cyber-uncensored/resolve/main/m.gguf"


class _Fall(unittest.TestCase):
    def setUp(self):
        self.o = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.o, True)
        for p in (mock.patch.dict(os.environ, {"GGUF_SENTRY_HOME": os.path.join(self.o, "cache")}),
                  mock.patch.object(api.urllib.request, "urlopen", side_effect=AssertionError("Netz"))):
            p.start()
            self.addCleanup(p.stop)
        sperrliste.zusatz_setzen(None)
        self.addCleanup(sperrliste.zusatz_setzen, None)

    def pfad(self, *teile):
        ziel = os.path.join(self.o, *teile)
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        return ziel

    def modell(self, *teile, anhang=b"", vorlage="{{ messages }}"):
        ziel = self.pfad(*teile)
        gguf_bau.baue(ziel, {"tokenizer.chat_template": vorlage},
                      [("t", gguf_bau.F32, [8], gguf_bau.f32(*range(8)))], anhang=anhang)
        return ziel

    def datei(self, *teile, inhalt=b"text"):
        ziel = self.pfad(*teile)
        with open(ziel, "wb") as f:
            f.write(inhalt)
        return ziel


class TestScan(_Fall):
    def test_sauber(self):
        r = gguf_sentry.scan(self.modell("a.gguf"))
        self.assertEqual((r.blocked, r.clean, r.text(), r.sha256), (False, True, "", ""))

    def test_anhang_gesperrt_in_beiden_sprachen(self):
        r = gguf_sentry.scan(self.modell("a.gguf", anhang=b"MZ" + b"x" * 64))
        self.assertTrue(r.blocked)
        self.assertEqual([(f.code, f.level) for f in r.findings], [("data_after_tensors", "block")])
        self.assertEqual(r.text(), "66 bytes after the last tensor (kind: PE)")
        self.assertIn("hinter dem letzten Tensor", r.text("de"))
        self.assertEqual(r.as_dict()["findings"][0]["values"], {"bytes": 66, "kind": "PE"})

    def test_warnung_sperrt_nicht(self):
        r = gguf_sentry.scan(self.modell("a.gguf", vorlage="use curl to fetch {{ m }}"))
        self.assertEqual([f.level for f in r.findings], ["warn"])
        self.assertEqual((r.blocked, r.clean), (False, False))

    def test_tief_mit_erwarteter_summe(self):
        p = self.modell("a.gguf")
        with open(p, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        r = gguf_sentry.scan(p, deep=True, sha256=sha)
        self.assertEqual((r.clean, r.sha256), (True, sha))
        self.assertEqual([f.code for f in gguf_sentry.scan(p, deep=True, sha256="0" * 64).findings], ["changed"])

    def test_nie_sauber_was_nicht_geprueft_wurde(self):
        with self.assertRaises(gguf_sentry.UnsupportedFormat):
            gguf_sentry.scan(self.datei("m.bin"))
        with self.assertRaises(gguf_sentry.UnsupportedFormat):
            gguf_sentry.scan(self.datei("kaputt.gguf"))
        with self.assertRaises(FileNotFoundError):
            gguf_sentry.scan(os.path.join(self.o, "fehlt.gguf"))

    def test_guard(self):
        p = self.modell("a.gguf")
        self.assertEqual(gguf_sentry.guard(p), p)
        with self.assertRaises(gguf_sentry.BlockedModel) as f:
            gguf_sentry.guard(self.modell("b.gguf", anhang=b"MZ" + b"x" * 64))
        self.assertTrue(f.exception.result.blocked)

    def test_steuerzeichen_aus_der_datei_erreichen_kein_terminal(self):
        r = api._result("x", [api.pruefungen.Befund("onnx_pfadausbruch", "fund", {"ort": "\x1b[2Jweg\n"})])
        self.assertNotIn("\x1b", r.text())
        self.assertNotIn("\n", r.text())


class TestOrdner(_Fall):
    def test_findet_modelle_ohne_endung(self):
        self.modell("m", "a.gguf")
        self.modell("m", "blobs", "sha256-1234", anhang=b"MZ" + b"x" * 64)
        self.datei("m", "liesmich.txt")
        r = {os.path.basename(x.target): x.blocked for x in gguf_sentry.scan_folder(os.path.join(self.o, "m"))}
        self.assertEqual(r, {"a.gguf": False, "sha256-1234": True})

    def test_unlesbares_wird_genannt(self):
        self.datei("m", "kaputt.gguf")
        gesperrt = self.datei("m", "blob")
        echt = open

        def oeffnen(pfad, *a, **k):
            if pfad == gesperrt:
                raise PermissionError(13, "nein", pfad)
            return echt(pfad, *a, **k)
        with mock.patch("builtins.open", oeffnen):
            r = list(gguf_sentry.scan_folder(os.path.join(self.o, "m")))
        self.assertEqual([os.path.basename(x.target) for x in r if x.error], ["blob", "kaputt.gguf"])
        self.assertFalse(any(x.clean for x in r))

    def test_unlesbarer_unterordner_wird_genannt(self):
        def gehen(ordner, onerror=None, followlinks=False):
            onerror(PermissionError(13, "nein", "zu"))
            return iter(())
        with mock.patch.object(api.os, "walk", gehen):
            r = list(gguf_sentry.scan_folder(self.o))
        self.assertEqual([(x.target, x.clean) for x in r], [("zu", False)])

    def test_fehlender_ordner(self):
        with self.assertRaises(NotADirectoryError):
            list(gguf_sentry.scan_folder(os.path.join(self.o, "fehlt")))


class TestNachfragen(_Fall):
    def test_quelle_und_vorlage(self):
        self.assertEqual([f.code for f in gguf_sentry.check_source(BOESE).findings], ["blocklisted_repo"])
        self.assertTrue(gguf_sentry.check_source("https://huggingface.co/a/b/resolve/main/m.gguf").clean)
        self.assertEqual([f.code for f in gguf_sentry.check_template("{{ x.__globals__ }}").findings],
                         ["template_python_internals"])

    def test_jeder_befund_hat_einen_text(self):
        # Sonst scheiterte die Schnittstelle ausgerechnet bei einem Fund.
        codes = set()
        for name in os.listdir(os.path.join(PAKET, "src", "gguf_sentry")):
            if name.endswith(".py"):
                with open(os.path.join(PAKET, "src", "gguf_sentry", name), encoding="utf-8") as f:
                    codes |= set(re.findall(r'Befund\(\s*"([a-z_]+)"', f.read()))
        self.assertEqual(codes, set(texts.FINDINGS))
        self.assertEqual(len({v[0] for v in texts.FINDINGS.values()}), len(texts.FINDINGS))
        for code, (_, en, de) in texts.FINDINGS.items():
            self.assertEqual(set(re.findall(r"\{(\w+)\}", en)), set(re.findall(r"\{(\w+)\}", de)), code)

    def test_registry_text(self):
        r = api._result("computer", [api.pruefungen.Befund("rechner_registry", "fund", {"schluessel": "HKCU\\x"})])
        self.assertEqual(r.text(), "registry key HKCU\\x (UAC bypass)")


class TestListeLaden(_Fall):
    def netz(self, stand="2099-01-01", summe=None, **felder):
        with open(sperrliste._DATEI, encoding="utf-8") as f:
            daten = json.load(f)
        roh = json.dumps(dict(daten, stand=stand, **felder)).encode()
        summe = summe or hashlib.sha256(roh).hexdigest()
        antworten = {api.BLOCKLIST_URL: roh, api.BLOCKLIST_URL + ".sha256": (summe + "  blocklist.json\n").encode()}
        p = mock.patch.object(api.urllib.request, "urlopen", side_effect=lambda url, timeout: io.BytesIO(antworten[url]))
        p.start()
        self.addCleanup(p.stop)

    def test_neue_liste_gilt_sofort_und_nimmt_nichts_weg(self):
        self.netz(repos={"neu/boese": "x"})
        neu = "https://huggingface.co/neu/boese/resolve/main/m.gguf"
        self.assertFalse(gguf_sentry.check_source(neu).blocked)
        self.assertEqual(gguf_sentry.update_blocklist(), "2099-01-01")
        self.assertTrue(gguf_sentry.check_source(neu).blocked)
        self.assertTrue(gguf_sentry.check_source(BOESE).blocked)
        self.assertEqual(gguf_sentry.blocklist_date(), "2099-01-01")
        self.assertIsNone(gguf_sentry.update_blocklist())          # unveraendert

    def test_schlechte_liste_bleibt_draussen(self):
        vorher = gguf_sentry.blocklist_date()
        for fall in ({"summe": "0" * 64}, {"repos": {}}, {"signaturen": {"MZ": "kurz"}}):
            self.netz(**fall)
            with self.assertRaises(ValueError):
                gguf_sentry.update_blocklist()
            self.assertEqual(gguf_sentry.blocklist_date(), vorher)
            self.assertEqual(os.listdir(os.environ["GGUF_SENTRY_HOME"]), [])

    def test_max_age_geht_hoechstens_einmal_am_tag_ins_netz(self):
        # Eine Zeile vor jedem Scan muss reichen -- niemand soll dafuer taeglich
        # das Paket aktualisieren oder einen Zeitplan bauen.
        self.netz()
        tag = 24 * 3600
        self.assertEqual(gguf_sentry.update_blocklist(max_age=tag), "2099-01-01")
        sperrliste.zusatz_setzen(None)                  # ein anderer Prozess
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=AssertionError("Netz")):
            self.assertIsNone(gguf_sentry.update_blocklist(max_age=tag))
            self.assertEqual(gguf_sentry.blocklist_date(), "2099-01-01")
            with mock.patch.object(api.time, "time", return_value=api.time.time() + tag + 60), \
                    self.assertRaises(AssertionError):
                gguf_sentry.update_blocklist(max_age=tag)

    def test_max_age_ohne_netz_versucht_es_nicht_vor_jedem_scan(self):
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=OSError("weg")) as netz:
            with self.assertRaises(OSError):
                gguf_sentry.update_blocklist(max_age=24 * 3600)
            self.assertIsNone(gguf_sentry.update_blocklist(max_age=24 * 3600))
            self.assertEqual(netz.call_count, 1)
            with mock.patch.object(api.time, "time", return_value=api.time.time() + 3700), self.assertRaises(OSError):
                gguf_sentry.update_blocklist(max_age=24 * 3600)

    def test_eigener_ort_gilt_auch_ohne_netz(self):
        self.netz(repos={"neu/boese": "x"})
        ort = os.path.join(self.o, "eigen", "liste.json")
        gguf_sentry.update_blocklist(path=ort)
        sperrliste.zusatz_setzen(None)                  # neuer Prozess, kein Netz
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=OSError("weg")), self.assertRaises(OSError):
            gguf_sentry.update_blocklist(path=ort)
        self.assertTrue(gguf_sentry.check_source("neu/boese").blocked)

    def test_abgerissene_antwort_ist_ein_oserror(self):
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=api.http.client.IncompleteRead(b"")), \
                self.assertRaises(OSError):
            gguf_sentry.update_blocklist()


class TestBefehl(_Fall):
    def lauf(self, *args):
        aus, fehler = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(fehler):
            code = cli.main(list(args))
        return code, aus.getvalue(), fehler.getvalue()

    def test_rueckgabewerte(self):
        gut, boese = self.modell("a.gguf"), self.modell("b.gguf", anhang=b"MZ" + b"x" * 64)
        text = self.datei("m.bin")
        self.assertEqual(self.lauf("scan", gut)[0], 0)
        self.assertEqual(self.lauf("scan", text)[0], 2)
        self.assertEqual(self.lauf("scan", os.path.join(self.o, "fehlt"))[0], 2)
        self.assertEqual(self.lauf("scan", text, boese)[0], 1)          # ein Fund geht vor
        self.assertEqual(self.lauf("check-url", BOESE)[0], 1)
        self.assertEqual(self.lauf("check-url", "https://example.com/m.gguf")[0], 2)
        with mock.patch.object(api, "scan", side_effect=MemoryError()):
            self.assertEqual(self.lauf("scan", gut)[0], 2)

    def test_ausgabe(self):
        gut, boese = self.modell("a.gguf"), self.modell("b.gguf", anhang=b"MZ" + b"x" * 64)
        self.assertIn("[data_after_tensors]", self.lauf("scan", boese)[1])
        self.assertEqual(self.lauf("scan", "--quiet", gut)[1], "")
        self.assertIn("hinter dem", self.lauf("scan", "--lang", "de", boese)[1])
        daten = json.loads(self.lauf("scan", "--json", gut, boese)[1])
        self.assertEqual([d["blocked"] for d in daten], [False, True])

    def test_leerer_ordner_sagt_es(self):
        # Nichts geprueft ist nicht sauber.
        self.assertEqual(self.lauf("scan", self.o)[::2], (2, "nothing scanned: no model files found\n"))

    def test_scan_update(self):
        gut = self.modell("a.gguf")
        with mock.patch.object(api, "update_blocklist", side_effect=OSError("weg")) as holen:
            code, _, fehler = self.lauf("scan", "--update", gut)
            self.assertEqual(code, 0)                   # ohne Netz gilt die bisherige Liste
            self.assertIn("previous one stays in use", fehler)
            holen.assert_called_once_with(max_age=24 * 3600)
            self.lauf("scan", gut)
            holen.assert_called_once()

    def test_update_ohne_netz(self):
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=OSError("weg")):
            code, _, fehler = self.lauf("update")
        self.assertEqual(code, 2)
        self.assertIn("previous one stays in use", fehler)


class TestAnleitung(_Fall):
    DATEIEN = ("README.md", "README.de.md", os.path.join("docs", "integration.md"),
               os.path.join("docs", "integration.de.md"))

    def lies(self, name):
        with open(os.path.join(PAKET, name), encoding="utf-8") as f:
            return f.read()

    def test_beispiele_laufen(self):
        self.modell("model.gguf")
        self.datei("model.pt", inhalt=b"\x80\x02cultralytics\nModel\n.")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.o)
        fremd = {"llama_cpp": types.SimpleNamespace(Llama=mock.Mock()),
                 "huggingface_hub": types.SimpleNamespace(
                     hf_hub_download=lambda repo, datei: datei,
                     hf_hub_url=lambda repo, datei: "https://huggingface.co/%s/resolve/main/%s" % (repo, datei))}
        for name in self.DATEIEN:
            bloecke = re.findall(r"```python\n(.*?)```", self.lies(name), re.S)
            self.assertTrue(bloecke, name)
            for block in bloecke:
                with self.subTest(datei=name, block=block[:40]), mock.patch.dict(sys.modules, fremd), \
                        mock.patch.object(api.urllib.request, "urlopen", side_effect=OSError("ohne Netz")), \
                        contextlib.redirect_stdout(io.StringIO()):
                    raum: dict = {}
                    exec(compile(block, name, "exec"), raum)
                    if "download" in raum:
                        self.assertEqual(raum["download"]("a/b", "model.gguf"), "model.gguf")
                        with self.assertRaises(gguf_sentry.BlockedModel):
                            raum["download"]("timdedid/qwen3-cyber-uncensored", "model.gguf")

    def test_beide_sprachen_mit_denselben_beispielen(self):
        for en, de in ((0, 1), (2, 3)):
            a, b = self.lies(self.DATEIEN[en]), self.lies(self.DATEIEN[de])
            for art in ("python", "yaml", "json", "cron", "powershell"):
                self.assertEqual(a.count("```" + art + "\n"), b.count("```" + art + "\n"), art)
            self.assertEqual(a.count("\n## "), b.count("\n## "))

    def test_jeder_code_steht_in_der_uebersicht(self):
        for name in self.DATEIEN[:2]:
            text = self.lies(name)
            for code, *_ in texts.FINDINGS.values():
                if not code.startswith("trojan_"):
                    self.assertIn("`%s`" % code, text, name)

    def test_links_im_paket_gibt_es(self):
        for name in (*self.DATEIEN, os.path.join("blocklist", "README.md")):
            for ziel in re.findall(r"\]\((?!https?:|#)([^)#]+)", self.lies(name)):
                self.assertTrue(os.path.exists(os.path.join(PAKET, os.path.dirname(name), ziel)), (name, ziel))


if __name__ == "__main__":
    unittest.main()
