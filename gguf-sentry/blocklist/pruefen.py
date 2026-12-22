"""
blocklist/pruefen.py -- prueft die Sperrliste und legt sie zum Hochladen ab.

    python3 gguf-sentry/blocklist/pruefen.py --ziel dist [--alt veroeffentlicht.json]

Form und Grenzen prueft das Paket selbst (gguf_sentry/sperrliste.py,
pruefe_liste) -- dieselbe Pruefung, die eine geladene Liste bei jedem Anwender
durchlaeuft. Hier kommt dazu, was nur vor dem Veroeffentlichen zaehlt: neuer
Inhalt braucht einen neuen Stand, und der liegt nicht in der Zukunft.
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

ORDNER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ORDNER, "..", "src"))
from gguf_sentry.sperrliste import MAX_BYTES, pruefe_liste       # noqa: E402

LISTE = os.path.join(ORDNER, "..", "src", "gguf_sentry", "sperrliste.json")
NAME = "blocklist.json"


def pruefe_wechsel(alt, neu) -> None:
    """Neuer Inhalt nur mit neuerem Stand -- daran merkt Remi AI, dass es noch einmal prueft."""
    if alt != neu and neu["stand"] <= alt["stand"]:
        raise ValueError("stand %s ist nicht neuer als %s" % (neu["stand"], alt["stand"]))


def pruefe_datum(daten, heute) -> None:
    """Ein Vertipper in der Zukunft sperrte jede spaetere Liste aus (nie rueckwaerts)."""
    if datetime.date.fromisoformat(daten["stand"]) > heute + datetime.timedelta(days=1):
        raise ValueError("stand %s liegt in der Zukunft" % daten["stand"])


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--liste", default=LISTE)
    p.add_argument("--alt")
    p.add_argument("--ziel", required=True)
    a = p.parse_args(argv)
    with open(a.liste, "rb") as f:
        roh = f.read()
    if len(roh) > MAX_BYTES:
        raise ValueError("groesser als %d Bytes" % MAX_BYTES)
    daten = json.loads(roh)
    pruefe_liste(daten)
    pruefe_datum(daten, datetime.datetime.now(datetime.timezone.utc).date())
    if a.alt:
        with open(a.alt, encoding="utf-8") as f:
            pruefe_wechsel(json.load(f), daten)
    os.makedirs(a.ziel, exist_ok=True)
    with open(os.path.join(a.ziel, NAME), "wb") as f:
        f.write(roh)
    with open(os.path.join(a.ziel, NAME + ".sha256"), "w", encoding="utf-8", newline="\n") as f:
        f.write(hashlib.sha256(roh).hexdigest() + "  " + NAME + "\n")
    print("gueltig: Stand %s, %d Repos, %d Dateien, %d Signaturen, %d Regeln" % (
        daten["stand"], len(daten["repos"]), len(daten["dateien"]),
        len(daten["signaturen"]), len(daten["vorlagen_regeln"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
