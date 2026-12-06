"""
tests/test_llamacpp_workflow.py -- der Workflow, der llama.cpp und das Rad
baut (.github/workflows/llamacpp.yml).

Was die Matrix wirklich baut, zeigt erst der Lauf. Vorher festhalten laesst
sich: nur von Hand, Varianten aus llamacpp/bau.py, Rechte nur dort, wo
veroeffentlicht wird, kein Ausdruck in einer Shellzeile, die Messraeder aus
PrismMLs Paketen (Schritt 1) werden nie veroeffentlicht, und kein Rad
verlaesst den Lauf ohne Strukturpruefung und venv-Probe.
"""
import ast
import os
import re
import sys
import unittest
from typing import Any

import yaml

from tests import WURZEL, _laden

bau = _laden("llamacpp_bau_wf", "llamacpp", "bau.py")
strukturen = _laden("llamacpp_strukturen_wf", "llamacpp", "strukturen.py")

DATEI = os.path.join(WURZEL, ".github", "workflows", "llamacpp.yml")


def _laden_wf() -> Any:
    with open(DATEI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _text() -> str:
    with open(DATEI, encoding="utf-8") as f:
        return f.read()


def _ausloeser(wf) -> dict:
    # YAML 1.1 liest den Schluessel "on" als True.
    return wf.get("on", wf.get(True))


def _alle_schritte(wf) -> list:
    return [s for job in wf["jobs"].values() for s in job.get("steps", [])]


def _namen(wf, job: str) -> list:
    return [s.get("name") or s.get("uses") for s in wf["jobs"][job]["steps"]]


class TestLlamacppWorkflow(unittest.TestCase):

    def setUp(self):
        self.wf = _laden_wf()
        self.text = _text()

    def test_nur_von_hand(self):
        an = _ausloeser(self.wf)
        self.assertEqual(list(an), ["workflow_dispatch"])
        eingaben = an["workflow_dispatch"]["inputs"]
        self.assertEqual(eingaben["veroeffentlichen"]["type"], "boolean")
        self.assertIs(eingaben["veroeffentlichen"]["default"], False)
        self.assertEqual(eingaben["herkunft"]["type"], "choice")
        self.assertEqual(sorted(eingaben["herkunft"]["options"]), sorted(bau.HERKUENFTE))
        self.assertEqual(eingaben["herkunft"]["default"], "prism")
        self.assertEqual(sorted(eingaben["system"]["options"]), sorted(bau.SYSTEME + ("alle",)))

    def test_matrix_kommt_aus_dem_skript(self):
        lauf = self.wf["jobs"]["auswahl"]["steps"][-1]["run"]
        self.assertIn('llamacpp/bau.py --matrix "$SYSTEM" --herkunft "$HERKUNFT"', lauf)
        matrix = self.wf["jobs"]["bauen"]["strategy"]["matrix"]
        self.assertEqual(matrix, "${{ fromJSON(needs.auswahl.outputs.varianten) }}")
        for variante in bau.PRISM_VARIANTEN:
            self.assertNotIn("- variante: " + variante, self.text)

    def test_kein_ausdruck_in_einer_shellzeile(self):
        for schritt in _alle_schritte(self.wf):
            if "run" in schritt:
                self.assertNotIn("${{", schritt["run"], schritt.get("name"))

    def test_rechte_nur_im_veroeffentlichungsjob(self):
        self.assertEqual(self.wf["permissions"], {})
        for name, job in self.wf["jobs"].items():
            erwartet = {"contents": "write"} if name == "veroeffentlichen" else {"contents": "read"}
            self.assertEqual(job["permissions"], erwartet, name)

    def test_prism_wird_nie_veroeffentlicht(self):
        job = self.wf["jobs"]["veroeffentlichen"]
        self.assertEqual(job["needs"], "bauen")
        self.assertEqual(job["if"], "inputs.veroeffentlichen && inputs.herkunft == 'eigen'")

    def test_strukturpruefung_vor_dem_packen(self):
        namen = _namen(self.wf, "bauen")
        for system in ("Windows", "Linux, Mac"):
            self.assertLess(namen.index("Strukturpruefung (%s)" % system),
                            namen.index("Rad packen (%s)" % system))
        # Windows im vcvars64 MIT Werkzeugen (vswhere -requires): die
        # Community-Ausgabe ohne C++ waehlte sonst den falschen Ordner.
        for s in self.wf["jobs"]["bauen"]["steps"]:
            if s.get("name", "").endswith("(Windows)") and "vcvars64" in s.get("run", ""):
                self.assertIn("-requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                              s["run"])

    def test_venv_probe_vor_dem_hochladen(self):
        namen = _namen(self.wf, "bauen")
        hochladen = namen.index("actions/upload-artifact@v7")
        for name in ("Rauchtest", "Nur laden"):
            self.assertLess(namen.index("Rad packen (Linux, Mac)"), namen.index(name))
            self.assertLess(namen.index(name), hochladen)
        schritte = {s.get("name"): s for s in self.wf["jobs"]["bauen"]["steps"]}
        self.assertIn("--venv-probe", schritte["Rauchtest"]["run"])
        self.assertIn("--modell", schritte["Rauchtest"]["run"])
        self.assertIn("--venv-probe", schritte["Nur laden"]["run"])
        self.assertNotIn("--modell", schritte["Nur laden"]["run"])
        # GPU-Varianten rechnen auf dem Runner nicht (kein Treiber): nur laden.
        self.assertIn("cuda", schritte["Nur laden"]["if"])
        self.assertIn("vulkan", schritte["Nur laden"]["if"])

    def test_rauchmodell_mit_cache_und_summe(self):
        cache = next(s for s in self.wf["jobs"]["bauen"]["steps"]
                     if s.get("uses", "").startswith("actions/cache"))
        self.assertIn(bau.RAUCH_MODELL["sha"], cache["with"]["key"])
        laden = next(s for s in self.wf["jobs"]["bauen"]["steps"]
                     if s.get("name") == "Rauchmodell")
        self.assertIn("llamacpp/bau.py --rauchmodell", laden["run"])

    def test_actions_auf_node_24(self):
        erwartet = {"actions/checkout": "v7", "actions/setup-python": "v6",
                    "actions/cache": "v6", "actions/upload-artifact": "v7",
                    "actions/download-artifact": "v8"}
        for schritt in _alle_schritte(self.wf):
            uses = schritt.get("uses", "")
            if uses:
                name, _, version = uses.partition("@")
                self.assertEqual(version, erwartet[name], uses)

    def test_checkout_mindestens_v6_0_3(self):
        # SHA-256-Repo: erst ab checkout v6.0.3 (actions/checkout#2439).
        for schritt in _alle_schritte(self.wf):
            if schritt.get("uses", "").startswith("actions/checkout"):
                self.assertEqual(schritt["uses"], "actions/checkout@v7")
                self.assertIs(schritt["with"]["persist-credentials"], False)

    def test_hochladen_nur_raeder_und_summen(self):
        hoch = next(s for s in self.wf["jobs"]["bauen"]["steps"]
                    if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertIn("dist/llama_cpp_python-*", hoch["with"]["path"])
        self.assertEqual(hoch["with"]["if-no-files-found"], "error")

    def test_keine_fremde_adresse_im_klon(self):
        # Die Forgejo-Adresse kommt nur aus dem Secret.
        hosts = set(re.findall(r"https://([A-Za-z0-9.-]+)", self.text))
        self.assertEqual(hosts, set())


def _installiert(schritte) -> str:
    return " ".join(s.get("run", "") for s in schritte if "pip install" in s.get("run", ""))


class TestPaketeDerBindung(unittest.TestCase):
    """Die Strukturpruefung importiert die gepatchte Bindung, und die braucht
    typing_extensions. Die Remi-Laufzeit hat es, der Runner nicht: der erste
    Lauf der Suite nach dem Push (06.12.2026) scheiterte mit 8 Fehlern
    "No module named 'typing_extensions'"."""

    def test_pakete_decken_die_importe_der_bindung(self):
        ordner = os.path.join(WURZEL, "llamacpp", "bindung", "llama_cpp")
        fremd = set()
        for datei in ("llama_cpp.py", "_ctypes_extensions.py"):
            with open(os.path.join(ordner, datei), encoding="utf-8") as f:
                baum = ast.parse(f.read())
            for knoten in ast.walk(baum):
                if isinstance(knoten, ast.Import):
                    namen = [a.name for a in knoten.names]
                elif isinstance(knoten, ast.ImportFrom) and not knoten.level:
                    namen = [knoten.module or ""]
                else:
                    continue
                for name in namen:
                    oben = name.split(".")[0]
                    if oben not in sys.stdlib_module_names and oben not in (
                            "llama_cpp", "__future__"):
                        fremd.add(oben.replace("_", "-"))
        self.assertEqual(fremd, set(strukturen.BINDUNG_PAKETE))

    def test_suite_installiert_sie(self):
        with open(os.path.join(WURZEL, ".github", "workflows", "tests.yml"),
                  encoding="utf-8") as f:
            schritte = yaml.safe_load(f)["jobs"]["tests"]["steps"]
        for paket in strukturen.BINDUNG_PAKETE:
            self.assertIn(paket, _installiert(schritte))

    def test_bau_installiert_sie_vor_der_strukturpruefung(self):
        schritte = _laden_wf()["jobs"]["bauen"]["steps"]
        erste = next(i for i, s in enumerate(schritte)
                     if (s.get("name") or "").startswith("Strukturpruefung"))
        for paket in strukturen.BINDUNG_PAKETE:
            self.assertIn(paket, _installiert(schritte[:erste]))


class TestRauchmodellLaden(unittest.TestCase):
    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def test_url_auf_huggingface(self):
        self.assertEqual(bau.rauchmodell_url(),
                         "https://huggingface.co/prism-ml/Ternary-Bonsai-2-4B-gguf/resolve/main/"
                         "Ternary-Bonsai-2-4B-PQ2_0.gguf")

    def test_vorhandenes_richtiges_modell_wird_nicht_geladen(self):
        import hashlib
        from unittest import mock
        pfad = os.path.join(self.tmp, bau.RAUCH_MODELL["datei"])
        with open(pfad, "wb") as f:
            f.write(b"gguf")
        modell = dict(bau.RAUCH_MODELL, sha=hashlib.sha256(b"gguf").hexdigest())
        with mock.patch.object(bau, "RAUCH_MODELL", modell), \
                mock.patch.object(bau, "_herunterladen", side_effect=AssertionError):
            self.assertEqual(bau.rauchmodell_laden(self.tmp), pfad)

    def test_falsche_summe_bricht_ab_und_loescht(self):
        from unittest import mock

        def laden(url, ziel):
            with open(ziel, "wb") as f:
                f.write(b"falsch")
        with mock.patch.object(bau, "_herunterladen", laden):
            with self.assertRaises(RuntimeError):
                bau.rauchmodell_laden(self.tmp)
        self.assertEqual(os.listdir(self.tmp), [])


if __name__ == "__main__":
    unittest.main()
