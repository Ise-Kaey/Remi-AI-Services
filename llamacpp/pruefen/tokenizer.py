"""
llamacpp/pruefen/tokenizer.py -- Tokenizer-Gegenprobe des Rads gegen die
tokenizer.json des Modells (Hugging Face).

    python -I tokenizer.py --modell MODELL.gguf --tokenizer tokenizer.json

Qwen4 setzt ignore_merges: steht ein ganzes Wortstueck (Treffer der
Trennregel) im Wortschatz, wird es EIN Token, ohne die Merges zu fragen.
Geprueft wird genau das: jede Vokabel, die fuer sich ein Wortstueck ist, muss
der llama.cpp-Tokenizer (vocab_only, ohne Override) zu ihrer eigenen ID
machen. Bau 1 mit pre=qwen35 wich bei 201 Vokabeln ab; ab Bau 2 erkennt
llama.cpp "qwen4" selbst (patches/01-qwen4-vokabel.patch).

Die Trennregel ist die Qwen-Regel (L/M/N nach Unicode-Kategorie), hier ohne das
regex-Paket nachgebaut. Ausgabe: eine JSON-Zeile; Rueckgabe 0 nur ohne
Abweichung. Nur Standardbibliothek und llama_cpp aus der venv.
"""
import argparse
import json
import sys
import unicodedata

def _kat(c):
    return unicodedata.category(c)[0]


def ist_l(c): return _kat(c) == "L"
def ist_m(c): return _kat(c) == "M"
def ist_n(c): return _kat(c) == "N"
def ist_s(c): return c.isspace()


KONTRAKTIONEN = ["s", "t", "re", "ve", "m", "ll", "d"]


def erster_treffer(s, i=0):
    """Laenge des ersten Treffers der Qwen-Trennregel ab i (leftmost-first)."""
    n = len(s)
    # 1: (?i:'s|'t|'re|'ve|'m|'ll|'d)
    if s[i] == "'":
        for k in KONTRAKTIONEN:
            if s[i + 1:i + 1 + len(k)].lower() == k:
                return 1 + len(k)
    # 2: [^\r\n\p{L}\p{N}]?[\p{L}\p{M}]+
    def lm_lauf(j):
        k = j
        while k < n and (ist_l(s[k]) or ist_m(s[k])):
            k += 1
        return k - j
    c = s[i]
    if c not in "\r\n" and not ist_l(c) and not ist_n(c):
        lauf = lm_lauf(i + 1)
        if lauf:
            return 1 + lauf
    lauf = lm_lauf(i)
    if lauf:
        return lauf
    # 3: \p{N}
    if ist_n(c):
        return 1
    # 4: ' ?[^\s\p{L}\p{M}\p{N}]+[\r\n]*'
    def zeichen_lauf(j):
        k = j
        while k < n and not (ist_s(s[k]) or ist_l(s[k]) or ist_m(s[k]) or ist_n(s[k])):
            k += 1
        return k - j
    for start in ([i + 1, i] if c == " " else [i]):
        lauf = zeichen_lauf(start)
        if lauf:
            k = start + lauf
            while k < n and s[k] in "\r\n":
                k += 1
            return k - i
    # Leerraum
    w = 0
    while i + w < n and ist_s(s[i + w]):
        w += 1
    if w:
        # 5: \s*[\r\n]+
        letzte = max((j for j in range(i, i + w) if s[j] in "\r\n"), default=None)
        if letzte is not None:
            return letzte + 1 - i
        # 6: \s+(?!\S)
        if i + w == n:
            return w
        if w > 1:
            return w - 1
        # 7: \s+
        return w
    return 1


def stuecke(s):
    i, aus = 0, []
    while i < len(s):
        k = erster_treffer(s, i)
        aus.append(s[i:i + k])
        i += k
    return aus


def bytes_zu_unicode():
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) \
        + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def vergleichen(tok_json: str, tokenisieren) -> tuple:
    """(geprueft, {text: (soll_id, ist_ids)}) ueber alle Ein-Stueck-Vokabeln."""
    with open(tok_json, encoding="utf-8") as f:
        vocab = json.load(f)["model"]["vocab"]
    zurueck = bytes_zu_unicode()
    geprueft, abweichend = 0, {}
    for stueck, tid in vocab.items():
        try:
            text = bytes(zurueck[ch] for ch in stueck).decode("utf-8")
        except (KeyError, UnicodeDecodeError):
            continue  # Teil eines Mehrbyte-Zeichens: kein Wortstueck
        if not text or stuecke(text) != [text]:
            continue
        geprueft += 1
        ids = tokenisieren(text)
        if ids != [tid]:
            abweichend[text] = (tid, ids)
    return geprueft, abweichend


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Tokenizer-Gegenprobe des llama-cpp-python-Rads")
    p.add_argument("--modell", required=True)
    p.add_argument("--tokenizer", required=True, help="tokenizer.json des Modells")
    a = p.parse_args(argv)
    from llama_cpp import Llama

    llm = Llama(model_path=a.modell, vocab_only=True, verbose=False)
    geprueft, abweichend = vergleichen(
        a.tokenizer, lambda t: llm.tokenize(t.encode("utf-8"), add_bos=False, special=False))
    print(json.dumps({"geprueft": geprueft, "abweichungen": len(abweichend),
                      "beispiele": [[t, s, i] for t, (s, i) in list(abweichend.items())[:10]],
                      "richtig": geprueft > 0 and not abweichend}, ensure_ascii=False))
    return 0 if geprueft > 0 and not abweichend else 1


if __name__ == "__main__":
    sys.exit(main())
