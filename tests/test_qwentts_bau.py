"""
tests/test_qwentts_bau.py -- das Bauskript fuer tts-server (qwentts/bau.py).

Gebaut wird hier NICHTS: CMake, Compiler und CUDA fehlen in der Suite. Geprueft
werden die Namen (der Vertrag mit Remi AI), die Argumente fuer CMake, der
Quellstand im Repo und das Packen aus einem nachgestellten Bauordner -- also
genau das, was beim Nutzer ankommt.
"""
import hashlib
import json
import os
import tarfile
import tempfile
import unittest
import zipfile

from tests import bau, WURZEL

MSVC = ("msvcp140.dll", "vcomp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")


def _schreiben(pfad: str, inhalt: bytes = b"x") -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb") as f:
        f.write(inhalt)


def _quelle(wurzel: str) -> str:
    """Ein Quellbaum mit den vier Lizenzen, wie qwentts.cpp ihn hat."""
    quelle = os.path.join(wurzel, "quelle")
    _schreiben(os.path.join(quelle, "LICENSE"), b"MIT qwentts")
    _schreiben(os.path.join(quelle, "ggml", "LICENSE"), b"MIT ggml")
    _schreiben(os.path.join(quelle, "vendor", "cpp-httplib", "LICENSE"), b"MIT httplib")
    _schreiben(os.path.join(quelle, "vendor", "yyjson", "yyjson.h"),
               b"/*====\n Copyright (c) 2020 YaoYuan\n MIT\n====*/\n#ifndef YYJSON_H\n")
    return quelle


def _bauordner(wurzel: str, windows: bool, msvc=MSVC, mit_server=True) -> str:
    bau_ordner = os.path.join(wurzel, "bau")
    endung = ".exe" if windows else ""
    if mit_server:
        _schreiben(os.path.join(bau_ordner, "tts-server" + endung))
    _schreiben(os.path.join(bau_ordner, "qwen-tts" + endung))
    for name in (("ggml.dll", "ggml-base.dll", "ggml-cuda.dll") if windows
                 else ("libggml.so", "libggml-base.so")):
        _schreiben(os.path.join(bau_ordner, name))
    # Was nicht ins Paket gehoert: Zwischenstaende von CMake.
    _schreiben(os.path.join(bau_ordner, "CMakeCache.txt"))
    _schreiben(os.path.join(bau_ordner, "CMakeFiles", "x.obj"))
    if windows:
        for name in msvc:
            _schreiben(os.path.join(bau_ordner, name))
    return bau_ordner


def _namen(paket: str) -> set:
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            return set(z.namelist())
    with tarfile.open(paket, "r:gz") as tf:
        return set(tf.getnames())


def _lesen(paket: str, name: str) -> bytes:
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            return z.read(name)
    with tarfile.open(paket, "r:gz") as tf:
        datei = tf.extractfile(name)
        assert datei is not None
        return datei.read()


class TestVertrag(unittest.TestCase):
    """Die Namen, die Remi AI (install/modelle.py) woertlich erwartet."""

    def test_stand(self):
        self.assertEqual(bau.QUELLE_COMMIT, "2edb35f87b709a070b2d5379f77e5c52a1daa585")
        self.assertEqual(bau.GGML_COMMIT, "ef4555b7aede4467a5de803b103615e0a5f30dd8")

    def test_paketname_je_variante(self):
        self.assertEqual(bau.paket_name("win-cpu-x64"), "qwentts-2edb35f-win-cpu-x64.zip")
        self.assertEqual(bau.paket_name("win-cuda12-x64"),
                         "qwentts-2edb35f-win-cuda12-x64.zip")
        self.assertEqual(bau.paket_name("linux-cuda12-x64"),
                         "qwentts-2edb35f-linux-cuda12-x64.tar.gz")
        self.assertEqual(bau.paket_name("macos-arm64"), "qwentts-2edb35f-macos-arm64.tar.gz")

    def test_tag_je_system(self):
        self.assertEqual(bau.tag("win-cuda12-x64"), "qwentts-2edb35f-windows")
        self.assertEqual(bau.tag("win-cpu-x64"), "qwentts-2edb35f-windows")
        self.assertEqual(bau.tag("linux-cpu-x64"), "qwentts-2edb35f-linux")
        self.assertEqual(bau.tag("macos-arm64"), "qwentts-2edb35f-macos")
        self.assertEqual(bau.tag("linux"), "qwentts-2edb35f-linux")

    def test_fuenf_varianten(self):
        self.assertEqual(set(bau.VARIANTEN),
                         {"win-cuda12-x64", "win-cpu-x64", "linux-cuda12-x64",
                          "linux-cpu-x64", "macos-arm64"})

    def test_unbekannte_variante_wirft(self):
        for falsch in ("win-vulkan-x64", "freebsd"):
            with self.assertRaises(ValueError):
                bau.tag(falsch)


class TestMatrix(unittest.TestCase):
    def test_ein_system(self):
        self.assertEqual(bau.matrix("windows"),
                         {"include": [{"variante": "win-cuda12-x64", "system": "windows"},
                                      {"variante": "win-cpu-x64", "system": "windows"}]})
        self.assertEqual([m["variante"] for m in bau.matrix("macos")["include"]],
                         ["macos-arm64"])

    def test_alle(self):
        self.assertEqual(sorted(m["variante"] for m in bau.matrix("alle")["include"]),
                         sorted(bau.VARIANTEN))

    def test_unbekannt_wirft(self):
        with self.assertRaises(ValueError):
            bau.matrix("solaris")


class TestQuelle(unittest.TestCase):
    """qwentts/quelle/ ist der Stand, den das Skript nennt -- unveraendert."""

    QUELLE = os.path.join(WURZEL, "qwentts", "quelle")

    def test_lizenzen_und_bauteile_da(self):
        for teile in [t for _, t in bau.LIZENZEN] + [("vendor", "yyjson", "yyjson.h"),
                                                     ("CMakeLists.txt",),
                                                     ("tools", "tts-server.cpp"),
                                                     ("ggml", "CMakeLists.txt")]:
            self.assertTrue(os.path.isfile(os.path.join(self.QUELLE, *teile)), teile)

    def test_submodul_zeigt_auf_den_ggml_stand(self):
        # .gitmodules nennt den Fork; der Commit steht in bau.GGML_COMMIT.
        with open(os.path.join(self.QUELLE, ".gitmodules"), encoding="utf-8") as f:
            self.assertIn(bau.GGML_URL, f.read())

    def test_kein_crlf_in_quelltexten(self):
        # Windows-Falle: git archive mit core.autocrlf=true schreibt CRLF.
        for teile in (("src", "tts-server.h"), ("CMakeLists.txt",),
                      ("ggml", "src", "ggml.c")):
            with open(os.path.join(self.QUELLE, *teile), "rb") as f:
                self.assertNotIn(b"\r\n", f.read(), teile)


class TestCmake(unittest.TestCase):
    ARCHITEKTUREN = "-DCMAKE_CUDA_ARCHITECTURES=61-real;75-virtual;80-virtual;86-real;89-real;120a-real"

    def test_cuda_varianten_bauen_cuda_mit_fester_architekturliste(self):
        for variante in ("win-cuda12-x64", "linux-cuda12-x64"):
            argumente = bau.cmake_argumente(variante)
            self.assertIn("-DGGML_CUDA=ON", argumente, variante)
            self.assertIn(self.ARCHITEKTUREN, argumente, variante)

    def test_cpu_varianten_ohne_cuda(self):
        for variante in ("win-cpu-x64", "linux-cpu-x64"):
            self.assertFalse([a for a in bau.cmake_argumente(variante) if "GGML_CUDA" in a],
                             variante)

    def test_mac_baut_metal(self):
        self.assertIn("-DGGML_METAL=ON", bau.cmake_argumente("macos-arm64"))

    def test_mac_zielt_auf_macos_14_unabhaengig_vom_runner(self):
        # Ohne festes Ziel nimmt CMake die Version der Baumaschine: auf
        # macos-26 liefe das Paket erst ab macOS 26.
        argumente = bau.cmake_argumente("macos-arm64")
        self.assertIn("-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0", argumente)
        self.assertIn("-DCMAKE_OSX_ARCHITECTURES=arm64", argumente)
        for variante in ("win-cpu-x64", "linux-cpu-x64"):
            self.assertFalse([a for a in bau.cmake_argumente(variante) if "CMAKE_OSX" in a])

    def test_nie_die_geteilte_bibliothek(self):
        for variante in bau.VARIANTEN:
            self.assertFalse([a for a in bau.cmake_argumente(variante) if "QWEN_SHARED" in a],
                             variante)

    def test_linux_und_mac_finden_ihre_bibliotheken_daneben(self):
        # Ohne das zeigt die RPATH auf den Bauordner der CI.
        for variante, ort in (("linux-cpu-x64", "$ORIGIN"), ("linux-cuda12-x64", "$ORIGIN"),
                              ("macos-arm64", "@loader_path")):
            argumente = bau.cmake_argumente(variante)
            self.assertIn("-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON", argumente, variante)
            self.assertIn("-DCMAKE_INSTALL_RPATH=" + ort, argumente, variante)
        for variante in ("win-cpu-x64", "win-cuda12-x64"):
            self.assertFalse([a for a in bau.cmake_argumente(variante) if "RPATH" in a],
                             variante)

    def test_unbekannte_variante_wirft(self):
        with self.assertRaises(ValueError):
            bau.cmake_argumente("win-vulkan-x64")


class TestPacken(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wurzel = self._tmp.name
        self.quelle = _quelle(self.wurzel)
        self.ziel = os.path.join(self.wurzel, "dist")

    def test_paket_enthaelt_programm_lizenzen_hinweis_und_manifest(self):
        for variante, windows in (("linux-cpu-x64", False), ("win-cuda12-x64", True)):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, variante), windows)
                paket = bau.packen(bau_ordner, self.quelle, variante, self.ziel)
                namen = _namen(paket)
                endung = ".exe" if windows else ""
                for erwartet in ("tts-server" + endung, "qwen-tts" + endung,
                                 "LICENSE-qwentts.cpp", "LICENSE-ggml",
                                 "LICENSE-cpp-httplib", "LICENSE-yyjson",
                                 "HINWEIS.txt", ".manifest.json"):
                    self.assertIn(erwartet, namen)
                self.assertTrue([n for n in namen if "ggml" in n and not n.startswith("LICENSE")])
                self.assertNotIn("CMakeCache.txt", namen)
                self.assertFalse([n for n in namen if n.startswith("CMakeFiles")])
                hinweis = _lesen(paket, "HINWEIS.txt").decode("utf-8")
                self.assertIn("github.com/ServeurpersoCom/qwentts.cpp @ " + bau.QUELLE_COMMIT,
                              hinweis)
                self.assertIn("github.com/ServeurpersoCom/ggml @ " + bau.GGML_COMMIT, hinweis)
                self.assertNotIn("faster-qwen3-tts", hinweis)   # keine unbelegte Herkunft
                self.assertIn("github.com/Ise-Kaey/Remi-AI-Services", hinweis)
                self.assertIn(b"YaoYuan", _lesen(paket, "LICENSE-yyjson"))
                self.assertNotIn(b"#ifndef", _lesen(paket, "LICENSE-yyjson"))

    def test_manifest_traegt_groesse_und_pruefsumme(self):
        bau_ordner = _bauordner(self.wurzel, False)
        paket = bau.packen(bau_ordner, self.quelle, "linux-cpu-x64", self.ziel)
        manifest = json.loads(_lesen(paket, ".manifest.json"))
        self.assertEqual(manifest["tts-server"]["groesse"], 1)
        self.assertEqual(manifest["tts-server"]["sha256"], hashlib.sha256(b"x").hexdigest())
        self.assertEqual(manifest["_build"], bau.QUELLE_COMMIT)
        self.assertNotIn(".manifest.json", manifest)

    def test_paket_ist_flach(self):
        bau_ordner = _bauordner(self.wurzel, False)
        paket = bau.packen(bau_ordner, self.quelle, "linux-cpu-x64", self.ziel)
        self.assertFalse([n for n in _namen(paket) if "/" in n or "\\" in n])

    def test_windows_paket_bringt_die_msvc_laufzeit(self):
        bau_ordner = _bauordner(self.wurzel, True)
        paket = bau.packen(bau_ordner, self.quelle, "win-cpu-x64", self.ziel)
        for name in MSVC:
            self.assertIn(name, _namen(paket))

    def test_windows_ohne_msvc_laufzeit_kein_paket(self):
        bau_ordner = _bauordner(self.wurzel, True, msvc=MSVC[:3])
        with self.assertRaises(RuntimeError):
            bau.packen(bau_ordner, self.quelle, "win-cpu-x64", self.ziel)

    def test_ohne_tts_server_kein_paket(self):
        bau_ordner = _bauordner(self.wurzel, False, mit_server=False)
        with self.assertRaises(RuntimeError):
            bau.packen(bau_ordner, self.quelle, "linux-cpu-x64", self.ziel)

    def test_beschreibung_neben_dem_paket(self):
        bau_ordner = _bauordner(self.wurzel, False)
        paket = bau.packen(bau_ordner, self.quelle, "linux-cuda12-x64", self.ziel)
        self.assertEqual(os.path.basename(paket), "qwentts-2edb35f-linux-cuda12-x64.tar.gz")
        with open(bau.beipack_pfad(paket), encoding="utf-8") as f:
            beipack = json.load(f)
        with open(paket, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(beipack["sha256"], sha)
        self.assertEqual(beipack["groesse"], os.path.getsize(paket))
        self.assertEqual(beipack["archiv"], os.path.basename(paket))
        self.assertEqual(beipack["variante"], "linux-cuda12-x64")
        self.assertEqual(beipack["build"], bau.QUELLE_COMMIT)
        self.assertTrue(bau.beipack_pfad(paket).endswith(
            "qwentts-2edb35f-linux-cuda12-x64.json"))

    def test_versionierte_bibliotheken_bleiben_verweise(self):
        # ggml setzt SOVERSION: libggml-base.so -> .so.0 -> .so.0.9.4. Als
        # Kopien laege die CUDA-Bibliothek dreimal im Paket.
        bau_ordner = _bauordner(self.wurzel, False)
        echt = os.path.join(bau_ordner, "libggml-cuda.so.0.9.4")
        _schreiben(echt, b"cuda")
        try:
            os.symlink("libggml-cuda.so.0.9.4", os.path.join(bau_ordner, "libggml-cuda.so.0"))
            os.symlink("libggml-cuda.so.0", os.path.join(bau_ordner, "libggml-cuda.so"))
        except (OSError, NotImplementedError) as e:
            self.skipTest("keine Verweise auf diesem System: %s" % e)
        paket = bau.packen(bau_ordner, self.quelle, "linux-cuda12-x64", self.ziel)
        with tarfile.open(paket, "r:gz") as tf:
            self.assertTrue(tf.getmember("libggml-cuda.so").issym())
            self.assertEqual(tf.getmember("libggml-cuda.so").linkname, "libggml-cuda.so.0")
            self.assertTrue(tf.getmember("libggml-cuda.so.0").issym())
            self.assertTrue(tf.getmember("libggml-cuda.so.0.9.4").isfile())

    def test_installieren_packt_in_den_zielordner(self):
        for variante, windows in (("linux-cpu-x64", False), ("win-cpu-x64", True)):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, variante), windows)
                paket = bau.packen(bau_ordner, self.quelle, variante, self.ziel)
                ziel = os.path.join(self.wurzel, "installiert", variante)
                bau.installieren(paket, ziel)
                endung = ".exe" if windows else ""
                self.assertTrue(os.path.isfile(os.path.join(ziel, "tts-server" + endung)))


class TestKommandozeile(unittest.TestCase):
    def test_matrix_als_json(self):
        import contextlib
        import io
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            self.assertEqual(bau.main(["--matrix", "linux"]), 0)
        self.assertEqual(json.loads(aus.getvalue()), bau.matrix("linux"))

    def test_tag_fuer_den_workflow(self):
        # Der Workflow fragt den Tag ab, statt ihn ein zweites Mal zu schreiben.
        import contextlib
        import io
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            self.assertEqual(bau.main(["--tag", "macos"]), 0)
        self.assertEqual(aus.getvalue(), "qwentts-2edb35f-macos\n")


if __name__ == "__main__":
    unittest.main()
