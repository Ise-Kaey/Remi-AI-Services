"""
tests/test_llamacpp_rauchtest.py -- Rauchtest und Selbsttest des Rads
(llamacpp/pruefen/rauchtest.py) und die venv-Probe in bau.py.

"Laden ist nicht rechnen": ein Rad gilt erst als gut, wenn es auf eine feste
Frage die richtige Antwort gibt. Hier ohne Modell und ohne Bibliothek:
geprueft werden die Bewertung der Antwort, der Abgleich der Vorgabewerte und
was die venv-Probe aufruft.
"""
import os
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
        self.assertEqual(rauchtest.basis_namen(("ggml.dll",)), ("ggml-base.dll",))
        self.assertEqual(rauchtest.basis_namen(("libggml.so.0", "libggml.so")),
                         ("libggml-base.so.0", "libggml-base.so"))
        self.assertEqual(rauchtest.basis_namen(("libggml.0.dylib", "libggml.dylib")),
                         ("libggml-base.0.dylib", "libggml-base.dylib"))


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
