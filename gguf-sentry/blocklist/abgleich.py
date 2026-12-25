"""
blocklist/abgleich.py -- was steht in den Quellen, das die Sperrliste nicht kennt?

    python3 gguf-sentry/blocklist/abgleich.py --check gguf_check.py --radar regeln.yar
                                   --bericht bericht.md

Quellen: gguf-check (python/gguf_check.py, MIT) und gguf-radar
(rules/gguf_supply_chain_threats.yar, CC BY 4.0). Beide werden nur GELESEN:
Konstanten aus dem Syntaxbaum, Zeichenketten per Muster -- fremder Code laeuft
hier nie. Eingetragen wird nichts von selbst; der Bericht geht in ein Issue,
und erst eine geaenderte sperrliste.json wird veroeffentlicht.

Bewusst Weggelassenes steht mit Grund in ausnahmen.json. Dort steht auch die
Summe der zuletzt durchgesehenen Regeldatei: aendert sich eine Bedingung bei
gleichen Woertern, faellt das nur daran auf.
"""
import argparse
import ast
import hashlib
import json
import os
import re
import sys

ORDNER = os.path.dirname(os.path.abspath(__file__))
#: Konstante in gguf_check.py -> Feld der Liste ("" = nur melden).
KONSTANTEN = {"KNOWN_MALICIOUS_FILE_SHA256": "dateien",
              "KNOWN_CONTEXT_FILE_SHA256": "dateien",
              "KNOWN_MALICIOUS_TEMPLATE_SHA256": "vorlagen",
              "KNOWN_MALICIOUS_REPOS": "repos",
              "KNOWN_BENIGN_TEMPLATE_SHA256": "gutartige_vorlagen",
              "OLLIE_BINARY_SIGNATURES": "signaturen"}
#: So heissen Listen dort; eine, die KONSTANTEN nicht kennt, wird gemeldet.
_LISTENNAME = re.compile(r"KNOWN_\w+|\w*MALICIOUS\w*|\w+_(?:SIGNATURES|SHA256)")
_ZAUN = "~~~~~~"
#: GitHub nimmt je Issue hoechstens 65536 Zeichen.
_BERICHT_MAX = 60_000


def konstanten(quelltext: str) -> list:
    """Die Eintraege aus gguf_check.py. ValueError, wenn eine Konstante fehlt oder rechnet."""
    try:
        baum = ast.parse(quelltext)
    except SyntaxError as e:
        raise ValueError("gguf_check.py: %s" % e) from e
    gefunden, raus = {}, []
    for k in baum.body:
        ziele = k.targets if isinstance(k, ast.Assign) else [k.target] if isinstance(k, ast.AnnAssign) else []
        for z in ziele:
            if isinstance(z, ast.Name) and z.id in KONSTANTEN and k.value is not None:
                gefunden[z.id] = ast.literal_eval(k.value)       # wirft ValueError bei Code
            elif isinstance(z, ast.Name) and _LISTENNAME.fullmatch(z.id):
                raus.append({"art": "konstante", "wert": z.id, "quelle": "gguf-check",
                             "text": "eine Liste, die der Abgleich nicht liest"})
    fehlt = sorted(set(KONSTANTEN) - set(gefunden))
    if fehlt:
        raise ValueError("gguf_check.py ohne %s" % ", ".join(fehlt))
    for name, werte in gefunden.items():
        paare = werte.items() if isinstance(werte, dict) else werte
        for wert, text in paare:
            wert = wert.decode("utf-8", "replace") if isinstance(wert, bytes) else str(wert)
            if KONSTANTEN[name] in ("dateien", "vorlagen", "repos", "gutartige_vorlagen"):
                wert = wert.lower()
            raus.append({"art": KONSTANTEN[name], "wert": wert, "quelle": "gguf-check",
                         "text": str(text[0] if isinstance(text, tuple) else text)})
    return raus


def regeln(yar: str) -> list:
    """Jede Textzeichenkette der YARA-Regeln, mit Regel und Namen."""
    raus = []
    for regel in re.finditer(r"(?ms)^rule\s+(\w+)[^{]*\{(.*?)^\}", yar):
        for name, wert in re.findall(r'(\$\w+)\s*=\s*"((?:[^"\\\n]|\\.)*)"', regel[2]):
            raus.append({"art": "regel %s %s" % (regel[1], name), "wert": ast.literal_eval('"%s"' % wert),
                         "quelle": "gguf-radar", "text": ""})
    if not raus:
        raise ValueError("keine Regel in der YARA-Datei")
    return raus


def vergleichen(check: str, yar: str, liste: dict, ausnahmen: dict) -> dict:
    """{"neu", "weg", "regeln_geaendert"} -- "weg": steht bei uns, die Quelle fuehrt es nicht mehr."""
    dort = konstanten(check) + regeln(yar)
    ausgenommen = {e["wert"].lower() for e in ausnahmen["ausnahmen"]}
    woerter = {w.lower() for w in liste["signaturen"]}
    woerter |= {w.lower() for r in liste["vorlagen_regeln"].values() for g in r["gruppen"] for w in g}

    def bekannt(e) -> bool:
        # Ein gutartiger Eintrag schaltet unsere Pruefung ab. Gebraucht wird er nur bei
        # Fehlalarm; gemeldet wird er, wenn wir dieselbe Vorlage sperren.
        if e["art"] == "gutartige_vorlagen":
            return e["wert"] not in liste["vorlagen"]
        # Hashes und Repos JE FELD: dort boese und bei uns gutartig ist die wichtigste Meldung.
        hier = woerter if e["art"] not in ("repos", "dateien", "vorlagen") else liste[e["art"]]
        return e["wert"].lower() in ausgenommen or e["wert"].lower() in hier
    werte = {e["wert"].lower() for e in dort}
    return {"neu": [e for e in dort if not bekannt(e)],
            "weg": [{"art": feld, "wert": w, "quelle": "", "text": str(t)}
                    for feld in ("repos", "dateien", "vorlagen", "signaturen")
                    for w, t in liste[feld].items() if w.lower() not in werte],
            "regeln_geaendert": hashlib.sha256(yar.encode("utf-8")).hexdigest() != ausnahmen["regeldatei_sha256"]}


def bericht(d: dict) -> str:
    """Der Issue-Text; "" ohne Unterschied. Fremdes nur im Zaun, je Eintrag eine JSON-Zeile."""
    if not (d["neu"] or d["weg"] or d["regeln_geaendert"]):
        return ""
    zeilen = ["In den Quellen steht etwas, das die Sperrliste nicht kennt. Nichts davon ist uebernommen.",
              "", "- **Uebernehmen:** in `gguf-sentry/src/gguf_sentry/sperrliste.json` eintragen, `stand` hochsetzen, pushen.",
              "- **Weglassen:** mit Grund in `gguf-sentry/blocklist/ausnahmen.json`.", ""]
    if d["regeln_geaendert"]:
        zeilen += ["Die Regeldatei von gguf-radar hat sich geaendert: Bedingungen durchsehen, danach "
                   "`regeldatei_sha256` in `ausnahmen.json` nachziehen. Einzeln stehen unten nur "
                   "Textzeichenketten, keine Hex- oder Regex-Muster.", ""]
    daten = [json.dumps(dict(e, was=was), ensure_ascii=True, sort_keys=True).replace("~", "\\u007e")
             for was in ("neu", "weg") for e in d[was]]
    if daten:
        platz = _BERICHT_MAX - sum(len(z) + 1 for z in zeilen)
        gezeigt = []
        for z in daten:
            platz -= len(z) + 1
            if platz < 0:
                break
            gezeigt.append(z)
        zeilen += [_ZAUN, *gezeigt, _ZAUN]
        if len(gezeigt) < len(daten):
            zeilen += ["", "Dazu %d weitere, hier gekuerzt." % (len(daten) - len(gezeigt))]
    return "\n".join(zeilen) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--check", required=True)
    p.add_argument("--radar", required=True)
    p.add_argument("--bericht", required=True)
    a = p.parse_args(argv)

    def lies(pfad):
        with open(pfad, encoding="utf-8", newline="") as f:
            return f.read()
    d = vergleichen(lies(a.check), lies(a.radar), json.loads(lies(os.path.join(ORDNER, "..", "src", "gguf_sentry", "sperrliste.json"))),
                    json.loads(lies(os.path.join(ORDNER, "ausnahmen.json"))))
    with open(a.bericht, "w", encoding="utf-8", newline="\n") as f:
        f.write(bericht(d))
    print("neu: %d, weg: %d, Regeldatei geaendert: %s" % (len(d["neu"]), len(d["weg"]), d["regeln_geaendert"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
