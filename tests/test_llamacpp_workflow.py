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

from tests import ACTIONS, WURZEL, _laden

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
        schritt = self.wf["jobs"]["auswahl"]["steps"][-1]
        lauf = schritt["run"]
        self.assertIn('llamacpp/bau.py --matrix "$SYSTEM" --herkunft "$HERKUNFT"', lauf)
        # Eine Variante allein (roten Job wiederholen); das Skript weist sie
        # beim Veroeffentlichen ab.
        self.assertIn('--variante "$VARIANTE" --veroeffentlichen "$VEROEFFENTLICHEN"', lauf)
        self.assertEqual(schritt["env"]["VARIANTE"], "${{ inputs.variante }}")
        self.assertEqual(schritt["env"]["VEROEFFENTLICHEN"], "${{ inputs.veroeffentlichen }}")
        eingabe = _ausloeser(self.wf)["workflow_dispatch"]["inputs"]["variante"]
        self.assertEqual(eingabe["default"], "alle")
        self.assertEqual(eingabe["options"], ["alle"] + list(bau.PRISM_VARIANTEN))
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
            erwartet = ({"contents": "write", "id-token": "write", "attestations": "write"}
                        if name == "veroeffentlichen" else {"contents": "read"})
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
        hochladen = namen.index(ACTIONS["actions/upload-artifact"])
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
        for schritt in _alle_schritte(self.wf):
            uses = schritt.get("uses", "")
            if uses:
                self.assertEqual(uses, ACTIONS[uses.partition("@")[0]])

    def test_checkout_mindestens_v6_0_3(self):
        # SHA-256-Repo: erst ab checkout v6.0.3 (actions/checkout#2439).
        for schritt in _alle_schritte(self.wf):
            if schritt.get("uses", "").startswith("actions/checkout"):
                self.assertEqual(schritt["uses"], ACTIONS["actions/checkout"])
                self.assertIs(schritt["with"]["persist-credentials"], False)

    def test_hochladen_nur_raeder_und_summen(self):
        hoch = next(s for s in self.wf["jobs"]["bauen"]["steps"]
                    if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertIn("dist/llama_cpp_python-*", hoch["with"]["path"])
        self.assertEqual(hoch["with"]["if-no-files-found"], "error")

    def test_nur_die_werkzeugquellen_als_adresse(self):
        # Die Forgejo-Adresse kommt nur aus dem Secret; fest stehen nur die
        # Quellen von CUDA, dem Vulkan-SDK und glslc unter Linux.
        hosts = set(re.findall(r"https://([A-Za-z0-9.-]+)", self.text))
        self.assertEqual(hosts, {"developer.download.nvidia.com", "sdk.lunarg.com",
                                 "github.com"})


def _schritt(wf, job: str, name: str) -> dict:
    return next(s for s in wf["jobs"][job]["steps"] if s.get("name") == name)


def _teile(text: str) -> list:
    return re.findall(r"@\{ n = .*\}", text)


class TestEigenerBau(unittest.TestCase):
    """Schritt 2: eigener CMake-Lauf, Linux im Container, CUDA und Vulkan
    aus festen Quellen, Server-Archiv und Rad je System in EIN Release."""

    def setUp(self):
        self.wf = _laden_wf()
        self.job = self.wf["jobs"]["bauen"]
        with open(os.path.join(WURZEL, ".github", "workflows", "qwentts.yml"),
                  encoding="utf-8") as f:
            self.qwentts = yaml.safe_load(f)

    def test_linux_im_manylinux_2_28_container(self):
        # Container und Vulkan liest die Matrix aus bau.py; leer = Runner.
        self.assertEqual(self.job["container"], "${{ matrix.container }}")
        self.assertIn("timeout-minutes", self.job)
        self.assertEqual(int(self.job["timeout-minutes"]), 240)
        # setup-python bringt Ubuntu-Pythons -- im Container nimmt der Bau
        # das Python des Abbilds.
        py = next(s for s in self.job["steps"]
                  if s.get("uses", "").startswith("actions/setup-python"))
        self.assertEqual(py["if"], "matrix.container == ''")
        im = _schritt(self.wf, "bauen", "Python im Container")
        self.assertEqual(im["if"], "matrix.container != ''")
        self.assertIn("/opt/python/cp312-cp312/bin", im["run"])

    def test_cuda_windows_aus_redist_archiven(self):
        s = _schritt(self.wf, "bauen", "CUDA 12.8 (Windows)")
        self.assertIn("inputs.herkunft == 'eigen'", s["if"])
        self.assertIn("matrix.variante == 'win-cuda'", s["if"])
        vorbild = _schritt(self.qwentts, "bauen", "CUDA 12.8 (Windows)")
        self.assertEqual(_teile(s["run"]), _teile(vorbild["run"]))
        self.assertEqual(len(_teile(s["run"])), 8)
        self.assertIn("Get-FileHash", s["run"])

    def test_cuda_linux_12_8_im_container(self):
        s = _schritt(self.wf, "bauen", "CUDA 12.8 (Linux)")
        self.assertIn("inputs.herkunft == 'eigen'", s["if"])
        self.assertIn("matrix.variante == 'linux-cuda'", s["if"])
        self.assertIn("cuda-toolkit-12-8", s["run"])
        self.assertIn("dnf", s["run"])
        self.assertNotIn("sudo", s["run"])
        self.assertTrue(self.job["env"]["CUDA_RHEL8_REPO"].endswith(
            "/compute/cuda/repos/rhel8/x86_64"))
        # gpgkey nur als Datei: mit einer Adresse holte dnf -y einen anderen
        # Schluessel von selbst nach.
        self.assertIn("gpgcheck=1", s["run"])
        self.assertIn("gpgkey=file:", s["run"])

    def test_vulkan_sdk_nur_wenn_gewollt(self):
        win = _schritt(self.wf, "bauen", "Vulkan-SDK (Windows)")
        lin = _schritt(self.wf, "bauen", "Vulkan (Linux)")
        self.assertEqual(win["if"], "matrix.vulkan && runner.os == 'Windows'")
        self.assertEqual(lin["if"], "matrix.vulkan && runner.os == 'Linux'")
        # LunarG mit fester Version (wie PrismMLs eigener Vulkan-Bau) und
        # eigener Summe; glslc muss danach da sein (ggml-vulkan verlangt es).
        self.assertEqual(self.job["env"]["VULKAN_VERSION"], "1.4.313.2")
        self.assertIn("Get-FileHash", win["run"])
        self.assertIn("$env:VULKAN_SHA256", win["run"])
        self.assertIn("glslc.exe", win["run"])
        self.assertIn("vulkan-loader-devel", lin["run"])
        self.assertIn("glslc --version", lin["run"])

    def test_glslc_unter_linux_aus_festen_quellen(self):
        # AlmaLinux 8 hat kein glslc-Paket, LunarGs Linux-SDK verlangt
        # glibc 2.35: glslc wird im Container gebaut. Jede Quelle per Commit
        # festgenagelt und nach dem Holen gegengeprueft; die Header aus
        # SDK 1.4.313 wie unter Windows (die aus EL8 sind zu alt).
        lin = _schritt(self.wf, "bauen", "Vulkan (Linux)")
        env = lin["env"]
        self.assertEqual(env["QUELLE"], "https://github.com")
        erwartet = {
            "SHADERC_COMMIT": "3362e24c42ab5bf7ad32c0fec64b0a0ddeb2fda1",
            "GLSLANG_COMMIT": "697683e6b8871420d7d942b1a2fe233242ab5608",
            "SPIRV_TOOLS_COMMIT": "a62abcb402009b9ca5975e6167c09f237f630e0e",
            "SPIRV_HEADERS_COMMIT": "aa6cef192b8e693916eb713e7a9ccadf06062ceb",
            "VULKAN_HEADERS_COMMIT": "409c16be502e39fe70dd6fe2d9ad4842ef2c9a53",
        }
        for name, commit in erwartet.items():
            self.assertEqual(env[name], commit)
            self.assertIn("$" + name, lin["run"])
        self.assertIn("rev-parse HEAD", lin["run"])
        self.assertIn("--target glslc_exe", lin["run"])
        for aus in ("-DSHADERC_SKIP_TESTS=ON", "-DSPIRV_WERROR=OFF",
                    "-DSHADERC_ENABLE_WERROR_COMPILE=OFF"):
            self.assertIn(aus, lin["run"])
        for paket in ("epel-release", "powertools", "spirv-headers-devel", "vulkan-headers "):
            self.assertNotIn(paket, lin["run"])
        # shaderc reicht SKIP_INSTALL als "$<NOT:ON>" an glslang weiter -- im
        # if() ist das wahr, glslang exportiert dann gegen ein nicht
        # exportiertes SPIRV-Tools-opt und das Konfigurieren bricht ab.
        self.assertNotIn("SHADERC_SKIP_INSTALL", lin["run"])

    def test_ohne_vulkan_summe_kein_release(self):
        # Die Summe des Installers traegt der erste Lauf ins Log; ohne sie
        # baut der Lauf, veroeffentlicht aber nicht.
        win = _schritt(self.wf, "bauen", "Vulkan-SDK (Windows)")
        self.assertEqual(win["env"]["VEROEFFENTLICHEN"], "${{ inputs.veroeffentlichen }}")
        self.assertIn("$env:VEROEFFENTLICHEN -eq 'true'", win["run"])

    def test_vulkan_summe_aus_dem_ersten_lauf(self):
        # LunarG veroeffentlicht keine Summe: festgehalten aus dem Log des
        # ersten eigenen Laufs (06.12., Lauf 47670738394, win-cpu).
        self.assertEqual(self.job["env"]["VULKAN_SHA256"],
                         "34a921d951858274ca8e470e9d0a3b7624db41216b3908ccea9f73c8a1b7500e")

    def test_vulkan_vor_dem_bau(self):
        namen = _namen(self.wf, "bauen")
        for vor in ("CUDA 12.8 (Windows)", "Vulkan-SDK (Windows)"):
            self.assertLess(namen.index(vor), namen.index("Bauen und packen (Windows)"))
        for vor in ("CUDA 12.8 (Linux)", "Vulkan (Linux)"):
            self.assertLess(namen.index(vor), namen.index("Bauen und packen (Linux, Mac)"))

    def test_eigener_bau_packt_und_probt(self):
        win = _schritt(self.wf, "bauen", "Bauen und packen (Windows)")
        rest = _schritt(self.wf, "bauen", "Bauen und packen (Linux, Mac)")
        for s in (win, rest):
            self.assertIn("inputs.herkunft == 'eigen'", s["if"])
            self.assertIn("--packen", s["run"])
            self.assertIn("--aus dist", s["run"])
        self.assertIn("-requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64", win["run"])
        # Die Messraeder packt nur Schritt 1.
        for name in ("Rad packen (Windows)", "Rad packen (Linux, Mac)"):
            self.assertIn("inputs.herkunft == 'prism'", _schritt(self.wf, "bauen", name)["if"])
        probe = _schritt(self.wf, "bauen", "Startprobe")
        self.assertIn("inputs.herkunft == 'eigen'", probe["if"])
        self.assertIn("!contains(matrix.variante, 'cuda')", probe["if"])
        self.assertIn("--startprobe", probe["run"])
        namen = _namen(self.wf, "bauen")
        self.assertLess(namen.index("Bauen und packen (Linux, Mac)"), namen.index("Startprobe"))
        self.assertLess(namen.index("Startprobe"), namen.index(ACTIONS["actions/upload-artifact"]))

    def test_hochladen_auch_die_archive(self):
        hoch = next(s for s in self.job["steps"]
                    if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertIn("dist/llamacpp-*", hoch["with"]["path"])

    def test_veroeffentlichen_je_system_mit_tag_aus_dem_skript(self):
        job = self.wf["jobs"]["veroeffentlichen"]
        self.assertEqual(job["strategy"]["matrix"]["system"],
                         self.qwentts["jobs"]["veroeffentlichen"]["strategy"]["matrix"]["system"])
        self.assertIn('llamacpp/bau.py --tag "$SYSTEM"', _schritt(self.wf, "veroeffentlichen",
                                                                   "Tag")["run"])
        lade = next(s for s in job["steps"]
                    if s.get("uses", "").startswith("actions/download-artifact"))
        self.assertIs(lade["with"]["merge-multiple"], True)

    def test_ein_veroeffentlichter_stand_wird_nie_ueberschrieben(self):
        lauf = "\n".join(s.get("run", "") for s in self.wf["jobs"]["veroeffentlichen"]["steps"])
        pruefen = lauf.index('gh release view "$TAG"')
        anlegen = lauf.index("gh release create")
        self.assertLess(pruefen, anlegen)
        self.assertIn("exit 1", lauf[pruefen:anlegen])
        self.assertIn("--prerelease --latest=false", lauf)
        self.assertIn('--title "llamacpp $TAG"', lauf)

    def test_gesamtsumme_ueber_archive_und_raeder(self):
        lauf = _schritt(self.wf, "veroeffentlichen", "Gesamtsumme")["run"]
        self.assertIn("shopt -s nullglob", lauf)
        for muster in ("llamacpp-*.zip", "llamacpp-*.tar.gz", "llama_cpp_python-*.whl"):
            self.assertIn(muster, lauf)
        self.assertIn('"$TAG.sha256"', lauf)

    def test_forgejo_hinter_variable_und_nie_blockierend(self):
        s = _schritt(self.wf, "veroeffentlichen", "Forgejo")
        self.assertEqual(s["if"], "vars.FORGEJO_AKTIV == 'ja'")
        self.assertIs(s["continue-on-error"], True)
        self.assertEqual(s["env"]["FORGEJO_URL"], "${{ secrets.FORGEJO_URL }}")
        self.assertEqual(s["env"]["FORGEJO_TOKEN"], "${{ secrets.FORGEJO_TOKEN }}")
        self.assertIn('--summe "$TAG.sha256"', s["run"])
        self.assertEqual(self.wf["jobs"]["veroeffentlichen"]["env"]["FORGEJO_REPO"],
                         self.qwentts["jobs"]["veroeffentlichen"]["env"]["FORGEJO_REPO"])


def _installiert(schritte) -> str:
    text = " ".join(s.get("run", "") for s in schritte if "pip install" in s.get("run", ""))
    if "-r werkzeug/bau-pakete.txt" in text:
        with open(os.path.join(WURZEL, "werkzeug", "bau-pakete.txt"), encoding="utf-8") as f:
            text += f.read()
    return text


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
