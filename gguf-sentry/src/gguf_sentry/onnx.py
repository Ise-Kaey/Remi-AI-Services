"""
gguf_sentry/onnx.py -- externe Datenorte eines ONNX-Modells, ohne onnx.

ONNX kann Gewichte in Nachbardateien auslagern: ein TensorProto nennt dann
unter ``external_data`` einen Eintrag ``location``. Steht dort ein absoluter
Pfad oder ``..``, liest die Laufzeit beim Laden eine Datei AUSSERHALB des
Modellordners -- ein bekannter Weg, fremde Dateien in ein Modell zu ziehen.

Gelesen wird das Protobuf-Wire-Format von Hand, nur die Felder auf dem Weg:

    ModelProto.graph (7), .training_info (20), .functions (25)
    GraphProto.initializer (5) -> TensorProto, .sparse_initializer (15)
    GraphProto.node (1) -> NodeProto.attribute (5) -> AttributeProto
        .t (5), .g (6), .tensors (10), .graphs (11)   (Unter-Graphen)
        .sparse_tensor (22), .sparse_tensors (23)
    TensorProto.external_data (13) -> StringStringEntryProto key (1), value (2)

Feldnummern nach onnx/onnx.proto3.
"""
import mmap
import os

#: Wie tief Unter-Graphen (If, Loop) verfolgt werden. Protobuf selbst liest
#: hoechstens 100 Ebenen, und jeder Unter-Graph braucht drei.
MAX_TIEFE = 40


class OnnxFehler(Exception):
    """Kein lesbares Protobuf."""

    orte: "list | tuple" = ()


def _varint(daten, pos: int) -> tuple:
    wert, schub = 0, 0
    while True:
        if pos >= len(daten) or schub > 63:
            raise OnnxFehler("varint past the end")
        b = daten[pos]
        pos += 1
        wert |= (b & 0x7F) << schub
        if not b & 0x80:
            return wert, pos
        schub += 7


def _ueberspringen(daten, pos: int, ende: int, typ: int) -> int:
    """Ein Feld ohne Laengenangabe; die Position danach."""
    tiefe = 0
    while True:
        if typ == 0:
            _wert, pos = _varint(daten, pos)
        elif typ == 1:
            pos += 8
        elif typ == 5:
            pos += 4
        elif typ == 2:
            laenge, pos = _varint(daten, pos)
            pos += laenge
        elif typ == 3:
            tiefe += 1
        elif typ == 4 and tiefe:
            tiefe -= 1
        else:
            raise OnnxFehler("wire type %d" % typ)
        if pos > ende:
            raise OnnxFehler("field past the end")
        if not tiefe:
            return pos
        schluessel, pos = _varint(daten, pos)
        typ = schluessel & 7


def _felder(daten, start: int, ende: int):
    """
    (nummer, von, bis) der laengenbegrenzten Felder (Wire-Typ 2) zwischen
    ``start`` und ``ende``. Die uebrigen werden uebersprungen, auch die alten
    Gruppen (3/4): jeder Protobuf-Leser tut das, und wer hier aussteigt,
    uebersieht, was dahinter steht.
    """
    pos = start
    while pos < ende:
        schluessel, pos = _varint(daten, pos)
        nummer, typ = (schluessel & 0xFFFFFFFF) >> 3, schluessel & 7      # Tags haben 32 Bit
        if typ != 2:
            pos = _ueberspringen(daten, pos, ende, typ)
            continue
        laenge, pos = _varint(daten, pos)
        if pos + laenge > ende:
            raise OnnxFehler("field past the end")
        yield nummer, pos, pos + laenge
        pos += laenge


def _tensor(daten, von: int, bis: int, orte: list) -> None:
    for nummer, a, b in _felder(daten, von, bis):
        if nummer != 13:
            continue
        schluessel = text = ""
        for n, x, y in _felder(daten, a, b):
            inhalt = bytes(daten[x:y]).decode("utf-8", "replace")
            if n == 1:
                schluessel = inhalt
            elif n == 2:
                text = inhalt
        if schluessel == "location":
            orte.append(text)


def _duenn(daten, von: int, bis: int, orte: list) -> None:
    """SparseTensorProto: values (1) und indices (2) sind Tensoren."""
    for nummer, a, b in _felder(daten, von, bis):
        if nummer in (1, 2):
            _tensor(daten, a, b, orte)


def _knoten(daten, von: int, bis: int, orte: list, tiefe: int) -> None:
    for nummer, a, b in _felder(daten, von, bis):
        if nummer == 5:
            _attribut(daten, a, b, orte, tiefe)


def _graph(daten, von: int, bis: int, orte: list, tiefe: int) -> None:
    if tiefe > MAX_TIEFE:
        raise OnnxFehler("graphs nested too deep")
    for nummer, a, b in _felder(daten, von, bis):
        if nummer == 5:
            _tensor(daten, a, b, orte)
        elif nummer == 15:
            _duenn(daten, a, b, orte)
        elif nummer == 1:
            _knoten(daten, a, b, orte, tiefe)


def _attribut(daten, von: int, bis: int, orte: list, tiefe: int) -> None:
    for nummer, a, b in _felder(daten, von, bis):
        if nummer in (5, 10):
            _tensor(daten, a, b, orte)
        elif nummer in (22, 23):
            _duenn(daten, a, b, orte)
        elif nummer in (6, 11):
            _graph(daten, a, b, orte, tiefe + 1)


def _modell(daten, orte: list) -> None:
    for nummer, a, b in _felder(daten, 0, len(daten)):
        if nummer == 7:
            _graph(daten, a, b, orte, 0)
        elif nummer == 20:                      # TrainingInfoProto
            for n, x, y in _felder(daten, a, b):
                if n in (1, 2):
                    _graph(daten, x, y, orte, 0)
        elif nummer == 25:                      # FunctionProto
            for n, x, y in _felder(daten, a, b):
                if n == 7:
                    _knoten(daten, x, y, orte, 0)
                elif n == 11:
                    _attribut(daten, x, y, orte, 0)


def externe_orte(pfad: str) -> list:
    """
    Alle ``location``-Eintraege. Wirft ``OnnxFehler``; was bis dahin gefunden
    wurde, steht in dessen ``orte``.
    """
    orte: list = []
    if os.path.getsize(pfad) == 0:
        raise OnnxFehler("empty")
    with open(pfad, "rb") as f, \
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as daten:
        try:
            _modell(daten, orte)
        except OnnxFehler as e:
            e.orte = orte
            raise
    return orte


def bricht_aus(ort: str) -> bool:
    """Absolut, mit Laufwerk oder mit ``..`` -- zeigt aus dem Ordner heraus."""
    o = ort.replace("\\", "/")
    if o.startswith("/") or (len(o) > 1 and o[1] == ":"):
        return True
    return ".." in o.split("/")
