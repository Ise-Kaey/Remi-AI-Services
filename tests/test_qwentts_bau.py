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


CPU_VARIANTEN = ("x64", "sse42", "haswell", "alderlake", "skylakex")


def _bauordner(wurzel: str, windows: bool, msvc=MSVC, mit_server=True,
               cpu=CPU_VARIANTEN, gomp=True, mac=False, vulkan=True) -> str:
    """Ein Bauordner, wie ihn ein Lauf mit GGML_BACKEND_DL und
    GGML_CPU_ALL_VARIANTS hinterlaesst; unter Linux mit libgomp daneben."""
    bau_ordner = os.path.join(wurzel, "bau")
    endung = ".exe" if windows else ""
    if mit_server:
        _schreiben(os.path.join(bau_ordner, "tts-server" + endung))
    _schreiben(os.path.join(bau_ordner, "qwen-tts" + endung))
    if windows:
        namen = ["ggml.dll", "ggml-base.dll", "ggml-cuda.dll"]
        namen += ["ggml-cpu-%s.dll" % v for v in cpu]
        namen += ["ggml-vulkan.dll"] if vulkan else []
    elif mac:
        namen = ["libggml.dylib", "libggml-base.dylib", "libggml-cpu.dylib",
                 "libggml-metal.dylib"]
    else:
        namen = ["libggml.so", "libggml-base.so"]
        namen += ["libggml-cpu-%s.so" % v for v in cpu]
        namen += ["libggml-vulkan.so"] if vulkan else []
        if gomp:
            namen += ["libgomp.so.1", "LICENSE-libgomp"]
    for name in namen:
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
        self.assertEqual(bau.paket_name("win-cpu-x64"), "qwentts-2edb35f-b3-win-cpu-x64.zip")
        self.assertEqual(bau.paket_name("win-cuda12-x64"),
                         "qwentts-2edb35f-b3-win-cuda12-x64.zip")
        self.assertEqual(bau.paket_name("linux-cuda12-x64"),
                         "qwentts-2edb35f-b3-linux-cuda12-x64.tar.gz")
        self.assertEqual(bau.paket_name("macos-arm64"), "qwentts-2edb35f-b3-macos-arm64.tar.gz")

    def test_tag_je_system(self):
        self.assertEqual(bau.tag("win-cuda12-x64"), "qwentts-2edb35f-b3-windows")
        self.assertEqual(bau.tag("win-cpu-x64"), "qwentts-2edb35f-b3-windows")
        self.assertEqual(bau.tag("linux-cpu-x64"), "qwentts-2edb35f-b3-linux")
        self.assertEqual(bau.tag("macos-arm64"), "qwentts-2edb35f-b3-macos")
        self.assertEqual(bau.tag("linux"), "qwentts-2edb35f-b3-linux")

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
                         {"include": [{"variante": "win-cuda12-x64", "system": "windows",
                                       "vulkan": False},
                                      {"variante": "win-cpu-x64", "system": "windows",
                                       "vulkan": True}]})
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

    def test_cpu_varianten_bringen_vulkan_mit(self):
        # b3 (20.12.2026): wie VULKAN_IN_CPU im llama-Bau -- eine AMD- oder
        # Intel-Grafik rechnet, ohne Treiber laedt das Backend nicht.
        for variante in ("win-cpu-x64", "linux-cpu-x64"):
            self.assertIn("-DGGML_VULKAN=ON", bau.cmake_argumente(variante), variante)
        for variante in ("win-cuda12-x64", "linux-cuda12-x64", "macos-arm64"):
            self.assertFalse([a for a in bau.cmake_argumente(variante) if "VULKAN" in a],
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

    def test_nie_fuer_den_prozessor_der_baumaschine(self):
        # GGML_NATIVE=ON (die Vorgabe) schnitt b1 auf den Runner zu: unter
        # Linux mit AVX-512 -- "Illegal instruction" auf einem i5-13600KF,
        # der keins hat (03.12.2026).
        for variante in bau.VARIANTEN:
            argumente = bau.cmake_argumente(variante)
            self.assertIn("-DGGML_NATIVE=OFF", argumente, variante)
            self.assertNotIn("-DGGML_NATIVE=ON", argumente, variante)

    def test_x86_bringt_alle_cpu_varianten_mit(self):
        # ggml waehlt beim Start die passende: AVX2/VNNI auf dem i5, AVX-512
        # auf einem Zen 4 -- wie in den Releases von llama.cpp.
        for variante in ("win-cpu-x64", "win-cuda12-x64", "linux-cpu-x64", "linux-cuda12-x64"):
            argumente = bau.cmake_argumente(variante)
            self.assertIn("-DGGML_BACKEND_DL=ON", argumente, variante)
            self.assertIn("-DGGML_CPU_ALL_VARIANTS=ON", argumente, variante)

    def test_mac_bleibt_ohne_ladbare_backends(self):
        # Ohne -mcpu=native zielt Apples clang auf den M1; Metal rechnet.
        argumente = bau.cmake_argumente("macos-arm64")
        self.assertFalse([a for a in argumente if "BACKEND_DL" in a or "ALL_VARIANTS" in a])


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
        self.assertEqual(os.path.basename(paket), "qwentts-2edb35f-b3-linux-cuda12-x64.tar.gz")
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
            "qwentts-2edb35f-b3-linux-cuda12-x64.json"))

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

    def test_alle_cpu_varianten_kommen_ins_paket(self):
        for variante, windows, muster in (("win-cpu-x64", True, "ggml-cpu-%s.dll"),
                                          ("linux-cpu-x64", False, "libggml-cpu-%s.so")):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, variante), windows)
                namen = _namen(bau.packen(bau_ordner, self.quelle, variante, self.ziel))
                for v in CPU_VARIANTEN:
                    self.assertIn(muster % v, namen)

    def test_cpu_paket_ohne_vulkan_kein_paket(self):
        # ggml laedt Backends stumm: ein CPU-Paket ohne ggml-vulkan rechnete
        # auf der AMD-Karte wortlos auf der CPU.
        for variante, windows in (("win-cpu-x64", True), ("linux-cpu-x64", False)):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, "ov-" + variante),
                                        windows, vulkan=False)
                with self.assertRaises(RuntimeError):
                    bau.packen(bau_ordner, self.quelle, variante, self.ziel,
                               needed=lambda pfad: [])

    def test_cuda_paket_braucht_kein_vulkan(self):
        bau_ordner = _bauordner(os.path.join(self.wurzel, "cuda-ov"), True, vulkan=False)
        self.assertTrue(bau.packen(bau_ordner, self.quelle, "win-cuda12-x64", self.ziel))

    def test_x86_ohne_cpu_varianten_kein_paket(self):
        # Fehlen sie, ist der Bau wieder auf eine CPU zugeschnitten -- oder
        # tts-server findet gar keinen CPU-Teil.
        for variante, windows in (("win-cuda12-x64", True), ("linux-cpu-x64", False)):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, variante), windows,
                                        cpu=("haswell",))
                with self.assertRaises(RuntimeError):
                    bau.packen(bau_ordner, self.quelle, variante, self.ziel)

    def test_linux_paket_bringt_libgomp_und_ihre_lizenz(self):
        # Auf einem schlanken Ubuntu Server fehlt libgomp1 (03.12.2026, WSL2).
        bau_ordner = _bauordner(self.wurzel, False)
        namen = _namen(bau.packen(bau_ordner, self.quelle, "linux-cuda12-x64", self.ziel))
        self.assertIn("libgomp.so.1", namen)
        self.assertIn("LICENSE-libgomp", namen)

    def test_linux_ohne_libgomp_kein_paket(self):
        bau_ordner = _bauordner(self.wurzel, False, gomp=False)
        with self.assertRaises(RuntimeError):
            bau.packen(bau_ordner, self.quelle, "linux-cpu-x64", self.ziel)

    def test_mac_paket_ohne_cpu_varianten(self):
        bau_ordner = _bauordner(self.wurzel, False, mac=True)
        namen = _namen(bau.packen(bau_ordner, self.quelle, "macos-arm64", self.ziel))
        self.assertIn("libggml-metal.dylib", namen)
        self.assertNotIn("libgomp.so.1", namen)

    def test_beipack_nennt_die_baunummer(self):
        bau_ordner = _bauordner(self.wurzel, False)
        paket = bau.packen(bau_ordner, self.quelle, "linux-cpu-x64", self.ziel)
        with open(bau.beipack_pfad(paket), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["bau"], 3)

    def test_installieren_packt_in_den_zielordner(self):
        for variante, windows in (("linux-cpu-x64", False), ("win-cpu-x64", True)):
            with self.subTest(variante=variante):
                bau_ordner = _bauordner(os.path.join(self.wurzel, variante), windows)
                paket = bau.packen(bau_ordner, self.quelle, variante, self.ziel)
                ziel = os.path.join(self.wurzel, "installiert", variante)
                bau.installieren(paket, ziel)
                endung = ".exe" if windows else ""
                self.assertTrue(os.path.isfile(os.path.join(ziel, "tts-server" + endung)))


READELF = """
Dynamic section at offset 0x2d0 contains 30 entries:
  Tag        Type                         Name/Value
 0x0000000000000001 (NEEDED)             Shared library: [libggml-base.so.0]
 0x0000000000000001 (NEEDED)             Shared library: [libgomp.so.1]
 0x0000000000000001 (NEEDED)             Shared library: [libstdc++.so.6]
 0x000000000000001d (RUNPATH)            Library runpath: [$ORIGIN]
"""


class TestAbhaengigkeiten(unittest.TestCase):
    """Was ein Linux-Paket ausserhalb seiner selbst braucht. Die Startprobe
    auf dem Runner fand libgomp nicht -- der hat sie vorinstalliert."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ordner = self._tmp.name
        for name in ("tts-server", "libggml-base.so.0", "libgomp.so.1"):
            _schreiben(os.path.join(self.ordner, name))

    def test_liest_needed_aus_readelf(self):
        self.assertEqual(bau.needed_aus(READELF),
                         ["libggml-base.so.0", "libgomp.so.1", "libstdc++.so.6"])

    def test_paket_eigene_und_glibc_sind_erlaubt(self):
        def needed(pfad):
            return ["libggml-base.so.0", "libgomp.so.1", "libc.so.6", "libm.so.6",
                    "libstdc++.so.6", "libgcc_s.so.1", "ld-linux-x86-64.so.2"]
        self.assertEqual(bau.fremde_bibliotheken(self.ordner, "linux-cpu-x64", needed), [])

    def test_fehlt_libgomp_im_paket_ist_sie_fremd(self):
        os.remove(os.path.join(self.ordner, "libgomp.so.1"))
        fremd = bau.fremde_bibliotheken(self.ordner, "linux-cpu-x64",
                                        lambda pfad: ["libgomp.so.1"])
        self.assertIn("libgomp.so.1", [lib for _datei, lib in fremd])

    def test_cuda_laufzeit_nur_fuer_cuda_varianten(self):
        cuda = ["libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12", "libcuda.so.1"]
        self.assertEqual(bau.fremde_bibliotheken(self.ordner, "linux-cuda12-x64",
                                                 lambda pfad: cuda), [])
        self.assertTrue(bau.fremde_bibliotheken(self.ordner, "linux-cpu-x64",
                                                lambda pfad: cuda))

    def test_vulkan_loader_nur_fuer_cpu_varianten(self):
        self.assertEqual(bau.fremde_bibliotheken(self.ordner, "linux-cpu-x64",
                                                 lambda pfad: ["libvulkan.so.1"]), [])
        self.assertTrue(bau.fremde_bibliotheken(self.ordner, "linux-cuda12-x64",
                                                lambda pfad: ["libvulkan.so.1"]))

    def test_packen_bricht_bei_fremder_bibliothek_ab(self):
        tmp = tempfile.mkdtemp(dir=self.ordner)
        quelle = _quelle(tmp)
        bau_ordner = _bauordner(tmp, False)
        with self.assertRaises(RuntimeError):
            # libvulkan ist seit b3 im CPU-Paket erlaubt -- libX11 nie.
            bau.packen(bau_ordner, quelle, "linux-cpu-x64", os.path.join(tmp, "dist"),
                       needed=lambda pfad: ["libX11.so.6"])

    def test_keine_elf_datei_hat_keine_abhaengigkeiten(self):
        self.assertEqual(bau.readelf_needed(os.path.join(self.ordner, "tts-server")), [])


class TestVersionskennung(unittest.TestCase):
    """qwentts.cpp schreibt ``git rev-parse --short HEAD`` aus quelle/ in die
    Programme. quelle/ hat kein eigenes .git -- git stieg in DIESES Repo
    hinauf, und tts-server meldete den Commit von Remi-AI-Services statt
    2edb35f (lokaler Bau b2, 03.12.2026)."""

    def setUp(self):
        import shutil
        import subprocess
        if shutil.which("git") is None:
            self.skipTest("git fehlt")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = self._tmp.name
        self.quelle = os.path.join(self.repo, "qwentts", "quelle")
        os.makedirs(self.quelle)
        _schreiben(os.path.join(self.quelle, "CMakeLists.txt"))
        git = ["git", "-C", self.repo, "-c", "user.name=probe", "-c", "user.email=probe@example.invalid"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "probe"], check=True)

    def _rev_parse(self, env):
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=self.quelle,
                              env=env, capture_output=True, text=True).returncode

    def test_ohne_grenze_findet_git_das_umgebende_repo(self):
        # Gegenprobe: ohne die Grenze gibt es die Falle wirklich.
        self.assertEqual(self._rev_parse(dict(os.environ)), 0)

    def test_bau_umgebung_haelt_git_in_der_quelle(self):
        self.assertNotEqual(self._rev_parse(bau.bau_umgebung(self.quelle)), 0)

    def test_bauen_baut_mit_dieser_umgebung(self):
        from unittest import mock
        aufrufe = []
        with mock.patch.object(bau, "_lauf",
                               side_effect=lambda befehl, **kw: aufrufe.append((befehl, kw))):
            bau.bauen(self.quelle, os.path.join(self.repo, "bau"), "macos-arm64")
        self.assertEqual(len(aufrufe), 2)
        for befehl, kw in aufrufe:
            env = kw.get("env")
            self.assertIsInstance(env, dict, befehl)
            assert isinstance(env, dict)
            self.assertEqual(env.get("GIT_CEILING_DIRECTORIES"),
                             os.path.dirname(os.path.abspath(self.quelle)))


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
        self.assertEqual(aus.getvalue(), "qwentts-2edb35f-b3-macos\n")


if __name__ == "__main__":
    unittest.main()
