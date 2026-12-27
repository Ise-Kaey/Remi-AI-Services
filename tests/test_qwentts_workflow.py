"""
tests/test_qwentts_workflow.py -- der Workflow, der tts-server baut.

Was die Matrix wirklich baut, zeigt erst der Lauf. Vorher festhalten laesst
sich: nur von Hand, Varianten und Tags aus qwentts/bau.py, Rechte nur dort,
wo veroeffentlicht wird, kein Ausdruck in einer Shellzeile, ein Release je
System, das nie ersetzt wird, und keine Forgejo-Adresse im Klon.
"""
import os
import re
import unittest
from typing import Any

import yaml

from tests import ACTIONS, WURZEL, bau

DATEI = os.path.join(WURZEL, ".github", "workflows", "qwentts.yml")


def _laden() -> Any:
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


def _schritt(wf, job: str, name: str) -> dict:
    return next(s for s in wf["jobs"][job]["steps"] if s.get("name") == name)


class TestQwenttsWorkflow(unittest.TestCase):

    def setUp(self):
        self.wf = _laden()
        self.text = _text()

    def test_nur_von_hand(self):
        an = _ausloeser(self.wf)
        self.assertEqual(list(an), ["workflow_dispatch"])
        eingaben = an["workflow_dispatch"]["inputs"]
        self.assertEqual(eingaben["veroeffentlichen"]["type"], "boolean")
        self.assertIs(eingaben["veroeffentlichen"]["default"], False)

    def test_systemauswahl_passt_zum_skript(self):
        system = _ausloeser(self.wf)["workflow_dispatch"]["inputs"]["system"]
        self.assertEqual(system["type"], "choice")
        self.assertEqual(sorted(system["options"]), sorted(bau.SYSTEME + ("alle",)))

    def test_matrix_kommt_aus_dem_skript(self):
        # Keine zweite Liste der Varianten im Workflow.
        lauf = self.wf["jobs"]["auswahl"]["steps"][-1]["run"]
        self.assertIn('qwentts/bau.py --matrix "$SYSTEM"', lauf)
        matrix = self.wf["jobs"]["bauen"]["strategy"]["matrix"]
        self.assertEqual(matrix, "${{ fromJSON(needs.auswahl.outputs.varianten) }}")
        for variante in bau.VARIANTEN:
            self.assertNotIn("- variante: " + variante, self.text)

    def test_jedes_system_hat_einen_runner(self):
        runs_on = self.wf["jobs"]["bauen"]["runs-on"]
        for system, runner in (("windows", "windows-2022"), ("linux", "ubuntu-22.04")):
            self.assertIn("matrix.system == '%s' && '%s'" % (system, runner), runs_on)
        # macos-14 gibt es nicht mehr ("configuration ... is not supported",
        # 03.12.2026); fest benannt statt macos-latest, das still wandert.
        self.assertIn("'macos-26'", runs_on)
        self.assertNotIn("latest", runs_on)

    def test_kein_ausdruck_in_einer_shellzeile(self):
        for schritt in _alle_schritte(self.wf):
            if "run" in schritt:
                self.assertNotIn("${{", schritt["run"], schritt.get("name"))

    def test_rechte_nur_im_veroeffentlichungsjob(self):
        self.assertEqual(self.wf["permissions"], {})
        for name, job in self.wf["jobs"].items():
            erwartet = ({"contents": "write", "id-token": "write", "attestations": "write"}
                        if name == "veroeffentlichen" else {"contents": "read"})
            self.assertEqual(job["permissions"], erwartet, name)

    def test_veroeffentlichen_nur_nach_dem_bauen_und_nur_auf_wunsch(self):
        job = self.wf["jobs"]["veroeffentlichen"]
        self.assertEqual(job["needs"], "bauen")
        self.assertIn("inputs.veroeffentlichen", job["if"])

    def test_ein_release_je_gewaehltem_system(self):
        matrix = self.wf["jobs"]["veroeffentlichen"]["strategy"]["matrix"]["system"]
        self.assertIn("inputs.system == 'alle'", matrix)
        self.assertIn('["windows","linux","macos"]', matrix)
        self.assertEqual(list(bau.SYSTEME), ["windows", "linux", "macos"])

    def test_tag_kommt_aus_dem_skript(self):
        self.assertIn('qwentts/bau.py --tag "$SYSTEM"',
                      _schritt(self.wf, "veroeffentlichen", "Tag")["run"])
        self.assertNotIn(bau.kurz(), self.text)

    def test_artefakte_des_systems(self):
        laden = next(s for s in self.wf["jobs"]["veroeffentlichen"]["steps"]
                     if s.get("uses", "").startswith("actions/download-artifact"))
        muster = laden["with"]["pattern"]
        self.assertIn("matrix.system == 'windows' && 'win'", muster)
        # Die Artefakte heissen wie die Varianten, und die Varianten beginnen so.
        for variante, system in bau.VARIANTEN.items():
            self.assertTrue(variante.startswith("win-" if system == "windows" else system + "-"))

    def test_actions_auf_node_24(self):
        # checkout erst ab v6.0.3 mit SHA-256-Repos (actions/checkout#2439):
        # v5 legt ein SHA-1-Repo an und findet den 64-stelligen Commit nicht
        # ("couldn't find remote ref", erster Lauf am 03.12.2026).
        for schritt in _alle_schritte(self.wf):
            uses = schritt.get("uses", "")
            if uses.startswith("actions/checkout"):
                self.assertEqual(uses, ACTIONS["actions/checkout"])
            if uses.startswith("actions/setup-python"):
                self.assertEqual(uses, ACTIONS["actions/setup-python"])

    def test_ruft_das_bauskript(self):
        aufrufe = [s["run"] for s in _alle_schritte(self.wf)
                   if "--packen" in s.get("run", "")]
        self.assertEqual(len(aufrufe), 2)       # Windows und der Rest
        for aufruf in aufrufe:
            self.assertRegex(aufruf, r"qwentts[\\/]bau\.py")

    def test_ein_veroeffentlichter_stand_wird_nie_ueberschrieben(self):
        # Die Builds sind nicht bitgleich. Ein zweiter Lauf mit --clobber
        # ersetzte Archive, deren Pruefsummen Remi AI schon festhaelt --
        # jede Installation scheiterte danach.
        zeilen = "\n".join(s.get("run", "") for s in _alle_schritte(self.wf))
        self.assertNotIn("--clobber", zeilen)
        self.assertNotIn("gh release upload", zeilen)
        anlegen = [s["run"] for s in _alle_schritte(self.wf)
                   if "gh release create" in s.get("run", "")]
        self.assertEqual(len(anlegen), 1)
        vorher, _, nachher = zeilen.partition("gh release create")
        self.assertIn("gh release view", vorher)
        self.assertIn("exit 1", vorher)
        self.assertIn("--prerelease --latest=false", nachher)

    def test_gesamtsumme_ohne_leeres_muster(self):
        lauf = _schritt(self.wf, "veroeffentlichen", "Gesamtsumme")["run"]
        self.assertIn("shopt -s nullglob", lauf)
        self.assertIn('"$TAG.sha256"', lauf)

    def test_reihenfolge(self):
        namen = [s.get("name") for s in self.wf["jobs"]["veroeffentlichen"]["steps"]]
        self.assertLess(namen.index("Tag"), namen.index("Gesamtsumme"))
        self.assertLess(namen.index("Gesamtsumme"), namen.index("Release anlegen"))
        self.assertLess(namen.index("Release anlegen"), namen.index("Forgejo"))

    def test_forgejo_hinter_variable_und_nie_blockierend(self):
        schritt = _schritt(self.wf, "veroeffentlichen", "Forgejo")
        self.assertIn("vars.FORGEJO_AKTIV == 'ja'", schritt["if"])
        self.assertIs(schritt["continue-on-error"], True)
        self.assertEqual(schritt["env"]["FORGEJO_URL"], "${{ secrets.FORGEJO_URL }}")
        self.assertIn("werkzeug/forgejo_release.py", schritt["run"])
        self.assertIn('--summe "$TAG.sha256"', schritt["run"])
        self.assertIn('git ls-remote origin "refs/tags/$TAG"', schritt["run"])

    def test_keine_forgejo_adresse_im_klon(self):
        # Die Adresse der Instanz kommt nur aus dem Secret.
        hosts = set(re.findall(r"https://([A-Za-z0-9.-]+)", self.text))
        # Oeffentlich seit b3: das Vulkan-SDK (LunarG) und die Quellen von glslc.
        self.assertEqual(hosts - {"developer.download.nvidia.com", "sdk.lunarg.com",
                                  "github.com"}, set())

    def test_auch_der_testlauf_kann_sha256(self):
        with open(os.path.join(WURZEL, ".github", "workflows", "tests.yml"),
                  encoding="utf-8") as f:
            tests = yaml.safe_load(f)
        checkouts = [s["uses"] for job in tests["jobs"].values() for s in job["steps"]
                     if s.get("uses", "").startswith("actions/checkout")]
        self.assertEqual(checkouts, [ACTIONS["actions/checkout"]])

    def test_cuda_windows_aus_redist_archiven(self):
        # Der Netzwerkinstaller hing im ersten Lauf (03.12.2026) ohne jede
        # Ausgabe, bis der Job abgebrochen wurde. Die Redist-Archive sind
        # einzeln ladbar, pruefbar und brauchen keinen Installer.
        lauf = _schritt(self.wf, "bauen", "CUDA 12.8 (Windows)")["run"]
        self.assertNotIn("Start-Process", lauf)
        self.assertNotIn("network_installers", self.text)
        self.assertIn("Get-FileHash", lauf)
        for teil in ("cuda_nvcc", "cuda_cudart", "libcublas", "cuda_cccl"):
            self.assertRegex(lauf, r'%s"\s*;\s*v\s*=\s*"[0-9.]+"\s*;\s*s\s*=\s*"[0-9a-f]{64}"' % teil)

    def test_vulkan_sdk_unter_windows_mit_fester_summe(self):
        schritt = _schritt(self.wf, "bauen", "Vulkan-SDK (Windows)")
        self.assertIn("matrix.vulkan", schritt["if"])
        self.assertIn("Get-FileHash", schritt["run"])
        self.assertIn("VULKAN_SHA256", schritt["run"])
        umgebung = self.wf["jobs"]["bauen"]["env"]
        self.assertRegex(umgebung["VULKAN_SHA256"], r"^[0-9a-f]{64}$")
        self.assertRegex(umgebung["VULKAN_VERSION"], r"^\d+\.\d+\.\d+\.\d+$")

    def test_vulkan_unter_linux_per_commit_festgenagelt(self):
        schritt = _schritt(self.wf, "bauen", "Vulkan (Linux)")
        self.assertIn("matrix.vulkan", schritt["if"])
        for name in ("SHADERC_COMMIT", "GLSLANG_COMMIT", "SPIRV_TOOLS_COMMIT",
                     "SPIRV_HEADERS_COMMIT", "VULKAN_HEADERS_COMMIT"):
            self.assertRegex(schritt["env"][name], r"^[0-9a-f]{40}$", name)
        self.assertIn("glslc --version", schritt["run"])

    def test_startprobe_laedt_die_backends(self):
        # --help kehrt vor backend_load() zurueck; ein unbekanntes Geraet laesst
        # tts-server alle Backends laden und sie aufzaehlen (backend_check_device).
        lauf = _schritt(self.wf, "bauen", "Startprobe")["run"]
        self.assertIn("--device KEIN", lauf)
        self.assertIn('grep -q "Available:', lauf)

    def test_vulkan_schritte_haben_eine_frist(self):
        for name in ("Vulkan-SDK (Windows)", "Vulkan (Linux)"):
            frist = _schritt(self.wf, "bauen", name).get("timeout-minutes", 0)
            self.assertTrue(0 < frist <= 45, "%s: %r" % (name, frist))

    def test_cuda_schritte_haben_eine_frist(self):
        # Ein haengender Schritt darf nicht die Frist des ganzen Jobs fressen.
        for name in ("CUDA 12.8 (Windows)", "CUDA 12.8 (Linux)"):
            frist = _schritt(self.wf, "bauen", name).get("timeout-minutes", 0)
            self.assertIsInstance(frist, int, name)
            self.assertTrue(0 < frist <= 30, "%s: %r" % (name, frist))

    def test_bauen_hat_luft_fuer_cuda_unter_windows(self):
        # win-cuda12-x64 stand im ersten Lauf (03.12.2026) nach 72 Minuten
        # bei 95 von 193 Ninja-Schritten -- 150 Minuten reichen nicht sicher.
        self.assertGreaterEqual(int(self.wf["jobs"]["bauen"]["timeout-minutes"]), 240)

    def test_nie_ein_rollender_kanal(self):
        self.assertNotIn("stable", self.text)
        self.assertNotIn("nightly", self.text)


if __name__ == "__main__":
    unittest.main()
