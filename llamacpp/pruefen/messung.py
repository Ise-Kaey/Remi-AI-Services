"""
llamacpp/pruefen/messung.py -- rechnet das Rad auf CUDA, Metal oder Vulkan
richtig, und wie schnell?

Fuer die Messung auf echter Hardware (das Tor vor dem Veroeffentlichen; CI
hat keine GPU). Laeuft wie rauchtest.py in einer venv mit dem Rad:

    python -I messung.py --modell Ternary-Bonsai-2-4B-PQ2_0.gguf --gpu-schichten 99

Vier feste Fragen, je fuenfmal, gierig. Jede Antwort wird gegen ein
erwartetes Wort geprueft; ausgegeben werden je Frage die Antworten, Treffer
und Tokens je Sekunde, am Ende eine JSON-Zeile. Rueckgabe 0 nur, wenn jede
Antwort trifft -- "laden ist nicht rechnen".

Nur Standardbibliothek und llama_cpp aus der venv.
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rauchtest  # noqa: E402  (liegt daneben; -I nimmt den Skriptordner nicht auf)

#: (Frage, erwartetes Wort). Die erste ist die Frage des Rauchtests.
FRAGEN = (
    (rauchtest.FRAGE, rauchtest.ERWARTET),
    ("What is 12 plus 30? Answer with the number only.", "42"),
    ("What is the largest planet in our solar system? Answer with one word.", "jupiter"),
    ("Which language is spoken in Brazil? Answer with one word.", "portuguese"),
)
WIEDERHOLUNGEN = 5


def trifft(text: str, erwartet: str) -> bool:
    woerter = re.findall(r"[a-z0-9]+", text.casefold())
    return 1 <= woerter.count(erwartet) <= 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Messung des llama-cpp-python-Rads")
    p.add_argument("--modell", required=True)
    p.add_argument("--gpu-schichten", type=int, default=99)
    p.add_argument("--max-tokens", type=int, default=16)
    a = p.parse_args(argv)

    import llama_cpp

    liste = rauchtest.geraete()
    print("Geraete: %s" % ", ".join(n for n, _t in liste))
    funde = rauchtest.gpu_funde(liste, a.gpu_schichten)
    if funde:
        print(json.dumps({"version": getattr(llama_cpp, "__version__", ""),
                          "gpu_schichten": a.gpu_schichten, "richtig": False,
                          "funde": funde}, ensure_ascii=False))
        return 1
    llm = llama_cpp.Llama(model_path=a.modell, n_ctx=512, n_gpu_layers=a.gpu_schichten,
                          seed=0, verbose=False)
    print(llama_cpp.llama_print_system_info().decode("utf-8", "replace").strip())
    bericht, alle_richtig = [], True
    for frage, erwartet in FRAGEN:
        antworten, raten = [], []
        for _ in range(WIEDERHOLUNGEN):
            anfang = time.perf_counter()
            text, tokens = rauchtest.antworten(llm, frage, a.max_tokens)
            dauer = time.perf_counter() - anfang
            antworten.append(text)
            raten.append(tokens / dauer if dauer > 0 else 0.0)
        treffer = sum(trifft(t, erwartet) for t in antworten)
        alle_richtig = alle_richtig and treffer == WIEDERHOLUNGEN
        print("%-72s %d/%d  %.1f t/s  %r" % (frage[:72], treffer, WIEDERHOLUNGEN,
                                             sum(raten) / len(raten), antworten[0]))
        bericht.append({"frage": frage, "treffer": treffer, "antworten": antworten,
                        "tokens_je_s": round(sum(raten) / len(raten), 1)})
    print(json.dumps({"version": getattr(llama_cpp, "__version__", ""),
                      "gpu_schichten": a.gpu_schichten, "richtig": alle_richtig,
                      "fragen": bericht}, ensure_ascii=False))
    return 0 if alle_richtig else 1


if __name__ == "__main__":
    sys.exit(main())
