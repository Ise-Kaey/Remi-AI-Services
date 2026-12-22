"""
python -m shared.modellpruefung [--tief] PFAD...
python -m shared.modellpruefung --rechner [--entfernen]

Prueft Modelldateien und schreibt das Ergebnis als JSON auf stdout:

    {"dateien": [{"pfad": ..., "befunde": [...], "sha256": ...}]}

``sha256`` steht nur bei --tief (sonst wird keiner gerechnet). Exitcodes wie
gguf-check: 0 sauber, 1 mindestens ein Fund, 2 Fehler (Datei fehlt oder ist
nicht lesbar). Ein Fund geht vor: wer 1 sieht, muss handeln.

--rechner sucht Spuren des Trojaners ollie (geloescht wird nur unter Windows) und schreibt
``{"rechner": [...], "entfernt": [...]}``; Exitcode 1 bei Fund.

Laeuft ohne Remi. Mit scan, check-url, computer oder update vorn: der Befehl
gguf-sentry (cli.py).
"""
import argparse
import json
import os
import sys

from . import rechner
from .befund import hat_fund
from .gguf import ist_gguf
from .pruefungen import schnell
from .tiefe import tief


def _rechner(entfernen: bool) -> int:
    befunde = rechner.pruefen()
    entfernt = rechner.entfernen(befunde) if entfernen and befunde else []
    json.dump({"rechner": [b.als_dict() for b in befunde],
               "entfernt": entfernt},
              sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 1 if hat_fund(befunde) else 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("scan", "check-url", "computer", "update", "--version"):
        from . import cli               # die Befehle von gguf-sentry
        return cli.main(argv)
    teiler = argparse.ArgumentParser(prog="python -m %s" % __package__)
    teiler.add_argument("--tief", action="store_true",
                        help="read the whole file (hash, weights, ONNX)")
    teiler.add_argument("--rechner", action="store_true",
                        help="look for traces of the ollie trojan")
    teiler.add_argument("--entfernen", action="store_true",
                        help="with --rechner: delete what was found (Windows)")
    teiler.add_argument("pfade", nargs="*")
    args = teiler.parse_args(argv)
    if args.rechner:
        return _rechner(args.entfernen)
    if not args.pfade:
        teiler.error("PFAD or --rechner required")

    dateien, fund, fehler = [], False, False
    for pfad in args.pfade:
        eintrag = {"pfad": pfad}
        try:
            if not os.path.isfile(pfad):
                raise OSError("file missing")
            if not ist_gguf(pfad) and not pfad.lower().endswith(".onnx"):
                raise OSError("neither GGUF nor ONNX")
            if args.tief:
                befunde, sha = tief(pfad)
                eintrag["sha256"] = sha
            else:
                befunde = schnell(pfad)
            eintrag["befunde"] = [b.als_dict() for b in befunde]
            fund = fund or hat_fund(befunde)
        except OSError as e:
            eintrag["fehler"] = str(e)
            fehler = True
        dateien.append(eintrag)

    json.dump({"dateien": dateien}, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 1 if fund else (2 if fehler else 0)


if __name__ == "__main__":
    sys.exit(main())
