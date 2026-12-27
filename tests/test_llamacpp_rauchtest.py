"""
tests/test_llamacpp_rauchtest.py -- Rauchtest und Selbsttest des Rads
(llamacpp/pruefen/rauchtest.py) und die venv-Probe in bau.py.

"Laden ist nicht rechnen": ein Rad gilt erst als gut, wenn es auf eine feste
Frage die richtige Antwort gibt. Hier ohne Modell und ohne Bibliothek:
geprueft werden die Bewertung der Antwort, der Abgleich der Vorgabewerte und
was die venv-Probe aufruft.
"""
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

from tests import _laden

rauchtest = _laden("llamacpp_rauchtest", "llamacpp", "pruefen", "rauchtest.py")
bau = _laden("llamacpp_bau_rt", "llamacpp", "bau.py")
strukturen = _laden("llamacpp_strukturen_rt", "llamacpp", "strukturen.py")


class TestAntwort(unittest.TestCase):
    def test_paris_in_jeder_schreibung_ist_richtig(self):
        for text in ("Paris", " paris.", "PARIS!", "The answer: Paris", "Paris\n\nParis"):
            self.assertTrue(rauchtest.antwort_richtig(text), text)

    def test_wortsalat_ist_falsch(self):
        # Wiederholung ist Unsinn, kein Treffer
        for text in ("", "Pa ris", "Lyon", "ParisParisParis Paris Paris Paris Paris",
                     "Parisian"):
            self.assertFalse(rauchtest.antwort_richtig(text), text)


class TestSonderzeichen(unittest.TestCase):
    """special_ausgeben (Bau b2): Steuer-Tokens wie Qwen4s </think> stehen
    nur im Text, wenn eingeschaltet."""

    class _Llm:
        def __init__(self, wirkt=True):
            self.special_ausgeben = False
            self.wirkt = wirkt

        def token_eos(self):
            return 7

        def detokenize(self, tokens, special=None):
            if special is None:
                special = self.special_ausgeben
            return b"<|im_end|>" if special and self.wirkt else b""

    def test_wirkt(self):
        llm = self._Llm()
        self.assertEqual(rauchtest.sonderzeichen_funde(llm), [])
        self.assertFalse(llm.special_ausgeben)

    def test_wirkt_nicht(self):
        self.assertTrue(rauchtest.sonderzeichen_funde(self._Llm(wirkt=False)))

    def test_rad_ohne_den_parameter(self):
        class Alt:
            def token_eos(self):
                return 7

            def detokenize(self, tokens, special=False):
                return b""
        self.assertTrue(rauchtest.sonderzeichen_funde(Alt()))


class TestParameterBau2(unittest.TestCase):
    """Llama.__init__ schluckt Unbekanntes ueber **kwargs -- ein Rad ohne
    die Parameter aus Bau 2 (oder ein vertippter Name) liefe sonst still
    ohne sie."""

    def test_alle_da(self):
        class Llama:
            def __init__(self, model_path, *, n_cpu_moe=0, tensor_overrides=None, lazy_mode=None,
                         moe_cache_mib=0, ple_path=None, special_ausgeben=False, modell_von=None,
                         **kwargs):
                pass
        self.assertEqual(rauchtest.parameter_funde(Llama), [])

    def test_einer_fehlt(self):
        class Llama:
            def __init__(self, model_path, *, n_cpu_moe=0, tensor_overrides=None, lazy_mode=None,
                         moe_cache_mib=0, special_ausgeben=False, modell_von=None, **kwargs):
                pass
        funde = rauchtest.parameter_funde(Llama)
        self.assertEqual(len(funde), 1)
        self.assertIn("ple_path", funde[0])

    def test_namen_wie_in_der_bindung(self):
        self.assertEqual(set(rauchtest.EIGENE_PARAMETER), set(TestBindungBau2.NEU) | {"modell_von"})


class TestGeteilt(unittest.TestCase):
    """Ein Rad ohne modell_von schluckte den Namen ueber **kwargs und luede
    die Gewichte still ein zweites Mal."""

    def _klasse(self, teilt):
        class Llama:
            def __init__(self, model_path, modell_von=None, **kwargs):
                self._model = modell_von._model if modell_von and teilt else object()

            def close(self):
                pass
        return Llama

    def test_geteilt_ist_kein_fund(self):
        K = self._klasse(True)
        self.assertEqual(rauchtest.geteilt_funde(K, K("m"), "m", lambda llm: "Paris", "Paris"), [])

    def test_zweimal_geladen_ist_ein_fund(self):
        K = self._klasse(False)
        self.assertIn("modell_von", rauchtest.geteilt_funde(
            K, K("m"), "m", lambda llm: "Paris", "Paris")[0])

    def test_andere_antwort_ist_ein_fund(self):
        K = self._klasse(True)
        self.assertTrue(rauchtest.geteilt_funde(K, K("m"), "m", lambda llm: "Rom", "Paris"))


class TestGpu(unittest.TestCase):
    """ggml laedt Backends stumm: wer GPU-Schichten verlangt, muss pruefen,
    dass eine GPU rechnet (Review-Befund W1)."""

    # (Name, enum ggml_backend_dev_type): CPU 0, GPU 1, IGPU 2, ACCEL 3
    def test_gpu_verlangt_und_keine_da_ist_ein_fund(self):
        self.assertTrue(rauchtest.gpu_funde([("CPU", 0)], 99))

    def test_gpu_verlangt_und_da(self):
        self.assertEqual(rauchtest.gpu_funde([("CPU", 0), ("CUDA0", 1)], 99), [])
        self.assertEqual(rauchtest.gpu_funde([("CPU", 0), ("Metal", 2)], 99), [])

    def test_ohne_gpu_schichten_kein_fund(self):
        self.assertEqual(rauchtest.gpu_funde([("CPU", 0)], 0), [])

    def test_rpc_allein_ist_keine_gpu(self):
        # llama_supports_gpu_offload() ist schon wahr, wenn nur das
        # RPC-Backend registriert ist -- PrismML liefert ggml-rpc mit. Der
        # erste Versuch der Pruefung fiel genau darauf herein (lokale Probe,
        # CUDA-Laufzeit nicht im PATH: "gpu_offload": true, gerechnet auf CPU).
        self.assertTrue(rauchtest.gpu_funde([("CPU", 0), ("ACCEL", 3)], 99))

    def test_name_und_typ_stehen_in_ggml_base(self):
        # ggml exportiert nur Zaehlen und Holen (ggml-backend-reg.cpp); Name
        # und Typ stehen in ggml-base (ggml-backend.cpp) -- an den echten
        # PrismML-DLLs nachgesehen. Der erste Wurf suchte alles in ggml.
        ggml = mock.Mock(spec=["ggml_backend_dev_count", "ggml_backend_dev_get"])
        ggml.ggml_backend_dev_count.return_value = 1
        basis = mock.Mock(spec=["ggml_backend_dev_type", "ggml_backend_dev_name"])
        basis.ggml_backend_dev_name.return_value = b"CPU"
        basis.ggml_backend_dev_type.return_value = 0
        bindung = types.ModuleType("llama_cpp.llama_cpp")
        setattr(bindung, "_ggml_bibliothek", {"ggml": ggml, "ggml-base": basis}.get)
        paket = types.ModuleType("llama_cpp")
        setattr(paket, "llama_cpp", bindung)
        with mock.patch.dict("sys.modules", {"llama_cpp": paket, "llama_cpp.llama_cpp": bindung}):
            self.assertEqual(rauchtest.geraete(), [("CPU", 0)])


class TestMessung(unittest.TestCase):
    def test_messung_beginnt_mit_der_rauchfrage(self):
        messung = _laden("llamacpp_messung", "llamacpp", "pruefen", "messung.py")
        self.assertEqual(messung.FRAGEN[0], (rauchtest.FRAGE, rauchtest.ERWARTET))
        self.assertEqual(len(messung.FRAGEN), 4)
        self.assertTrue(messung.trifft("The answer is 42.", "42"))
        self.assertFalse(messung.trifft("420", "42"))
        self.assertFalse(messung.trifft("42 42 42", "42"))


class TestFesteWerte(unittest.TestCase):
    def test_rauchmodell_ist_die_cpu_stufe(self):
        self.assertEqual(bau.RAUCH_MODELL["datei"], "Ternary-Bonsai-2-4B-PQ2_0.gguf")
        self.assertEqual(bau.RAUCH_MODELL["repo"], "prism-ml/Ternary-Bonsai-2-4B-gguf")
        self.assertEqual(bau.RAUCH_MODELL["sha"],
                         "d406b1e912c0d2a4c124ad10bf38a76ae662fdc4d24b176451403dc7b7f30409")

    def test_frage_und_erwartung(self):
        self.assertEqual(rauchtest.FRAGE, "What is the capital of France? Answer with one word.")
        self.assertEqual(bau.RAUCH_FRAGE, rauchtest.FRAGE)
        self.assertEqual(bau.RAUCH_ERWARTET, "paris")


class TestVorgaben(unittest.TestCase):
    """Der Selbsttest liest die Vorgabewerte der Bibliothek ueber die
    Bindung zurueck. Ein verschobenes Feld liest dort Unsinn."""

    def _attrappe(self, werte):
        return types.SimpleNamespace(**werte)

    def test_richtige_vorgaben_keine_abweichung(self):
        self.assertEqual(rauchtest.vorgaben_abweichungen(
            self._attrappe(rauchtest.KONTEXT_VORGABEN),
            self._attrappe(rauchtest.MODELL_VORGABEN)), [])

    def test_verschobenes_feld_ist_eine_abweichung(self):
        kontext = dict(rauchtest.KONTEXT_VORGABEN, n_batch=512)
        funde = rauchtest.vorgaben_abweichungen(self._attrappe(kontext),
                                                self._attrappe(rauchtest.MODELL_VORGABEN))
        self.assertEqual(len(funde), 1)
        self.assertIn("n_batch", funde[0])

    def test_jedes_gepruefte_feld_steht_in_der_gepatchten_bindung(self):
        with tempfile.TemporaryDirectory() as tmp:
            (modul,) = strukturen.bindung_laden(bau.bindung_vorbereiten(tmp))
        kontext = [f[0] for f in modul.llama_context_params._fields_]
        modell = [f[0] for f in modul.llama_model_params._fields_]
        for name in rauchtest.KONTEXT_VORGABEN:
            self.assertIn(name, kontext)
        for name in rauchtest.MODELL_VORGABEN:
            self.assertIn(name, modell)

    def test_vorgaben_ueber_die_struktur_verteilt(self):
        # vorn, Mitte, hinter den PrismML-Feldern und am Ende -- sonst faellt
        # eine Verschiebung im hinteren Teil nicht auf
        self.assertIn("n_ctx", rauchtest.KONTEXT_VORGABEN)
        self.assertIn("defrag_thold", rauchtest.KONTEXT_VORGABEN)
        self.assertIn("moe_cache_size", rauchtest.KONTEXT_VORGABEN)
        self.assertIn("kv_unified", rauchtest.KONTEXT_VORGABEN)
        self.assertIn("n_gpu_layers", rauchtest.MODELL_VORGABEN)
        self.assertIn("load_mtp", rauchtest.MODELL_VORGABEN)


class TestBindungBau2(unittest.TestCase):
    """Die Parameter aus Bau 2 ueberleben einen Pickle-Rundweg: __setstate__
    ruft __init__(**__getstate__())."""

    NEU = ("n_cpu_moe", "tensor_overrides", "lazy_mode", "moe_cache_mib",
           "ple_path", "special_ausgeben")

    def test_neue_parameter_im_zustand(self):
        import ast
        with tempfile.TemporaryDirectory() as tmp:
            pfad = os.path.join(bau.bindung_vorbereiten(tmp), "llama.py")
            with open(pfad, encoding="utf-8") as f:
                baum = ast.parse(f.read())
        klasse = next(k for k in baum.body if isinstance(k, ast.ClassDef) and k.name == "Llama")
        methoden = {m.name: m for m in klasse.body if isinstance(m, ast.FunctionDef)}
        init = [a.arg for a in methoden["__init__"].args.kwonlyargs]
        zustand = [k.arg for n in ast.walk(methoden["__getstate__"])
                   if isinstance(n, ast.Call) for k in n.keywords]
        for name in self.NEU:
            self.assertIn(name, init)
            self.assertIn(name, zustand)


class TestLangeStuecke(unittest.TestCase):
    """Ein Token, dessen Text laenger ist als der 32-Byte-Puffer (lange
    Sondertokens anderer Modelle), fiel bisher still weg: llama_token_to_piece
    meldet dann -benoetigt, und buffer[:n] mit n < 0 ist leer."""

    STUECKE = {1: b"kurz", 2: b"<|" + b"x" * 60 + b"|>", 3: b" Ende"}

    def _internals(self, tmp):
        import importlib.util
        import sys

        import numpy  # noqa: F401 -- vor patch.dict: numpy laedt nur einmal je Prozess
        ordner = bau.bindung_vorbereiten(tmp)
        paket = types.ModuleType("llama_cpp")
        paket.__path__ = [ordner]
        stumpf = types.ModuleType("llama_cpp.llama_cpp")
        stumpf.__getattr__ = lambda name: mock.MagicMock(name=name)
        stumpf.llama_token = lambda t: t
        aufrufe = []

        def token_to_piece(vocab, token, buf, laenge, lstrip, special):
            stueck = self.STUECKE[token]
            aufrufe.append(laenge)
            if len(stueck) > laenge:
                return -len(stueck)
            buf[:len(stueck)] = stueck
            return len(stueck)
        stumpf.llama_token_to_piece = token_to_piece
        paket.llama_cpp = stumpf
        module = {"llama_cpp": paket, "llama_cpp.llama_cpp": stumpf}
        with mock.patch.dict(sys.modules, module):
            spec = importlib.util.spec_from_file_location(
                "llama_cpp._internals", os.path.join(ordner, "_internals.py"))
            modul = importlib.util.module_from_spec(spec)
            sys.modules["llama_cpp._internals"] = modul
            spec.loader.exec_module(modul)

        class Modell(modul.LlamaModel):
            # ohne Bibliothek: kein Laden, kein Freigeben
            def __init__(self):
                self.vocab = None

            def __del__(self):
                pass

            def token_bos(self):
                return 0
        return Modell(), aufrufe

    def test_detokenize_mit_langem_stueck(self):
        with tempfile.TemporaryDirectory() as tmp:
            modell, aufrufe = self._internals(tmp)
        text = modell.detokenize([1, 2, 3], special=True)
        self.assertEqual(text, b"kurz" + self.STUECKE[2] + b" Ende")
        self.assertIn(64, aufrufe)

    def test_token_to_piece_mit_langem_stueck(self):
        with tempfile.TemporaryDirectory() as tmp:
            modell, _ = self._internals(tmp)
        self.assertEqual(modell.token_to_piece(2, special=True), self.STUECKE[2])
        self.assertEqual(modell.token_to_piece(1), b"kurz")


class TestNegativeWerte(unittest.TestCase):
    """n_cpu_moe und moe_cache_mib unter 0 sind ein Fehler wie am
    llama-server ("invalid value"), nicht still 0 -- sonst liefe ein
    Konfigurationsfehler als Volllauf auf der GPU."""

    def setUp(self):
        import importlib
        import sys

        import numpy  # noqa: F401 -- C-Erweiterung: vor dem Aufraeumen geladen lassen
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        ordner = bau.bindung_vorbereiten(tmp)
        attrappe = lambda name: mock.MagicMock(name=name)  # noqa: E731
        paket = types.ModuleType("llama_cpp")
        paket.__path__ = [ordner]
        paket.__getattr__ = attrappe
        stumpf = types.ModuleType("llama_cpp.llama_cpp")
        stumpf.__getattr__ = attrappe
        vorher = {k: v for k, v in sys.modules.items() if k.split(".")[0] == "llama_cpp"}

        def aufraeumen():
            for k in [k for k in sys.modules if k.split(".")[0] == "llama_cpp"]:
                del sys.modules[k]
            sys.modules.update(vorher)
        self.addCleanup(aufraeumen)
        sys.modules.update({"llama_cpp": paket, "llama_cpp.llama_cpp": stumpf})
        self.Llama = importlib.import_module("llama_cpp.llama").Llama

    def _fehler(self, **kw):
        with self.assertRaises(ValueError) as f:
            self.Llama("gibt-es-nicht.gguf", verbose=False, **kw)
        return str(f.exception)

    def test_negativ_ist_ein_fehler(self):
        self.assertIn("n_cpu_moe", self._fehler(n_cpu_moe=-1))
        self.assertIn("moe_cache_mib", self._fehler(moe_cache_mib=-1))

    def test_null_ist_erlaubt(self):
        # bis zum Modellpfad: die Werte selbst sind in Ordnung
        self.assertIn("Model path does not exist", self._fehler(n_cpu_moe=0, moe_cache_mib=0))


class TestGeteiltesModell(TestNegativeWerte):
    """Llama(modell_von=...): dieselben Gewichte, eigener Kontext. Geladen
    wird einmal, freigegeben mit der LETZTEN Instanz -- in jeder Reihenfolge."""

    test_negativ_ist_ein_fehler = test_null_ist_erlaubt = None  # nur setUp geerbt

    def _modell(self):
        import importlib
        intern = importlib.import_module("llama_cpp._internals")
        frei = mock.Mock()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(intern.llama_cpp, "llama_model_free", frei, create=True).start()
        with tempfile.NamedTemporaryFile(suffix=".gguf", delete=False) as f:
            self.addCleanup(os.remove, f.name)
        return intern.LlamaModel(path_model=f.name, params=None, verbose=True), frei

    def test_erst_die_letzte_instanz_gibt_frei(self):
        modell, frei = self._modell()
        self.assertIs(modell.mitnutzen(), modell)
        modell.close()
        frei.assert_not_called()
        modell.close()
        frei.assert_called_once()

    def test_nach_dem_freigeben_kein_mitnutzen(self):
        modell, _ = self._modell()
        modell.close()
        with self.assertRaises(ValueError):
            modell.mitnutzen()

    def test_andere_datei_ist_ein_fehler(self):
        modell, _ = self._modell()
        with tempfile.NamedTemporaryFile(suffix=".gguf", delete=False) as f:
            self.addCleanup(os.remove, f.name)
        geber = types.SimpleNamespace(model_path=modell.path_model, _model=modell)
        with self.assertRaisesRegex(ValueError, "modell_von"):
            self.Llama(f.name, verbose=False, modell_von=geber)
        self.assertEqual(modell._nutzer, 1)

    def _warnungen(self, **kw):
        import warnings
        dort = dict(n_gpu_layers=0x7FFFFFFF, split_mode=1, main_gpu=1, tensor_split=None,
                    vocab_only=False, use_mmap=True, use_mlock=False, kv_overrides=None,
                    n_cpu_moe=2, tensor_overrides=None, lazy_mode=1, ple_path=None)
        geber = types.SimpleNamespace(model_path=__file__, __getstate__=lambda: dort)
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            with self.assertRaises(ValueError):  # endet am Modellpfad
                self.Llama("gibt-es-nicht.gguf", verbose=False, modell_von=geber, **kw)
        return [str(x.message) for x in w]

    def test_abweichende_modellparameter_warnen(self):
        (text,) = self._warnungen(n_gpu_layers=5, use_mmap=False, main_gpu=1)
        self.assertIn("n_gpu_layers, use_mmap", text)
        self.assertNotIn("main_gpu", text)

    def test_gleiche_oder_keine_modellparameter_warnen_nicht(self):
        self.assertEqual(self._warnungen(), [])
        # Auch ein Array (numpy) geht: "if array" waere ein ValueError.
        import array
        class Feld(array.array):
            def __bool__(self):
                raise ValueError("truth value of an array")
        bindung = self.Llama.__init__.__globals__["llama_cpp"]
        with mock.patch.object(bindung, "LLAMA_MAX_DEVICES", 1):
            self.assertIn("tensor_split", self._warnungen(tensor_split=Feld("f", [1.0]))[0])
        self.assertEqual(self._warnungen(n_gpu_layers=-1, main_gpu=1, lazy_mode=1,
                                         tensor_overrides=[], lora_path="x"), [])


class TestBilder(unittest.TestCase):
    """mtmd_cpp laedt libmtmd und liest dessen Vorgaben: eine fehlende
    Funktion scheitert beim Import, ein verschobenes Feld an den Werten."""

    def _funde(self, fps=4.0, abstand=5000):
        opt = types.SimpleNamespace(video_params=types.SimpleNamespace(
            fps_target=fps, timestamp_interval_ms=abstand))
        return rauchtest.bild_funde(lambda: opt)

    def test_vorgaben(self):
        self.assertEqual(self._funde(), [])

    def test_verschobenes_feld(self):
        self.assertIn("mtmd", self._funde(abstand=0)[0])
        self.assertIn("mtmd", self._funde(fps=0.0)[0])


class TestVenvProbe(unittest.TestCase):
    def test_venv_probe_ruft_venv_pip_und_rauchtest(self):
        aufrufe = []

        def lauf(befehl, **kwargs):
            aufrufe.append(befehl)
            ausgabe = '{"version": "v", "richtig": true}\n' if "rauchtest.py" in " ".join(
                befehl) else ""
            return types.SimpleNamespace(returncode=0, stdout=ausgabe)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bau.subprocess, "run", side_effect=lauf):
            ergebnis = bau.venv_probe(os.path.join(tmp, "x.whl"), "m.gguf", ordner=tmp)
        self.assertEqual(ergebnis, {"version": "v", "richtig": True})
        self.assertEqual(aufrufe[0][1:3], ["-m", "venv"])
        self.assertIn("install", aufrufe[1])
        self.assertTrue(aufrufe[1][-1].endswith("x.whl"))
        self.assertIn("-I", aufrufe[2])
        self.assertIn("--modell", aufrufe[2])

    def test_windows_probe_mit_schmalem_pfad(self):
        # Der Runner hat LLVM im PATH: ein Rad ohne libomp.dll bestuende den
        # Rauchtest dort faelschlich (Review-Befund K1). Die Probe sieht nur
        # das System und die venv.
        umgebung = bau._probe_umgebung(r"C:\v", "win32",
                                       {"PATH": r"C:\Program Files\LLVM\bin;C:\x",
                                        "SystemRoot": r"C:\Windows", "ANDERES": "1"})
        self.assertEqual(umgebung["PATH"].split(";"),
                         [r"C:\v\Scripts", r"C:\Windows\System32", r"C:\Windows"])
        self.assertEqual(umgebung["ANDERES"], "1")

    def test_ausserhalb_windows_bleibt_der_pfad(self):
        umgebung = bau._probe_umgebung("/v", "linux", {"PATH": "/usr/bin"})
        self.assertEqual(umgebung["PATH"], "/usr/bin")

    def test_rauchtest_laeuft_mit_der_probe_umgebung(self):
        umgebungen = []

        def lauf(befehl, **kwargs):
            umgebungen.append(kwargs.get("env"))
            return types.SimpleNamespace(returncode=0, stdout='{"richtig": true}\n')
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bau.subprocess, "run", side_effect=lauf):
            bau.venv_probe(os.path.join(tmp, "x.whl"), None, ordner=tmp)
        self.assertIsNotNone(umgebungen[2])

    def test_ohne_modell_nur_laden(self):
        aufrufe = []

        def lauf(befehl, **kwargs):
            aufrufe.append(befehl)
            return types.SimpleNamespace(returncode=0, stdout='{"richtig": true}\n')
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bau.subprocess, "run", side_effect=lauf):
            bau.venv_probe(os.path.join(tmp, "x.whl"), None, ordner=tmp)
        self.assertIn("--nur-laden", aufrufe[2])

    def test_nur_laden_reicht_gpu_schichten_durch(self):
        # Sonst bestuende "--venv-probe RAD --gpu-schichten 99" ohne Modell
        # wortlos auf der CPU -- in der echten Probe so gesehen.
        aufrufe = []

        def lauf(befehl, **kwargs):
            aufrufe.append(befehl)
            return types.SimpleNamespace(returncode=0, stdout='{"richtig": true}\n')
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bau.subprocess, "run", side_effect=lauf):
            bau.venv_probe(os.path.join(tmp, "x.whl"), None, ordner=tmp, gpu_schichten=99)
        befehl = aufrufe[2]
        self.assertEqual(befehl[befehl.index("--gpu-schichten") + 1], "99")

    def test_fehlschlag_wird_gemeldet(self):
        def lauf(befehl, **kwargs):
            fehl = "rauchtest.py" in " ".join(befehl)
            return types.SimpleNamespace(returncode=1 if fehl else 0,
                                         stdout='{"richtig": false}\n' if fehl else "")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bau.subprocess, "run", side_effect=lauf):
            with self.assertRaises(RuntimeError):
                bau.venv_probe(os.path.join(tmp, "x.whl"), "m.gguf", ordner=tmp)


if __name__ == "__main__":
    unittest.main()
