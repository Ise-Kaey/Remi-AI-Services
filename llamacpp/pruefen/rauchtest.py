"""
llamacpp/pruefen/rauchtest.py -- rechnet das installierte Rad richtig?

Laeuft in einer FRISCHEN venv, in die nur das Rad (mit seinen
Abhaengigkeiten) installiert ist -- nicht im Prozess des Bauskripts:

    python -I rauchtest.py --modell Ternary-Bonsai-2-4B-PQ2_0.gguf
    python -I rauchtest.py --nur-laden

Drei Stufen:

  1. Selbsttest: die Vorgabewerte der Bibliothek ueber die Bindung
     zuruecklesen (llama_context_default_params, llama_model_default_params).
     Ein verschobenes Feld liest hier Unsinn -- vor jedem Modell.
  2. Rauchtest: eine feste Frage, gierig beantwortet. "Laden ist nicht
     rechnen": ein falsch rechnender Typ (PQ2_0) laedt, liefert aber
     Wortsalat.
  3. Eigene Parameter: Llama kennt sie (parameter_funde, schon im
     Selbsttest), geladen mit n_cpu_moe und tensor_overrides, danach
     special_ausgeben (sonderzeichen_funde) und modell_von (geteilt_funde).

Ausgabe: EINE JSON-Zeile {"version", "system_info", "vorgaben", "antwort",
"richtig", "tokens_je_s"}. Rueckgabe 0 nur, wenn alles stimmt.

Nur Standardbibliothek und llama_cpp aus der venv. Die Vorgabewerte sind
die von PrismMLs llama-context.cpp/llama-model.cpp (prism-b12397-30256a2).
"""
import argparse
import json
import re
import sys
import time

FRAGE = "What is the capital of France? Answer with one word."
ERWARTET = "paris"

#: llama_context_default_params() bei PrismML -- ueber die Struktur verteilt,
#: damit eine Verschiebung an jeder Stelle auffaellt.
KONTEXT_VORGABEN = {
    "n_ctx": 512,
    "n_batch": 2048,
    "n_ubatch": 512,
    "n_seq_max": 1,
    "yarn_ext_factor": -1.0,
    "yarn_orig_ctx": 0,
    "defrag_thold": -1.0,
    "type_k": 1,            # GGML_TYPE_F16
    "type_v": 1,
    "moe_cache_size": 0,
    "offload_kqv": True,
    "no_perf": True,
    "op_offload": True,
    "swa_full": True,
    "kv_unified": False,
}

#: llama_model_default_params() bei PrismML.
MODELL_VORGABEN = {
    "n_gpu_layers": -1,
    "main_gpu": 0,
    "vocab_only": False,
    "use_extra_bufts": True,
    "load_mtp": False,
}


def antwort_richtig(text: str) -> bool:
    """``paris`` als eigenes Wort, ein- oder zweimal. Oefter ist eine
    Schleife, kein Treffer."""
    woerter = re.findall(r"[a-z]+", text.casefold())
    return 1 <= woerter.count(ERWARTET) <= 2


def vorgaben_abweichungen(kontext, modell) -> list:
    funde = []
    for name, objekt, soll in ([("kontext", kontext, KONTEXT_VORGABEN),
                                ("modell", modell, MODELL_VORGABEN)]):
        for feld, wert in soll.items():
            ist = getattr(objekt, feld)
            if ist != wert:
                funde.append("%s.%s: gelesen %r, erwartet %r" % (name, feld, ist, wert))
    return funde


#: enum ggml_backend_dev_type: GPU und IGPU rechnen auf der Grafik.
_GPU_TYPEN = (1, 2)


def basis_namen(namen) -> tuple:
    """Die Namen von ggml-base zu denen von ggml (``ggml.dll`` ->
    ``ggml-base.dll``, ``libggml.so.0`` -> ``libggml-base.so.0``)."""
    return tuple(re.sub(r"^(lib)?ggml\.", r"\1ggml-base.", n) for n in namen)


def _laden(ordner, namen):
    import ctypes
    for name in namen:
        if (ordner / name).exists():
            return ctypes.CDLL(str(ordner / name))
    return None


def geraete() -> list:
    """(Name, Typ) jedes Geraets, das ggml geladen hat -- direkt bei ggml
    gefragt. NICHT llama_supports_gpu_offload(): das ist schon wahr, wenn
    nur das RPC-Backend registriert ist (PrismML liefert ggml-rpc mit).

    Zaehlen und Holen exportiert ggml, Name und Typ ggml-base."""
    import ctypes
    from llama_cpp import llama_cpp as bindung

    # _GGML_NAMEN bringt erst bindung.patch mit (Upstream kennt es nicht)
    namen = getattr(bindung, "_GGML_NAMEN", {}).get(sys.platform,
                                                     ("libggml.so.0", "libggml.so"))
    ggml = _laden(bindung._base_path, namen)
    basis = _laden(bindung._base_path, basis_namen(namen))
    if ggml is None or basis is None:
        return []
    ggml.ggml_backend_dev_count.restype = ctypes.c_size_t
    ggml.ggml_backend_dev_get.argtypes = [ctypes.c_size_t]
    ggml.ggml_backend_dev_get.restype = ctypes.c_void_p
    basis.ggml_backend_dev_type.argtypes = [ctypes.c_void_p]
    basis.ggml_backend_dev_type.restype = ctypes.c_int
    basis.ggml_backend_dev_name.argtypes = [ctypes.c_void_p]
    basis.ggml_backend_dev_name.restype = ctypes.c_char_p
    raus = []
    for i in range(ggml.ggml_backend_dev_count()):
        geraet = ggml.ggml_backend_dev_get(i)
        raus.append(((basis.ggml_backend_dev_name(geraet) or b"").decode("utf-8", "replace"),
                     basis.ggml_backend_dev_type(geraet)))
    return raus


def gpu_funde(liste, gpu_schichten: int) -> list:
    """Wer GPU-Schichten verlangt, braucht ein GPU-Geraet. ggml laedt
    Backends in Release-Bauten STUMM; fehlt z. B. die CUDA-Laufzeit, rechnete
    ein cu-Rad wortlos auf der CPU -- und eine Messung waere keine."""
    if gpu_schichten > 0 and not any(typ in _GPU_TYPEN for _name, typ in liste):
        return ["GPU-Schichten verlangt, aber kein GPU-Geraet geladen (%s)"
                % (", ".join(n for n, _t in liste) or "keine Geraete")]
    return []


#: Die eigenen Parameter an Llama(...).
EIGENE_PARAMETER = ("n_cpu_moe", "tensor_overrides", "lazy_mode", "moe_cache_mib",
                    "ple_path", "special_ausgeben", "modell_von")


def parameter_funde(llama_klasse) -> list:
    """Llama.__init__ schluckt Unbekanntes ueber **kwargs: ohne diese
    Pruefung liefe ein Rad ohne die Parameter (oder mit vertipptem Namen)
    still ohne sie."""
    import inspect

    bekannt = inspect.signature(llama_klasse.__init__).parameters
    fehlt = [n for n in EIGENE_PARAMETER if n not in bekannt]
    return ["Llama kennt nicht: %s" % ", ".join(fehlt)] if fehlt else []


def sonderzeichen_funde(llm) -> list:
    """special_ausgeben (ab ba8becb-b2): das Ende-Token steht nur im Text, wenn
    eingeschaltet -- sonst fiele Qwen4s </think> still weg. Ein Rad ohne den
    Parameter faellt hier auf."""
    eog = llm.token_eos()
    aus = llm.detokenize([eog])
    llm.special_ausgeben = True
    try:
        an = llm.detokenize([eog])
    finally:
        llm.special_ausgeben = False
    if aus or not an:
        return ["special_ausgeben wirkt nicht (aus=%r, an=%r)" % (aus, an)]
    return []


def geteilt_funde(llama_klasse, llm, modell: str, fragen, erwartet: str) -> list:
    """modell_von: eine zweite Instanz auf denselben Gewichten antwortet
    dasselbe -- auch noch, wenn die erste schon geschlossen ist. Schliesst
    ``llm``."""
    zweite = llama_klasse(model_path=modell, n_ctx=512, seed=0, verbose=False, modell_von=llm)
    try:
        if zweite._model is not llm._model:
            return ["modell_von wirkt nicht: das Modell wurde zweimal geladen"]
        llm.close()
        text = fragen(zweite)
    finally:
        zweite.close()
    return [] if text == erwartet else ["modell_von: %r statt %r" % (text, erwartet)]


def antworten(llm, frage: str, max_tokens: int):
    """(Text, erzeugte Tokens) -- gierig.

    Mit der Vorlage des Modells und ``enable_thinking=False``: denkende
    Modelle (Bonsai 2 baut auf Qwen 3.5) schreiben sonst erst ihren
    Denkweg, und 16 Tokens reichen nie bis zur Antwort. Geprueft wird das
    Rechnen, nicht das Denken. Ohne Vorlage im GGUF der gewoehnliche Chat.
    """
    from llama_cpp.llama_chat_format import Jinja2ChatFormatter

    nachricht: list = [{"role": "user", "content": frage}]
    vorlage = llm.metadata.get("tokenizer.chat_template")
    if not vorlage:
        r = llm.create_chat_completion(messages=nachricht, temperature=0.0, top_k=1,
                                       max_tokens=max_tokens)
        return r["choices"][0]["message"]["content"] or "", r["usage"]["completion_tokens"]
    zeichen = lambda t: llm.detokenize([t], special=True).decode("utf-8", "replace")  # noqa: E731
    form = Jinja2ChatFormatter(vorlage, eos_token=zeichen(llm.token_eos()),
                               bos_token=zeichen(llm.token_bos()))(
        messages=nachricht, enable_thinking=False)
    r = llm.create_completion(form.prompt, temperature=0.0, top_k=1, max_tokens=max_tokens,
                              stop=form.stop)
    return r["choices"][0]["text"], r["usage"]["completion_tokens"]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Rauchtest des llama-cpp-python-Rads")
    p.add_argument("--modell")
    p.add_argument("--nur-laden", action="store_true")
    p.add_argument("--gpu-schichten", type=int, default=0)
    p.add_argument("--max-tokens", type=int, default=16)
    a = p.parse_args(argv)
    if not a.nur_laden and not a.modell:
        p.error("--modell oder --nur-laden")

    import llama_cpp

    ergebnis = {
        "version": getattr(llama_cpp, "__version__", ""),
        "system_info": llama_cpp.llama_print_system_info().decode("utf-8", "replace").strip(),
    }
    funde = vorgaben_abweichungen(llama_cpp.llama_context_default_params(),
                                  llama_cpp.llama_model_default_params())
    ergebnis["vorgaben"] = funde or "ok"
    funde += parameter_funde(llama_cpp.Llama)
    liste = geraete()
    ergebnis["geraete"] = [n for n, _t in liste]
    funde += gpu_funde(liste, a.gpu_schichten)
    if funde or a.nur_laden:
        ergebnis["richtig"] = not funde
        if funde:
            ergebnis["funde"] = funde
        print(json.dumps(ergebnis, ensure_ascii=False))
        return 0 if not funde else 1

    # n_cpu_moe und tensor_overrides (ab ba8becb-b2) belegen das Override-Feld der
    # Modellparameter; ein falsch gebautes Feld liesse das Laden scheitern.
    # Beim dichten Rauchmodell passt das MoE-Muster nichts, output_norm ist
    # winzig -- die Antwort bleibt dieselbe.
    llm = llama_cpp.Llama(model_path=a.modell, n_ctx=512, n_gpu_layers=a.gpu_schichten,
                          seed=0, verbose=False, n_cpu_moe=1,
                          tensor_overrides=[(r"output_norm", "CPU")])
    anfang = time.perf_counter()
    text, tokens = antworten(llm, FRAGE, a.max_tokens)
    dauer = time.perf_counter() - anfang
    funde = sonderzeichen_funde(llm) + geteilt_funde(
        llama_cpp.Llama, llm, a.modell, lambda m: antworten(m, FRAGE, a.max_tokens)[0], text)
    ergebnis.update(antwort=text, richtig=antwort_richtig(text) and not funde,
                    tokens_je_s=round(tokens / dauer, 1) if dauer > 0 else 0.0)
    if funde:
        ergebnis["funde"] = funde
    print(json.dumps(ergebnis, ensure_ascii=False))
    return 0 if ergebnis["richtig"] else 1


if __name__ == "__main__":
    sys.exit(main())
