"""
gguf_sentry/rechner.py -- ist der Rechner schon befallen? (05.12.2026)

Die Sperrliste haelt boese Modelle fern. Wer eines aus der Malspark-Welle
schon gestartet hat, traegt den Trojaner "ollie" bereits. Drei Spuren unter
Windows:

    %APPDATA%\\ollie                    sein Arbeitsordner (rat.log, Plugins)
    d.exe in %TEMP% oder C:\\Temp       das Implantat
    HKCU\\Software\\Classes\\ms-settings\\Shell\\Open\\command
                                        UAC-Umgehung ueber fodhelper

Unter Linux und macOS (22.12.2026) nur ein Hinweis: das Windows-Implantat nennt
den Pfad ~/.config/ollie/rat.conf. Ein eigenes Implantat ist nicht bekannt, der
Ordnername allein beweist nichts -- auffaellig, und nie geloescht.

Befunde sind Daten
wie im Rest des Pakets -- der Aufrufer warnt, bietet das Loeschen an und
raet danach zu einem Virenscan. ``entfernen`` loescht nur, was ihm
uebergeben wird.

Nur Standardbibliothek (``winreg`` nur unter Windows).
"""
import hashlib
import os
import shutil
import sys
import time

from . import sperrliste
from .befund import AUFFAELLIG, FUND, Befund

HASH_GRENZE = 50 * 1024 * 1024
_LOESCHBAR = ("rechner_ollie_ordner", "rechner_d_exe", "rechner_registry")
FESTE_ORTE = ("C:\\Temp",)
SCHLUESSEL = "Software\\Classes\\ms-settings\\Shell\\Open\\command"
# Eltern, die mit dem Schluessel kamen; geloescht nur, wenn leer.
_ELTERN = ("Software\\Classes\\ms-settings\\Shell\\Open",
           "Software\\Classes\\ms-settings\\Shell",
           "Software\\Classes\\ms-settings")


if sys.platform == "win32":
    import winreg

    class _WinRegistry:
        """HKEY_CURRENT_USER ueber winreg."""

        def vorhanden(self, pfad):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, pfad))
            except FileNotFoundError:
                return False
            return True

        def loeschen(self, pfad):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, pfad)

        def leer(self, pfad):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, pfad) as k:
                unterschluessel, werte, _ = winreg.QueryInfoKey(k)
            return unterschluessel == 0 and werte == 0

    def _standard_registry():
        return _WinRegistry()
else:
    def _standard_registry():
        return None


def _sha256(pfad):
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for stueck in iter(lambda: f.read(1 << 20), b""):
            h.update(stueck)
    return h.hexdigest()


def _d_exe_orte(umgebung, feste_orte):
    orte, gesehen = [], set()
    temp = umgebung.get("TEMP") or umgebung.get("TMP") or ""
    for ordner in ([temp] if temp else []) + list(feste_orte):
        pfad = os.path.join(ordner, "d.exe")
        schluessel = os.path.normcase(os.path.normpath(pfad))
        if schluessel not in gesehen:
            gesehen.add(schluessel)
            orte.append(pfad)
    return orte


def _d_exe_befund(pfad):
    try:
        st = os.stat(pfad)
    except OSError:
        return None
    try:
        sha = _sha256(pfad) if st.st_size < HASH_GRENZE else ""
    except OSError:
        sha = ""        # gesperrt, etwa weil sie laeuft -- erst recht nennen
    werte = {"pfad": pfad, "groesse": st.st_size,
             "datum": time.strftime("%Y-%m-%d %H:%M",
                                    time.localtime(st.st_mtime)),
             "sha256": sha}
    bekannt = sha and sperrliste.lade()["dateien"].get(sha)
    return Befund("rechner_d_exe", FUND if bekannt else AUFFAELLIG, werte)


def pruefen(umgebung=None, plattform=None, registry=None,
            feste_orte=FESTE_ORTE) -> list:
    """Spuren von ollie auf diesem Rechner."""
    umgebung = os.environ if umgebung is None else umgebung
    if (plattform or sys.platform) != "win32":
        heim = umgebung.get("HOME") or ""
        ordner = os.path.join(heim, ".config", "ollie")
        return [Befund("rechner_ollie_posix", AUFFAELLIG, {"pfad": ordner})] \
            if heim and os.path.isdir(ordner) else []
    registry = _standard_registry() if registry is None else registry
    befunde = []

    appdata = umgebung.get("APPDATA") or ""
    if appdata:
        ordner = os.path.join(appdata, "ollie")
        if os.path.isdir(ordner):
            befunde.append(Befund("rechner_ollie_ordner", FUND,
                                  {"pfad": ordner}))

    for pfad in _d_exe_orte(umgebung, feste_orte):
        if os.path.isfile(pfad):
            befund = _d_exe_befund(pfad)
            if befund:
                befunde.append(befund)

    if registry is not None:
        try:
            gefunden = registry.vorhanden(SCHLUESSEL)
        except OSError:
            gefunden = False
        if gefunden:
            befunde.append(Befund("rechner_registry", FUND,
                                  {"schluessel": "HKCU\\" + SCHLUESSEL}))
    return befunde


def loeschbar(code, stufe) -> bool:
    """Was entfernen() anfasst: nur sichere Funde. Eine unbekannte d.exe ist
    bloss auffaellig und kann jedem Programm gehoeren."""
    return code in _LOESCHBAR and stufe == FUND


def _grund(e):
    return "gesperrt" if isinstance(e, PermissionError) else type(e).__name__


def _registry_entfernen(registry):
    registry.loeschen(SCHLUESSEL)
    for pfad in _ELTERN:
        if not (registry.vorhanden(pfad) and registry.leer(pfad)):
            break
        registry.loeschen(pfad)


def entfernen(befunde, registry=None) -> list:
    """Loescht, was die Befunde nennen (nur ``loeschbar``); je Befund
    ``{ziel, ok, grund}``.

    Was schon weg ist, zaehlt als erledigt. Eine gesperrte Datei (laufendes
    Implantat) meldet ``grund="gesperrt"`` -- dann hilft ein Neustart oder
    der Virenscanner.
    """
    ergebnis = []
    for b in befunde:
        if not loeschbar(b.code, b.stufe):
            continue
        if b.code == "rechner_registry":
            ziel = b.werte.get("schluessel", "")
        else:
            ziel = b.werte.get("pfad", "")
        try:
            if b.code == "rechner_ollie_ordner":
                if os.path.isdir(ziel):
                    shutil.rmtree(ziel)
            elif b.code == "rechner_d_exe":
                try:
                    os.remove(ziel)
                except FileNotFoundError:
                    pass
            elif b.code == "rechner_registry":
                registry = _standard_registry() if registry is None else registry
                if registry is None:
                    ergebnis.append({"ziel": ziel, "ok": False,
                                     "grund": "keine_registry"})
                    continue
                if registry.vorhanden(SCHLUESSEL):
                    _registry_entfernen(registry)
        except OSError as e:
            ergebnis.append({"ziel": ziel, "ok": False, "grund": _grund(e)})
            continue
        ergebnis.append({"ziel": ziel, "ok": True, "grund": ""})
    return ergebnis
