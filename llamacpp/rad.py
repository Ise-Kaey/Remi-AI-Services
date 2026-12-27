"""
llamacpp/rad.py -- ein Python-Rad (PEP 427) ohne Werkzeug von aussen schreiben
und pruefen.

Das Rad ist reines Python plus ``llama_cpp/lib/`` mit den Bibliotheken; der
Python-Tag ist ``py3-none``, weil die Bindung ueber ctypes laedt und keine
Erweiterung uebersetzt wird.

WARUM EINE EIGENE PRUEFUNG: die Upstream-Metal-Raeder 0.3.29 und 0.3.31--0.3.35
sind mit falschen CRC-32 veroeffentlicht; pip bricht beim Entpacken mit
``BadZipFile: Bad CRC-32`` ab. ``pruefen`` liest deshalb JEDEN Eintrag ganz
(CRC), vergleicht ihn mit RECORD, verbietet Symlinks (pip legt sie als
Textdateien an) und gleicht Dateinamen, dist-info, METADATA und WHEEL ab.

Gleiche Eingabe gibt dasselbe Rad: feste Zeitstempel (1980-01-01), feste
Rechte, sortierte Eintraege, RECORD zuletzt.

Nur Standardbibliothek.
"""
import base64
import csv
import hashlib
import io
import os
import re
import stat
import zipfile

#: Wie das Original (0.3.31, gegen die installierte METADATA gelesen).
ABHAENGIGKEITEN = ("typing-extensions>=4.5.0", "numpy>=1.20.0", "diskcache>=5.6.1",
                   "jinja2>=2.11.3")

#: Nur im cuda-Rad, nur als Extra: wer das CUDA-Toolkit hat, braucht sie nicht.
CUDA_EXTRA = ("nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12")

_ZEIT = (1980, 1, 1, 0, 0, 0)
_RECHTE = 0o644


def _summe(daten: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(daten).digest()).rstrip(b"=").decode()


def metadata(version: str, cuda: bool) -> str:
    zeilen = [
        "Metadata-Version: 2.1",
        "Name: llama_cpp_python",
        "Version: " + version,
        "Summary: Python bindings for llama.cpp (PrismML fork with upstream backports)",
        "Home-page: https://github.com/Ise-Kaey/Remi-AI-Services",
        "Project-URL: Upstream, https://github.com/abetlen/llama-cpp-python",
        "License: MIT",
        "Requires-Python: >=3.8",
    ]
    zeilen += ["Requires-Dist: " + a for a in ABHAENGIGKEITEN]
    if cuda:
        zeilen.append("Provides-Extra: cuda")
        zeilen += ['Requires-Dist: %s; extra == "cuda"' % a for a in CUDA_EXTRA]
    return "\n".join(zeilen) + "\n"


def wheel_datei(plattform: str) -> str:
    return ("Wheel-Version: 1.0\n"
            "Generator: remi-ai-services (llamacpp/rad.py)\n"
            "Root-Is-Purelib: false\n"
            "Tag: py3-none-%s\n" % plattform)


def record(eintraege) -> str:
    """``eintraege``: (Name im Rad, Inhalt) -- Inhalt ``None`` fuer RECORD selbst."""
    puffer = io.StringIO()
    w = csv.writer(puffer, lineterminator="\n")
    for name, daten in eintraege:
        if daten is None:
            w.writerow([name, "", ""])
        else:
            w.writerow([name, _summe(daten), len(daten)])
    return puffer.getvalue()


def _dateiname_teil(text: str) -> str:
    """PEP 427: ``-`` wird ``_``; der ``+`` der lokalen Version bleibt."""
    return re.sub(r"[^\w\d.+]+", "_", text)


def rad_dateiname(dist_name: str, version: str, plattform: str) -> str:
    return "%s-%s-py3-none-%s.whl" % (_dateiname_teil(dist_name), _dateiname_teil(version),
                                      plattform)


def _info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_ZEIT)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | _RECHTE) << 16
    return info


def schreiben(ziel: str, dist_name: str, version: str, plattform: str, dateien,
              cuda: bool) -> str:
    """
    Das Rad nach ``ziel`` schreiben; ``dateien`` sind (Pfad auf der Platte,
    Name im Rad). Gibt den Pfad des Rads zurueck.
    """
    info_ordner = "%s-%s.dist-info" % (_dateiname_teil(dist_name), _dateiname_teil(version))
    inhalt = []
    for pfad, name in sorted(dateien, key=lambda d: d[1]):
        if name.startswith(info_ordner + "/"):
            raise ValueError("dist-info gehoert dem Rad: %s" % name)
        with open(pfad, "rb") as f:
            inhalt.append((name, f.read()))
    inhalt.append((info_ordner + "/METADATA", metadata(version, cuda).encode("utf-8")))
    inhalt.append((info_ordner + "/WHEEL", wheel_datei(plattform).encode("utf-8")))
    rec_name = info_ordner + "/RECORD"
    rec = record(inhalt + [(rec_name, None)]).encode("utf-8")

    pfad = os.path.join(ziel, rad_dateiname(dist_name, version, plattform))
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        for name, daten in inhalt + [(rec_name, rec)]:
            z.writestr(_info(name), daten)
    return pfad


def _kopfzeilen(text: str) -> dict:
    raus: dict = {}
    for zeile in text.splitlines():
        if ": " in zeile:
            k, v = zeile.split(": ", 1)
            raus.setdefault(k, []).append(v)
    return raus


def pruefen(pfad: str) -> list:
    """Jeder Fund als Satz; leer heisst: das Rad ist heil."""
    funde = []
    name = os.path.basename(pfad)
    teile = re.match(r"^([^-]+)-([^-]+)-py3-none-([^-]+)\.whl$", name)
    if not teile:
        return ["Dateiname ist kein Rad nach PEP 427: %s" % name]
    dist, version, plattform = teile.groups()
    try:
        z = zipfile.ZipFile(pfad)
    except (zipfile.BadZipFile, OSError) as e:
        return ["kein lesbares ZIP: %s" % e]
    with z:
        inhalte = {}
        for info in z.infolist():
            if stat.S_ISLNK(info.external_attr >> 16):
                funde.append("Symlink im Rad: %s" % info.filename)
            try:
                inhalte[info.filename] = z.read(info)
            except Exception as e:  # BadZipFile (CRC), zlib.error, EOFError
                funde.append("%s: %s" % (info.filename, e))
        if not funde:
            # Die Pflicht aus der Spec; nach dem Lesen oben doppelt, aber billig.
            try:
                schlecht = z.testzip()
            except Exception as e:
                schlecht = str(e)
            if schlecht is not None:
                funde.append("testzip: %s" % schlecht)

    info_ordner = "%s-%s.dist-info" % (dist, version)
    rec_name = info_ordner + "/RECORD"
    if rec_name not in inhalte:
        return funde + ["%s fehlt (Name oder Version passen nicht zum Inhalt)" % rec_name]
    gelistet = {}
    for zeile in csv.reader(io.StringIO(inhalte[rec_name].decode("utf-8"))):
        if zeile:
            gelistet[zeile[0]] = zeile[1:]
    for eintrag, daten in inhalte.items():
        if eintrag == rec_name:
            continue
        if eintrag not in gelistet:
            funde.append("nicht in RECORD: %s" % eintrag)
            continue
        summe, groesse = (gelistet[eintrag] + ["", ""])[:2]
        if summe != _summe(daten) or groesse != str(len(daten)):
            funde.append("RECORD-Summe passt nicht: %s" % eintrag)
    for eintrag in gelistet:
        if eintrag not in inhalte:
            funde.append("in RECORD, fehlt im Rad: %s" % eintrag)

    meta = _kopfzeilen(inhalte.get(info_ordner + "/METADATA", b"").decode("utf-8"))
    if _dateiname_teil(meta.get("Name", [""])[0]) != dist:
        funde.append("Name in METADATA passt nicht zum Dateinamen")
    if _dateiname_teil(meta.get("Version", [""])[0]) != version:
        funde.append("Version in METADATA passt nicht zum Dateinamen")
    rad_kopf = _kopfzeilen(inhalte.get(info_ordner + "/WHEEL", b"").decode("utf-8"))
    if rad_kopf.get("Tag") != ["py3-none-" + plattform]:
        funde.append("Tag in WHEEL passt nicht zum Dateinamen")
    return funde
