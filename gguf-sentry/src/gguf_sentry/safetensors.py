"""
gguf_sentry/safetensors.py -- der Kopf einer safetensors-Datei.

Das Format traegt keinen Code. Geprueft wird, was die Vorgabe verbietet und wo
sich etwas verstecken laesst: 8 Byte Laenge, dann JSON, dann die Tensoren
lueckenlos bis zum Dateiende.
"""
import json
import os
import struct

from . import pruefungen
from .befund import AUFFAELLIG, FUND, Befund

#: Grenze des Formats. Gelesen wird weniger: JSON braucht als Python-Objekte ein
#: Vielfaches, und echte Koepfe bleiben unter 10 MiB.
MAX_FORMAT = 100_000_000
MAX_KOPF = 16 * 2 ** 20

#: Bits je Wert, nach safetensors/src/tensor.rs.
BITS = {"F4": 4, "F6_E2M3": 6, "F6_E3M2": 6, "BOOL": 8, "I8": 8, "U8": 8, "F8_E5M2": 8, "F8_E4M3": 8, "F8_E8M0": 8,
        "F8_E4M3FNUZ": 8, "F8_E5M2FNUZ": 8, "I16": 16, "U16": 16, "F16": 16, "BF16": 16, "I32": 32, "U32": 32,
        "F32": 32, "I64": 64, "U64": 64, "F64": 64, "C64": 64}


def _einmalig(paare: list) -> dict:
    d = dict(paare)
    if len(d) != len(paare):
        raise ValueError("duplicate key")
    return d


def _zahl(wert) -> int:
    if type(wert) is not int or wert < 0:
        raise ValueError("bad number in the header")
    return wert


def _tensoren(kopf: dict) -> tuple:
    """([(von, bis, name)], unbekannte Datentypen); ValueError bei einem Widerspruch."""
    aus, unbekannt = [], set()
    for name, t in kopf.items():
        if not isinstance(t, dict) or not isinstance(t.get("shape"), list) \
                or not isinstance(t.get("data_offsets"), list) or len(t["data_offsets"]) != 2:
            raise ValueError("bad entry %.80s" % name)
        von, bis = map(_zahl, t["data_offsets"])
        bits = BITS.get(str(t.get("dtype")))
        if bits is None:
            unbekannt.add(str(t.get("dtype"))[:40])
        else:
            for n in t["shape"]:
                bits *= _zahl(n)
                if bits > 2 ** 70:
                    raise ValueError("bad shape of %.80s" % name)
            if bits != (bis - von) * 8:
                raise ValueError("wrong size of %.80s" % name)
        if bis < von:
            raise ValueError("wrong size of %.80s" % name)
        aus.append((von, bis, name))
    return sorted(aus), sorted(unbekannt)


def _daten(f, beginn: int, groesse: int, tensoren: list) -> list:
    """Ueberlappung, Luecken, Ende."""
    befunde, stand, davor, widerspruch = [], 0, "", ""
    for von, bis, name in tensoren:
        if von < stand:
            return befunde + [Befund("tensoren_ueberlappen", FUND, {"a": davor, "b": name})]
        if von > stand:
            widerspruch = "gap before %.80s" % name
            etwas, art = pruefungen._bereich(f, beginn + stand, min(von, groesse) - stand)
            if etwas:
                befunde.append(Befund("luecke_nicht_leer", FUND if art else AUFFAELLIG,
                                      {"von": beginn + stand, "bytes": von - stand, "art": art}))
        stand, davor = bis, name
    if stand > groesse:
        widerspruch = "%d bytes are missing at the end" % (stand - groesse)
    if widerspruch:
        befunde.append(Befund("kopf_kaputt", FUND, {"grund": widerspruch}))
    if groesse > stand:
        art = pruefungen._bereich(f, beginn + stand, min(groesse - stand, pruefungen.ANHANG_BUDGET))[1]
        befunde.append(Befund("anhang_hinter_tensoren", FUND if art else AUFFAELLIG,
                              {"bytes": groesse - stand, "art": art}))
    return befunde


def befunde(pfad: str) -> "list | None":
    """None, wenn die Datei kein safetensors ist (erkannt am Inhalt)."""
    gesamt = os.path.getsize(pfad)
    with open(pfad, "rb") as f:
        anfang = f.read(9)
        if len(anfang) < 9 or anfang[8:] != b"{":
            return None
        n = struct.unpack("<Q", anfang[:8])[0]
        if not 2 <= n <= MAX_FORMAT:
            return None
        benannt = pfad.lower().endswith(".safetensors")
        try:
            if n > gesamt - 8:
                raise ValueError("the header is cut off")
            if n > MAX_KOPF:
                return [Befund("nicht_ganz_geprueft", AUFFAELLIG,
                               {"grund": "the header is longer than %d bytes" % MAX_KOPF})]
            f.seek(8)
            kopf = json.loads(f.read(n).decode("utf-8").rstrip(" "), object_pairs_hook=_einmalig)
            texte = kopf.pop("__metadata__", None) or {}
            if not isinstance(texte, dict) or not all(isinstance(v, str) for v in texte.values()):
                raise ValueError("__metadata__ must only contain text")
            tensoren, unbekannt = _tensoren(kopf)
        except (ValueError, RecursionError) as e:
            # Ohne Endung heisst ein unlesbarer Kopf nur: etwas anderes.
            return [Befund("kopf_kaputt", FUND, {"grund": "%.200s" % e})] if benannt else None
        # Mit Vorsilbe: Felder namens tokenizer.* laesst die Pruefung sonst aus.
        gefunden = pruefungen._metadaten_befunde({"__metadata__." + k: v for k, v in texte.items()})
        gefunden += _daten(f, 8 + n, gesamt - 8 - n, tensoren)
        if unbekannt:
            gefunden.append(Befund("nicht_ganz_geprueft", AUFFAELLIG,
                                   {"grund": "unknown data type %s" % ", ".join(unbekannt[:5])}))
    return gefunden
