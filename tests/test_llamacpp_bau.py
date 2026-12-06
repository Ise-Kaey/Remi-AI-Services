"""
tests/test_llamacpp_bau.py -- das Bauskript fuer llama.cpp und das Rad
(llamacpp/bau.py).

Gebaut wird hier NICHTS. Geprueft werden die Namen -- der Vertrag mit Remi AI
(install/modelle.py und shared/llama_rad.py dort) -- und die Matrix fuer die
CI. Wer hier einen Namen aendert, bricht jede Installation.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import _laden

bau = _laden("llamacpp_bau", "llamacpp", "bau.py")

#: Ein Attrappen-Commit mit dem echten Kurzstand: die Namen haengen nur an
#: den ersten sieben Zeichen.
ATTRAPPE = "ba8becb" + "0" * 33


class _Stand(unittest.TestCase):
    def setUp(self):
        for name, wert in (("QUELLE_COMMIT", ATTRAPPE), ("BINDUNG_VERSION", "0.3.38"),
                           ("BAU", 1)):
            p = mock.patch.object(bau, name, wert)
            p.start()
            self.addCleanup(p.stop)


class TestVertrag(_Stand):
    def test_tag_passt_zum_forgejo_muster(self):
        # forgejo.yml laesst nur ^[a-z0-9]+-[0-9a-f]{7}(-b[0-9]+)?-[a-z]+$ durch
        self.assertEqual(bau.tag("win-cuda"), "llamacpp-ba8becb-b1-windows")
        self.assertEqual(bau.tag("macos"), "llamacpp-ba8becb-b1-macos")
        for welches in ("windows", "linux", "macos"):
            self.assertRegex(bau.tag(welches), r"^[a-z0-9]+-[0-9a-f]{7}(-b[0-9]+)?-[a-z]+$")

    def test_paketnamen(self):
        self.assertEqual(bau.paket_name("win-cpu"), "llamacpp-ba8becb-b1-win-cpu.zip")
        self.assertEqual(bau.paket_name("linux-cuda"), "llamacpp-ba8becb-b1-linux-cuda.tar.gz")
        self.assertEqual(bau.paket_name("macos-arm64"), "llamacpp-ba8becb-b1-macos-arm64.tar.gz")

    def test_radname_traegt_art_und_bau(self):
        self.assertEqual(bau.rad_version("win-cuda", "eigen"),
                         "0.3.38+prism.b12303.ba8becb.cu128.b1")
        self.assertEqual(bau.rad_name("win-cuda", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12303.ba8becb.cu128.b1"
                         "-py3-none-win_amd64.whl")
        self.assertEqual(bau.rad_name("linux-cpu", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12303.ba8becb.cpu.b1"
                         "-py3-none-manylinux_2_28_x86_64.whl")
        self.assertEqual(bau.rad_name("macos-arm64", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12303.ba8becb.metal.b1"
                         "-py3-none-macosx_14_0_arm64.whl")
        self.assertEqual(bau.rad_art("linux-cuda", "eigen"), "cu128")

    def test_schritt_1_ist_bau_0_und_traegt_die_prism_cuda(self):
        # PrismML baut fuer Windows nur CUDA 12.4, fuer Linux 12.8; die Raeder
        # aus Schritt 1 werden nie veroeffentlicht.
        self.assertEqual(bau.rad_version("win-cuda", "prism"),
                         "0.3.38+prism.b12303.ba8becb.cu124.b0")
        self.assertEqual(bau.rad_version("linux-cuda", "prism"),
                         "0.3.38+prism.b12303.ba8becb.cu128.b0")
        self.assertTrue(bau.rad_name("linux-cpu", "prism").endswith(
            "-manylinux_2_34_x86_64.whl"))
        self.assertEqual(bau.rad_art("win-vulkan", "prism"), "vulkan")

    def test_vulkan_messraeder_nur_aus_prism(self):
        with self.assertRaises(ValueError):
            bau.rad_name("win-vulkan", "eigen")

    def test_unbekannte_herkunft_wirft(self):
        with self.assertRaises(ValueError):
            bau.rad_version("win-cpu", "ggml-org")

    def test_unbekannte_variante_wirft(self):
        with self.assertRaises(ValueError):
            bau.system("win-arm64")


class TestMatrix(_Stand):
    def test_matrix_schritt_1_kennt_die_vulkan_messraeder(self):
        varianten = [e["variante"] for e in bau.matrix("alle", "prism")["include"]]
        self.assertIn("win-vulkan", varianten)
        self.assertIn("linux-vulkan", varianten)
        eigen = [e["variante"] for e in bau.matrix("alle", "eigen")["include"]]
        self.assertNotIn("win-vulkan", eigen)
        self.assertEqual(sorted(eigen), sorted(bau.VARIANTEN))

    def test_matrix_je_system(self):
        self.assertEqual({e["system"] for e in bau.matrix("linux", "prism")["include"]},
                         {"linux"})
        self.assertEqual([e["variante"] for e in bau.matrix("macos", "eigen")["include"]],
                         ["macos-arm64"])

    def test_unbekanntes_system_wirft(self):
        with self.assertRaises(ValueError):
            bau.matrix("freebsd", "eigen")


def _schreiben(pfad: str, inhalt: bytes = b"x") -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb") as f:
        f.write(inhalt)


class TestErneuern(unittest.TestCase):
    """--erneuern holt beide Quellen; hier ohne Netz, mit Attrappen fuer git."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.befehle = []

    def _auspacken(self, repo, commit, ziel):
        # Was git archive aus den beiden Klonen liefern wuerde.
        self.befehle.append(["archive", repo, commit])
        if "llama-cpp-python" in repo:
            _schreiben(os.path.join(ziel, "llama_cpp", "llama_cpp.py"), b"# bindung")
            _schreiben(os.path.join(ziel, "llama_cpp", "lib", ".gitkeep"))
            _schreiben(os.path.join(ziel, "LICENSE.md"), b"MIT")
            _schreiben(os.path.join(ziel, "pyproject.toml"), b"[project]")
            _schreiben(os.path.join(ziel, "vendor", "llama.cpp", "README.md"))
            _schreiben(os.path.join(ziel, "tests", "test_llama.py"))
            _schreiben(os.path.join(ziel, "CMakeLists.txt"))
        else:
            _schreiben(os.path.join(ziel, "include", "llama.h"), b"struct llama_model_params;")
            _schreiben(os.path.join(ziel, "LICENSE"), b"MIT")
            _schreiben(os.path.join(ziel, "models", "ggml-vocab-gemma-4.gguf"))
            _schreiben(os.path.join(ziel, "docs", "build.md"))
            _schreiben(os.path.join(ziel, "src", "models", "llama.cpp"))

    def _erneuern(self):
        quelle = os.path.join(self.tmp, "quelle")
        bindung = os.path.join(self.tmp, "bindung")
        _schreiben(os.path.join(quelle, "alt.txt"))
        _schreiben(os.path.join(bindung, "alt.txt"))
        with mock.patch.object(bau, "_lauf", side_effect=lambda b, **k: self.befehle.append(b)), \
                mock.patch.object(bau, "_archiv_auspacken", side_effect=self._auspacken):
            bau.erneuern(quelle, bindung)
        return quelle, bindung

    def test_bindung_ist_nur_der_python_teil(self):
        _quelle, bindung = self._erneuern()
        inhalt = sorted(os.path.relpath(os.path.join(w, d), bindung).replace("\\", "/")
                        for w, _u, ds in os.walk(bindung) for d in ds)
        self.assertEqual(inhalt, ["LICENSE.md", "llama_cpp/lib/.gitkeep",
                                  "llama_cpp/llama_cpp.py", "pyproject.toml"])

    def test_alter_stand_wird_ersetzt(self):
        quelle, bindung = self._erneuern()
        self.assertFalse(os.path.exists(os.path.join(quelle, "alt.txt")))
        self.assertFalse(os.path.exists(os.path.join(bindung, "alt.txt")))
        self.assertTrue(os.path.isfile(os.path.join(quelle, "include", "llama.h")))

    def test_testmodelle_und_doku_bleiben_draussen(self):
        # 77 MB Vokabel-GGUFs fuer die Tests und 42 MB Doku -- der Bau braucht
        # keins davon (LLAMA_BUILD_TESTS=OFF). src/models/ ist Quelltext.
        quelle, _bindung = self._erneuern()
        self.assertFalse(os.path.exists(os.path.join(quelle, "models")))
        self.assertFalse(os.path.exists(os.path.join(quelle, "docs")))
        self.assertTrue(os.path.isfile(os.path.join(quelle, "src", "models", "llama.cpp")))
        self.assertEqual(bau.WEGGELASSEN, ("models", "docs"))

    def test_prism_nur_der_eine_commit_ohne_verlauf(self):
        self._erneuern()
        holen = [b for b in self.befehle if "fetch" in b]
        self.assertTrue(holen)
        self.assertIn("--depth", holen[0])
        self.assertIn(bau.QUELLE_COMMIT, holen[0])
        self.assertTrue(any(bau.BINDUNG_COMMIT in b for b in self.befehle))


class TestStand(unittest.TestCase):
    def test_stand_ist_festgenagelt(self):
        self.assertRegex(bau.QUELLE_COMMIT, r"^ba8becb[0-9a-f]{33}$")
        self.assertRegex(bau.BINDUNG_COMMIT, r"^[0-9a-f]{40}$")
        self.assertEqual(bau.BINDUNG_VERSION, "0.3.38")

    def test_quellkopien_liegen_im_repo(self):
        self.assertTrue(os.path.isfile(os.path.join(bau.QUELLE, "include", "llama.h")))
        self.assertTrue(os.path.isfile(os.path.join(bau.BINDUNG, "llama_cpp", "llama_cpp.py")))
        self.assertTrue(os.path.isfile(os.path.join(bau.BINDUNG, "LICENSE.md")))


class TestFesteWerte(unittest.TestCase):
    def test_varianten_wie_remis_llama_pakete(self):
        self.assertEqual(bau.VARIANTEN, {"win-cuda": "windows", "win-cpu": "windows",
                                         "linux-cuda": "linux", "linux-cpu": "linux",
                                         "macos-arm64": "macos"})

    def test_cuda_architekturen(self):
        self.assertEqual(bau.CUDA_ARCHITEKTUREN,
                         "61-real;75-real;75-virtual;80-virtual;86-real;89-real;120a-real")

    def test_prism_release_und_mac_ziel(self):
        self.assertEqual(bau.PRISM_RELEASE, "prism-b12303-ba8becb")
        self.assertEqual(bau.MACOS_ZIEL, "14.0")

    def test_vulkan_erst_nach_der_messung(self):
        self.assertFalse(bau.VULKAN_IN_CPU)


if __name__ == "__main__":
    unittest.main()
