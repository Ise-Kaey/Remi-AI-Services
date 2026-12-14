"""
tests/test_postgresql_bau.py -- das Bauskript fuer PostgreSQL (postgresql/bau.py).

Gebaut wird hier NICHTS: Meson und Compiler fehlen in der Suite. Geprueft
werden die Namen (der Vertrag mit Remi AI), die Quelle im Repo, die Schalter
fuer Meson und das Packen aus einem nachgestellten Installationsordner.
"""
import hashlib
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree

from tests import pgbau

SUMME = "441dfae4280cae3e0425e5f876f80559fb0731c140f1aae22b3e5a54d0411bfd"


def _summe(pfad: str) -> str:
    with open(pfad, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestVertrag(unittest.TestCase):
    """Die Namen, die Remi AI woertlich erwartet."""

    def test_stand(self):
        self.assertEqual((pgbau.VERSION, pgbau.BAU), ("18.7", 1))

    def test_paketnamen(self):
        self.assertEqual(pgbau.paket_name("win-x64"), "postgresql-18.7-b1-win-x64.zip")
        self.assertEqual(pgbau.paket_name("linux-x64"), "postgresql-18.7-b1-linux-x64.tar.gz")
        self.assertEqual(pgbau.paket_name("macos-arm64"),
                         "postgresql-18.7-b1-macos-arm64.tar.gz")

    def test_tags(self):
        self.assertEqual(pgbau.tag("win-x64"), "postgresql-18.7-b1-windows")
        self.assertEqual(pgbau.tag("linux-x64"), "postgresql-18.7-b1-linux")
        self.assertEqual(pgbau.tag("macos"), "postgresql-18.7-b1-macos")

    def test_unbekanntes_wirft(self):
        for falsch in ("win-arm64", "freebsd"):
            with self.assertRaises(ValueError):
                pgbau.tag(falsch)
        with self.assertRaises(ValueError):
            pgbau.matrix("solaris")

    def test_matrix_nennt_den_container(self):
        # glibc 2.28 gibt es nur im alten Abbild, nicht auf dem Runner.
        linux = pgbau.matrix("linux")["include"]
        self.assertEqual([z["variante"] for z in linux], ["linux-x64"])
        self.assertIn("manylinux_2_28_x86_64", linux[0]["container"])
        for system in ("windows", "macos"):
            self.assertEqual(pgbau.matrix(system)["include"][0]["container"], "")
        self.assertEqual(sorted(z["variante"] for z in pgbau.matrix("alle")["include"]),
                         sorted(pgbau.VARIANTEN))


class TestQuelle(unittest.TestCase):
    """postgresql/quelle/ ist das Archiv von postgresql.org, unveraendert."""

    def test_archiv_im_repo_ist_das_original(self):
        self.assertEqual(pgbau.QUELLE_SHA256, SUMME)
        self.assertEqual(_summe(pgbau.QUELLE), SUMME)

    def test_falsche_summe_wird_nicht_ausgepackt(self):
        with tempfile.TemporaryDirectory() as tmp:
            fremd = os.path.join(tmp, "fremd.tar.bz2")
            with open(fremd, "wb") as f:
                f.write(b"etwas anderes")
            ziel = os.path.join(tmp, "ziel")
            with self.assertRaisesRegex(RuntimeError, "Pruefsumme"):
                pgbau.quelle_auspacken(ziel, fremd)
            self.assertFalse(os.path.exists(ziel))


class TestMeson(unittest.TestCase):
    def test_keine_zusaetze(self):
        for variante in pgbau.VARIANTEN:
            a = pgbau.meson_argumente(variante, "/z/postgresql")
            for schalter in ("-Dauto_features=disabled", "-Dssl=none", "-Duuid=none",
                             "-Dllvm=disabled", "-Drpath=false", "--buildtype=release",
                             "--wrap-mode=nodownload", "--libdir=lib",
                             "--prefix=/z/postgresql"):
                self.assertIn(schalter, a, variante)

    def test_linux_sucht_neben_sich(self):
        self.assertIn("-Dc_link_args=-Wl,-rpath,$ORIGIN/../lib:$ORIGIN",
                      pgbau.meson_argumente("linux-x64", "/z"))
        for variante in ("win-x64", "macos-arm64"):
            self.assertNotIn("rpath,", " ".join(pgbau.meson_argumente(variante, "/z")))

    def test_mac_ziel(self):
        # Ohne Ziel naehme clang die Version der Baumaschine (macOS 26).
        self.assertEqual(pgbau.bau_umgebung("macos-arm64")["MACOSX_DEPLOYMENT_TARGET"], "14.0")

    def test_git_perl_laesst_schalter_in_ruhe(self):
        # Das Perl aus Git machte aus link /nologo den Pfad
        # C:\\Program Files\\Git\\nologo (LNK1181, 14.12.2026).
        self.assertEqual(pgbau.bau_umgebung("win-x64")["MSYS2_ARG_CONV_EXCL"], "*")

    def test_installationsordner_nennt_postgresql(self):
        # Sonst legt der Bau share/ und lib/ eine Ebene tiefer an.
        self.assertEqual(os.path.basename(pgbau.installationsordner("/bau")), "postgresql")

    @unittest.skipUnless(os.name == "nt", "win_flex gibt es nur unter Windows")
    def test_win_flex_bekommt_seinen_ordner(self):
        # pgflex startet flex nur mit FLEX_TMP_DIR; win_flex 2.5.26 liest
        # allein TMP und stuerzt ohne ab (0xC0000409, erster Bau 14.12.2026).
        with tempfile.TemporaryDirectory() as tmp:
            echt = os.path.join(tmp, "mit leer", "win_flex.cmd")
            _schreiben(echt, b"@echo TMP=%TMP% ARGS=%*\r\n@exit /b 3\r\n")
            huelle = pgbau.flex_huelle(echt, tmp)
            lauf = subprocess.run([huelle, "-b", "a b.l"], env={"FLEX_TMP_DIR": tmp},
                                  capture_output=True, text=True)
            self.assertEqual(lauf.stdout.strip(), 'TMP=%s ARGS=-b "a b.l"' % tmp)
            self.assertEqual(lauf.returncode, 3)


class TestMacVerweise(unittest.TestCase):
    AUSGABE = ("/x/postgresql/bin/psql:\n"
               "\t/x/postgresql/lib/libpq.5.dylib (compatibility version 5.0.0)\n"
               "\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)\n")

    def test_absolute_verweise_werden_relativ(self):
        self.assertEqual(pgbau.mac_aenderungen(self.AUSGABE, "/x/postgresql", "bin"),
                         [("/x/postgresql/lib/libpq.5.dylib",
                           "@loader_path/../lib/libpq.5.dylib")])
        self.assertEqual(pgbau.mac_aenderungen(self.AUSGABE, "/x/postgresql", "lib"),
                         [("/x/postgresql/lib/libpq.5.dylib", "@loader_path/libpq.5.dylib")])

    def test_ordner_und_verweise_zaehlen_nicht(self):
        # lib/ enthaelt auch pgxs/ und pkgconfig/; open() darauf wirft.
        with tempfile.TemporaryDirectory() as tmp:
            ordner = _installation(tmp, "macos-arm64")
            for name in ("bin/psql", "lib/plpgsql.dylib"):
                _schreiben(os.path.join(ordner, *name.split("/")), b"\xcf\xfa\xed\xfe")
            self.assertEqual([os.path.relpath(p, ordner).replace("\\", "/")
                              for p in pgbau.programmdateien(ordner)],
                             ["bin/psql", "lib/plpgsql.dylib"])


def _schreiben(pfad: str, inhalt: bytes = b"x") -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb") as f:
        f.write(inhalt)


def _installation(wurzel: str, variante: str, ohne=()) -> str:
    """Ein Installationsordner, wie ihn ``meson install`` hinterlaesst."""
    windows = variante.startswith("win")
    exe = ".exe" if windows else ""
    modul = {"win-x64": ".dll", "linux-x64": ".so", "macos-arm64": ".dylib"}[variante]
    namen = ["bin/" + p + exe for p in pgbau.PROGRAMME]
    namen += ["bin/pgbench" + exe, "include/libpq-fe.h", "lib/pkgconfig/libpq.pc",
              "lib/pgxs/Makefile", "share/doc/README", "share/man/man1/psql.1",
              "share/postgres.bki", "share/timezone/UTC",
              "share/extension/plpgsql.control", "share/extension/plpgsql--1.0.sql",
              "share/extension/hstore.control", "share/extension/hstore--1.8.sql"]
    namen += ["lib/" + m + modul for m in
              ("plpgsql", "dict_snowball", "utf8_and_iso8859_1", "pgoutput",
               "libpqwalreceiver", "hstore", "auto_explain", "_int")]
    namen += {"win-x64": ["bin/libpq.dll", "bin/vcruntime140.dll", "lib/libpq.lib",
                          "lib/libpgport.a"],
              "linux-x64": ["lib/libpq.so.5", "lib/libpq.a"],
              "macos-arm64": ["lib/libpq.5.dylib", "lib/libpq.a"]}[variante]
    ordner = os.path.join(wurzel, "postgresql")
    for name in namen:
        if name not in ohne:
            _schreiben(os.path.join(ordner, *name.split("/")), name.encode())
    return ordner


def _info(needed=(), glibc=(2, 17), befunde=(), utf8=True):
    return lambda pfad: {"needed": list(needed), "glibc": glibc, "befunde": list(befunde),
                         "utf8": utf8}


def _inhalt(paket: str) -> dict:
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            return {n: z.read(n) for n in z.namelist()}
    raus = {}
    with tarfile.open(paket, "r:gz") as tf:
        for m in tf.getmembers():
            datei = tf.extractfile(m)
            assert datei is not None, m.name
            raus[m.name] = datei.read()
    return raus


class TestPacken(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.quelle = os.path.join(self.tmp, "quelle")
        _schreiben(os.path.join(self.quelle, "COPYRIGHT"), b"PostgreSQL License")
        _schreiben(os.path.join(self.quelle, "src", "common", "sha1.c"),
                   b"/*\n * Copyright (C) WIDE Project.\n * Redistribution and use in source\n"
                   b" * and binary forms, with or without modification\n */\nint x;\n"
                   b"/* liest das binary format */\n")

    def _packen(self, variante: str, info=None, ohne=()) -> str:
        return pgbau.packen(_installation(self.tmp, variante, ohne), self.quelle, variante,
                            os.path.join(self.tmp, "dist"), info or _info())

    def test_aufbau(self):
        for variante, server, modul in (
                ("win-x64", "bin/postgres.exe", "lib/plpgsql.dll"),
                ("linux-x64", "bin/postgres", "lib/plpgsql.so"),
                ("macos-arm64", "bin/postgres", "lib/plpgsql.dylib")):
            namen = _inhalt(self._packen(variante))
            for name in (server, modul, "share/postgres.bki", "share/timezone/UTC",
                         "share/extension/plpgsql.control", "LICENSE-PostgreSQL",
                         "HINWEIS.txt", ".manifest.json"):
                self.assertIn(name, namen, variante)
        self.assertEqual(namen["LICENSE-PostgreSQL"], b"PostgreSQL License")

    def test_libpq_liegt_da_wo_sie_gesucht_wird(self):
        self.assertIn("bin/libpq.dll", _inhalt(self._packen("win-x64")))
        self.assertIn("lib/libpq.so.5", _inhalt(self._packen("linux-x64")))
        self.assertIn("lib/libpq.5.dylib", _inhalt(self._packen("macos-arm64")))

    def test_ballast_bleibt_draussen(self):
        for variante in pgbau.VARIANTEN:
            for name in _inhalt(self._packen(variante)):
                for teil in ("hstore.", "hstore--", "auto_explain", "_int.", "pgbench",
                             "include/", "pkgconfig", "pgxs", "share/doc", "share/man",
                             ".lib", ".a\0"):
                    self.assertNotIn(teil, name + "\0", variante)

    def test_fremde_lizenzvermerke_liegen_bei(self):
        # Teile des Kerns stehen unter BSD-Lizenzen anderer Urheber, und die
        # verlangen ihren Vermerk auch im fertigen Programm.
        text = _inhalt(self._packen("linux-x64"))["LICENSE-third-party"].decode()
        self.assertIn("src/common/sha1.c", text)
        self.assertIn("Copyright (C) WIDE Project.\nRedistribution and use in source\n", text)
        self.assertNotIn("liest das", text)

    def test_ohne_fund_stimmt_die_suche_nicht_mehr(self):
        with tempfile.TemporaryDirectory() as leer:
            with self.assertRaisesRegex(RuntimeError, "Lizenz"):
                pgbau.fremde_lizenzen(leer)

    def test_ein_fehlendes_teil_haelt_auf(self):
        for variante, fehlt in (("win-x64", "bin/initdb.exe"),
                                ("win-x64", "bin/vcruntime140.dll"),
                                ("win-x64", "bin/libpq.dll"),
                                ("linux-x64", "lib/libpq.so.5"),
                                ("linux-x64", "lib/dict_snowball.so"),
                                ("macos-arm64", "share/postgres.bki")):
            with tempfile.TemporaryDirectory() as tmp:
                ordner = _installation(tmp, variante, (fehlt,))
                with self.assertRaisesRegex(RuntimeError, fehlt.split("/")[1]):
                    pgbau.packen(ordner, self.quelle, variante, tmp, _info())

    def test_fremde_bibliothek_haelt_auf(self):
        for variante, fremd in (("linux-x64", "libicuuc.so.60"),
                                ("win-x64", "libssl-3-x64.dll"),
                                ("macos-arm64", "/opt/homebrew/lib/libzstd.1.dylib")):
            with self.assertRaisesRegex(RuntimeError, "zstd|icuuc|ssl"):
                self._packen(variante, _info(needed=[fremd]))

    def test_was_jedes_system_hat_ist_erlaubt(self):
        self._packen("linux-x64", _info(needed=["libc.so.6", "libm.so.6", "libpq.so.5"]))
        self._packen("win-x64", _info(needed=["KERNEL32.dll", "VCRUNTIME140.dll",
                                              "api-ms-win-crt-heap-l1-1-0.dll", "LIBPQ.dll"]))
        self._packen("macos-arm64", _info(needed=["/usr/lib/libSystem.B.dylib",
                                                  "@loader_path/../lib/libpq.5.dylib"]))

    def test_hoechstens_glibc_2_28(self):
        self._packen("linux-x64", _info(glibc=(2, 28)))
        with self.assertRaisesRegex(RuntimeError, "2.34"):
            self._packen("linux-x64", _info(glibc=(2, 34)))

    def test_mac_nichts_neueres_als_14(self):
        # strchrnul gibt es erst ab macOS 15.4; ein Bau auf macOS 26 naehme sie.
        with self.assertRaisesRegex(RuntimeError, "strchrnul"):
            self._packen("macos-arm64", _info(befunde=["_strchrnul"]))

    def test_windows_programm_ohne_utf8_haelt_auf(self):
        # Ohne scheitert initdb, sobald der Ordner einen Umlaut hat: es
        # schickt seinen Pfad in der Codepage an eine UTF-8-Datenbank.
        with self.assertRaisesRegex(RuntimeError, "initdb.exe: ohne UTF-8"):
            self._packen("win-x64", _info(utf8=False))
        self._packen("linux-x64", _info(utf8=False))

    def test_manifest_und_beipack(self):
        for variante in pgbau.VARIANTEN:
            paket = self._packen(variante)
            inhalt = _inhalt(paket)
            manifest = json.loads(inhalt.pop(".manifest.json"))
            self.assertEqual(manifest.pop("_build"), "18.7")
            self.assertEqual({n: hashlib.sha256(b).hexdigest() for n, b in inhalt.items()},
                             {n: e["sha256"] for n, e in manifest.items()})
            with open(pgbau.beipack_pfad(paket), encoding="utf-8") as f:
                beipack = json.load(f)
            self.assertEqual((beipack["build"], beipack["bau"], beipack["variante"]),
                             ("18.7", 1, variante))
            self.assertEqual(beipack["archiv"], os.path.basename(paket))
            self.assertEqual(beipack["sha256"], _summe(paket))


class TestUtf8Manifest(unittest.TestCase):
    def test_stellt_die_codepage_um(self):
        with open(pgbau.UTF8_MANIFEST, encoding="utf-8") as f:
            wurzel = ElementTree.fromstring(f.read().split("?>", 1)[1])
        eintrag = [e for e in wurzel.iter() if e.tag.endswith("}activeCodePage")]
        self.assertEqual([e.text for e in eintrag], ["UTF-8"])

    def test_erkennt_das_manifest_im_programm(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "x.exe")
            _schreiben(exe, b"MZ ohne")
            self.assertFalse(pgbau.hat_utf8_manifest(exe))
            with open(pgbau.UTF8_MANIFEST, "rb") as f:
                _schreiben(exe, b"MZ" + f.read())
            self.assertTrue(pgbau.hat_utf8_manifest(exe))


class TestAusgabenLesen(unittest.TestCase):
    """Was readelf, dumpbin, otool und nm ausgeben."""

    def test_dumpbin(self):
        text = ("Dump of file x.exe\n\n  Image has the following dependencies:\n\n"
                "    KERNEL32.dll\n    libpq.dll\n\n  Summary\n\n        1000 .data\n")
        self.assertEqual(pgbau.dumpbin_needed(text), ["KERNEL32.dll", "libpq.dll"])

    def test_readelf(self):
        text = (" 0x1 (NEEDED)  Shared library: [libpq.so.5]\n"
                " 0x1 (NEEDED)  Shared library: [libc.so.6]\n 0xe (SONAME) [x.so]\n")
        self.assertEqual(pgbau.readelf_needed(text), ["libpq.so.5", "libc.so.6"])
        self.assertEqual(pgbau.readelf_glibc("Name: GLIBC_2.2.5  Name: GLIBC_2.28 "), (2, 28))
        self.assertEqual(pgbau.readelf_glibc(""), ())

    def test_libpq_muss_neben_dem_programm_gesucht_werden(self):
        braucht = " 0x1 (NEEDED)  Shared library: [libpq.so.5]\n"
        pfad = " 0x1d (RUNPATH) Library runpath: [$ORIGIN/../lib:$ORIGIN]\n"
        self.assertEqual(pgbau.readelf_rpath_fehlt(braucht + pfad), [])
        self.assertEqual(pgbau.readelf_rpath_fehlt(pfad), [])
        self.assertEqual(pgbau.readelf_rpath_fehlt(" (NEEDED) [libc.so.6]\n"), [])
        for falsch in ("", " 0x1d (RUNPATH) Library runpath: [/bau/postgresql/lib]\n"):
            self.assertEqual(len(pgbau.readelf_rpath_fehlt(braucht + falsch)), 1)

    def test_otool(self):
        self.assertEqual(pgbau.otool_needed(TestMacVerweise.AUSGABE),
                         ["/x/postgresql/lib/libpq.5.dylib", "/usr/lib/libSystem.B.dylib"])

    def test_mac_zu_neu(self):
        self.assertEqual(pgbau.mac_zu_neu("_strchr\n_strchrnul\n", "    minos 14.0\n"),
                         ["_strchrnul"])
        self.assertEqual(pgbau.mac_zu_neu("_strchr\n", "    minos 26.0\n"), ["minos 26.0"])
        self.assertEqual(pgbau.mac_zu_neu("_strchr\n", "    minos 14.0\n"), [])


if __name__ == "__main__":
    unittest.main()
