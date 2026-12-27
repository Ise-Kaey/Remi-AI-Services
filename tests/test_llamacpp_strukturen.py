"""
tests/test_llamacpp_strukturen.py -- passt die Python-Bindung zu PrismMLs
llama.h? (llamacpp/strukturen.py)

Die Bindung liest die C-Strukturen ueber ctypes. Weicht ein Feld ab, laedt sie
trotzdem -- und liest jeden Parameter dahinter verschoben: stiller Unsinn. Die
Pruefung vergleicht sizeof/offsetof aus einem kompilierten Programm mit den
ctypes-Werten, dazu die Konstanten und ob jede gebundene Funktion in den
Koepfen steht. Hier ohne Compiler: geprueft wird, was erzeugt und verglichen
wird. Den echten Lauf macht ``bau.py --strukturen``.
"""
import ctypes
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests import _laden

strukturen = _laden("llamacpp_strukturen", "llamacpp", "strukturen.py")
bau = _laden("llamacpp_bau_s", "llamacpp", "bau.py")


class _Wert(ctypes.Union):
    _fields_ = [("val_i64", ctypes.c_int64), ("val_f64", ctypes.c_double)]


class _Kopf(ctypes.Structure):
    _fields_ = [("a", ctypes.c_int32), ("b", ctypes.c_int64), ("wert", _Wert)]


class _OhneFelder(ctypes.Structure):
    pass


def _modul(**klassen):
    m = types.ModuleType("attrappe")
    for name, klasse in klassen.items():
        setattr(m, name, klasse)
        klasse.__module__ = "attrappe"
    for name, wert in (("LLAMA_FTYPE_MOSTLY_PQ2_0", 141), ("GGML_TYPE_COUNT", 40),
                       ("LLAMA_VERSION_TEXT", "nur Text"),  # keine Zahl -> keine Konstante
                       ("llama_klein", 3),                  # kein GROSSNAME -> keine Konstante
                       ("LLAMA_WAHR", True)):               # bool ist keine Konstante
        setattr(m, name, wert)
    return m


class TestErfassen(unittest.TestCase):
    def test_strukturen_nur_mit_feldern_und_ohne_ausnahmen(self):
        m = _modul(_Kopf=_Kopf, _OhneFelder=_OhneFelder, _Wert=_Wert)
        namen = [k.__name__ for k in strukturen.strukturen([m], ausnahmen=("_Wert",))]
        self.assertEqual(namen, ["_Kopf"])

    def test_konstanten_nur_ganze_zahlen_mit_grossnamen(self):
        self.assertEqual(strukturen.konstanten([_modul()]),
                         {"GGML_TYPE_COUNT": 40, "LLAMA_FTYPE_MOSTLY_PQ2_0": 141})

    def test_nur_konstanten_aus_den_koepfen_werden_verglichen(self):
        # LLAMA_VOCAB_PRE_TYPE_* spiegeln eine interne Aufzaehlung (src/) --
        # gegen die Koepfe nicht pruefbar, also nicht ins Programm.
        konst = {"LLAMA_FTYPE_MOSTLY_PQ2_0": 141, "LLAMA_VOCAB_PRE_TYPE_GPT2": 7,
                 "LLAMA_FTYPE_MOSTLY_Q2_0": 41}
        kopf = "LLAMA_FTYPE_MOSTLY_PQ2_0 = 141,\n LLAMA_FTYPE_MOSTLY_Q2_0 = 41,"
        geprueft, uebrig = strukturen.nur_in_koepfen(konst, [kopf])
        self.assertEqual(geprueft, {"LLAMA_FTYPE_MOSTLY_PQ2_0": 141,
                                    "LLAMA_FTYPE_MOSTLY_Q2_0": 41})
        self.assertEqual(uebrig, ["LLAMA_VOCAB_PRE_TYPE_GPT2"])

    def test_teilname_zaehlt_nicht(self):
        geprueft, _ = strukturen.nur_in_koepfen({"LLAMA_FTYPE_MOSTLY_Q2": 1},
                                                ["LLAMA_FTYPE_MOSTLY_Q2_0 = 41"])
        self.assertEqual(geprueft, {})

    def test_ausnahmen_gelten_auch_fuer_konstanten(self):
        self.assertEqual(strukturen.konstanten([_modul()], ausnahmen=("GGML_TYPE_COUNT",)),
                         {"LLAMA_FTYPE_MOSTLY_PQ2_0": 141})


class TestProgramm(unittest.TestCase):
    def setUp(self):
        self.text = strukturen.c_programm([_Kopf], {"GGML_TYPE_COUNT": 40},
                                          ["llama.h", "mtmd.h"], anonym=("_Wert",))

    def test_cpp_mit_blossen_typnamen(self):
        # C++: "struct llama_model_params" und "typedef struct {} mtmd_caps"
        # gehen beide unter dem blossen Namen.
        self.assertIn('#include "llama.h"', self.text)
        self.assertIn('#include "mtmd.h"', self.text)
        self.assertIn("sizeof(_Kopf)", self.text)
        self.assertIn("offsetof(_Kopf, a)", self.text)
        self.assertIn("offsetof(_Kopf, b)", self.text)

    def test_anonyme_union_ueber_ihr_erstes_feld(self):
        # C kennt kein Feld "wert" -- die Union ist anonym.
        self.assertIn("offsetof(_Kopf, val_i64)", self.text)
        self.assertNotIn("offsetof(_Kopf, wert)", self.text)

    def test_konstanten_als_ganze_zahl(self):
        self.assertIn("(long long)(GGML_TYPE_COUNT)", self.text)

    def test_feldtypen_und_prototypen_fragt_der_compiler(self):
        # decltype statt einer Suche im Text: ein Kommentar im Kopf genuegt nicht.
        text = strukturen.c_programm([_Kopf], {}, [], anonym=("_Wert",),
                                     funktionen={"llama_n_ctx": ["ganz4u", "zeiger8"]})
        self.assertIn("typ<decltype(_Kopf::a)>()", text)
        self.assertIn("typ<decltype(_Kopf::val_i64)>()", text)
        self.assertIn("Prototyp<decltype(llama_n_ctx)>", text)


class TestVergleich(unittest.TestCase):
    def setUp(self):
        self.py = strukturen.ctypes_werte([_Kopf], {"GGML_TYPE_COUNT": 40}, anonym=("_Wert",))

    def test_form(self):
        self.assertEqual(self.py["strukturen"]["_Kopf"]["sizeof"], ctypes.sizeof(_Kopf))
        self.assertEqual(self.py["strukturen"]["_Kopf"]["felder"],
                         {"a": 0, "b": 8, "wert": 16})
        self.assertEqual(self.py["strukturen"]["_Kopf"]["typen"],
                         {"a": "ganz4", "b": "ganz8", "wert": "ganz8"})
        self.assertEqual(self.py["konstanten"], {"GGML_TYPE_COUNT": 40})

    def test_gleiche_werte_keine_abweichung(self):
        self.assertEqual(strukturen.abweichungen(self.py, self.py), [])

    def test_verschobenes_feld_ist_eine_abweichung(self):
        c = json.loads(json.dumps(self.py))
        c["strukturen"]["_Kopf"]["felder"]["b"] = 16
        c["strukturen"]["_Kopf"]["sizeof"] = 40
        self.assertEqual(len(strukturen.abweichungen(c, self.py)), 2)

    def test_fehlende_struktur_im_c_ist_eine_abweichung(self):
        self.assertTrue(strukturen.abweichungen({"strukturen": {}, "konstanten": {}}, self.py))

    def test_andere_konstante_ist_eine_abweichung(self):
        c = json.loads(json.dumps(self.py))
        c["konstanten"]["GGML_TYPE_COUNT"] = 44
        self.assertEqual(strukturen.abweichungen(c, self.py),
                         ["Konstante GGML_TYPE_COUNT: C 44, Bindung 40"])

    def test_anderer_feldtyp_gleicher_groesse_ist_eine_abweichung(self):
        # float statt int32: gleiche Groesse, gleicher Offset, falscher Wert.
        c = json.loads(json.dumps(self.py))
        c["strukturen"]["_Kopf"]["typen"]["a"] = "gleit4"
        self.assertEqual(strukturen.abweichungen(c, self.py),
                         ["Struktur _Kopf.a: Typ C gleit4, Bindung ganz4"])

    def test_aufzaehlung_im_kopf_ist_eine_ganze_zahl(self):
        # GCC legt enum ohne negative Werte unsigned ab, MSVC als int.
        c = json.loads(json.dumps(self.py))
        c["strukturen"]["_Kopf"]["typen"]["a"] = "enum4"
        self.assertEqual(strukturen.abweichungen(c, self.py), [])
        c["strukturen"]["_Kopf"]["typen"]["a"] = "enum8"
        self.assertEqual(len(strukturen.abweichungen(c, self.py)), 1)

    def test_prototypen(self):
        py = strukturen.ctypes_werte([], {}, funktionen={"f": ["void", "zeiger8", "ganz4"]})
        gleich = {"funktionen": {"f": ["void", "zeiger8", "enum4"]}}
        self.assertEqual(strukturen.abweichungen(gleich, py), [])
        for anders in (["void", "zeiger8"], ["void", "zeiger8", "gleit4"],
                       ["ganz4", "zeiger8", "ganz4"]):
            self.assertEqual(len(strukturen.abweichungen({"funktionen": {"f": anders}}, py)), 1)
        self.assertEqual(len(strukturen.abweichungen({"funktionen": {}}, py)), 1)

    def test_ctypes_typen(self):
        for typ, soll in ((None, "void"), (ctypes.c_bool, "bool1"), (ctypes.c_uint8, "ganz1u"),
                          (ctypes.c_char_p, "zeiger8"), (ctypes.c_void_p, "zeiger8"),
                          (ctypes.POINTER(_Kopf), "zeiger8"), (ctypes.CFUNCTYPE(None), "zeiger8"),
                          (ctypes.c_float, "gleit4"), (ctypes.c_double, "gleit8"),
                          (ctypes.c_char * 128, "feld128"), (_Kopf, "struktur24")):
            self.assertEqual(strukturen.typ_name(typ), soll)

    def test_ausgabe_des_programms_lesen(self):
        text = json.dumps(self.py)
        self.assertEqual(strukturen.c_ausgabe_lesen("Vorspann\n" + text + "\n"), self.py)


class TestFunktionen(unittest.TestCase):
    QUELLE = '''
@ctypes_function("llama_model_load_from_file", [ctypes.c_char_p], llama_model_p_ctypes)
def llama_model_load_from_file(path): ...
@ctypes_function(
    "llama_model_meta_arr_n", [llama_model_p_ctypes, ctypes.c_char_p], ctypes.c_int32
)
def llama_model_meta_arr_n(model, key): ...
@ctypes_function("llama_batch_init", [ctypes.c_int32], llama_batch, enabled=False)
def llama_batch_init(n): ...
'''
    KOPF = '''
    LLAMA_API struct llama_model * llama_model_load_from_file(
                             const char * path_model,
              struct llama_model_params   params);
    DEPRECATED(LLAMA_API struct llama_batch llama_batch_init(int32_t n), "alt");
'''

    def test_fehlende_funktion_wird_gefunden(self):
        self.assertEqual(strukturen.fehlende_funktionen([self.QUELLE], [self.KOPF]),
                         ["llama_model_meta_arr_n"])

    def test_nur_im_kommentar_genannt_ist_nicht_vorhanden(self):
        for kommentar in ("// siehe llama_model_meta_arr_n()\n",
                          "/* llama_model_meta_arr_n(model, key)\n   entfaellt */"):
            self.assertEqual(
                strukturen.fehlende_funktionen([self.QUELLE], [self.KOPF + kommentar]),
                ["llama_model_meta_arr_n"])

    def test_vorhandene_auch_hinter_deprecated(self):
        self.assertNotIn("llama_batch_init",
                         strukturen.fehlende_funktionen([self.QUELLE], [self.KOPF]))


class TestEchteBindung(unittest.TestCase):
    """Die Bindung im Repo laedt OHNE Bibliothek (Attrappe fuer den Lader)."""

    def test_bindung_laedt_ohne_bibliothek(self):
        module = strukturen.bindung_laden(os.path.join(bau.BINDUNG, "llama_cpp"))
        namen = [k.__name__ for k in strukturen.strukturen(module, bau.STRUKTUR_AUSNAHMEN)]
        self.assertIn("llama_model_params", namen)
        self.assertIn("llama_context_params", namen)
        self.assertNotIn("llama_model_kv_override_value", namen)  # anonym

    def test_gebundene_funktionen_mit_prototyp(self):
        # Nur was argtypes hat, ist gebunden; auch die direkt aus ggml geholten.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            module = strukturen.bindung_laden(bau.bindung_vorbereiten(tmp))
        funktionen = strukturen.funktionen(module)
        self.assertGreater(len(funktionen), 200)
        self.assertEqual(funktionen["llama_n_ctx"], ["ganz4u", "zeiger8"])
        self.assertEqual(funktionen["llama_free"], ["void", "zeiger8"])
        self.assertEqual(funktionen["ggml_backend_reg_count"], ["ganz8u"])
        self.assertEqual(funktionen["ggml_backend_load_all_from_path"], ["void", "zeiger8"])
        self.assertEqual(funktionen["ggml_backend_cpu_buffer_type"], ["zeiger8"])

    def test_laden_hinterlaesst_kein_llama_cpp(self):
        vorher = {n: m for n, m in __import__("sys").modules.items()
                  if n == "llama_cpp" or n.startswith("llama_cpp.")}
        strukturen.bindung_laden(os.path.join(bau.BINDUNG, "llama_cpp"))
        nachher = {n: m for n, m in __import__("sys").modules.items()
                   if n == "llama_cpp" or n.startswith("llama_cpp.")}
        self.assertEqual(vorher, nachher)


@unittest.skipUnless(shutil.which("git"), "git fehlt")
class TestPatch(unittest.TestCase):
    def test_patch_greift_auf_die_quellkopie(self):
        ergebnis = subprocess.run(
            ["git", "apply", "--check", "--directory", "llamacpp/bindung",
             os.path.join("llamacpp", "bindung.patch")],
            cwd=os.path.dirname(bau.HIER), capture_output=True, text=True)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)


class TestGepatchteBindungPasstZuDenKoepfen(unittest.TestCase):
    """Ohne Compiler pruefbar: jede gebundene Funktion steht in PrismMLs
    Koepfen. Sonst scheitert schon ``import llama_cpp`` (getattr auf die
    Bibliothek)."""

    def test_keine_gebundene_funktion_fehlt(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            paket = bau.bindung_vorbereiten(tmp)
            self.assertEqual(bau.fehlende_funktionen(paket), [])

    def test_gepatcht_liest_die_prism_felder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            paket = bau.bindung_vorbereiten(tmp)
            self.assertFalse(os.path.exists(os.path.join(paket, "llama_cpp_ext.py")))
            (modul,) = strukturen.bindung_laden(paket)
        kontext = [f[0] for f in modul.llama_context_params._fields_]
        self.assertIn("path_kv_mean_center", kontext)
        self.assertNotIn("moe_cache_cpu_share", kontext)
        self.assertEqual(kontext.index("defrag_thold"), kontext.index("yarn_orig_ctx") + 1)
        self.assertEqual(modul.llama_model_params._fields_[0][0], "dspark_head_source")
        self.assertEqual(modul.LLAMA_FTYPE_MOSTLY_PQ2_0, 141)
        self.assertFalse(hasattr(modul, "LLAMA_DFLASH_VARIANT_DSPARK"))
        # Aus dem MSVC-Lauf: PrismMLs ggml.h und Altlasten der Bindung 0.3.38
        self.assertEqual(modul.GGML_TYPE_COUNT, 146)
        self.assertEqual(modul.GGML_TYPE_PQ2_0M, 145)
        self.assertEqual((modul.LLAMA_SESSION_VERSION, modul.LLAMA_STATE_SEQ_VERSION), (11, 4))
        self.assertEqual(modul.llama_opt_params._fields_[-1][0], "optimizer_type")

    def test_bilder_nach_prismmls_koepfen(self):
        # mtmd_helper_init_opt geht beim Laden jedes Bildes als Wert hinueber.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            module = strukturen.bindung_laden(bau.bindung_vorbereiten(tmp), bau.BINDUNG_MODULE)
        mtmd = module[1]
        self.assertEqual([f[0] for f in mtmd.mtmd_helper_video_init_params._fields_],
                         ["fps_target", "ffmpeg_bin_dir", "timestamp_interval_ms"])
        funktionen = strukturen.funktionen(module)
        self.assertIn("mtmd_helper_bitmap_init_from_buf", funktionen)
        self.assertIn("llama_n_ctx", funktionen)
        self.assertNotIn("mtmd_helper_get_media_meta", funktionen)
        self.assertEqual(strukturen.konstanten(module)["MTMD_INPUT_CHUNK_TYPE_IMAGE"], 1)

    def test_interne_koepfe_zaehlen_nicht(self):
        texte = "\n".join(bau._koepfe_lesen(bau.QUELLE))
        self.assertIn("mtmd_helper_eval_chunk_single", texte)
        self.assertNotIn("struct clip_ctx", texte)

    def _gepatcht(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (modul,) = strukturen.bindung_laden(bau.bindung_vorbereiten(tmp))
        return modul

    def _ggml(self, anzahl):
        ggml = mock.Mock(spec=["ggml_backend_reg_count", "ggml_backend_load_all_from_path"])
        ggml.ggml_backend_reg_count.side_effect = anzahl
        return ggml

    def test_backends_werden_geladen_wenn_keiner_da_ist(self):
        # GGML_BACKEND_DL (PrismML und der eigene Bau): CPU-, CUDA-, Metal-
        # und Vulkan-Backend sind eigene Bibliotheken. Ohne diesen Aufruf
        # scheitert jedes Modell an "no backends are loaded".
        import pathlib
        modul, ggml = self._gepatcht(), self._ggml([0, 1])
        self.assertTrue(modul._ggml_backends_laden(ggml, pathlib.Path("lib")))
        ggml.ggml_backend_load_all_from_path.assert_called_once_with(b"lib")

    def test_openmp_aus_dem_rad_vor_den_backends(self):
        # ggml laedt seine Backends mit blossem LoadLibraryW; deren vcomp140
        # suchte Windows sonst nur im System und im PATH, nicht im Rad.
        import pathlib
        import tempfile
        modul, ggml, folge = self._gepatcht(), self._ggml([0, 1]), []
        ggml.ggml_backend_load_all_from_path.side_effect = lambda p: folge.append("backends")
        with tempfile.TemporaryDirectory() as tmp:
            # CUDA daneben gelegt: bis b1 fand Windows es ueber den PATH-Eintrag.
            namen = ["vcomp140.dll", "cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll"]
            for name in namen:
                open(os.path.join(tmp, name), "wb").close()
            with mock.patch.object(modul.ctypes, "CDLL", side_effect=folge.append):
                modul._ggml_backends_laden(ggml, pathlib.Path(tmp))
            self.assertEqual(folge, [os.path.join(tmp, n) for n in namen] + ["backends"])

    def test_kein_backend_ladbar_ist_ein_lauter_fehler(self):
        # ggml laedt in Release-Bauten STUMM (NDEBUG -> silent). Ohne diese
        # Pruefung kaeme der Fehler erst beim Modell und ohne Grund
        # (Review-Befund W1) -- z. B. wenn libomp.dll fehlt.
        import pathlib
        with self.assertRaises(RuntimeError):
            self._gepatcht()._ggml_backends_laden(self._ggml([0, 0]), pathlib.Path("lib"))

    def test_vorhandene_backends_bleiben(self):
        # Ein Bau ohne GGML_BACKEND_DL hat seine Backends schon: nichts laden.
        import pathlib
        ggml = self._ggml([2])
        self.assertFalse(self._gepatcht()._ggml_backends_laden(ggml, pathlib.Path("lib")))
        ggml.ggml_backend_load_all_from_path.assert_not_called()

    def test_ggml_ist_die_kopie_die_llama_nutzt(self):
        # Ein zweites Laden ueber den Pfad traefe bei gesetztem LD_LIBRARY_PATH
        # eine andere Kopie als libllama -- und die haette keine Backends.
        import pathlib
        import tempfile
        modul = self._gepatcht()
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "ggml.dll"), "wb").close()
            open(os.path.join(tmp, "libggml.so.0"), "wb").close()
            with mock.patch.object(modul, "_base_path", pathlib.Path(tmp)), \
                    mock.patch.object(modul.ctypes, "CDLL", side_effect=lambda n: n) as laden:
                for plattform in ("linux", "darwin"):
                    with mock.patch("sys.platform", plattform):
                        self.assertIs(modul._ggml_bibliothek("ggml"), modul._lib)
                laden.assert_not_called()
                # GetProcAddress sucht nicht in den Abhaengigkeiten: unter
                # Windows das schon geladene Modul, ueber seinen Namen.
                with mock.patch("sys.platform", "win32"):
                    self.assertEqual(modul._ggml_bibliothek("ggml"), "ggml.dll")

    def test_ungepatcht_fehlen_welche(self):
        # Gegenprobe: die Pruefung kann scheitern.
        self.assertIn("llama_model_meta_arr_n",
                      bau.fehlende_funktionen(os.path.join(bau.BINDUNG, "llama_cpp")))


class TestLaderFindetDasRad(unittest.TestCase):
    def test_llama_und_mtmd_unter_dem_namen_im_rad(self):
        """
        Lauf 52121134385 (27.12.2026): Linux und macOS rot, weil im Rad
        libmtmd.so.0 lag und die Bindung libmtmd.so suchte. Hier treffen
        Radbau und Lader aufeinander.
        """
        bau_namen = {
            "linux-cpu": ("linux", ("lib%s.so", "lib%s.so.0", "lib%s.so.0.7.0")),
            "macos-arm64": ("darwin", ("lib%s.dylib", "lib%s.0.dylib", "lib%s.0.7.0.dylib"))}
        for variante, (plattform, muster) in bau_namen.items():
            with self.subTest(variante=variante), tempfile.TemporaryDirectory() as tmp:
                bin_ordner, lib = os.path.join(tmp, "bin"), os.path.join(tmp, "lib")
                os.makedirs(bin_ordner)
                os.makedirs(lib)
                for stamm in ("llama", "mtmd", "ggml"):
                    for m in muster:
                        open(os.path.join(bin_ordner, m % stamm), "wb").close()
                for name in bau.lib_dateien(bin_ordner, variante):
                    open(os.path.join(lib, name), "wb").close()
                pfad = os.path.join(bau.bindung_vorbereiten(tmp), "_ctypes_extensions.py")
                spec = importlib.util.spec_from_file_location("_lader_" + plattform, pfad)
                modul = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(modul)
                with mock.patch.object(sys, "platform", plattform), \
                        mock.patch.object(modul.ctypes, "CDLL", side_effect=lambda p, **_: p):
                    for stamm in ("llama", "mtmd"):
                        geladen = modul.load_shared_library(stamm, pathlib.Path(lib))
                        # der SONAME: genau so verlangt ihn libmtmd von libllama
                        self.assertEqual(os.path.basename(geladen), muster[1] % stamm)


class TestLaderUnterWindows(unittest.TestCase):
    """winmode=0 (RTLD_GLOBAL ist dort 0) hiess die alte Suchreihenfolge: eine
    ggml.dll im Arbeitsordner gewann gegen die des Rads."""

    def test_keine_alte_suchreihenfolge_und_kein_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfad = os.path.join(bau.bindung_vorbereiten(tmp), "_ctypes_extensions.py")
            spec = importlib.util.spec_from_file_location("erweiterung_probe", pfad)
            modul = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modul)
            lib = os.path.join(tmp, "llama.dll")
            open(lib, "wb").close()
            with mock.patch("sys.platform", "win32"), \
                    mock.patch.dict(os.environ, {"PATH": "vorher"}, clear=True), \
                    mock.patch.object(os, "add_dll_directory", create=True) as ordner, \
                    mock.patch.object(modul.ctypes, "CDLL") as laden:
                modul.load_shared_library("llama", pathlib.Path(tmp))
                self.assertEqual(os.environ["PATH"], "vorher")
            laden.assert_called_once_with(lib)
            ordner.assert_called_with(tmp)


if __name__ == "__main__":
    unittest.main()
