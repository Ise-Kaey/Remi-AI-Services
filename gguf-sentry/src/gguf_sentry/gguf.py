"""
gguf_sentry/gguf.py -- liest den Kopf einer GGUF-Datei, misstrauisch.

Den Kopf schreibt, wer die Datei baut -- bei einem Schadmodell der Angreifer.
Jede Zahl daraus (Anzahl, Laenge, Offset) wird deshalb gegen die
Dateigroesse und feste Obergrenzen gehalten, BEVOR danach gelesen oder
Speicher angelegt wird. Ein kaputter Kopf ist ein ``GGUFFehler``, nie ein
Speicherueberlauf oder eine Endlosschleife.

Format nach ggml (docs/gguf.md): Signatur "GGUF", Version (uint32),
Tensorzahl und KV-Zahl (uint64), dann die Metadaten, dann die Tensortabelle,
dann Polster bis zur Ausrichtung, dann die Daten. Little-endian. Version 1
(uint32-Zaehler) wird nicht gelesen; sie ist seit 2023 ausgestorben.
"""
import array
import os
import re
import struct
import sys
from dataclasses import dataclass, field

SIGNATUR = b"GGUF"
VERSIONEN = (2, 3)
STANDARD_AUSRICHTUNG = 32

#: Obergrenzen. Grosszuegig fuer echte Modelle (Tokenizer mit 262.144
#: Eintraegen, Tensorzahlen um 1.000), eng genug gegen einen Kopf, der
#: Speicher oder Zeit verschwenden soll.
MAX_TENSOREN = 1_000_000
MAX_KV = 100_000
MAX_STRING = 64 * 2 ** 20
MAX_ARRAY = 16 * 2 ** 20
MAX_DIMS = 8
MAX_TIEFE = 2
#: GESAMTBUDGETS (Abschlussdurchsicht 04.12.2026): Grenzen je Array reichten
#: nicht -- vier uint8-Arrays zu je 16 M Elementen in 64 MiB kosteten als
#: Python-Listen 640 MiB. Der Kopf darf hoechstens MAX_KOPF Bytes lang sein
#: (wie gguf-check: MAX_GGUF_HEADER_BUDGET = 256 << 20), Zeichenketten in
#: Arrays zusammen hoechstens MAX_STRINGS_GESAMT (echte Modelle: rund 1 M fuer
#: Tokens und Merges). Zahlen-Arrays liegen kompakt in array.array.
MAX_KOPF = 256 * 2 ** 20
MAX_STRINGS_GESAMT = 8_000_000

(UINT8, INT8, UINT16, INT16, UINT32, INT32, FLOAT32, BOOL, STRING, ARRAY,
 UINT64, INT64, FLOAT64) = range(13)

#: Zahlen-Arrays als array.array: ein Element kostet so viele Bytes wie in
#: der Datei, nicht 8 bis 16 wie in einer Liste. BOOL liegt als uint8.
_ARRAY_TYPEN = {UINT8: "B", INT8: "b", UINT16: "H", INT16: "h", UINT32: "I",
                INT32: "i", FLOAT32: "f", BOOL: "B", UINT64: "Q", INT64: "q",
                FLOAT64: "d"}

_FESTE = {UINT8: "<B", INT8: "<b", UINT16: "<H", INT16: "<h", UINT32: "<I",
          INT32: "<i", FLOAT32: "<f", BOOL: "<?", UINT64: "<Q", INT64: "<q",
          FLOAT64: "<d"}

#: ggml-Typ -> (Werte je Block, Bytes je Block), nach ggml/src/ggml.c
#: (type_traits). Unbekannte Typen bekommen die Groesse -1; die Pruefungen
#: lassen deren Grenzen dann aus, statt zu raten.
GGML_TYPEN = {
    0: (1, 4),      # F32
    1: (1, 2),      # F16
    2: (32, 18),    # Q4_0
    3: (32, 20),    # Q4_1
    6: (32, 22),    # Q5_0
    7: (32, 24),    # Q5_1
    8: (32, 34),    # Q8_0
    9: (32, 36),    # Q8_1
    10: (256, 84),  # Q2_K
    11: (256, 110),  # Q3_K
    12: (256, 144),  # Q4_K
    13: (256, 176),  # Q5_K
    14: (256, 210),  # Q6_K
    15: (256, 292),  # Q8_K
    16: (256, 66),  # IQ2_XXS
    17: (256, 74),  # IQ2_XS
    18: (256, 98),  # IQ3_XXS
    19: (256, 50),  # IQ1_S
    20: (32, 18),   # IQ4_NL
    21: (256, 110),  # IQ3_S
    22: (256, 82),  # IQ2_S
    23: (256, 136),  # IQ4_XS
    24: (1, 1),     # I8
    25: (1, 2),     # I16
    26: (1, 4),     # I32
    27: (1, 8),     # I64
    28: (1, 8),     # F64
    29: (256, 56),  # IQ1_M
    30: (1, 2),     # BF16
    34: (256, 54),  # TQ1_0
    35: (256, 66),  # TQ2_0
    39: (32, 17),   # MXFP4
    40: (64, 36),   # NVFP4
    41: (128, 18),  # Q1_0
    42: (64, 18),   # Q2_0
    # Nur in PrismMLs llama.cpp (Bonsai; ggml-common.h, Stand ba8becb):
    142: (128, 34),  # PQ2_0
    143: (128, 28),  # PTQ1_0
    144: (64, 10),   # PQ1_0
    145: (128, 36),  # PQ2_0M
}


class GGUFFehler(Exception):
    """Die Datei ist kein lesbares GGUF -- Grund im Text."""


@dataclass
class Tensor:
    name: str
    typ: int
    dims: tuple
    offset: int      # relativ zum Datenbeginn
    groesse: int     # Bytes; -1 bei unbekanntem Typ


@dataclass
class Kopf:
    version: int
    metadaten: dict = field(default_factory=dict)
    tensoren: list = field(default_factory=list)
    ausrichtung: int = STANDARD_AUSRICHTUNG
    kopf_ende: int = 0
    daten_beginn: int = 0
    daten_ende: int = 0
    datei_groesse: int = 0


def tensor_groesse(typ: int, dims: tuple) -> int:
    """Bytes eines Tensors; -1 bei unbekanntem Typ."""
    art = GGML_TYPEN.get(typ)
    if art is None:
        return -1
    block, je_block = art
    anzahl = 1
    for d in dims:
        anzahl *= d
    return -(-anzahl // block) * je_block


class _Leser:
    """Liest sequentiell und haelt jede Laenge gegen den Rest der Datei."""

    def __init__(self, f, groesse: int):
        self._f = f
        self.groesse = groesse
        self.pos = 0
        self.strings = 0

    def rest(self) -> int:
        return self.groesse - self.pos

    def bytes(self, n: int) -> bytes:
        if n < 0 or n > self.rest():
            raise GGUFFehler("length %d past end of file (position %d)"
                             % (n, self.pos))
        if self.pos + n > MAX_KOPF:
            raise GGUFFehler("header larger than %d bytes" % MAX_KOPF)
        daten = self._f.read(n)
        if len(daten) != n:
            raise GGUFFehler("file ends early (position %d)" % self.pos)
        self.pos += n
        return daten

    def fest(self, fmt: str):
        return struct.unpack(fmt, self.bytes(struct.calcsize(fmt)))[0]

    def string(self) -> str:
        laenge = self.fest("<Q")
        if laenge > MAX_STRING:
            raise GGUFFehler("string of %d bytes" % laenge)
        return self.bytes(laenge).decode("utf-8", errors="replace")

    def _zahlen(self, elem: int, anzahl: int):
        """Ein Zahlen-Array kompakt (array.array), little-endian wie die Datei."""
        groesse = struct.calcsize(_FESTE[elem])
        daten = self.bytes(anzahl * groesse)
        werte = array.array(_ARRAY_TYPEN[elem])
        if werte.itemsize != groesse:
            # Plattform mit anderer Breite (etwa "I" mit 8 Bytes): der lange Weg.
            return list(struct.unpack("<%d%s" % (anzahl, _FESTE[elem][1]), daten))
        werte.frombytes(daten)
        if sys.byteorder != "little":
            werte.byteswap()
        return werte

    def wert(self, typ: int, tiefe: int = 0):
        if typ in _FESTE:
            return self.fest(_FESTE[typ])
        if typ == STRING:
            return self.string()
        if typ == ARRAY:
            if tiefe >= MAX_TIEFE:
                raise GGUFFehler("array nested too deep")
            elem = self.fest("<I")
            anzahl = self.fest("<Q")
            if elem not in _FESTE and elem not in (STRING, ARRAY):
                raise GGUFFehler("unknown element type %d" % elem)
            mindest = (struct.calcsize(_FESTE[elem]) if elem in _FESTE else 8)
            if anzahl > MAX_ARRAY or anzahl * mindest > self.rest():
                raise GGUFFehler("array of %d elements" % anzahl)
            if elem in _FESTE:
                return self._zahlen(elem, anzahl)
            # Auch Arrays in Arrays: jedes kostet ein Python-Objekt.
            self.strings += anzahl
            if self.strings > MAX_STRINGS_GESAMT:
                raise GGUFFehler("more than %d strings in arrays"
                                 % MAX_STRINGS_GESAMT)
            return [self.wert(elem, tiefe + 1) for _ in range(anzahl)]
        raise GGUFFehler("unknown value type %d" % typ)


def ist_gguf(pfad: str) -> bool:
    try:
        with open(pfad, "rb") as f:
            return f.read(4) == SIGNATUR
    except OSError:
        return False


_TEIL = re.compile(r"(.+-)\d{5}(-of-\d{5}\.gguf)", re.I)


def teile(pfad: str) -> list:
    """
    Alle vorhandenen Dateien eines geteilten Modells (``-00001-of-00003.gguf``),
    sonst nur ``pfad``: wer Teil 1 laedt, laedt die anderen mit.
    """
    ordner, name = os.path.split(pfad)
    m = _TEIL.fullmatch(name)
    if not m:
        return [pfad]
    try:
        namen = os.listdir(ordner or ".")
    except OSError:
        return [pfad]
    # Ohne Gross-/Kleinschreibung: Windows und macOS finden Teil 2 auch so.
    gesucht = [g.lower() for g in m.groups()]
    gleich = {n for n in namen for k in [_TEIL.fullmatch(n)]
              if k and [g.lower() for g in k.groups()] == gesucht}
    return [pfad if n == name else os.path.join(ordner, n) for n in sorted(gleich | {name})]


def lies_kopf(pfad: str) -> Kopf:
    """Kopf, Metadaten und Tensortabelle. Wirft ``GGUFFehler``."""
    try:
        groesse = os.path.getsize(pfad)
        f = open(pfad, "rb")
    except OSError as e:
        raise GGUFFehler("not readable: %s" % e) from e
    with f:
        lies = _Leser(f, groesse)
        if lies.bytes(4) != SIGNATUR:
            raise GGUFFehler("no GGUF signature")
        version = lies.fest("<I")
        if version not in VERSIONEN:
            raise GGUFFehler("GGUF version %d" % version)
        n_tensoren = lies.fest("<Q")
        n_kv = lies.fest("<Q")
        # Jeder Eintrag braucht mindestens 8 Bytes Laengenfeld -- mehr
        # Eintraege, als Bytes uebrig sind, sind gelogen.
        if n_tensoren > MAX_TENSOREN or n_tensoren * 8 > lies.rest():
            raise GGUFFehler("%d tensors" % n_tensoren)
        if n_kv > MAX_KV or n_kv * 8 > lies.rest():
            raise GGUFFehler("%d metadata entries" % n_kv)

        kopf = Kopf(version=version, datei_groesse=groesse)
        for _ in range(n_kv):
            schluessel = lies.string()
            typ = lies.fest("<I")
            # Doppelt lehnt auch llama.cpp ab. Andere Leser nehmen den ersten
            # oder den letzten -- geprueft waere dann nicht, was geladen wird.
            if schluessel in kopf.metadaten:
                raise GGUFFehler("duplicate key %r" % schluessel[:100])
            kopf.metadaten[schluessel] = lies.wert(typ)

        namen = set()
        for _ in range(n_tensoren):
            name = lies.string()
            if name in namen:
                raise GGUFFehler("duplicate tensor %r" % name[:100])
            namen.add(name)
            n_dims = lies.fest("<I")
            if n_dims > MAX_DIMS:
                raise GGUFFehler("tensor %r with %d dimensions" % (name, n_dims))
            dims = tuple(lies.fest("<Q") for _ in range(n_dims))
            typ = lies.fest("<I")
            offset = lies.fest("<Q")
            kopf.tensoren.append(Tensor(name, typ, dims, offset,
                                        tensor_groesse(typ, dims)))
        kopf.kopf_ende = lies.pos

    ausrichtung = kopf.metadaten.get("general.alignment", STANDARD_AUSRICHTUNG)
    if (not isinstance(ausrichtung, int) or isinstance(ausrichtung, bool)
            or ausrichtung <= 0 or ausrichtung & (ausrichtung - 1)
            or ausrichtung > 2 ** 20):
        raise GGUFFehler("alignment %r" % (ausrichtung,))
    kopf.ausrichtung = ausrichtung
    kopf.daten_beginn = -(-kopf.kopf_ende // ausrichtung) * ausrichtung
    ende = kopf.daten_beginn
    for t in kopf.tensoren:
        if t.groesse < 0:
            ende = max(ende, kopf.daten_beginn + t.offset)
            continue
        t_ende = kopf.daten_beginn + t.offset + t.groesse
        if t_ende > groesse:
            raise GGUFFehler("tensor %r runs past end of file" % t.name)
        ende = max(ende, t_ende)
    kopf.daten_ende = ende
    return kopf
