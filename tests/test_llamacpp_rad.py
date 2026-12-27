"""
tests/test_llamacpp_rad.py -- das llama-cpp-python-Rad (llamacpp/rad.py) und
was bau.py hineinlegt.

Hintergrund der Unversehrtheitspruefung: die Upstream-Metal-Raeder 0.3.29 und
0.3.31--0.3.35 sind mit falschen CRC-32 veroeffentlicht; pip bricht beim
Entpacken ab. Ein kaputtes Rad darf den Bau nie verlassen -- deshalb hier die
Gegenproben: kippendes Byte, falsche RECORD-Summe, Symlink.
"""
import base64
import hashlib
import json
import os
import stat
import tempfile
import unittest
import zipfile
from unittest import mock

from tests import _laden

rad = _laden("llamacpp_rad", "llamacpp", "rad.py")
bau = _laden("llamacpp_bau_r", "llamacpp", "bau.py")

VERSION = "0.3.38+prism.b12397.30256a2.cpu.b1"


def _datei(ordner: str, name: str, inhalt: bytes) -> str:
    pfad = os.path.join(ordner, name)
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb") as f:
        f.write(inhalt)
    return pfad


class _Ordner(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name


class TestMetadata(unittest.TestCase):
    def test_metadata_bringt_die_abhaengigkeiten(self):
        text = rad.metadata(VERSION, cuda=False)
        for zeile in ("Metadata-Version: 2.1", "Name: llama_cpp_python",
                      "Version: " + VERSION, "Requires-Python: >=3.8",
                      "Requires-Dist: typing-extensions>=4.5.0",
                      "Requires-Dist: numpy>=1.20.0",
                      "Requires-Dist: diskcache>=5.6.1",
                      "Requires-Dist: jinja2>=2.11.3", "License: MIT"):
            self.assertIn(zeile, text.splitlines())
        self.assertNotIn("nvidia", text)
        self.assertNotIn("Provides-Extra", text)

    def test_cuda_laufzeit_nur_als_extra(self):
        text = rad.metadata("0.3.38+prism.b12397.30256a2.cu128.b1", cuda=True)
        zeilen = text.splitlines()
        self.assertIn("Provides-Extra: cuda", zeilen)
        self.assertIn('Requires-Dist: nvidia-cuda-runtime-cu12; extra == "cuda"', zeilen)
        self.assertIn('Requires-Dist: nvidia-cublas-cu12; extra == "cuda"', zeilen)
        # Pflicht bleibt nur, was jedes Rad braucht
        pflicht = [z for z in zeilen if z.startswith("Requires-Dist:") and "extra ==" not in z]
        self.assertEqual(len(pflicht), 4)

    def test_wheel_datei_ist_plattformrad(self):
        text = rad.wheel_datei("win_amd64")
        self.assertIn("Wheel-Version: 1.0", text.splitlines())
        self.assertIn("Root-Is-Purelib: false", text.splitlines())
        self.assertIn("Tag: py3-none-win_amd64", text.splitlines())

    def test_record_mit_urlsicherer_summe_ohne_gleichheitszeichen(self):
        inhalt = b"abc"
        summe = base64.urlsafe_b64encode(hashlib.sha256(inhalt).digest()).rstrip(b"=").decode()
        text = rad.record([("llama_cpp/a.py", inhalt), ("x.dist-info/RECORD", None)])
        self.assertEqual(text.splitlines(),
                         ["llama_cpp/a.py,sha256=%s,3" % summe, "x.dist-info/RECORD,,"])


class TestSchreiben(_Ordner):
    def _rad(self, plattform="win_amd64", version=VERSION):
        a = _datei(self.tmp, "q/__init__.py", b"__version__ = 'x'\n")
        dll = _datei(self.tmp, "q/llama.dll", b"MZ" + bytes(range(256)) * 40)
        ziel = os.path.join(self.tmp, "aus")
        os.makedirs(ziel, exist_ok=True)
        return rad.schreiben(ziel, "llama_cpp_python", version, plattform,
                             [(a, "llama_cpp/__init__.py"), (dll, "llama_cpp/lib/llama.dll")],
                             cuda=False)

    def test_geschriebenes_rad_ist_heil(self):
        pfad = self._rad()
        self.assertEqual(rad.pruefen(pfad), [])
        self.assertEqual(os.path.basename(pfad),
                         "llama_cpp_python-%s-py3-none-win_amd64.whl" % VERSION)
        with zipfile.ZipFile(pfad) as z:
            namen = z.namelist()
        info = "llama_cpp_python-%s.dist-info/" % VERSION
        for name in ("llama_cpp/__init__.py", "llama_cpp/lib/llama.dll", info + "METADATA",
                     info + "WHEEL", info + "RECORD"):
            self.assertIn(name, namen)
        self.assertEqual(namen[-1], info + "RECORD")

    def test_gleiche_eingabe_gleiches_rad(self):
        erstes = self._rad()
        with open(erstes, "rb") as f:
            vorher = f.read()
        os.remove(erstes)
        with open(self._rad(), "rb") as f:
            self.assertEqual(f.read(), vorher)

    def _umschreiben(self, pfad, aendern):
        """Das Rad Eintrag fuer Eintrag neu schreiben; ``aendern(info, daten)``
        gibt (info, daten) zurueck."""
        neu = pfad + ".neu"
        with zipfile.ZipFile(pfad) as alt, zipfile.ZipFile(neu, "w", zipfile.ZIP_DEFLATED) as z:
            for info in alt.infolist():
                info2, daten = aendern(info, alt.read(info))
                z.writestr(info2, daten)
        os.replace(neu, pfad)

    def test_kaputte_crc_wird_gefunden(self):
        pfad = self._rad()
        with zipfile.ZipFile(pfad) as z:
            info = z.getinfo("llama_cpp/lib/llama.dll")
            anfang = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
        with open(pfad, "r+b") as f:
            # ein Byte mitten im komprimierten Datenteil kippen, Kopf unberuehrt
            f.seek(anfang + info.compress_size // 2)
            byte = f.read(1)
            f.seek(-1, os.SEEK_CUR)
            f.write(bytes([byte[0] ^ 0xFF]))
        funde = rad.pruefen(pfad)
        self.assertTrue(funde)
        self.assertTrue(any("llama_cpp/lib/llama.dll" in f for f in funde), funde)

    def test_falsche_record_summe_wird_gefunden(self):
        pfad = self._rad()

        def aendern(info, daten):
            if info.filename == "llama_cpp/__init__.py":
                return info, daten + b"# veraendert\n"
            return info, daten
        self._umschreiben(pfad, aendern)
        funde = rad.pruefen(pfad)
        self.assertTrue(any("RECORD" in f and "llama_cpp/__init__.py" in f for f in funde), funde)

    def test_fehlender_record_eintrag_wird_gefunden(self):
        pfad = self._rad()
        with zipfile.ZipFile(pfad, "a") as z:
            z.writestr("llama_cpp/fremd.py", b"x")
        self.assertTrue(any("llama_cpp/fremd.py" in f for f in rad.pruefen(pfad)))

    def test_symlink_im_rad_wird_gefunden(self):
        pfad = self._rad()

        def aendern(info, daten):
            if info.filename == "llama_cpp/lib/llama.dll":
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            return info, daten
        self._umschreiben(pfad, aendern)
        self.assertTrue(any("Symlink" in f for f in rad.pruefen(pfad)))

    def test_name_passt_nicht_zur_metadata(self):
        pfad = self._rad()
        falsch = pfad.replace(VERSION, VERSION.replace("cpu", "cu128"))
        os.rename(pfad, falsch)
        self.assertTrue(any("Name" in f or "Version" in f for f in rad.pruefen(falsch)))

    def test_kein_zip_ist_ein_fund(self):
        pfad = os.path.join(self.tmp, "llama_cpp_python-%s-py3-none-win_amd64.whl" % VERSION)
        with open(pfad, "wb") as f:
            f.write(b"kein zip")
        self.assertTrue(rad.pruefen(pfad))


class TestLibDateien(_Ordner):
    def _anlegen(self, *namen):
        for name in namen:
            _datei(self.tmp, name, name.encode())

    def test_lib_dateien_windows(self):
        self._anlegen("llama.dll", "ggml-base.dll", "ggml-cpu-x64.dll", "mtmd.dll",
                      "llama-server.exe", "msvcp140.dll", "test-foo.exe",
                      "llama-common.dll", "llama-server-impl.dll", "ggml-rpc-server.exe")
        self.assertEqual(sorted(bau.lib_dateien(self.tmp, "win-cpu")),
                         ["ggml-base.dll", "ggml-cpu-x64.dll", "llama.dll", "msvcp140.dll",
                          "mtmd.dll"])

    def test_windows_openmp_laufzeit_kommt_mit(self):
        # PrismMLs win-cpu baut mit clang und GGML_OPENMP: ggml-base und jede
        # CPU-Variante brauchen libomp.dll. Fehlt sie, laedt auf einem
        # sauberen Windows kein CPU-Backend (Review-Befund K1).
        self._anlegen("llama.dll", "ggml-base.dll", "libomp.dll", "LICENSE-LLVM-OpenMP")
        self.assertIn("libomp.dll", bau.lib_dateien(self.tmp, "win-cpu"))

    def test_lib_dateien_linux_unter_soname(self):
        # Kopien statt Links (wie nach einem Auspacken ohne Links): der Name
        # entscheidet.
        self._anlegen("libllama.so", "libllama.so.0", "libllama.so.0.0.12397",
                      "libggml.so", "libggml.so.0", "libggml.so.0.9.4",
                      "libggml-cpu-haswell.so", "libmtmd.so.0", "libmtmd.so.0.0.12397",
                      "libgomp.so.1", "llama-server", "libllama-common.so.0")
        self.assertEqual(sorted(bau.lib_dateien(self.tmp, "linux-cpu")),
                         ["libggml-cpu-haswell.so", "libggml.so.0", "libgomp.so.1",
                          "libllama.so.0", "libmtmd.so.0"])

    def test_lib_dateien_macos(self):
        self._anlegen("libllama.dylib", "libllama.0.dylib", "libllama.0.0.12397.dylib",
                      "libggml.dylib", "libggml.0.dylib", "libggml.0.9.4.dylib",
                      "libggml-metal.0.dylib", "llama-server")
        self.assertEqual(sorted(bau.lib_dateien(self.tmp, "macos-arm64")),
                         ["libggml-metal.0.dylib", "libggml.0.dylib", "libllama.0.dylib"])

    @unittest.skipUnless(hasattr(os, "symlink"), "kein symlink")
    def test_linux_links_werden_echte_dateien(self):
        _datei(self.tmp, "libggml.so.0.9.4", b"ELF-ggml")
        try:
            os.symlink("libggml.so.0.9.4", os.path.join(self.tmp, "libggml.so.0"))
        except OSError:
            self.skipTest("symlink braucht hier Rechte")
        paare = dict((n, p) for p, n in bau.lib_paare(self.tmp, "linux-cpu"))
        self.assertEqual(list(paare), ["libggml.so.0"])
        self.assertFalse(os.path.islink(paare["libggml.so.0"]))


class TestPrismPakete(unittest.TestCase):
    def test_prism_pakete_wie_in_remi(self):
        # dieselben Werte wie Remis install/modelle.py:LLAMA_PAKETE
        self.assertEqual(bau.PRISM_PAKETE["win-cuda"],
                         ("bin-win-cuda-12.4-x64.zip",
                          "bdb165beaef64b4361acf64e52e68c5f1d642e20d101aa49a88fcce57fa13151"))
        self.assertEqual(bau.PRISM_PAKETE["linux-cpu"][1],
                         "918384b7242d13d73c4bfc2cdadcca41570443728cb20b6cd8e0bb7fb4ad343e")

    def test_jede_prism_variante_hat_ein_paket(self):
        self.assertEqual(sorted(bau.PRISM_PAKETE), sorted(bau.PRISM_VARIANTEN))
        for archiv, summe in bau.PRISM_PAKETE.values():
            self.assertRegex(summe, r"^[0-9a-f]{64}$")
            self.assertTrue(archiv.endswith((".zip", ".tar.gz")))

    def test_prism_url(self):
        self.assertEqual(bau.prism_url("win-vulkan"),
                         "https://github.com/PrismML-Eng/llama.cpp/releases/download/"
                         "prism-b12397-30256a2/llama-prism-b12397-30256a2-bin-win-vulkan-x64.zip")


class TestPrismLaden(_Ordner):
    def test_falsche_summe_bricht_ab(self):
        def laden(url, ziel):
            with open(ziel, "wb") as f:
                f.write(b"nicht das Paket")
        with mock.patch.object(bau, "_herunterladen", laden):
            with self.assertRaises(RuntimeError):
                bau.prism_laden("win-cpu", self.tmp)

    def test_richtige_summe_packt_flach_aus(self):
        quelle = os.path.join(self.tmp, "q.zip")
        with zipfile.ZipFile(quelle, "w") as z:
            z.writestr("llama.dll", b"MZ")
            z.writestr("ggml-base.dll", b"MZ2")
        with open(quelle, "rb") as f:
            summe = hashlib.sha256(f.read()).hexdigest()

        def laden(url, ziel):
            with open(quelle, "rb") as q, open(ziel, "wb") as f:
                f.write(q.read())
        pakete = dict(bau.PRISM_PAKETE, **{"win-cpu": ("bin-win-cpu-x64.zip", summe)})
        with mock.patch.object(bau, "_herunterladen", laden), \
                mock.patch.object(bau, "PRISM_PAKETE", pakete):
            ordner = bau.prism_laden("win-cpu", os.path.join(self.tmp, "ablage"))
        self.assertEqual(sorted(os.listdir(ordner)), ["ggml-base.dll", "llama.dll"])


class TestRadPacken(_Ordner):
    def test_rad_packen_legt_alles_hinein_und_prueft(self):
        lib = os.path.join(self.tmp, "lib")
        for name in ("llama.dll", "mtmd.dll", "ggml-base.dll", "ggml.dll", "llama-server.exe"):
            _datei(lib, name, b"MZ" + name.encode())
        ziel = os.path.join(self.tmp, "aus")
        with mock.patch.object(bau, "_lauf", side_effect=AssertionError("kein git hier")):
            # bindung_vorbereiten ohne git: Attrappe, die nur kopiert
            def vorbereiten(ordner, patchen=True):
                paket = os.path.join(ordner, "llama_cpp")
                _datei(paket, "__init__.py", b'__version__ = "0.3.38"\n')
                _datei(paket, "llama_cpp.py", b"# bindung\n")
                return paket
            with mock.patch.object(bau, "bindung_vorbereiten", vorbereiten):
                pfad = bau.rad_packen(lib, "win-cpu", "prism", ziel)
        self.assertEqual(os.path.basename(pfad), bau.rad_name("win-cpu", "prism"))
        self.assertEqual(rad.pruefen(pfad), [])
        with zipfile.ZipFile(pfad) as z:
            namen = set(z.namelist())
            init = z.read("llama_cpp/__init__.py").decode()
        for name in ("llama_cpp/lib/llama.dll", "llama_cpp/lib/ggml.dll",
                     "llama_cpp/lib/ggml-base.dll", "llama_cpp/lib/LICENSE-llama-cpp-python",
                     "llama_cpp/lib/LICENSE-llama.cpp", "llama_cpp/lib/HINWEIS.txt"):
            self.assertIn(name, namen)
        self.assertNotIn("llama_cpp/lib/llama-server.exe", namen)
        # die Version des Rads steht auch im Paket
        self.assertIn('__version__ = "%s"' % bau.rad_version("win-cpu", "prism"), init)
        with open(pfad + ".sha256", encoding="utf-8") as f:
            with open(pfad, "rb") as r:
                self.assertEqual(f.read(), "%s  %s\n" % (hashlib.sha256(r.read()).hexdigest(),
                                                         os.path.basename(pfad)))
        with open(pfad[:-len(".whl")] + ".json", encoding="utf-8") as f:
            beipack = json.load(f)
        self.assertEqual(beipack["rad"], os.path.basename(pfad))
        self.assertEqual(beipack["herkunft"], "prism")
        self.assertEqual(beipack["variante"], "win-cpu")

    def test_ohne_llama_oder_mtmd_kein_rad(self):
        # Beide oeffnet die Bindung selbst; ggml kommt ueber libllama.
        for fehlt, da in (("mtmd", "llama.dll"), ("llama", "mtmd.dll")):
            with self.subTest(fehlt=fehlt), self.assertRaisesRegex(RuntimeError, fehlt + " fehlt"):
                self._packen("win-cpu", (da,), lib="lib-" + fehlt)

    def _packen(self, variante, namen, lib="lib"):
        lib = os.path.join(self.tmp, lib)
        for name in namen:
            _datei(lib, name, b"MZ" + name.encode())

        def vorbereiten(ordner, patchen=True):
            paket = os.path.join(ordner, "llama_cpp")
            _datei(paket, "__init__.py", b'__version__ = "0.3.38"\n')
            return paket
        with mock.patch.object(bau, "bindung_vorbereiten", vorbereiten):
            return bau.rad_packen(lib, variante, "prism", os.path.join(self.tmp, "aus"))

    def test_lizenzen_aus_dem_bibliotheksordner_kommen_mit(self):
        pfad = self._packen("win-cpu", ("llama.dll", "mtmd.dll", "ggml-base.dll", "libomp.dll",
                                        "LICENSE-LLVM-OpenMP"))
        with zipfile.ZipFile(pfad) as z:
            namen = set(z.namelist())
        self.assertIn("llama_cpp/lib/libomp.dll", namen)
        self.assertIn("llama_cpp/lib/LICENSE-LLVM-OpenMP", namen)

    def test_cuda_rad_ohne_cuda_backend_ist_kein_rad(self):
        # ggml laedt Backends in Release-Bauten STUMM: ein cu-Rad ohne
        # ggml-cuda rechnete wortlos auf der CPU (Review-Befund W1).
        with self.assertRaises(RuntimeError):
            self._packen("win-cuda", ("llama.dll", "mtmd.dll", "ggml-base.dll", "ggml-cpu-x64.dll"))
        self.assertTrue(self._packen("win-cuda", ("llama.dll", "mtmd.dll", "ggml-cuda.dll")))

    def test_vulkan_rad_ohne_vulkan_backend_ist_kein_rad(self):
        with self.assertRaises(RuntimeError):
            self._packen("win-vulkan", ("llama.dll", "mtmd.dll", "ggml-base.dll"))


if __name__ == "__main__":
    unittest.main()
