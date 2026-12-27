"""
tests/test_llamacpp_bau.py -- das Bauskript fuer llama.cpp und das Rad
(llamacpp/bau.py).

Gebaut wird hier NICHTS. Geprueft werden die Namen -- der Vertrag mit Remi AI
(install/modelle.py und shared/llama_rad.py dort) -- und die Matrix fuer die
CI. Wer hier einen Namen aendert, bricht jede Installation.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

from tests import _laden

bau = _laden("llamacpp_bau", "llamacpp", "bau.py")

#: Ein Attrappen-Commit mit dem echten Kurzstand: die Namen haengen nur an
#: den ersten sieben Zeichen.
ATTRAPPE = "30256a2" + "0" * 33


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
        self.assertEqual(bau.tag("win-cuda"), "llamacpp-30256a2-b1-windows")
        self.assertEqual(bau.tag("macos"), "llamacpp-30256a2-b1-macos")
        for welches in ("windows", "linux", "macos"):
            self.assertRegex(bau.tag(welches), r"^[a-z0-9]+-[0-9a-f]{7}(-b[0-9]+)?-[a-z]+$")

    def test_paketnamen(self):
        self.assertEqual(bau.paket_name("win-cpu"), "llamacpp-30256a2-b1-win-cpu.zip")
        self.assertEqual(bau.paket_name("linux-cuda"), "llamacpp-30256a2-b1-linux-cuda.tar.gz")
        self.assertEqual(bau.paket_name("macos-arm64"), "llamacpp-30256a2-b1-macos-arm64.tar.gz")

    def test_radname_traegt_art_und_bau(self):
        self.assertEqual(bau.rad_version("win-cuda", "eigen"),
                         "0.3.38+prism.b12397.30256a2.cu128.b1")
        self.assertEqual(bau.rad_name("win-cuda", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12397.30256a2.cu128.b1"
                         "-py3-none-win_amd64.whl")
        self.assertEqual(bau.rad_name("linux-cpu", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12397.30256a2.cpu.b1"
                         "-py3-none-manylinux_2_28_x86_64.whl")
        self.assertEqual(bau.rad_name("macos-arm64", "eigen"),
                         "llama_cpp_python-0.3.38+prism.b12397.30256a2.metal.b1"
                         "-py3-none-macosx_14_0_arm64.whl")
        self.assertEqual(bau.rad_art("linux-cuda", "eigen"), "cu128")

    def test_schritt_1_ist_bau_0_und_traegt_die_prism_cuda(self):
        # PrismML baut fuer Windows nur CUDA 12.4, fuer Linux 12.8; die Raeder
        # aus Schritt 1 werden nie veroeffentlicht.
        self.assertEqual(bau.rad_version("win-cuda", "prism"),
                         "0.3.38+prism.b12397.30256a2.cu124.b0")
        self.assertEqual(bau.rad_version("linux-cuda", "prism"),
                         "0.3.38+prism.b12397.30256a2.cu128.b0")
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

    def test_matrix_eine_variante(self):
        # Nach einem roten Job nur diesen wiederholen -- Container und Vulkan
        # wie in der vollen Matrix.
        voll = {e["variante"]: e for e in bau.matrix("alle", "eigen")["include"]}
        for welches in ("alle", "linux"):
            nur = bau.matrix(welches, "eigen", variante="linux-cpu")["include"]
            self.assertEqual(nur, [voll["linux-cpu"]])
        self.assertEqual(bau.matrix("alle", "eigen", variante="alle"), bau.matrix("alle", "eigen"))

    def test_variante_ausserhalb_der_auswahl_wirft(self):
        # Eine leere Matrix liesse den Lauf ohne Bau gruen enden.
        with self.assertRaises(ValueError):
            bau.matrix("windows", "eigen", variante="linux-cpu")
        with self.assertRaises(ValueError):
            bau.matrix("alle", "eigen", variante="win-vulkan")

    def test_einzelne_variante_wird_nie_veroeffentlicht(self):
        # Ein Release je System, nie ueberschrieben: mit nur einer Variante
        # fehlte die andere fuer immer unter diesem Tag.
        with self.assertRaises(ValueError):
            bau.matrix("alle", "eigen", variante="linux-cpu", veroeffentlichen=True)
        self.assertTrue(bau.matrix("alle", "eigen", veroeffentlichen=True)["include"])

    def test_matrix_cli_mit_variante(self):
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            rc = bau.main(["--matrix", "alle", "--herkunft", "eigen", "--variante", "linux-cpu"])
        self.assertEqual(rc, 0)
        self.assertEqual([e["variante"] for e in json.loads(aus.getvalue())["include"]],
                         ["linux-cpu"])
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ValueError):
                bau.main(["--matrix", "alle", "--herkunft", "eigen", "--variante", "linux-cpu",
                          "--veroeffentlichen", "true"])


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
        self.assertRegex(bau.QUELLE_COMMIT, r"^30256a2[0-9a-f]{33}$")
        self.assertRegex(bau.BINDUNG_COMMIT, r"^[0-9a-f]{40}$")
        self.assertEqual(bau.BINDUNG_VERSION, "0.3.38")

    def test_baunummer(self):
        # zweiter Bau des Stands 30256a2: DLL-Suche und ggml-Kopie der Bindung
        self.assertEqual(bau.BAU, 2)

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
        self.assertEqual(bau.PRISM_RELEASE, "prism-b12397-30256a2")
        self.assertEqual(bau.MACOS_ZIEL, "14.0")

    def test_vulkan_nach_der_messung_freigegeben(self):
        # Messung 06.12.2026, win-vulkan auf RTX 5070 Ti: 20/20 richtig
        # (PQ2_0, Bonsai 2 4B); freigegeben vom Betreiber.
        self.assertTrue(bau.VULKAN_IN_CPU)


class TestCmake(unittest.TestCase):
    """Die Schalter sind gegen PrismMLs CMakeLists (30256a2) gelesen."""

    def test_gemeinsam_fuer_alle(self):
        for v in bau.VARIANTEN:
            a = bau.cmake_argumente(v)
            for s in ("-DBUILD_SHARED_LIBS=ON", "-DGGML_NATIVE=OFF",
                      "-DCMAKE_BUILD_TYPE=Release", "-DLLAMA_BUILD_TESTS=OFF",
                      "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_OPENSSL=OFF"):
                self.assertIn(s, a, v)

    def test_kein_netz_im_bau(self):
        # LLAMA_USE_PREBUILT_UI (Vorgabe ON) laedt die Weboberflaeche beim
        # Bauen aus einem Hugging-Face-Bucket; LLAMA_CONNECT laedt ein
        # fertiges Programm. Beides nicht: der Bau holt nichts.
        for v in bau.VARIANTEN:
            a = bau.cmake_argumente(v)
            for s in ("-DLLAMA_USE_PREBUILT_UI=OFF", "-DLLAMA_BUILD_UI=OFF",
                      "-DLLAMA_CONNECT=OFF"):
                self.assertIn(s, a, v)

    def test_kein_toter_schalter(self):
        # LLAMA_CURL gibt es bei PrismML nur noch als Warnung (veraltet).
        for v in bau.VARIANTEN:
            self.assertFalse(any("LLAMA_CURL" in s for s in bau.cmake_argumente(v)), v)

    def test_stand_im_programm(self):
        # quelle/ hat kein .git: ohne die Angabe meldete der Server
        # "0-unknown" statt PrismMLs Stand.
        a = bau.cmake_argumente("linux-cpu")
        self.assertIn("-DLLAMA_BUILD_NUMBER=12397", a)
        self.assertIn("-DLLAMA_BUILD_COMMIT=30256a2", a)

    def test_cpu_varianten_alle(self):
        self.assertIn("-DGGML_CPU_ALL_VARIANTS=ON", bau.cmake_argumente("linux-cpu"))
        self.assertIn("-DGGML_BACKEND_DL=ON", bau.cmake_argumente("win-cuda"))

    def test_cuda(self):
        a = bau.cmake_argumente("win-cuda")
        self.assertIn("-DGGML_CUDA=ON", a)
        self.assertIn("-DCMAKE_CUDA_ARCHITECTURES=" + bau.CUDA_ARCHITEKTUREN, a)
        self.assertNotIn("-DGGML_CUDA=ON", bau.cmake_argumente("win-cpu"))

    def test_mac(self):
        a = bau.cmake_argumente("macos-arm64")
        for s in ("-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON", "-DGGML_CPU_KLEIDIAI=OFF",
                  "-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0", "-DCMAKE_OSX_ARCHITECTURES=arm64",
                  "-DCMAKE_INSTALL_RPATH=@loader_path"):
            self.assertIn(s, a)
        self.assertFalse(any("NEON" in s for s in a))

    def test_linux_rpath(self):
        self.assertIn("-DCMAKE_INSTALL_RPATH=$ORIGIN", bau.cmake_argumente("linux-cpu"))
        self.assertIn("-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON", bau.cmake_argumente("linux-cuda"))

    def test_vulkan_nur_nach_messung(self):
        with mock.patch.object(bau, "VULKAN_IN_CPU", False):
            self.assertNotIn("-DGGML_VULKAN=ON", bau.cmake_argumente("win-cpu"))
        with mock.patch.object(bau, "VULKAN_IN_CPU", True):
            self.assertIn("-DGGML_VULKAN=ON", bau.cmake_argumente("win-cpu"))
            self.assertIn("-DGGML_VULKAN=ON", bau.cmake_argumente("linux-cpu"))
            self.assertNotIn("-DGGML_VULKAN=ON", bau.cmake_argumente("win-cuda"))
            self.assertNotIn("-DGGML_VULKAN=ON", bau.cmake_argumente("macos-arm64"))


class TestBindungLf(unittest.TestCase):
    """Auch mit core.autocrlf=true (Windows-Runner) schreibt git apply die
    gepatchte Bindung mit LF -- sonst unterschiede sich das win-Rad
    bytegenau von den uebrigen."""

    def test_gepatchte_bindung_bleibt_lf(self):
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf",
               "GIT_CONFIG_VALUE_0": "true"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env):
            paket = bau.bindung_vorbereiten(tmp)
            for name in ("llama.py", "llama_cpp.py", "_internals.py"):
                with open(os.path.join(paket, name), "rb") as f:
                    self.assertFalse(b"\r" in f.read(), name)


class TestBauordnerAbgleich(unittest.TestCase):
    """Die gepatchte Kopie behaelt die Zeitstempel von quelle/ (sonst baute
    Ninja jedes Mal alles neu). Faellt ein Patch weg, waere die Datei wieder
    aelter als ihr .obj -- also: andere oder unbekannte Patches als beim
    letzten Bau leeren den Bauordner."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.patches = os.path.join(self.tmp, "patches")
        os.makedirs(self.patches)
        self._patch("a.patch", "eins")
        for name, wert in (("PATCH_ORDNER", self.patches), ("QUELL_PATCHES", ("a.patch",))):
            p = mock.patch.object(bau, name, wert)
            p.start()
            self.addCleanup(p.stop)
        self.bau = os.path.join(self.tmp, "bau")

    def _patch(self, name, inhalt):
        with open(os.path.join(self.patches, name), "w", encoding="utf-8") as f:
            f.write(inhalt)

    def _alt(self):
        os.makedirs(self.bau, exist_ok=True)
        alt = os.path.join(self.bau, "x.obj")
        open(alt, "w").close()
        return alt

    def test_neuer_ordner(self):
        bau.bauordner_abgleichen(self.bau)
        self.assertTrue(os.path.isfile(os.path.join(self.bau, bau.PATCH_STEMPEL)))

    def test_gleiche_patches_behalten_den_bau(self):
        bau.bauordner_abgleichen(self.bau)
        alt = self._alt()
        bau.bauordner_abgleichen(self.bau)
        self.assertTrue(os.path.isfile(alt))

    def test_geaenderter_patch_leert(self):
        bau.bauordner_abgleichen(self.bau)
        alt = self._alt()
        self._patch("a.patch", "zwei")
        bau.bauordner_abgleichen(self.bau)
        self.assertFalse(os.path.exists(alt))
        bau.bauordner_abgleichen(self.bau)  # danach wieder gleich
        self.assertTrue(os.path.isfile(os.path.join(self.bau, bau.PATCH_STEMPEL)))

    def test_entfernter_patch_leert(self):
        self._patch("b.patch", "drei")
        with mock.patch.object(bau, "QUELL_PATCHES", ("a.patch", "b.patch")):
            bau.bauordner_abgleichen(self.bau)
        alt = self._alt()
        bau.bauordner_abgleichen(self.bau)
        self.assertFalse(os.path.exists(alt))

    def test_ordner_ohne_stempel_leert(self):
        alt = self._alt()
        bau.bauordner_abgleichen(self.bau)
        self.assertFalse(os.path.exists(alt))


class TestQuellPatches(unittest.TestCase):
    """Die Upstream-Patches: quelle/ bleibt PrismMLs Stand, gebaut wird eine
    gepatchte Kopie (wie bei bindung.patch)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp()
        cls.vorher = _summe(os.path.join(bau.QUELLE, "src", "models", "qwen4exp.cpp"))
        with contextlib.redirect_stdout(io.StringIO()):
            cls.kopie = bau.quelle_vorbereiten(os.path.join(cls._tmp, "quelle"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _lesen(self, *teile):
        with open(os.path.join(self.kopie, *teile), encoding="utf-8") as f:
            return f.read()

    def test_patches_liegen_vor(self):
        self.assertTrue(bau.QUELL_PATCHES)
        for name in bau.QUELL_PATCHES:
            with open(os.path.join(bau.PATCH_ORDNER, name), "rb") as f:
                roh = f.read()
            self.assertNotIn(b"\r", roh, name)
            kopf = roh[:roh.index(b"diff --git")]
            self.assertRegex(kopf.decode("utf-8"), r"Upstream: ggml-org/llama\.cpp@[0-9a-f]{7}", name)

    def test_quelle_bleibt_unveraendert(self):
        self.assertEqual(_summe(os.path.join(bau.QUELLE, "src", "models", "qwen4exp.cpp")),
                         self.vorher)
        self.assertNotEqual(_summe(os.path.join(self.kopie, "src", "models", "qwen4exp.cpp")),
                            self.vorher)

    def test_weggelassenes_bleibt_draussen(self):
        for teil in bau.WEGGELASSEN:
            self.assertFalse(os.path.exists(os.path.join(self.kopie, teil)), teil)

    def test_kopie_bleibt_lf(self):
        with open(os.path.join(self.kopie, "src", "models", "qwen4exp.cpp"), "rb") as f:
            self.assertNotIn(b"\r", f.read())

    def test_mtp_hnorm(self):
        self.assertIn("hc*n_embd", self._lesen("src", "models", "qwen4exp.cpp"))

    def test_qwen4_vokabel(self):
        vokabel = self._lesen("src", "llama-vocab.cpp")
        zweig = vokabel[vokabel.index('tokenizer_pre == "qwen4"'):][:200]
        self.assertIn("LLAMA_VOCAB_PRE_TYPE_QWEN35", zweig)
        self.assertIn("ignore_merges = true", zweig)
        self.assertIn('reasoning_effort == "none" || reasoning_effort == "off"',
                      self._lesen("tools", "server", "server-common.cpp"))

    def test_ple_shards(self):
        self.assertIn('{"--ple", "--shard"}', self._lesen("common", "arg.cpp"))
        kopf = self._lesen("common", "common.h")
        self.assertIn("std::vector<std::string> shards;", kopf)
        self.assertIn("common_model_load(const std::vector<std::string> & paths", kopf)
        self.assertIn("is_ple_only", self._lesen("src", "llama-model-loader.cpp"))
        # --fit misst mit allen Teilen, sonst fehlte ihm die PLE-Tabelle
        self.assertNotRegex(self._lesen("common", "fit.cpp"), r"\bpath_model\b")
        self.assertIn("common_model_load(params.model.get_paths(), mparams)",
                      self._lesen("common", "common.cpp"))

    def test_nicht_passender_patch_bricht_ab(self):
        with tempfile.TemporaryDirectory() as tmp:
            kaputt = os.path.join(tmp, "99-kaputt.patch")
            with open(kaputt, "w", encoding="utf-8", newline="\n") as f:
                f.write("Upstream: ggml-org/llama.cpp@0000000\n\n"
                        "diff --git a/gibtsnicht.txt b/gibtsnicht.txt\n"
                        "--- a/gibtsnicht.txt\n+++ b/gibtsnicht.txt\n"
                        "@@ -1 +1 @@\n-alt\n+neu\n")
            with mock.patch.object(bau, "PATCH_ORDNER", tmp), \
                    mock.patch.object(bau, "QUELL_PATCHES", ("99-kaputt.patch",)), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(subprocess.CalledProcessError):
                    bau.quelle_vorbereiten(os.path.join(tmp, "q"))

    def test_packen_baut_aus_der_gepatchten_kopie(self):
        with mock.patch.object(bau, "strukturen_pruefen", return_value=[]), \
                mock.patch.object(bau, "quelle_vorbereiten", return_value="/k/quelle") as vor, \
                mock.patch.object(bau, "bauordner_abgleichen") as abgleich, \
                mock.patch.object(bau, "bauen") as bauen, \
                mock.patch.object(bau, "packen", return_value=("a.zip", "r.whl")), \
                contextlib.redirect_stdout(io.StringIO()):
            bau.main(["--packen", "--variante", "win-cpu", "--bau", "/b", "--aus", "/d"])
        vor.assert_called_once_with("/b-quelle")
        abgleich.assert_called_once_with("/b")
        self.assertEqual(bauen.call_args[0][:2], ("/k/quelle", "/b"))


def _summe(pfad):
    with open(pfad, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestBauen(unittest.TestCase):
    def _bauen(self, variante):
        aufrufe = []
        with mock.patch.object(bau, "_lauf", side_effect=lambda b, **k: aufrufe.append((b, k))), \
                mock.patch.object(bau, "_msvc_finden", return_value=["msvc"]), \
                mock.patch.object(bau, "_gomp_finden", return_value=("gomp", "lizenz")), \
                mock.patch.object(bau, "_msvc_kopieren") as msvc, \
                mock.patch.object(bau, "_gomp_kopieren") as gomp:
            bau.bauen("/q/quelle", "/b", variante)
        return aufrufe, msvc, gomp

    def test_ziele_server_llama_mtmd(self):
        aufrufe, _m, _g = self._bauen("linux-cpu")
        konfig, bauen = aufrufe[0][0], aufrufe[1][0]
        self.assertEqual(konfig[:7], ["cmake", "-S", "/q/quelle", "-B", "/b", "-G", "Ninja"])
        self.assertEqual(bauen[bauen.index("--target") + 1:], ["llama-server", "llama", "mtmd"])

    def test_git_steigt_nicht_aus_der_quelle(self):
        aufrufe, _m, _g = self._bauen("linux-cpu")
        for _b, k in aufrufe:
            self.assertEqual(k["env"]["GIT_CEILING_DIRECTORIES"],
                             os.path.dirname(os.path.abspath("/q/quelle")))

    def test_laufzeiten_je_system(self):
        # llama.cpp legt Programme und Bibliotheken nach <bau>/bin
        # (CMAKE_RUNTIME_OUTPUT_DIRECTORY); die Laufzeiten gehoeren daneben.
        _a, msvc, gomp = self._bauen("win-cuda")
        msvc.assert_called_once_with(os.path.join("/b", "bin"), ["msvc"])
        gomp.assert_not_called()
        _a, msvc, gomp = self._bauen("linux-cuda")
        msvc.assert_not_called()
        gomp.assert_called_once_with(os.path.join("/b", "bin"), ("gomp", "lizenz"))
        _a, msvc, gomp = self._bauen("macos-arm64")
        msvc.assert_not_called()
        gomp.assert_not_called()

    def test_gomp_lizenz_debian_oder_rhel(self):
        # Ubuntu legt sie unter /usr/share/doc/<paket>/copyright ab, der
        # manylinux-Container (AlmaLinux 8) unter /usr/share/licenses/.
        da = {"/usr/share/licenses/libgomp/COPYING.RUNTIME"}
        self.assertEqual(bau.gomp_lizenz(vorhanden=lambda p: p in da),
                         "/usr/share/licenses/libgomp/COPYING.RUNTIME")
        with self.assertRaises(RuntimeError):
            bau.gomp_lizenz(vorhanden=lambda p: False, suchen=lambda m: [])

    def test_gomp_lizenz_auch_aus_dem_gcc_toolset(self):
        # manylinux_2_28 baut mit gcc-toolset; RPM legt dessen Lizenzen unter
        # /opt/rh/<toolset>/root/usr/share/licenses/ ab.
        fund = "/opt/rh/gcc-toolset-14/root/usr/share/licenses/gcc-toolset-14-gcc/COPYING.RUNTIME"
        self.assertEqual(bau.gomp_lizenz(vorhanden=lambda p: False,
                                         suchen=lambda m: [fund] if "/opt/rh/" in m else []),
                         fund)

    def test_fehlende_laufzeit_bricht_vor_dem_cmake_ab(self):
        # Review 06.12.: libgomp und ihre Lizenz wurden erst NACH dem Bau
        # gesucht -- linux-cuda scheiterte so nach zwei Stunden.
        for variante, finden in (("linux-cuda", "_gomp_finden"), ("win-cuda", "_msvc_finden")):
            aufrufe = []
            with mock.patch.object(bau, "_lauf", side_effect=lambda b, **k: aufrufe.append(b)), \
                    mock.patch.object(bau, finden, side_effect=RuntimeError("fehlt")):
                with self.assertRaises(RuntimeError):
                    bau.bauen("/q/quelle", "/b", variante)
            self.assertEqual(aufrufe, [], variante)


WIN_BAU = ("llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll",
           "ggml.dll", "ggml-base.dll", "ggml-cpu-x64.dll", "ggml-cpu-haswell.dll",
           "mtmd.dll", "msvcp140.dll", "vcomp140.dll", "vcruntime140.dll",
           "vcruntime140_1.dll", "llama-cli.exe", "llama-cli-impl.dll")
LINUX_BAU = ("llama-server", "libllama-server-impl.so", "libllama-common.so.0",
             "libllama.so.0", "libggml.so.0", "libggml-base.so.0", "libggml-cpu-x64.so",
             "libggml-cpu-haswell.so", "libmtmd.so.0", "libgomp.so.1", "LICENSE-libgomp")


def _vorbereiten(ordner, patchen=True):
    """bindung_vorbereiten ohne git: eine Attrappe der Bindung."""
    paket = os.path.join(ordner, "llama_cpp")
    os.makedirs(paket)
    with open(os.path.join(paket, "__init__.py"), "w", encoding="utf-8") as f:
        f.write('__version__ = "0.3.38"\n')
    return paket


def _archiv_inhalt(pfad: str) -> dict:
    """Name -> Inhalt; Verweise als None."""
    raus = {}
    if pfad.endswith(".zip"):
        with zipfile.ZipFile(pfad) as z:
            for n in z.namelist():
                raus[n] = z.read(n)
    else:
        with tarfile.open(pfad) as tf:
            for m in tf.getmembers():
                f = tf.extractfile(m) if m.isfile() else None
                raus[m.name] = f.read() if f else None
    return raus


class TestPacken(_Stand):
    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.bau_ordner = os.path.join(self.tmp, "bau")
        self.ziel = os.path.join(self.tmp, "dist")
        p = mock.patch.object(bau, "bindung_vorbereiten", _vorbereiten)
        p.start()
        self.addCleanup(p.stop)

    def _bau(self, namen):
        bin_ordner = os.path.join(self.bau_ordner, "bin")
        os.makedirs(bin_ordner, exist_ok=True)
        for name in namen:
            with open(os.path.join(bin_ordner, name), "wb") as f:
                f.write(b"inhalt von " + name.encode())
        return bin_ordner

    def _packen(self, variante, **kw):
        return bau.packen(self.bau_ordner, bau.QUELLE, variante, self.ziel, **kw)

    def test_archiv_und_rad_tragen_dieselben_bibliotheken(self):
        self._bau(WIN_BAU)
        archiv, rad_pfad = self._packen("win-cpu")
        in_archiv = {n: hashlib.sha256(d).hexdigest()
                     for n, d in _archiv_inhalt(archiv).items() if n.endswith(".dll")}
        with zipfile.ZipFile(rad_pfad) as z:
            im_rad = {n.rsplit("/", 1)[1]: hashlib.sha256(z.read(n)).hexdigest()
                      for n in z.namelist() if "/lib/" in n and n.endswith(".dll")}
        # Das Archiv hat zusaetzlich die Teile des Servers
        server_teile = {"llama-server-impl.dll", "llama-common.dll"}
        self.assertEqual({n: s for n, s in in_archiv.items() if n not in server_teile}, im_rad)
        self.assertTrue(server_teile <= set(in_archiv))

    def test_archiv_ist_flach_mit_server_lizenz_hinweis_manifest(self):
        self._bau(WIN_BAU)
        archiv, _rad = self._packen("win-cpu")
        self.assertEqual(os.path.basename(archiv), bau.paket_name("win-cpu"))
        inhalt = _archiv_inhalt(archiv)
        for name in ("llama-server.exe", "LICENSE-llama.cpp", "HINWEIS.txt", ".manifest.json"):
            self.assertIn(name, inhalt)
        self.assertIn(b"patches/", inhalt["HINWEIS.txt"])  # nicht unveraendert
        self.assertFalse(any("/" in n for n in inhalt))
        # nur der Server: andere Programme und ihre Hilfsbibliotheken nicht
        self.assertNotIn("llama-cli.exe", inhalt)
        self.assertNotIn("llama-cli-impl.dll", inhalt)
        manifest = json.loads(inhalt[".manifest.json"])
        self.assertEqual(manifest["_build"], bau.QUELLE_COMMIT)
        self.assertEqual(manifest["llama.dll"]["sha256"],
                         hashlib.sha256(inhalt["llama.dll"]).hexdigest())

    def test_ohne_llama_server_kein_paket(self):
        self._bau([n for n in WIN_BAU if n != "llama-server.exe"])
        with self.assertRaises(RuntimeError):
            self._packen("win-cpu")
        self.assertFalse(os.path.isdir(self.ziel) and os.listdir(self.ziel))

    def test_windows_ohne_msvc_laufzeit_kein_paket(self):
        self._bau([n for n in WIN_BAU if n != "vcomp140.dll"])
        with self.assertRaises(RuntimeError):
            self._packen("win-cpu")

    def test_x86_ohne_cpu_varianten_kein_paket(self):
        self._bau([n for n in WIN_BAU if n != "ggml-cpu-haswell.dll"])
        with self.assertRaises(RuntimeError):
            self._packen("win-cpu")

    def test_linux_ohne_symlinks(self):
        # Entschieden wird am Namen: libllama.so, .so.0 und .so.0.0.1 als
        # echte Dateien (so kommen sie nach einem Auspacken ohne Links an)
        # werden EINE Datei unter dem SONAME, den llama-server laedt.
        self._bau(LINUX_BAU + ("libllama.so", "libllama.so.0.0.1"))
        archiv, _rad = self._packen("linux-cpu", needed=lambda p: [],
                                    versionen=lambda o: {"GLIBC": (2, 28)})
        inhalt = _archiv_inhalt(archiv)
        self.assertNotIn(None, inhalt.values())
        self.assertIn("libllama.so.0", inhalt)
        self.assertNotIn("libllama.so", inhalt)
        self.assertNotIn("libllama.so.0.0.1", inhalt)
        self.assertIn("libgomp.so.1", inhalt)
        self.assertIn("LICENSE-libgomp", inhalt)
        with tarfile.open(archiv) as tf:
            self.assertFalse(any(m.issym() or m.islnk() for m in tf.getmembers()))

    def test_tar_server_ist_ausfuehrbar(self):
        # Review 06.12.: copyfile liess das Ausfuehrrecht fallen -- jeder
        # Linux- und Mac-Server waere mit "Permission denied" gestartet.
        for variante in ("linux-cuda", "macos-arm64"):
            namen = (LINUX_BAU if variante.startswith("linux")
                     else ("llama-server", "libllama.0.dylib", "libggml.0.dylib",
                           "libggml-base.0.dylib", "libmtmd.0.dylib",
                           "libllama-common.0.dylib", "libllama-server-impl.dylib"))
            if variante == "linux-cuda":
                namen = namen + ("libggml-cuda.so",)
            shutil.rmtree(self.bau_ordner, ignore_errors=True)
            self._bau(namen)
            archiv, _rad = self._packen(variante, needed=lambda p: [],
                                        versionen=lambda o: {"GLIBC": (2, 28)})
            with tarfile.open(archiv) as tf:
                modi = {m.name: m.mode for m in tf.getmembers()}
            self.assertEqual(modi["llama-server"], 0o755, variante)
            self.assertTrue(all(m == 0o644 for n, m in modi.items() if n != "llama-server"),
                            (variante, modi))

    @unittest.skipUnless(hasattr(os, "symlink"), "kein symlink")
    def test_linux_kette_aus_links_wird_eine_datei(self):
        bin_ordner = self._bau([n for n in LINUX_BAU if n != "libllama.so.0"]
                               + ["libllama.so.0.0.1"])
        try:
            os.symlink("libllama.so.0.0.1", os.path.join(bin_ordner, "libllama.so.0"))
            os.symlink("libllama.so.0", os.path.join(bin_ordner, "libllama.so"))
        except OSError:
            self.skipTest("symlink braucht hier Rechte")
        archiv, _rad = self._packen("linux-cpu", needed=lambda p: [],
                                    versionen=lambda o: {"GLIBC": (2, 28)})
        inhalt = _archiv_inhalt(archiv)
        self.assertEqual(inhalt["libllama.so.0"], b"inhalt von libllama.so.0.0.1")

    def test_linux_glibc_ueber_2_28_bricht_ab(self):
        self._bau(LINUX_BAU)
        with self.assertRaises(RuntimeError) as fehler:
            self._packen("linux-cpu", needed=lambda p: [],
                         versionen=lambda o: {"GLIBC": (2, 34), "GLIBCXX": (3, 4, 25)})
        self.assertIn("2.34", str(fehler.exception))

    def test_linux_fremde_bibliothek_bricht_ab(self):
        self._bau(LINUX_BAU)
        needed = {"libllama-common.so.0": ["libcrypto.so.3", "libc.so.6"]}
        with self.assertRaises(RuntimeError) as fehler:
            self._packen("linux-cpu", needed=lambda p: needed.get(os.path.basename(p), []),
                         versionen=lambda o: {"GLIBC": (2, 28)})
        self.assertIn("libcrypto.so.3", str(fehler.exception))

    def test_linux_vulkan_und_cuda_vom_system_erlaubt(self):
        self._bau(LINUX_BAU + ("libggml-vulkan.so",))
        needed = {"libggml-vulkan.so": ["libvulkan.so.1"]}
        with mock.patch.object(bau, "VULKAN_IN_CPU", True):
            self._packen("linux-cpu", needed=lambda p: needed.get(os.path.basename(p), []),
                         versionen=lambda o: {"GLIBC": (2, 28)})
        self.assertIn("libcudart.so.12", bau.LINUX_CUDA)

    def test_linux_beipack_nennt_glibc(self):
        self._bau(LINUX_BAU)
        archiv, _rad = self._packen("linux-cpu", needed=lambda p: [],
                                    versionen=lambda o: {"GLIBC": (2, 27),
                                                         "GLIBCXX": (3, 4, 25)})
        with open(bau.beipack_pfad(archiv), encoding="utf-8") as f:
            beipack = json.load(f)
        self.assertEqual(beipack["glibc"], "2.27")
        self.assertEqual(beipack["glibcxx"], "3.4.25")
        self.assertEqual(beipack["archiv"], os.path.basename(archiv))

    def test_jede_datei_hat_ihre_sha256_daneben(self):
        self._bau(WIN_BAU)
        archiv, rad_pfad = self._packen("win-cpu")
        for pfad in (archiv, rad_pfad):
            with open(pfad + ".sha256", encoding="utf-8") as f, open(pfad, "rb") as r:
                self.assertEqual(f.read(), "%s  %s\n" % (hashlib.sha256(r.read()).hexdigest(),
                                                         os.path.basename(pfad)))


class TestGlibc(unittest.TestCase):
    def test_grenze(self):
        self.assertEqual(bau.LINUX_GLIBC_MAX, (2, 28))

    def test_hoechste_versionen(self):
        ausgabe = ("  0x0010: Name: GLIBC_2.17  Flags: none  Version: 3\n"
                   "  0x0020: Name: GLIBC_2.28  Flags: none  Version: 2\n"
                   "  0x0030: Name: GLIBCXX_3.4.25  Flags: none  Version: 5\n"
                   "  0x0040: Name: GLIBC_PRIVATE  Flags: none  Version: 6\n"
                   "  0x0050: Name: GLIBCXX_3.4.9  Flags: none  Version: 7\n")
        with tempfile.TemporaryDirectory() as ordner:
            with open(os.path.join(ordner, "libllama.so"), "wb") as f:
                f.write(b"\x7fELF" + b"\0" * 12)
            with open(os.path.join(ordner, "LICENSE"), "w") as f:
                f.write("kein ELF")
            gelesen = []

            def lesen(pfad):
                gelesen.append(os.path.basename(pfad))
                return ausgabe
            self.assertEqual(bau.hoechste_versionen(ordner, lesen=lesen),
                             {"GLIBC": (2, 28), "GLIBCXX": (3, 4, 25)})
        self.assertEqual(gelesen, ["libllama.so"])


class TestEigenerLauf(_Stand):
    """Was der Workflow fuer den eigenen Bau aus dem Skript liest: Container
    und Vulkan je Variante, Packen erst nach der Strukturpruefung, die
    Startprobe aus dem ausgepackten Archiv."""

    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def test_linux_im_manylinux_2_28_container(self):
        self.assertTrue(bau.CONTAINER_LINUX.startswith("quay.io/pypa/manylinux_2_28_x86_64@"))
        for e in bau.matrix("alle", "eigen")["include"]:
            erwartet = bau.CONTAINER_LINUX if e["system"] == "linux" else ""
            self.assertEqual(e["container"], erwartet, e["variante"])
        # Die Messraeder brauchen den Container nicht.
        for e in bau.matrix("alle", "prism")["include"]:
            self.assertEqual(e["container"], "", e["variante"])

    def test_vulkan_nur_in_cpu_varianten_des_eigenen_baus(self):
        with mock.patch.object(bau, "VULKAN_IN_CPU", True):
            gewollt = {e["variante"]: e["vulkan"]
                       for e in bau.matrix("alle", "eigen")["include"]}
            self.assertEqual(gewollt, {"win-cpu": True, "linux-cpu": True, "win-cuda": False,
                                       "linux-cuda": False, "macos-arm64": False})
            # PrismMLs Pakete bringen ihr Vulkan mit: kein SDK noetig.
            self.assertFalse(any(e["vulkan"] for e in bau.matrix("alle", "prism")["include"]))
        with mock.patch.object(bau, "VULKAN_IN_CPU", False):
            self.assertFalse(any(e["vulkan"] for e in bau.matrix("alle", "eigen")["include"]))
            self.assertNotIn("-DGGML_VULKAN=ON", bau.cmake_argumente("linux-cpu"))

    def _archiv(self, variante):
        os.makedirs(os.path.join(self.tmp, "dist"))
        pfad = os.path.join(self.tmp, "dist", bau.paket_name(variante))
        with zipfile.ZipFile(pfad, "w") as z:
            z.writestr("llama-server.exe", b"exe")
            z.writestr("llama.dll", b"dll")
        return pfad

    def test_startprobe_aus_dem_ausgepackten_archiv(self):
        paket = self._archiv("win-cpu")
        ordner = os.path.join(self.tmp, "probe")
        aufrufe = []

        def ausfuehren(befehl, **kw):
            aufrufe.append(befehl)
            self.assertTrue(os.path.isfile(os.path.join(ordner, "llama.dll")))
            return mock.Mock(returncode=0, stderr="", stdout="version: 0.7.0-dev (build 12397, commit 30256a2)\n"
                                                  "built with MSVC for Windows AMD64\n")
        zeile = bau.startprobe(paket, ordner, ausfuehren=ausfuehren)
        self.assertEqual(aufrufe, [[os.path.join(ordner, "llama-server.exe"), "--version"]])
        self.assertIn("build 12397, commit 30256a2", zeile)

    def test_startprobe_mit_fremdem_stand_scheitert(self):
        paket = self._archiv("win-cpu")
        for ausgabe in ("version: 0 (build 0, commit unknown)\n", ""):
            with self.assertRaises(RuntimeError):
                bau.startprobe(paket, os.path.join(self.tmp, "p%d" % len(ausgabe)),
                               ausfuehren=lambda b, **kw: mock.Mock(returncode=0, stdout=ausgabe, stderr=""))
        with self.assertRaises(RuntimeError):
            bau.startprobe(paket, os.path.join(self.tmp, "rc"), ausfuehren=lambda b, **kw: mock.Mock(
                returncode=1, stderr="", stdout="version: 0.7.0-dev (build 12397, commit 30256a2)\n"))

    def test_packen_erst_nach_der_strukturpruefung(self):
        schritte = []
        with mock.patch.object(bau, "strukturen_pruefen", return_value=["llama_foo fehlt"]), \
                mock.patch.object(bau, "bauen", side_effect=lambda *a: schritte.append("bauen")):
            rc = bau.main(["--packen", "--variante", "win-cpu", "--bau", self.tmp, "--aus", "d"])
        self.assertEqual(rc, 1)
        self.assertEqual(schritte, [])
        with mock.patch.object(bau, "strukturen_pruefen", return_value=[]), \
                mock.patch.object(bau, "quelle_vorbereiten",
                                  side_effect=lambda z: schritte.append("patchen") or z), \
                mock.patch.object(bau, "bauordner_abgleichen",
                                  side_effect=lambda b: schritte.append("abgleichen")), \
                mock.patch.object(bau, "bauen", side_effect=lambda *a: schritte.append("bauen")), \
                mock.patch.object(bau, "packen",
                                  side_effect=lambda *a: schritte.append("packen") or ("a", "r")):
            rc = bau.main(["--packen", "--variante", "win-cpu", "--bau", self.tmp, "--aus", "d"])
        self.assertEqual(rc, 0)
        self.assertEqual(schritte, ["patchen", "abgleichen", "bauen", "packen"])

    def test_packen_braucht_variante_bau_und_aus(self):
        for fehlt in (["--bau", "b", "--aus", "d"], ["--variante", "win-cpu", "--aus", "d"],
                      ["--variante", "win-cpu", "--bau", "b"]):
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                bau.main(["--packen"] + fehlt)


if __name__ == "__main__":
    unittest.main()
