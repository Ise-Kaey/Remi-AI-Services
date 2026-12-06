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
import json
import os
import shutil
import subprocess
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


class TestVergleich(unittest.TestCase):
    def setUp(self):
        self.py = strukturen.ctypes_werte([_Kopf], {"GGML_TYPE_COUNT": 40}, anonym=("_Wert",))

    def test_form(self):
        self.assertEqual(self.py["strukturen"]["_Kopf"]["sizeof"], ctypes.sizeof(_Kopf))
        self.assertEqual(self.py["strukturen"]["_Kopf"]["felder"],
                         {"a": 0, "b": 8, "wert": 16})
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
            self.assertFalse(os.path.exists(os.path.join(paket, "mtmd_cpp.py")))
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

    def _gepatcht(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (modul,) = strukturen.bindung_laden(bau.bindung_vorbereiten(tmp))
        return modul

    def test_backends_werden_geladen_wenn_keiner_da_ist(self):
        # GGML_BACKEND_DL (PrismML und der eigene Bau): CPU-, CUDA-, Metal-
        # und Vulkan-Backend sind eigene Bibliotheken. Ohne diesen Aufruf
        # scheitert jedes Modell an "no backends are loaded".
        import pathlib
        import tempfile
        modul = self._gepatcht()
        aufrufe = []

        class _Ggml:
            def __init__(self, pfad, **kwargs):
                aufrufe.append(("laden", os.path.basename(pfad)))
                # vorher keins, danach eins
                self.ggml_backend_reg_count = mock.Mock(side_effect=[0, 1])
                self.ggml_backend_load_all_from_path = mock.Mock(
                    side_effect=lambda p: aufrufe.append(("alle", p)))
        with tempfile.TemporaryDirectory() as tmp:
            name = {"win32": "ggml.dll", "darwin": "libggml.0.dylib"}.get(
                __import__("sys").platform, "libggml.so.0")
            open(os.path.join(tmp, name), "wb").close()
            with mock.patch.object(modul.ctypes, "CDLL", _Ggml):
                self.assertTrue(modul._ggml_backends_laden(pathlib.Path(tmp)))
        self.assertEqual(aufrufe, [("laden", name), ("alle", tmp.encode("utf-8"))])

    def test_kein_backend_ladbar_ist_ein_lauter_fehler(self):
        # ggml laedt in Release-Bauten STUMM (NDEBUG -> silent). Ohne diese
        # Pruefung kaeme der Fehler erst beim Modell und ohne Grund
        # (Review-Befund W1) -- z. B. wenn libomp.dll fehlt.
        import pathlib
        import tempfile
        modul = self._gepatcht()
        ggml = mock.Mock()
        ggml.ggml_backend_reg_count.return_value = 0
        with tempfile.TemporaryDirectory() as tmp:
            name = {"win32": "ggml.dll", "darwin": "libggml.0.dylib"}.get(
                __import__("sys").platform, "libggml.so.0")
            open(os.path.join(tmp, name), "wb").close()
            with mock.patch.object(modul.ctypes, "CDLL", return_value=ggml):
                with self.assertRaises(RuntimeError):
                    modul._ggml_backends_laden(pathlib.Path(tmp))

    def test_keine_ggml_bibliothek_kein_aufruf(self):
        import pathlib
        import tempfile
        modul = self._gepatcht()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(modul.ctypes, "CDLL", side_effect=AssertionError):
            self.assertFalse(modul._ggml_backends_laden(pathlib.Path(tmp)))

    def test_vorhandene_backends_bleiben(self):
        # Ein Bau ohne GGML_BACKEND_DL hat seine Backends schon: nichts laden.
        import pathlib
        import tempfile
        modul = self._gepatcht()
        ggml = mock.Mock()
        ggml.ggml_backend_reg_count.return_value = 2
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "ggml.dll"), "wb").close()
            open(os.path.join(tmp, "libggml.so.0"), "wb").close()
            open(os.path.join(tmp, "libggml.0.dylib"), "wb").close()
            with mock.patch.object(modul.ctypes, "CDLL", return_value=ggml):
                self.assertFalse(modul._ggml_backends_laden(pathlib.Path(tmp)))
        ggml.ggml_backend_load_all_from_path.assert_not_called()

    def test_ungepatcht_fehlen_welche(self):
        # Gegenprobe: die Pruefung kann scheitern.
        self.assertIn("llama_model_meta_arr_n",
                      bau.fehlende_funktionen(os.path.join(bau.BINDUNG, "llama_cpp")))


if __name__ == "__main__":
    unittest.main()
