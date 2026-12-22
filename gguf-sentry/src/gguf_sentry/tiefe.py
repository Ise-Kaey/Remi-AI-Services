"""
gguf_sentry/tiefe.py -- die Tiefenpruefung, von Hand angestossen.

Alles aus der Schnellpruefung, aber ohne Stichprobengrenzen, dazu:

- SHA-256 ueber die ganze Datei, gegen die Sperrliste und -- wo der Aufrufer
  ihn kennt -- gegen den Hash aus dem Manifest (``veraendert``);
- alle Gewichte: Bloecke mit Skala null benutzt das Modell nie, sie koennen also
  etwas anderes tragen -- ein Programm oder Text (``gewichte_inhalt``), sonst ab
  einer Menge auffaellig (``gewichte_skala_null``);
- Tokens vom Typ UNUSED, die zugleich Ergebnis einer BPE-Verschmelzung sind
  (``tokens_unused``) -- ein "unbenutztes" Token, das erzeugt werden kann;
- ONNX: externe Datenorte ausserhalb des Ordners (``onnx_pfadausbruch``).

Die Regeln fuer Skalen und Tokens folgen der Idee von gguf-check; die Schwellen
sind an echten Modellen gemessen.
"""
import array
import hashlib
import os
import struct

from . import gguf, onnx, pruefungen, sperrliste
from .befund import AUFFAELLIG, FUND, Befund

LESEBLOCK = 8 * 2 ** 20

#: ggml-Typ -> (Bytes je Block, Positionen der Skalen (fp16), Daten von, bis),
#: nach ggml-common.h. Eine Skala gilt als null, wenn ALLE genannten null sind.
#: IQ1_M, MXFP4 und NVFP4 legen ihre Skalen anders ab und fehlen.
SKALEN = {
    2: (18, (0,), 2, 18),            # Q4_0
    3: (20, (0, 2), 4, 20),          # Q4_1
    6: (22, (0,), 2, 22),            # Q5_0
    7: (24, (0, 2), 4, 24),          # Q5_1
    8: (34, (0,), 2, 34),            # Q8_0
    10: (84, (80, 82), 0, 80),       # Q2_K
    11: (110, (108,), 0, 108),       # Q3_K
    12: (144, (0, 2), 4, 144),       # Q4_K
    13: (176, (0, 2), 4, 176),       # Q5_K
    14: (210, (208,), 0, 208),       # Q6_K
    16: (66, (0,), 2, 66),           # IQ2_XXS
    17: (74, (0,), 2, 74),           # IQ2_XS
    18: (98, (0,), 2, 98),           # IQ3_XXS
    19: (50, (0,), 2, 50),           # IQ1_S
    20: (18, (0,), 2, 18),           # IQ4_NL
    21: (110, (0,), 2, 110),         # IQ3_S
    22: (82, (0,), 2, 82),           # IQ2_S
    23: (136, (0,), 2, 136),         # IQ4_XS
    34: (54, (52,), 0, 52),          # TQ1_0
    35: (66, (64,), 0, 64),          # TQ2_0
    41: (18, (0,), 2, 18),           # Q1_0
    42: (18, (0,), 2, 18),           # Q2_0
    142: (34, (0,), 2, 34),          # PQ2_0
    143: (28, (26,), 0, 26),         # PTQ1_0
    144: (10, (0,), 2, 10),          # PQ1_0
    145: (36, (0, 2), 4, 36),        # PQ2_0M
}
#: Ab so vielen Bytes je Tensor wird gemeldet, auch wenn nichts erkannt wurde.
#: Ein paar solcher Bloecke hat auch ein sauberes Modell: Zeilen nie benutzter
#: Tokens, deren Skala auf null rundet (gemessen 22.12.2026: hoechstens 2 KiB).
SKALEN_SCHWELLE = 32 * 1024
#: In Fenstern dieser Groesse wird es auf Programme und Text angesehen.
STROM_MAX = 4 * 2 ** 20

#: Hohes Byte einer fp16-Null: 0x00 oder 0x80 (minus null).
_NULL_HOCH = bytes(0 if b in (0, 0x80) else 1 for b in range(256))
_DRUCKBAR = bytes(range(32, 127)) + b"\t\r\n"

TOKEN_UNUSED = 5


def _ganzer_hash(pfad: str, fortschritt) -> str:
    gesamt = os.path.getsize(pfad)
    h, gelesen = hashlib.sha256(), 0
    with open(pfad, "rb") as f:
        while True:
            stueck = f.read(LESEBLOCK)
            if not stueck:
                break
            h.update(stueck)
            gelesen += len(stueck)
            if fortschritt is not None:
                fortschritt(gelesen, gesamt)
    if fortschritt is not None and gesamt == 0:
        fortschritt(0, 0)
    return h.hexdigest()


def _nullskalen(daten: bytes, je: int, skalen: tuple):
    """Nummern der Bloecke mit Skala null. Ganze Spalten auf einmal: schnell genug fuer alles."""
    n = len(daten) // je
    summe = 0
    for s in skalen:
        summe |= int.from_bytes(daten[s:n * je:je], "little")
        summe |= int.from_bytes(daten[s + 1:n * je:je].translate(_NULL_HOCH), "little")
    maske = summe.to_bytes(n, "little")
    i = maske.find(0)
    while i >= 0:
        yield i
        i = maske.find(0, i + 1)


def _inhalt(strom: bytes) -> str:
    """Programm, Archiv, bekannte Signatur oder Text in ungenutzten Gewichten; sonst ""."""
    art = pruefungen.programm(strom)
    if art:
        return art
    probe = strom[:65536].strip(b"\0")
    if len(probe) >= 256 and len(set(probe)) >= 16 and \
            len(probe.translate(None, _DRUCKBAR)) <= 0.03 * len(probe):
        return "text"
    return ""


def _gewichte(pfad: str, kopf: gguf.Kopf, fortschritt=None) -> list:
    """
    Bloecke mit Skala null, deren Daten trotzdem etwas enthalten -- jeder Block
    jedes Tensors. Bloecke aus lauter gleichen Bytes tragen nichts (Q4_0
    schreibt fuer Nullen 0x88).
    """
    befunde = []
    tensoren = [t for t in kopf.tensoren if t.typ in SKALEN and t.groesse > 0]
    gesamt, gelesen = sum(t.groesse for t in tensoren), 0
    with open(pfad, "rb") as f:
        for t in tensoren:
            je, skalen, von, bis = SKALEN[t.typ]
            stueck = max(1, LESEBLOCK // je) * je
            f.seek(kopf.daten_beginn + t.offset)
            strom, menge, bloecke, nr, letzter, art = bytearray(), 0, 0, 0, -2, ""
            for start in range(0, t.groesse, stueck):
                daten = f.read(min(stueck, t.groesse - start))
                n = len(daten) // je
                muster = daten[von:bis]
                if muster.count(muster[:1]) == len(muster) and daten == daten[:je] * n:
                    treffer = ()        # lauter gleiche leere Bloecke, oft Gigabytes davon
                else:
                    treffer = _nullskalen(daten, je, skalen)
                for i in treffer:
                    teil = daten[i * je + von:i * je + bis]
                    leer = teil.count(teil[0]) == len(teil)
                    if not leer:
                        menge += len(teil)
                        bloecke += 1
                    # Gleichfoermige nur mitten in einer Folge: auch ein
                    # Programm hat leere Stellen, und die Abstaende zaehlen.
                    if not leer or strom and nr + i == letzter + 1:
                        strom += teil
                        letzter = nr + i
                        if len(strom) >= STROM_MAX:
                            art = art or _inhalt(bytes(strom))
                            del strom[:-pruefungen.RAND]
                nr += n
                gelesen += len(daten)
                if fortschritt is not None:
                    fortschritt(gelesen, gesamt)
            art = art or (_inhalt(bytes(strom)) if menge else "")
            if art:
                befunde.append(Befund("gewichte_inhalt", FUND, {"tensor": t.name, "art": art}))
            elif menge >= SKALEN_SCHWELLE:
                befunde.append(Befund("gewichte_skala_null", AUFFAELLIG,
                                      {"tensor": t.name, "bloecke": bloecke}))
    return befunde


def _tokens_unused(metadaten: dict) -> list:
    tokens = metadaten.get("tokenizer.ggml.tokens")
    typen = metadaten.get("tokenizer.ggml.token_type")
    merges = metadaten.get("tokenizer.ggml.merges")
    # token_type kommt als array.array (Zahlen liegen kompakt, gguf.py).
    if not (isinstance(tokens, list) and isinstance(typen, (list, array.array))
            and isinstance(merges, list)) or len(tokens) != len(typen):
        return []
    unbenutzt = {tok for tok, typ in zip(tokens, typen) if typ == TOKEN_UNUSED}
    if not unbenutzt:
        return []
    treffer = []
    for merge in merges:
        if not isinstance(merge, str) or " " not in merge:
            continue
        links, rechts = merge.split(" ", 1)
        if links + rechts in unbenutzt:
            treffer.append(links + rechts)
    if not treffer:
        return []
    return [Befund("tokens_unused", AUFFAELLIG,
                   {"anzahl": len(treffer), "beispiel": treffer[0][:40]})]


def onnx_befunde(pfad: str) -> list:
    """Externe Datenorte ausserhalb des Ordners -- liest nur den Graphen."""
    befunde: list = []
    try:
        orte = onnx.externe_orte(pfad)
    except (onnx.OnnxFehler, OSError, ValueError) as e:
        befunde.append(Befund("onnx_kaputt", AUFFAELLIG, {"grund": str(e)}))
        # Muell am Ende macht aus einem Fund keine Warnung.
        orte = getattr(e, "orte", ())
    return befunde + [Befund("onnx_pfadausbruch", FUND, {"ort": ort})
                      for ort in orte if onnx.bricht_aus(ort)]


def tief(pfad: str, fortschritt=None, manifest_sha: str = "") -> tuple:
    """
    (Befunde, SHA-256 der ganzen Datei). ``fortschritt(gelesen, gesamt)``
    wird waehrend des Hashens gerufen.
    """
    ist_gguf, groesse = gguf.ist_gguf(pfad), os.path.getsize(pfad)

    def melde(gelesen, gesamt, ab=0):
        # Ein GGUF wird zweimal durchgegangen: Hash, dann Gewichte.
        if fortschritt is not None:
            fortschritt(ab + (groesse - ab) * gelesen // max(1, gesamt) if ab
                        else gelesen // 2 if ist_gguf else gelesen, groesse)

    sha = _ganzer_hash(pfad, melde)
    befunde = sperrliste.pruefe_hash(sha)
    soll = str(manifest_sha or "").strip().lower()
    if soll and soll != sha:
        befunde.append(Befund("veraendert", FUND, {"soll": soll, "ist": sha}))

    if ist_gguf:
        try:
            kopf = gguf.lies_kopf(pfad)
        except gguf.GGUFFehler as e:
            melde(1, 1, groesse // 2 or 1)
            return befunde + [Befund("kopf_kaputt", FUND, {"grund": str(e)})], sha
        befunde += pruefungen.gguf_befunde(pfad, kopf, 0, 0, 0)
        # Ueberlappende Tensoren (ein Fund) koennten dieselben Daten tausendfach
        # nennen -- das Lesen naehme kein Ende.
        if not any(b.code == "tensoren_ueberlappen" for b in befunde):
            befunde += _gewichte(pfad, kopf, lambda g, s: melde(g, s, groesse // 2 or 1))
        melde(1, 1, groesse // 2 or 1)
        befunde += _tokens_unused(kopf.metadaten)
    elif pfad.lower().endswith(".onnx"):
        befunde += onnx_befunde(pfad)
    return befunde, sha
