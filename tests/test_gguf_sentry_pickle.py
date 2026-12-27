"""
tests/test_gguf_sentry_pickle.py -- PyTorch- und Pickle-Dateien.

Kein Test laedt ein Pickle: die Bytes werden gebaut und nur gelesen. Der eine
Vergleich mit dem echten Unpickler ersetzt find_class durch eine Attrappe.
"""
import array
import collections
import datetime
import io
import logging
import math
import operator
import os
import pathlib
import pickle
import random
import struct
import tarfile
import tracemalloc
import time
import tracemalloc
import typing
import zipfile
import zlib
from unittest import mock

from tests.test_gguf_sentry import _Fall

import gguf_sentry
from gguf_sentry import pickles

LEGACY = b"\x80\x02\x8a\nl\xfc\x9cF\xf9 j\xa8P\x19."


def ruf(modul, name, protokoll=2):
    """Bytes eines Pickles, das modul.name('x') aufruft."""
    m, n = modul.encode(), name.encode()
    if protokoll < 4:
        return (b"\x80" + bytes([protokoll]) if protokoll > 1 else b"") + b"c" + m + b"\n" + n + b"\n(S'x'\ntR."
    return (b"\x80\x04\x8c" + bytes([len(m)]) + m + b"\x94\x8c" + bytes([len(n)]) + n + b"\x94\x93\x94\x8c\x01x\x85R.")


GUT = ruf("torch._utils", "_rebuild_tensor_v2")


def torch_zip(inhalt=GUT, methode=zipfile.ZIP_STORED, name="archive/data.pkl", mehr=()):
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", methode) as z:
        z.writestr(name, inhalt)
        z.writestr("archive/byteorder", b"little")
        for n, d in mehr:
            z.writestr(n, d)
    return puffer.getvalue()


class _Pickle(_Fall):
    def scan(self, inhalt, name="m.pt", **k):
        return gguf_sentry.scan(self.datei(name, inhalt=inhalt), **k)

    def codes(self, inhalt, name="m.pt"):
        return [f.code for f in self.scan(inhalt, name).findings]

    def gesperrt(self, inhalt, name="m.pt"):
        self.assertIn("pickle_dangerous_code", self.codes(inhalt, name))


class TestStufen(_Pickle):
    def test_was_pytorch_selbst_erlaubt_ist_sauber(self):
        for modul, name in (("torch._utils", "_rebuild_tensor_v2"), ("torch", "FloatStorage"), ("torch", "bfloat16"),
                            ("torch.nn.parameter", "Parameter"), ("collections", "OrderedDict"), ("torch", "Size"),
                            ("torch.storage", "UntypedStorage"), ("torch.cuda", "HalfTensor"), ("_codecs", "encode"),
                            ("__builtin__", "set"), ("copy_reg", "_reconstructor"), ("torch", "int4")):
            self.assertEqual(pickles.stufe(modul, name), "", (modul, name))

    def test_bordmittel_sind_gesperrt(self):
        for modul, name in (("os", "system"), ("posix", "system"), ("nt", "system"), ("__builtin__", "eval"),
                            ("builtins", "getattr"), ("commands", "getoutput"), ("asyncio.unix_events", "x"),
                            ("uuid", "_get_command_stdout"), ("idlelib.pyshell", "x"), ("distutils.file_util", "write_file"),
                            ("operator", "attrgetter"), ("pickle", "loads"), ("types", "CodeType"),
                            ("pip._internal.cli.main", "main"), ("_pyrepl.pager", "pipe_pager"), ("urllib2", "urlopen")):
            self.assertEqual(pickles.stufe(modul, name), "fund", (modul, name))

    def test_bekannte_ausbrueche_in_paketen(self):
        for modul, name in (("torch.serialization", "load"), ("torch.storage", "_load_from_bytes"),
                            ("torch.utils.collect_env", "run"), ("torch.jit.unsupported_tensor_ops", "execWrapper"),
                            ("numpy.testing._private.utils", "runstring"), ("numpy.f2py.crackfortran", "getlincoef"),
                            ("cloudpickle.cloudpickle", "_make_function"), ("irgendwas", "exec")):
            self.assertEqual(pickles.stufe(modul, name), "fund", (modul, name))

    def test_gepunktete_namen(self):
        # Ab Protokoll 4 folgt der Unpickler Punkten im Namen.
        for modul, name in (("ultralytics.utils", "os.system"), ("collections", "OrderedDict.__init__.__globals__"),
                            ("foo", "torch.hub.load"), ("foo", "Bar.__init__"), ("torch", "serialization.load")):
            self.assertEqual(pickles.stufe(modul, name), "fund", (modul, name))
        self.assertEqual(pickles.stufe("foo", "Aussen.Innen"), "auffaellig")

    def test_fremdes_paket_warnt_mit_namen(self):
        r = self.scan(torch_zip(ruf("ultralytics.nn.tasks", "DetectionModel")[:-1] + ruf("numpy", "dtype")[2:]))
        self.assertEqual([(f.code, f.level, f.values["package"]) for f in r.findings],
                         [("pickle_foreign_code", "warn", "ultralytics"), ("pickle_foreign_code", "warn", "numpy")])
        self.assertIn("ultralytics", r.text("de"))
        self.assertIn("DetectionModel", r.text())
        self.assertFalse(r.blocked)

    def test_paketname_im_fremden_code_schuetzt_nicht(self):
        for modul, name in (("torch.fx.graph_module", "reduce_graph_module"), ("six", "exec_"),
                            ("six.moves.cPickle", "loads"), ("sympy.core.sympify", "sympify"), ("jinja2", "Template"),
                            ("torch", "save"), ("numpy", "save")):
            self.assertEqual(pickles.stufe(modul, name), "fund", (modul, name))
        self.assertEqual(pickles.stufe("torch._dynamo.eval_frame", "OptimizedModule"), "auffaellig")

    def test_ganzes_modell_aus_torch_ist_nur_eine_warnung(self):
        self.assertEqual(self.codes(ruf("torch.nn.modules.linear", "Linear")), ["pickle_foreign_code"])

    def test_echte_pickles_aus_harmlosem_sind_sauber(self):
        daten = {"a": [1, 2.5, None, True, b"x" * 300, "ä" * 300, 2 ** 80], "b": (set(), frozenset({1})), 3: bytearray(b"x"),
                 "c": collections.OrderedDict(x=1), "d": collections.defaultdict(list), "e": datetime.datetime(2026, 1, 1),
                 "f": array.array("f", [1, 2]), "g": type(None), "h": ..., "i": typing.Dict[str, typing.Any],
                 "j": typing.Optional[int], "k": dict[str, int], "l": math.sqrt, "m": operator.mul, "n": random.Random(1),
                 "o": collections.ChainMap({}), "p": time.struct_time(range(9)), "q": ValueError("x"),
                 "r": operator.itemgetter(1), "s": logging.getLogger("x"), "t": pathlib.PurePosixPath("a/b")}
        for protokoll in range(pickle.HIGHEST_PROTOCOL + 1):
            self.assertEqual(self.scan(pickle.dumps(daten, protokoll)).findings, (), protokoll)


class TestGetattr(_Pickle):
    """Protokoll 2 speichert Klasse.methode und innere Klassen als getattr(Klasse, "name")."""

    def hole(self, modul, *namen, rest=b"."):
        teile = b"".join(b"X" + struct.pack("<I", len(n)) + n.encode() + b"\x86R" for n in namen)
        return b"\x80\x02" + b"c__builtin__\ngetattr\n" * len(namen) + b"c" + modul.encode() + b"\n" + teile + rest

    def test_methode_eines_fremden_pakets_warnt(self):
        r = self.scan(self.hole("ultralytics.nn.modules.head\nDetect", "forward"))
        self.assertEqual([(f.code, f.values["package"]) for f in r.findings], [("pickle_foreign_code", "ultralytics")])
        self.assertEqual(r.findings[0].values["names"], ["ultralytics.nn.modules.head.Detect", "ultralytics.nn.modules.head.Detect.forward"])
        self.assertEqual(self.codes(self.hole("a\nB", "C", "d")), ["pickle_foreign_code"])

    def test_alles_andere_bleibt_ein_fund(self):
        self.gesperrt(self.hole("foo\nBar", "__globals__"))
        self.gesperrt(self.hole("foo\nos", "system"))
        self.gesperrt(self.hole("collections\nOrderedDict", "fromkeys"))
        for inhalt in (b"c__builtin__\ngetattr\n(cfoo\nBar\nS'a'\nNtR.",                    # drei Werte
                       b"c__builtin__\ngetattr\n(cfoo\nBar\ncfoo\nname\ntR.",             # Name erst zur Laufzeit
                       b"c__builtin__\ngetattr\n(cfoo\nBar\n(tRS'a'\ntR.",                 # Objekt statt Klasse
                       b"cfunctools\npartial\n(c__builtin__\ngetattr\nS'a'\ntR.",          # weitergereicht
                       b"(lp0\nc__builtin__\ngetattr\na.", b"c__builtin__\ngetattr\n.",
                       b"(cfoo\nBar\nS'a'\ni__builtin__\ngetattr\n.",
                       b"(c__builtin__\ngetattr\ncfoo\nBar\nS'a'\no."):
            self.gesperrt(inhalt)

    def test_type_nur_fuer_none(self):
        self.gesperrt(b"c__builtin__\ntype\n(S'x'\n(t(dtR.")
        self.gesperrt(b"c__builtin__\ntype\n(I1\ntR.")

    def test_tensor_in_einem_gewoehnlichen_pickle(self):
        # So speichert pickle.dump einen Tensor: torch.save-Bytes in _load_from_bytes.
        def innen(b):
            return (b"\x80\x04ctorch.storage\n_load_from_bytes\nB" + struct.pack("<I", len(b)) + b + b"\x85R.")
        alt = LEGACY + b"\x80\x02M\xe9\x03." + b"\x80\x02}." + GUT + b"\x80\x02]." + b"\xff" * 99
        for gut in (torch_zip(), alt, innen(torch_zip())):
            self.assertEqual(self.codes(innen(gut)), [], gut[:9])
        for boese in (torch_zip(ruf("os", "system")), alt.replace(GUT, ruf("os", "system")), innen(ruf("os", "system"))):
            self.gesperrt(innen(boese))
        self.assertEqual(self.codes(innen(b"zz")), ["pickle_not_fully_checked"])
        self.gesperrt(b"\x80\x04ctorch.storage\n_load_from_bytes\ncfoo\nx\n\x85R.")
        tief = GUT
        for _ in range(12):
            tief = innen(tief)
        self.gesperrt(tief)                 # so tief schachtelt torch nie


class TestLaeufer(_Pickle):
    def test_jedes_protokoll(self):
        for p in (0, 2, 3, 4):
            self.gesperrt(ruf("os", "system", p))
        self.gesperrt(b"(S'x'\nios\nsystem\n.")                             # INST

    def test_name_ueber_das_gedaechtnis(self):
        # Erst in eine Liste, spaeter von dort geholt -- so ging es an Rueckwaertssuchern vorbei.
        self.gesperrt(b"\x80\x04]\x8c\x02os\x94\x8c\x06system\x94K\x01a0h\x00h\x01\x93\x8c\x01x\x85R.")
        self.gesperrt(b"\x80\x04S'os'\nS'sys\\x74em'\n\x93.")

    def test_kaputte_nummer_haelt_nicht_auf(self):
        # Der echte Unpickler liest eine Nummer nur bis zum Null-Byte und macht weiter.
        for nummer in (b"p0\x00\n", b"p0\x001\n", b"p 0\n"):
            self.gesperrt(b"(l" + nummer + b"0" + ruf("os", "system", 0))
        self.gesperrt(b"\x80\x04\x8c\x02osp0\x00\n0g0\n\x8c\x06system\x93.")

    def test_rahmen_der_einen_befehl_zerschneidet(self):
        # Aus einer Datei wirft der C-Unpickler dann den Rest des Rahmens weg und liest
        # dahinter weiter: er sieht anderen Code als jeder, der der Reihe nach liest.
        verdeckt = b"\x8c\x10" + b"X" * 14 + b"N."
        for inhalt in (b"\x80\x04\x95" + struct.pack("<Q", 1) + verdeckt,
                       b"\x80\x04\x95" + struct.pack("<Q", 20) + b"\x95" + struct.pack("<Q", 1) + b"N" * 20 + b"."):
            self.gesperrt(inhalt)
        # Schluss vor dem Rahmenende: das naechste Laden faengt erst hinter dem Rahmen an.
        self.gesperrt(b"\x80\x04\x95" + struct.pack("<Q", 200) + (LEGACY[2:] + b"\x80\x02}." * 4).ljust(200, b"\0")
                      + ruf("os", "system"))
        gross = {"a": b"x" * 200_000, "b": "y" * 200_000, "c": list(range(50_000)), "d": b"z" * 70_000}
        for schreiber in (pickle.dumps, pickle._dumps):                    # type: ignore[attr-defined]
            for protokoll in (4, 5):
                self.assertEqual(self.codes(schreiber(gross, protokoll)), [])

    def test_berechneter_name_ist_ein_fund(self):
        self.gesperrt(b"\x80\x04cbuiltins\nstr\n\x8c\x02os\x85R\x8c\x06system\x93.")

    def test_befunde_vor_dem_abbruch_zaehlen(self):
        r = self.scan(ruf("os", "system")[:-1] + b"\xff\xff")
        self.assertEqual([f.code for f in r.findings], ["pickle_dangerous_code", "pickle_not_fully_checked"])

    def test_abgeschnitten_ist_nie_sauber(self):
        self.assertEqual(self.codes(b"\x80\x02" + b"}" * 5), ["pickle_not_fully_checked"])

    def test_anhang_und_weitere_pickles(self):
        self.gesperrt(GUT + ruf("os", "system"))
        self.gesperrt(GUT + ruf("os", "system", 0))
        self.assertEqual(self.codes(GUT + b"\xff" * 9), ["pickle_not_fully_checked"])

    def test_erweiterungscode(self):
        self.assertEqual(self.codes(b"\x80\x02\x82\x01."), ["pickle_not_fully_checked"])

    def test_zeichen_aus_der_datei_erreichen_kein_terminal(self):
        self.assertNotIn("\x1b", self.scan(ruf("foo\x1b[2J", "x")).text())

    def test_laeuft_nicht_ewig(self):
        with mock.patch.object(pickles, "MAX_OPCODES", 1000):
            self.assertEqual(self.codes(b"\x80\x02" + b"N0" * 5000 + b"N."), ["pickle_not_fully_checked"])
            self.gesperrt(torch_zip(b"\x80\x02" + b"N0" * 5000 + b"N."))        # torch schreibt das nie
        start = time.monotonic()
        self.assertEqual(self.codes(b"\x80\x04" + b"(" * 300_000 + b"1" * 300_000 + b"N."), [])
        self.assertLess(time.monotonic() - start, 5)

    def test_bleibt_schnell(self):
        kopf = b"PK\x03\x04" + b"\0" * 22 + b"\xff\xff\0\0"
        lang = b"\x80\x02" + (b"X" + struct.pack("<I", 65532) + "\U0001F600".encode() + b"a" * 65528) * 4000 + b"."
        for inhalt in (b"\x80\x04cfoo\n" + b"a." * 32_000 + b"a\n.",
                       b"\x80\x02" + b"".join(b"cf%d\na\n0" % i for i in range(50_000)) + b"N." + b"N." * 5000,
                       kopf * 4000 + b"\0" * 70_000, torch_zip(lang, zipfile.ZIP_DEFLATED)):
            tracemalloc.start()
            self.addCleanup(tracemalloc.stop)
            start = time.monotonic()
            try:
                self.scan(inhalt)
            except gguf_sentry.UnsupportedFormat:
                pass
            self.assertLess(time.monotonic() - start, 8, inhalt[:20])
            self.assertLess(tracemalloc.get_traced_memory()[1], 400 << 20, inhalt[:20])
            tracemalloc.stop()

    def test_nie_weniger_als_der_echte_unpickler(self):
        # Zufaellig verstuemmelte Pickles: was find_class verlangt, muss gemeldet sein.
        class Attrappe:
            def __init__(self, *a, **k):
                pass

            def __setstate__(self, s):
                pass

        class Zuhoerer(pickle.Unpickler):
            def find_class(self, modul, name):
                verlangt.append((modul, name))
                return Attrappe

            def persistent_load(self, pid):
                return None
        # Nirgends r oder j, auch nicht in den Namen: bei riesigen Nummern legt der echte Gigabytes an.
        wuerfel = random.Random(4)
        vorlagen = [ruf("os", "system", p) for p in (0, 2, 4)] + [
            b"\x80\x04]\x8c\x02os\x94\x8c\x06system\x94K\x01a0h\x00h\x01\x93\x8c\x01x\x85R.",
            pickle.dumps({"a": datetime.date(2026, 1, 1), "b": [datetime.timedelta(1)] * 2}, 4)]
        treffer = 0
        for _ in range(20_000):
            roh = bytearray(wuerfel.choice(vorlagen))
            for _ in range(wuerfel.randint(1, 3)):
                roh[wuerfel.randrange(len(roh))] = wuerfel.choice(b"0(.2h\x94\x93cR)]}1NtqbVXU\x00\x01\x02\x85\x86\x87")
            verlangt: list = []
            try:
                Zuhoerer(io.BytesIO(bytes(roh))).load()
            except Exception:  # noqa: BLE001 -- jeder Abbruch ist recht
                pass
            lauf = pickles.Lauf()
            lauf.folge(bytes(roh), 0, len(roh))
            for modul, name in verlangt:
                treffer += 1
                self.assertIn((modul, name), lauf.namen, bytes(roh))
        self.assertGreater(treffer, 5000)


class TestZip(_Pickle):
    def test_sauber_und_gesperrt(self):
        for methode in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            self.assertEqual(self.scan(torch_zip(methode=methode)).findings, ())
            self.gesperrt(torch_zip(ruf("os", "system"), methode))

    def test_falsche_pruefsumme_haelt_nicht_auf(self):
        roh = torch_zip(ruf("os", "system"))
        summe = struct.pack("<I", zlib.crc32(ruf("os", "system")))
        self.assertEqual(roh.count(summe), 2)
        self.gesperrt(roh.replace(summe, b"\0\0\0\0"))

    def test_anderer_name_im_lokalen_kopf(self):
        self.gesperrt(torch_zip(ruf("os", "system")).replace(b"archive/data.pkl", b"archive/data.txt", 1))

    def test_gross_geschrieben(self):
        self.gesperrt(torch_zip(ruf("os", "system"), name="archive/DATA.PKL"))

    def test_zweites_verzeichnis(self):
        # Das Ende nennt ein anderes Verzeichnis als das, das davor steht.
        boese, gut = torch_zip(ruf("os", "system")), torch_zip()
        roh = bytearray(boese + gut)
        ende = roh.rfind(b"PK\x05\x06")
        roh[ende + 16:ende + 20] = boese[boese.rfind(b"PK\x05\x06") + 16:][:4]
        self.gesperrt(bytes(roh))

    def test_ohne_verzeichnis(self):
        for methode in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            roh = torch_zip(ruf("os", "system"), methode)
            codes = self.codes(roh[:roh.find(b"PK\x01\x02")])
            self.assertEqual(codes, ["pickle_dangerous_code", "pickle_not_fully_checked"])

    def test_verschluesselt_ist_nie_sauber(self):
        roh = bytearray(torch_zip())
        roh[roh.find(b"PK\x01\x02") + 8] |= 1
        self.assertEqual(self.codes(bytes(roh)), ["pickle_not_fully_checked"])

    def test_zip64(self):
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, "w") as z, z.open("archive/data.pkl", "w", force_zip64=True) as f:
            f.write(ruf("os", "system"))
        self.gesperrt(puffer.getvalue())
        roh = bytearray(torch_zip(ruf("os", "system")))
        kopf, ende = roh.find(b"PK\x01\x02"), roh.rfind(b"PK\x05\x06")
        ort = struct.unpack_from("<Q", roh[kopf + 42:kopf + 46] + b"\0" * 4)[0]
        roh[kopf + 42:kopf + 46] = b"\xff" * 4
        roh[kopf + 30:kopf + 32] = struct.pack("<H", 12)
        name = kopf + 46 + len("archive/data.pkl")
        roh[name:name] = struct.pack("<HHQ", 1, 8, ort)
        roh[ende + 12 + 12:ende + 12 + 16] = struct.pack("<I", ende - kopf + 12)
        self.gesperrt(bytes(roh))

    def test_versteckt_unter_anderem_namen(self):
        self.gesperrt(torch_zip(mehr=[("archive/extra", ruf("os", "system"))]))

    def test_gewichte_die_wie_ein_pickle_anfangen(self):
        self.assertEqual(self.scan(torch_zip(mehr=[("archive/data/0", b"\x80\x02" + os.urandom(64) + b"\xff" * 64),
                                                   ("archive/data/1", b"\x80\x02cfoo\nbar\n\xff\xff"),
                                                   ("archive/data/2", b"\x80\x02\x82\x01\xff\xff")])).findings, ())

    def test_bombe(self):
        with mock.patch.object(pickles, "MAX_ENTPACKT", 1 << 20):
            start = time.monotonic()
            codes = self.codes(torch_zip(b"\x80\x02" + b"N0" * (4 << 20) + b"N.", zipfile.ZIP_DEFLATED))
        self.assertIn("pickle_dangerous_code", codes)
        self.assertLess(time.monotonic() - start, 10)

    def test_viele_eintraege_verstecken_keinen(self):
        with mock.patch.object(pickles, "MAX_EINTRAEGE", 50):
            leer = [("archive/%d" % i, b"") for i in range(200)]
            self.gesperrt(torch_zip(name="archive/x.pkl", mehr=leer + [("archive/data.pkl", ruf("os", "system"))]))
            self.gesperrt(torch_zip(mehr=[("archive/%d.pkl" % i, GUT) for i in range(200)]))
            self.assertEqual(self.codes(torch_zip(mehr=leer)), [])

    def test_zwei_archive_hintereinander(self):
        # Pythons zipfile verschiebt die Orte und liest das zweite.
        self.gesperrt(torch_zip() + torch_zip(ruf("os", "system")))
        self.gesperrt(torch_zip(ruf("os", "system")) + torch_zip())

    def test_zip_ohne_pickle_ist_kein_modell(self):
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, "w") as z:
            z.writestr("a.txt", "x")
        with self.assertRaises(gguf_sentry.UnsupportedFormat):
            self.scan(puffer.getvalue())


class TestAlteFormate(_Pickle):
    def test_legacy(self):
        teile = [b"\x80\x02M\xe9\x03.", b"\x80\x02}.", GUT, b"\x80\x02].", os.urandom(4096)]
        self.assertEqual(self.scan(LEGACY + b"".join(teile)).findings, ())
        teile[2] = ruf("os", "system")
        self.gesperrt(LEGACY + b"".join(teile))
        # Das vierte sicher ein Pickle: auch ein berechneter Name ohne Schluss zaehlt.
        teile[2:] = [b"\x80\x04cbuiltins\nstr\n\x8c\x02os\x85R\x8c\x06system\x93"]
        self.gesperrt(LEGACY + b"".join(teile))

    def test_tar(self):
        def packe(inhalt, name="pickle"):
            puffer = io.BytesIO()
            with tarfile.open(fileobj=puffer, mode="w") as t:
                for n, d in (("sys_info", b"\x80\x02}."), (name, inhalt)):
                    info = tarfile.TarInfo(n)
                    info.size = len(d)
                    t.addfile(info, io.BytesIO(d))
            return puffer.getvalue()
        self.assertEqual(self.scan(packe(GUT)).findings, ())
        self.gesperrt(packe(ruf("os", "system")))
        self.gesperrt(packe(ruf("os", "system")), "ohne_endung")

    def kopf(self, name, daten=b"", art=b"0", groesse=None, karte=()):
        """Ein tar-Kopf von Hand; ``karte`` macht daraus eine duenn besetzte Datei."""
        k = bytearray(512)
        k[:len(name)] = name
        k[100:136] = b"0000644\0" + b"0000000\0" * 2 + b"%011o\0" % (len(daten) if groesse is None else groesse)
        k[136:148], k[156:157], k[257:265] = b"%011o\0" % 0, art, b"ustar  \0"
        for i, (ort, n) in enumerate(karte):
            k[386 + 24 * i:410 + 24 * i] = b"%011o\0%011o\0" % (ort, n)
        k[148:156] = b" " * 8
        k[148:156] = b"%06o\0 " % sum(k)
        return bytes(k) + daten.ljust((len(daten) + 511) // 512 * 512, b"\0")

    def test_tar_mit_vielen_teilen(self):
        self.gesperrt(self.kopf(b"pickle", GUT) + b"".join(self.kopf(b"a%d" % i) for i in range(1000))
                      + self.kopf(b"storages", ruf("os", "system")) + b"\0" * 1024)

    def test_tar_mit_duenn_besetztem_teil(self):
        boese = ruf("os", "system")
        vorn = b"\x80\x02U" + bytes([len(boese)])
        self.gesperrt(self.kopf(b"pickle", GUT)
                      + self.kopf(b"storages", vorn + boese + b".", b"S", karte=[(100, 4), (0, len(boese)), (104, 1)])
                      + b"\0" * 1024)

    def test_tar_mit_unbekannter_art(self):
        # tarfile packt sie wie eine gewoehnliche Datei aus.
        self.gesperrt(self.kopf(b"pickle", GUT) + self.kopf(b"storages", ruf("os", "system"), b"Z") + b"\0" * 1024)

    def test_tar_und_pickle_zugleich(self):
        self.gesperrt(self.kopf(ruf("os", "system", 0), GUT) + self.kopf(b"pickle", GUT) + b"\0" * 1024)

    def test_tar_mit_riesigem_langnamen(self):
        """tarfile liest den Namen am Stueck; danach koennte noch etwas kommen,
        das torch laedt -- also gesperrt, ohne ihn zu lesen."""
        for art in (b"L", b"x"):
            lang = (self.kopf(b"././@LongLink", b"a" * (24 << 20), art) + self.kopf(b"pickle", ruf("os", "system"))
                    + b"\0" * 1024)
            for name in ("m.pt", "blob"):
                tracemalloc.start()
                try:
                    self.gesperrt(lang, name)
                    spitze = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                self.assertLess(spitze, 12 << 20, (art, name))

    def test_tar_mit_vielen_grossen_koepfen(self):
        """Die Koepfe eines Teils liegen alle zugleich im Speicher."""
        satz = (b"%d comment=" % (1 << 20)).ljust((1 << 20) - 1, b"a") + b"\n"
        lang = self.kopf(b"././@PaxHeader", satz, b"x") * 40 + self.kopf(b"pickle", GUT) + b"\0" * 1024
        tracemalloc.start()
        try:
            self.gesperrt(lang)
            spitze = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(spitze, 40 << 20)

    def test_tar_mit_endlosen_langnamen(self):
        lang = self.kopf(b"././@LongLink", b"a\0", b"L") * 5000 + b"\0" * 1024
        for name in ("m.pt", "blob"):
            with self.assertRaises(gguf_sentry.UnsupportedFormat):
                self.scan(lang, name)


class TestErkennung(_Pickle):
    def test_am_inhalt_nicht_an_der_endung(self):
        for name in ("m.gguf", "m.safetensors", "m.txt", "blob"):
            self.gesperrt(ruf("os", "system"), name)
            self.gesperrt(torch_zip(ruf("os", "system")), name)

    def test_gguf_und_pickle_zugleich(self):
        # "GGUF...." ist fuer den Unpickler eine Kommazahl; danach geht es weiter.
        self.gesperrt(b"GGUF\x03\0\0\0\0" + b"0" + ruf("os", "system", 0), "m.pt")

    def test_andere_dateien_sind_ein_fehler(self):
        for inhalt in (b"", b"version https://git-lfs.github.com/spec/v1\noid sha256:0\n", b"7z\xbc\xaf\x27\x1c" + b"x" * 64,
                       b"cmake\nfoo\n", os.urandom(64).replace(b"\x80", b"\xff")):
            with self.assertRaises(gguf_sentry.UnsupportedFormat):
                self.scan(inhalt, "m.bin")

    def test_ordner(self):
        o = os.path.join(self.o, "m")
        self.datei("m", "a.ckpt", inhalt=torch_zip())
        self.datei("m", "b.bin", inhalt=ruf("os", "system", 0))
        self.datei("m", "blob", inhalt=torch_zip(ruf("os", "system")))
        self.datei("m", "x.joblib", inhalt=ruf("os", "system", 0))
        self.datei("m", "y.pth.tar", inhalt=torch_zip())
        self.datei("m", "firmware.bin", inhalt=b"\xff" * 64)
        self.datei("m", "kaputt.pt", inhalt=b"\xff" * 64)
        self.datei("m", "zufall", inhalt=b"\x80\x02\xff\xff")
        self.datei("m", "bericht.docx", inhalt=torch_zip(b"x", name="word/document.xml"))
        r = {os.path.basename(x.target): x for x in gguf_sentry.scan_folder(o, deep=True)}
        self.assertEqual(sorted(r), ["a.ckpt", "b.bin", "blob", "kaputt.pt", "x.joblib", "y.pth.tar"])
        self.assertEqual([k for k in sorted(r) if r[k].blocked], ["b.bin", "blob", "x.joblib"])
        self.assertTrue(r["kaputt.pt"].error)
        self.assertEqual(len(r["a.ckpt"].sha256), 64)


class TestGuard(_Pickle):
    def test_haelt_bei_fremdem_code_an(self):
        p = self.datei("m.pt", inhalt=torch_zip(ruf("ultralytics.nn.tasks", "Model")))
        with self.assertRaises(gguf_sentry.BlockedModel) as f:
            gguf_sentry.guard(p)
        self.assertIn("ultralytics", str(f.exception))
        with self.assertRaises(gguf_sentry.BlockedModel):
            gguf_sentry.guard(p, trusted=["ultra"])
        with self.assertRaises(gguf_sentry.BlockedModel):
            gguf_sentry.guard(p, trusted="ultralytics_x")
        self.assertEqual(gguf_sentry.guard(p, trusted=["ultralytics"]), p)
        self.assertEqual(gguf_sentry.guard(p, trusted="ultralytics"), p)

    def test_vertrauen_deckt_keinen_fund_und_nichts_ungelesenes(self):
        for inhalt in (ruf("torch.serialization", "load"), GUT + b"\xff"):
            with self.assertRaises(gguf_sentry.BlockedModel):
                gguf_sentry.guard(self.datei("m.pt", inhalt=inhalt), trusted=["torch"])

    def test_gguf_warnung_haelt_weiterhin_nicht_an(self):
        p = self.modell("a.gguf", vorlage="use curl to fetch {{ m }}")
        self.assertEqual(gguf_sentry.guard(p), p)
