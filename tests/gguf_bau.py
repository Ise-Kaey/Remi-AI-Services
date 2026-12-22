"""
tests/gguf_bau.py -- baut kleine GGUF-Dateien fuer die Tests der Modellpruefung.

Kein Modell, kein Netz: Kopf, Metadaten, Tensortabelle und Daten werden von
Hand geschrieben, nach dem Format von ggml (GGUF v3, little-endian).

Werte der Metadaten werden aus dem Python-Typ abgeleitet: str -> STRING,
bool -> BOOL, int -> UINT32 (bzw. UINT64 ueber 2**32), float -> FLOAT32,
list -> ARRAY (Elementtyp aus dem ersten Element; leere Liste -> UINT32).
Wer einen bestimmten Typ braucht, gibt ein Tupel ``(typ, wert)``.
"""
import struct

UINT8, INT8, UINT16, INT16, UINT32, INT32, FLOAT32, BOOL, STRING, ARRAY, \
    UINT64, INT64, FLOAT64 = range(13)

F32, F16, Q8_0 = 0, 1, 8


def _str(s) -> bytes:
    b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    return struct.pack("<Q", len(b)) + b


def _typ_von(wert) -> int:
    if isinstance(wert, tuple):
        return wert[0]
    if isinstance(wert, bool):
        return BOOL
    if isinstance(wert, str):
        return STRING
    if isinstance(wert, int):
        return UINT64 if wert >= 2 ** 32 or wert < 0 else UINT32
    if isinstance(wert, float):
        return FLOAT32
    if isinstance(wert, list):
        return ARRAY
    raise TypeError(type(wert))


def _wert(typ: int, wert) -> bytes:
    if isinstance(wert, tuple):
        wert = wert[1]
    if typ == STRING:
        return _str(wert)
    if typ == ARRAY:
        elem = _typ_von(wert[0]) if wert else UINT32
        return (struct.pack("<IQ", elem, len(wert))
                + b"".join(_wert(elem, w) for w in wert))
    formate = {UINT8: "<B", INT8: "<b", UINT16: "<H", INT16: "<h",
               UINT32: "<I", INT32: "<i", FLOAT32: "<f", BOOL: "<?",
               UINT64: "<Q", INT64: "<q", FLOAT64: "<d"}
    return struct.pack(formate[typ], wert)


def _auf(n: int, ausrichtung: int) -> int:
    return (n + ausrichtung - 1) // ausrichtung * ausrichtung


def kopf_bytes(metadaten: dict, tensoren: list, ausrichtung: int,
               luecke_nach: int = -1, luecke_laenge: int = 0,
               version: int = 3, n_tensoren=None, n_kv=None) -> tuple:
    """(Kopf-Bytes, Liste der Offsets) -- fuer Tests, die den Kopf verbiegen."""
    teile = [b"GGUF", struct.pack("<I", version),
             struct.pack("<QQ", len(tensoren) if n_tensoren is None else n_tensoren,
                         len(metadaten) if n_kv is None else n_kv)]
    for schluessel, wert in metadaten.items():
        typ = _typ_von(wert)
        teile.append(_str(schluessel) + struct.pack("<I", typ) + _wert(typ, wert))
    offsets, stand = [], 0
    for i, (name, typ, dims, daten) in enumerate(tensoren):
        offsets.append(stand)
        teile.append(_str(name) + struct.pack("<I", len(dims))
                     + b"".join(struct.pack("<Q", d) for d in dims)
                     + struct.pack("<IQ", typ, stand))
        stand = _auf(stand + len(daten), ausrichtung)
        if i == luecke_nach:
            stand = _auf(stand + luecke_laenge, ausrichtung)
    return b"".join(teile), offsets


def baue(pfad, metadaten: dict, tensoren: list, anhang: bytes = b"",
         luecke: bytes = b"", luecke_nach: int = 0, polster: bytes = b"",
         offsets=None) -> None:
    """
    Schreibt eine GGUF-Datei.

    ``tensoren``: Liste von (name, ggml_typ, dims, daten).
    ``luecke``: Bytes zwischen Tensor ``luecke_nach`` und dem naechsten.
    ``polster``: Bytes in das Polster zwischen Kopf und Datenbeginn (wird
    auf die Polsterlaenge gekuerzt).
    ``anhang``: Bytes hinter dem letzten Tensor.
    ``offsets``: eigene Offsets statt der berechneten (fuer Ueberlappungen).
    """
    angabe = metadaten.get("general.alignment", 32)
    ausrichtung = int(angabe[1] if isinstance(angabe, tuple) else angabe)
    kopf, berechnet = kopf_bytes(metadaten, tensoren, ausrichtung,
                                 luecke_nach if luecke else -1, len(luecke))
    if offsets is not None:
        kopf, _ = kopf_bytes(metadaten, [], ausrichtung)
        # Signatur 0:4, Version 4:8, Tensorzahl 8:16, KV-Zahl 16:24.
        kopf = kopf[:8] + struct.pack("<Q", len(tensoren)) + kopf[16:]
        for (name, typ, dims, _daten), off in zip(tensoren, offsets):
            kopf += (_str(name) + struct.pack("<I", len(dims))
                     + b"".join(struct.pack("<Q", d) for d in dims)
                     + struct.pack("<IQ", typ, off))
        berechnet = list(offsets)
    beginn = _auf(len(kopf), ausrichtung)
    pad = bytearray(beginn - len(kopf))
    pad[:len(polster)] = polster[:len(pad)]
    ende = 0
    for (name, typ, dims, daten), off in zip(tensoren, berechnet):
        ende = max(ende, off + len(daten))
    daten_bereich = bytearray(ende)
    for i, ((name, typ, dims, daten), off) in enumerate(zip(tensoren, berechnet)):
        daten_bereich[off:off + len(daten)] = daten
        if luecke and i == luecke_nach:
            start = _auf(off + len(daten), ausrichtung)
            daten_bereich[start:start + len(luecke)] = luecke
    with open(pfad, "wb") as f:
        f.write(kopf)
        f.write(bytes(pad))
        f.write(bytes(daten_bereich))
        f.write(anhang)


def f32(*werte) -> bytes:
    return struct.pack("<%df" % len(werte), *werte)
