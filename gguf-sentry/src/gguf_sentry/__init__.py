"""
gguf-sentry -- scans GGUF, ONNX, safetensors and PyTorch models for malware, without loading them.

    from gguf_sentry import scan
    result = scan("model.gguf")
    if result.blocked:
        print(result.text())

The public names are the English ones (api.py). The scanner behind them comes
from Remi AI and keeps its German names; Remi AI carries this folder word for
word as shared/modellpruefung/ and uses them directly:

    schnell(pfad, sha256="")      Kopf und Raender, live
    tief(pfad, ...)               alles, von Hand
    pruefe_quelle(url, sha256="") vor dem Download
    fingerabdruck(pfad)           billiger Vergleichswert fuer Zwischenspeicher
    rechner.pruefen()             Spuren des Trojaners ollie

NUR STANDARDBIBLIOTHEK und relative Importe: in Remi AI laeuft das auch im
Installer und in der Reparatur, bevor irgendein Paket installiert ist.

Gefahr besteht erst beim Ausfuehren eines Modells. Diese Pruefung liest
Bytes; sie laedt nichts, rendert keine Vorlage und fuehrt nichts aus.
Vorlage war gguf-check (NOTICE.md) -- nachgebaut, nicht eingebunden.
"""
__version__ = "0.2.0"

from . import gguf, rechner
from .api import (BLOCK, WARN, BlockedModel, Finding, Result, UnsupportedFormat,
                  blocklist_date, check_computer, check_source, check_template,
                  guard, scan, scan_folder, update_blocklist)
from .befund import AUFFAELLIG, FUND, Befund, hat_fund
from .pruefungen import fingerabdruck, schnell
from .sperrliste import pruefe_quelle, stand
from .tiefe import tief

__all__ = ["BLOCK", "WARN", "BlockedModel", "Finding", "Result", "UnsupportedFormat",
           "blocklist_date", "check_computer", "check_source", "check_template",
           "guard", "scan", "scan_folder", "update_blocklist",
           "AUFFAELLIG", "FUND", "Befund", "hat_fund", "fingerabdruck", "gguf",
           "schnell", "pruefe_quelle", "rechner", "stand", "tief"]
