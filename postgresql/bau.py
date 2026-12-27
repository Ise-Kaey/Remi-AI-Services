"""
postgresql/bau.py -- PostgreSQL bauen und packen, nur den Kern.

Fertige Pakete gibt es, aber keins laeuft auf allem, was Remi AI verspricht:
die von theseus-rs verlangen glibc 2.36 und macOS 15 (nachgelesen am
14.12.2026), die Installer von EDB richten einen Systemdienst ein. Gebaut wird
das unveraenderte Archiv von postgresql.org, das unter postgresql/quelle/
liegt. Die CI (.github/workflows/postgresql.yml) und ein lokaler Bau rufen
DIESES Skript.

    python postgresql/bau.py --variante win-x64 --bau B --packen
    python postgresql/bau.py --variante linux-x64 --installieren probe
    python postgresql/bau.py --matrix windows          (fuer die CI)

--packen        baut nach B und packt nach dist/
--installieren  packt das fertige Archiv in einen Ordner aus
--matrix        gibt die Varianten eines Systems als JSON fuer die CI aus
--tag           gibt den Release-Tag eines Systems aus (fuer die CI)

Gebraucht werden Meson, Ninja, Perl, Bison und Flex (unter Windows win_bison
und win_flex), alle im PATH. Unter Windows muss das Skript INNERHALB von
vcvars64 laufen: vcruntime140.dll kommt aus %VCToolsRedistDir%.

OHNE ZUSAETZE, mit Absicht: kein ICU, OpenSSL, zlib, LLVM, XML, Python. Damit
haengt das Paket an keiner fremden Bibliothek. Sortiert wird
mit dem eingebauten C.UTF-8, Verbindungen sind unverschluesselt -- gedacht ist
der Server fuer den eigenen Rechner.

DER VERTRAG MIT DEN NUTZERN DER PAKETE: Tag ``postgresql-<version>-b<bau>-<system>``,
Archiv ``postgresql-<version>-b<bau>-<variante>.zip|.tar.gz``. Anders als bei den
anderen Diensten ist es NICHT flach: PostgreSQL findet share/ und lib/ relativ
zu bin/. Oben liegen LICENSE-*, HINWEIS.txt und .manifest.json
(Pfad -> {groesse, sha256}, dazu "_build").

Nur Standardbibliothek.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HIER = os.path.dirname(os.path.abspath(__file__))
WURZEL = os.path.dirname(HIER)

DIENST = "postgresql"

#: Eine neue Version heisst neuer Tag: VERSION, QUELLE_SHA256 (von
#: postgresql.org, neben dem Archiv) und das Archiv in quelle/ tauschen.
VERSION = "18.7"
QUELLE_SHA256 = "441dfae4280cae3e0425e5f876f80559fb0731c140f1aae22b3e5a54d0411bfd"
QUELLE_URL = "https://ftp.postgresql.org/pub/source/v%s/postgresql-%s.tar.bz2" % (VERSION, VERSION)
QUELLE = os.path.join(HIER, "quelle", "postgresql-%s.tar.bz2" % VERSION)

#: Die Baunummer zur selben Version. Ein veroeffentlichter Tag wird nie
#: ersetzt; ein besserer Bau derselben Version bekommt die naechste Nummer.
BAU = 1

#: Variante -> System (der Tag-Teil). Windows packt .zip, der Rest .tar.gz.
VARIANTEN = {"win-x64": "windows", "linux-x64": "linux", "macos-arm64": "macos"}
SYSTEME = ("windows", "linux", "macos")

#: AlmaLinux 8 mit glibc 2.28, dasselbe Abbild wie bei llamacpp.
#: Stand 2026.12.26-1, ueber den Digest: ein Tag zeigt jede Woche woandershin.
CONTAINER_LINUX = ("quay.io/pypa/manylinux_2_28_x86_64"
                   "@sha256:277f0f39fe27975b3e40beaab66f459089f574bd0429b84baa319052a9fada8a")
GLIBC_MAX = (2, 28)

#: Die aelteste macOS-Version, auf der das Mac-Paket laufen soll, und was es
#: dort noch nicht gibt. Der Bau prueft das selbst; hier steht die Gegenprobe.
MACOS_ZIEL = "14.0"
MACOS_ZU_NEU = ("_strchrnul",)                  # ab macOS 15.4

#: Was ins Paket kommt; der Rest von bin/ (Replikation, Messwerkzeuge) nicht.
PROGRAMME = ("postgres", "initdb", "pg_ctl", "psql", "pg_dump", "pg_restore",
             "pg_isready", "pg_controldata")

#: Die Module des Kerns. ``*_and_*`` sind die Umwandlungen der Zeichensaetze.
#: Alles andere in lib/ kommt aus contrib/ und bleibt draussen.
MODULE = ("plpgsql", "dict_snowball", "pgoutput", "libpqwalreceiver", "euc2004_sjis2004")

#: Ohne diese Dateien richtet initdb keine Datenbank ein.
PFLICHT_SHARE = ("share/postgres.bki", "share/extension/plpgsql.control")
PFLICHT_MODULE = ("plpgsql", "dict_snowball", "utf8_and_iso8859_1")

MODUL_ENDUNG = {"windows": ".dll", "linux": ".so", "macos": ".dylib"}
LIBPQ = {"windows": "bin/libpq.dll", "linux": "lib/libpq.so.5", "macos": "lib/libpq.5.dylib"}

#: Die C-Laufzeit von MSVC; ein frisches Windows hat sie nicht.
MSVC_DLL = "vcruntime140.dll"

#: Stellt die Programme unter Windows (ab 10, Version 1903) auf UTF-8 um.
#: Ohne scheitert initdb in jedem Ordner mit Umlaut: es schickt seinen Pfad in
#: der Codepage des Systems an eine UTF-8-Datenbank (gemessen 14.12.2026).
UTF8_MANIFEST = os.path.join(HIER, "utf8.manifest")

#: Was ein Paket vom System nehmen darf. Alles andere muss im Paket liegen.
SYSTEM_LINUX = {"libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1",
                "ld-linux-x86-64.so.2"}
SYSTEM_WINDOWS = {"kernel32.dll", "advapi32.dll", "ws2_32.dll", "user32.dll", "shell32.dll",
                  "secur32.dll", "bcrypt.dll", "dbghelp.dll"}
SYSTEM_MAC = ("/usr/lib/", "/System/Library/")

MANIFEST = ".manifest.json"
ZIEL = os.path.join(WURZEL, "dist")


# --- Namen ------------------------------------------------------------------

def stand() -> str:
    """``18.7-b1`` -- der gemeinsame Teil von Tag und Archivname."""
    return "%s-b%d" % (VERSION, BAU)


def system(variante: str) -> str:
    if variante not in VARIANTEN:
        raise ValueError("unbekannte Variante: %s" % variante)
    return VARIANTEN[variante]


def tag(variante_oder_system: str) -> str:
    """``postgresql-18.7-b1-windows`` -- je System ein Release."""
    welches = (variante_oder_system if variante_oder_system in SYSTEME
               else system(variante_oder_system))
    return "%s-%s-%s" % (DIENST, stand(), welches)


def paket_name(variante: str) -> str:
    endung = ".zip" if system(variante) == "windows" else ".tar.gz"
    return "%s-%s-%s%s" % (DIENST, stand(), variante, endung)


def beipack_pfad(paket: str) -> str:
    """Die Beschreibung neben dem Archiv: ``<name>.json``."""
    return re.sub(r"(\.zip|\.tar\.gz)$", "", paket) + ".json"


def matrix(welches: str) -> dict:
    """Die Varianten eines Systems (oder ``alle``) fuer strategy.matrix."""
    if welches != "alle" and welches not in SYSTEME:
        raise ValueError("unbekanntes System: %s" % welches)
    return {"include": [{"variante": v, "system": s,
                         "container": CONTAINER_LINUX if s == "linux" else ""}
                        for v, s in VARIANTEN.items() if welches in ("alle", s)]}


# --- Quelle -----------------------------------------------------------------

def _sha256(pfad: str) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def quelle_auspacken(ziel: str, archiv: str = QUELLE) -> str:
    """Das Archiv pruefen und nach ``ziel`` auspacken. Gibt den Quellordner
    zurueck; was schon daliegt, wird ersetzt."""
    if _sha256(archiv) != QUELLE_SHA256:
        raise RuntimeError("Pruefsumme von %s passt nicht zu PostgreSQL %s"
                           % (os.path.basename(archiv), VERSION))
    quelle = os.path.join(ziel, "postgresql-" + VERSION)
    if os.path.isdir(quelle):
        shutil.rmtree(quelle)
    with tarfile.open(archiv, "r:bz2") as tf:
        tf.extractall(ziel, filter="data")
    return quelle


# --- Bauen ------------------------------------------------------------------

def installationsordner(bau_ordner: str) -> str:
    """DER NAME ZAEHLT: ohne "postgres" oder "pgsql" im Pfad legt der Bau
    share/ und lib/ eine Ebene tiefer an."""
    return os.path.join(bau_ordner, "postgresql")


def meson_argumente(variante: str, prefix: str) -> list:
    """Die Schalter fuer ``meson setup``, ohne die beiden Ordner."""
    argumente = ["--prefix=" + prefix, "--libdir=lib", "--buildtype=release",
                 "--wrap-mode=nodownload", "-Dauto_features=disabled", "-Dssl=none",
                 "-Duuid=none", "-Dllvm=disabled",
                 # Der Bau traegt sonst den Installationsordner fest ein.
                 "-Drpath=false"]
    if system(variante) == "linux":
        argumente.append("-Dc_link_args=-Wl,-rpath,$ORIGIN/../lib:$ORIGIN")
    return argumente


def bau_umgebung(variante: str) -> dict:
    env = dict(os.environ)
    if system(variante) == "macos":
        env["MACOSX_DEPLOYMENT_TARGET"] = MACOS_ZIEL
    if system(variante) == "windows":
        # Das Perl aus Git haelt Schalter wie /nologo sonst fuer Pfade.
        env["MSYS2_ARG_CONV_EXCL"] = "*"
    return env


def flex_huelle(win_flex: str, ordner: str) -> str:
    """Ein Befehl, der win_flex mit TMP startet. PostgreSQLs pgflex gibt nur
    FLEX_TMP_DIR weiter; win_flex 2.5.26 liest allein TMP und stuerzt ohne ab."""
    huelle = os.path.join(ordner, "flex_mit_tmp.cmd")
    with open(huelle, "w", encoding="utf-8", newline="\r\n") as f:
        f.write('@if defined FLEX_TMP_DIR set "TMP=%%FLEX_TMP_DIR%%"\n@call "%s" %%*\n' % win_flex)
    return huelle


def _lauf(befehl: list, env=None) -> None:
    print("> " + " ".join(befehl), flush=True)
    subprocess.run(befehl, check=True, env=env)


def _ausgabe(*befehl: str) -> str:
    return subprocess.run(befehl, check=True, capture_output=True, text=True,
                          errors="replace").stdout


def mac_aenderungen(otool: str, prefix: str, unterordner: str) -> list:
    """[(alt, neu)] fuer install_name_tool: Verweise auf den
    Installationsordner werden relativ zu dem, der sie braucht."""
    weg = "@loader_path/" + ("" if unterordner == "lib" else "../lib/")
    return [(n, weg + os.path.basename(n)) for n in otool_needed(otool)
            if n.startswith(prefix.rstrip("/") + "/lib/")]


def programmdateien(prefix: str) -> list:
    """Programme und Bibliotheken in bin/ und lib/, ohne Verweise; lib/
    enthaelt auch Ordner (pgxs, pkgconfig)."""
    pfade = [os.path.join(prefix, u, name) for u in ("bin", "lib")
             for name in sorted(os.listdir(os.path.join(prefix, u)))]
    return [p for p in pfade
            if os.path.isfile(p) and not os.path.islink(p) and _ist_programm(p)]


def _mac_verschiebbar(prefix: str) -> None:
    for pfad in programmdateien(prefix):
        name = os.path.basename(pfad)
        unterordner = os.path.basename(os.path.dirname(pfad))
        befehl = ["install_name_tool"]
        for alt, neu in mac_aenderungen(_ausgabe("otool", "-L", pfad), prefix, unterordner):
            befehl += ["-change", alt, neu]
        if name.startswith("libpq"):
            befehl += ["-id", "@loader_path/" + name]
        if len(befehl) > 1:
            _lauf(befehl + [pfad])
            # Die Aenderung macht die Signatur ungueltig, und ohne gueltige
            # beendet macOS das Programm beim Start.
            _lauf(["codesign", "--force", "--sign", "-", pfad])


def _msvc_kopieren(prefix: str) -> None:
    redist = os.environ.get("VCToolsRedistDir")
    if not redist:
        raise RuntimeError("VCToolsRedistDir fehlt -- das Skript muss in vcvars64 laufen")
    shutil.copy2(os.path.join(redist, "x64", "Microsoft.VC143.CRT", MSVC_DLL),
                 os.path.join(prefix, "bin", MSVC_DLL))


def _utf8_einbetten(prefix: str) -> None:
    for name in PROGRAMME:
        _lauf(["mt", "-nologo", "-manifest", UTF8_MANIFEST,
               "-outputresource:%s;#1" % os.path.join(prefix, "bin", name + ".exe")])


def hat_utf8_manifest(pfad: str) -> bool:
    with open(pfad, "rb") as f:
        return b">UTF-8</activeCodePage>" in f.read()


def bauen(quelle: str, bau_ordner: str, variante: str) -> str:
    """Bauen und installieren. Gibt den Installationsordner zurueck."""
    prefix = installationsordner(bau_ordner)
    arbeit = os.path.join(bau_ordner, "meson")
    env = bau_umgebung(variante)
    for alt in (prefix, arbeit):
        if os.path.isdir(alt):
            shutil.rmtree(alt)
    argumente = meson_argumente(variante, prefix)
    if system(variante) == "windows":
        win_flex = shutil.which("win_flex")
        if not win_flex:
            raise RuntimeError("win_flex fehlt im PATH (github.com/lexxmark/winflexbison)")
        argumente.append("-DFLEX=" + flex_huelle(win_flex, bau_ordner))
    _lauf(["meson", "setup", arbeit, quelle] + argumente, env)
    _lauf(["meson", "compile", "-C", arbeit], env)
    _lauf(["meson", "install", "-C", arbeit, "--quiet", "--no-rebuild"], env)
    if system(variante) == "macos":
        _mac_verschiebbar(prefix)
    if system(variante) == "windows":
        _msvc_kopieren(prefix)
        _utf8_einbetten(prefix)
    return prefix


# --- Was ein Programm braucht -----------------------------------------------

def _ist_programm(pfad: str) -> bool:
    """ELF, Mach-O oder PE -- an den ersten Bytes."""
    with open(pfad, "rb") as f:
        kopf = f.read(4)
    return kopf in (b"\x7fELF", b"\xcf\xfa\xed\xfe") or kopf[:2] == b"MZ"


def readelf_needed(text: str) -> list:
    return re.findall(r"\(NEEDED\).*\[(.+?)\]", text)


def readelf_glibc(text: str) -> tuple:
    """Die hoechste verlangte glibc aus ``readelf -V``; () ohne Angabe."""
    return max((tuple(int(z) for z in v.split("."))
                for v in re.findall(r"Name: GLIBC_([0-9][0-9.]*)", text)), default=())


def readelf_rpath_fehlt(text: str) -> list:
    """Wer libpq braucht, muss sie neben sich suchen. Sonst nimmt er die des
    Systems oder startet nicht, und auf der Baumaschine faellt es nicht auf."""
    if "libpq.so.5" not in readelf_needed(text):
        return []
    if re.search(r"\((?:RPATH|RUNPATH)\).*\$ORIGIN/\.\./lib", text):
        return []
    return ["sucht libpq nicht neben sich (RPATH fehlt)"]


def otool_needed(text: str) -> list:
    return re.findall(r"^\t(\S+) \(", text, re.MULTILINE)


def mac_zu_neu(nm: str, otool_l: str) -> list:
    """Was auf MACOS_ZIEL fehlt: zu neue Funktionen oder ein zu neues Ziel."""
    raus = [n for n in nm.split() if n in MACOS_ZU_NEU]
    raus += ["minos " + m for m in re.findall(r"^\s*minos ([0-9.]+)", otool_l, re.MULTILINE)
             if _zahlen(m) > _zahlen(MACOS_ZIEL)]
    return raus


def _zahlen(version: str) -> tuple:
    return tuple(int(z) for z in version.split("."))


def dumpbin_needed(text: str) -> list:
    return re.findall(r"^ +(\S+\.dll)\s*$", text, re.MULTILINE | re.IGNORECASE)


def binaer_info(variante: str):
    """Die Abfrage fuer ``packen``: pfad -> {needed, glibc, befunde, utf8}."""
    welches = system(variante)

    def fragen(pfad: str) -> dict:
        if welches == "linux":
            dynamisch = _ausgabe("readelf", "-d", "--wide", pfad)
            return {"needed": readelf_needed(dynamisch),
                    "glibc": readelf_glibc(_ausgabe("readelf", "-V", "--wide", pfad)),
                    "befunde": readelf_rpath_fehlt(dynamisch), "utf8": True}
        if welches == "macos":
            # Die erste Zeile einer Bibliothek ist ihr eigener Name.
            selbst = "@loader_path/" + os.path.basename(pfad)
            return {"needed": [n for n in otool_needed(_ausgabe("otool", "-L", pfad))
                               if n != selbst],
                    "glibc": (),
                    "befunde": mac_zu_neu(_ausgabe("nm", "-u", pfad),
                                         _ausgabe("otool", "-l", pfad)),
                    "utf8": True}
        return {"needed": dumpbin_needed(_ausgabe("dumpbin", "/nologo", "/dependents", pfad)),
                "glibc": (), "befunde": [], "utf8": hat_utf8_manifest(pfad)}
    return fragen


def _vom_system(name: str, welches: str) -> bool:
    if welches == "linux":
        return name in SYSTEM_LINUX
    if welches == "macos":
        return name.startswith(SYSTEM_MAC)
    return name.lower() in SYSTEM_WINDOWS or name.lower().startswith("api-ms-win-")


# --- Packen -----------------------------------------------------------------

def auswahl(installiert: str, variante: str) -> list:
    """Die Dateien fuers Paket, relativ und mit Schraegstrichen. Wirft
    RuntimeError, wenn etwas fehlt, ohne das der Server nicht startet."""
    welches = system(variante)
    exe = ".exe" if welches == "windows" else ""
    modul = MODUL_ENDUNG[welches]
    pflicht = ["bin/" + p + exe for p in PROGRAMME] + [LIBPQ[welches], *PFLICHT_SHARE]
    pflicht += ["lib/" + m + modul for m in PFLICHT_MODULE]
    if welches == "windows":
        pflicht.append("bin/" + MSVC_DLL)
    fehlt = [p for p in pflicht if not os.path.isfile(os.path.join(installiert, *p.split("/")))]
    if fehlt:
        raise RuntimeError("fehlt in %s: %s" % (installiert, ", ".join(fehlt)))

    namen = set(pflicht)
    for name in os.listdir(os.path.join(installiert, "lib")):
        kern, endung = os.path.splitext(name)
        if endung == modul and (kern in MODULE or "_and_" in kern):
            namen.add("lib/" + name)
    share = os.path.join(installiert, "share")
    for ordner, unter, dateien in os.walk(share):
        if ordner == share:
            unter[:] = [u for u in unter if u not in ("doc", "man")]
        rel = os.path.relpath(ordner, installiert).replace("\\", "/")
        namen.update(rel + "/" + d for d in dateien
                     if rel != "share/extension" or d.startswith("plpgsql"))
    return sorted(namen)


def pruefen(ordner: str, namen: list, variante: str, info) -> None:
    """Braucht ein Programm etwas, das nicht ueberall liegt? Auf der
    Baumaschine faellt das nicht auf, dort liegt es ja."""
    welches = system(variante)
    eigene = {os.path.basename(n).lower() for n in namen}
    befunde = []
    for name in namen:
        pfad = os.path.join(ordner, *name.split("/"))
        if not name.startswith(("bin/", "lib/")):
            continue
        angaben = info(pfad)
        for lib in angaben["needed"]:
            im_paket = ((welches != "macos" or lib.startswith("@loader_path/"))
                        and os.path.basename(lib).lower() in eigene)
            if not im_paket and not _vom_system(lib, welches):
                befunde.append("%s braucht %s" % (name, lib))
        if angaben["glibc"] > GLIBC_MAX:
            befunde.append("%s verlangt glibc %s" % (name, ".".join(map(str, angaben["glibc"]))))
        befunde += ["%s: %s" % (name, z) for z in angaben["befunde"]]
        # Nur die eigenen Programme: eine DLL folgt dem, das sie laedt.
        if name.endswith(".exe") and not angaben["utf8"]:
            befunde.append("%s: ohne UTF-8-Manifest" % name)
    if befunde:
        raise RuntimeError("liefe nicht ueberall: " + "; ".join(befunde[:10]))


def _hinweis(variante: str) -> str:
    return (
        "PostgreSQL %s, nur der Kern\n"
        "\n"
        "Quelle:   %s\n"
        "SHA-256:  %s\n"
        "Variante: %s\n"
        "Gebaut:   github.com/Ise-Kaey/Remi-AI-Services (postgresql/)\n"
        "\n"
        "Unveraenderte Quelle, gebaut fuer Remi AI und frei auch ohne Remi\n"
        "nutzbar. Ohne ICU, OpenSSL, zlib, LLVM und die Erweiterungen aus contrib.\n"
        "Die Lizenzen liegen als LICENSE-* daneben.\n"
        % (VERSION, QUELLE_URL, QUELLE_SHA256, variante))


def fremde_lizenzen(quelle: str) -> str:
    """Die Vermerke anderer Urheber im Kern (regulaere Ausdruecke, SHA, MD5,
    snprintf ...). Ihre BSD-Lizenzen verlangen sie auch im fertigen Programm;
    COPYRIGHT nennt sie nicht. Gesammelt aus den Kommentaren, damit eine neue
    Version nichts vergisst. Tests und Werkzeuge kommen nicht ins Paket."""
    vermerke: dict = {}
    wurzel = os.path.join(quelle, "src")
    for ordner, unter, dateien in os.walk(wurzel):
        if ordner == wurzel:
            unter[:] = [u for u in unter if u not in ("test", "tools", "tutorial")]
        unter.sort()
        for name in sorted(dateien):
            if not name.endswith((".c", ".h")):
                continue
            pfad = os.path.join(ordner, name)
            with open(pfad, encoding="utf-8", errors="replace") as f:
                kommentare = re.findall(r"/\*(.*?)\*/", f.read(), re.DOTALL)
            for kommentar in kommentare:
                if "Copyright" not in kommentar or not re.search(
                        r"Redistribution and use|Permission to use, copy", kommentar):
                    continue
                text = "\n".join(re.sub(r"^\s*\* ?", "", z).rstrip()
                                 for z in kommentar.splitlines()).strip()
                vermerke.setdefault(text, []).append(
                    os.path.relpath(pfad, quelle).replace("\\", "/"))
    if not vermerke:
        raise RuntimeError("keine Lizenzvermerke in %s gefunden" % wurzel)
    kopf = ("Parts of PostgreSQL carry notices of other authors. They are copied from\n"
            "the source files named above each notice.\n\n"
            "The word stemming code (dict_snowball) comes from the Snowball project,\n"
            "https://snowballstem.org, released under a BSD-style license.\n")
    return kopf + "".join("\n%s\n%s\n\n%s\n" % ("=" * 72, "\n".join(sorted(set(d))), text)
                          for text, d in vermerke.items())


def packen(installiert: str, quelle: str, variante: str, ziel_ordner: str, info=None) -> str:
    """
    Aus dem Installationsordner das Archiv machen. Gibt seinen Pfad zurueck.

    ``info`` sagt zu einem Programm, was es braucht (siehe ``binaer_info``);
    ohne Angabe fragen die Werkzeuge des Systems.
    """
    namen = auswahl(installiert, variante)
    pruefen(installiert, namen, variante, info or binaer_info(variante))

    with tempfile.TemporaryDirectory() as stufe:
        for name in namen:
            ziel = os.path.join(stufe, *name.split("/"))
            os.makedirs(os.path.dirname(ziel), exist_ok=True)
            # Folgt Verweisen: libpq.so.5 zeigt auf libpq.so.5.18.
            shutil.copy2(os.path.join(installiert, *name.split("/")), ziel)
        shutil.copyfile(os.path.join(quelle, "COPYRIGHT"),
                        os.path.join(stufe, "LICENSE-PostgreSQL"))
        for name, text in (("HINWEIS.txt", _hinweis(variante)),
                           ("LICENSE-third-party", fremde_lizenzen(quelle))):
            with open(os.path.join(stufe, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        namen = sorted(namen + ["LICENSE-PostgreSQL", "LICENSE-third-party", "HINWEIS.txt"])
        eintraege: dict = {}
        for name in namen:
            pfad = os.path.join(stufe, *name.split("/"))
            eintraege[name] = {"groesse": os.path.getsize(pfad), "sha256": _sha256(pfad)}
        eintraege["_build"] = VERSION
        with open(os.path.join(stufe, MANIFEST), "w", encoding="utf-8", newline="\n") as f:
            json.dump(eintraege, f, indent=2, sort_keys=True)
            f.write("\n")

        os.makedirs(ziel_ordner, exist_ok=True)
        paket = os.path.join(ziel_ordner, paket_name(variante))
        alle = [(os.path.join(stufe, *n.split("/")), n) for n in namen + [MANIFEST]]
        if paket.endswith(".zip"):
            with zipfile.ZipFile(paket, "w", zipfile.ZIP_DEFLATED) as z:
                for voll, name in alle:
                    z.write(voll, name)
        else:
            with tarfile.open(paket, "w:gz") as tf:
                for voll, name in alle:
                    tf.add(voll, arcname=name)

    beipack = {
        "build": VERSION,
        "bau": BAU,
        "variante": variante,
        "archiv": os.path.basename(paket),
        "groesse": os.path.getsize(paket),
        "sha256": _sha256(paket),
        "dateien": len(namen),
        "erstellt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(beipack_pfad(paket), "w", encoding="utf-8", newline="\n") as f:
        json.dump(beipack, f, indent=2, sort_keys=True)
        f.write("\n")
    return paket


def installieren(paket: str, ziel: str) -> None:
    """Das Archiv nach ``ziel`` auspacken (fuer die Startprobe)."""
    os.makedirs(ziel, exist_ok=True)
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            z.extractall(ziel)
    else:
        with tarfile.open(paket, "r:gz") as tf:
            tf.extractall(ziel, filter="data")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "\n").split("\n")[1].strip())
    p.add_argument("--bau", help="Bauordner (kurzer Pfad, unter Windows ohne Leerzeichen)")
    p.add_argument("--variante", choices=sorted(VARIANTEN))
    p.add_argument("--ziel", default=ZIEL, help="wohin das Archiv geht")
    p.add_argument("--packen", action="store_true")
    p.add_argument("--installieren", metavar="ORDNER")
    p.add_argument("--matrix", choices=SYSTEME + ("alle",))
    p.add_argument("--tag", choices=SYSTEME)
    a = p.parse_args(argv)

    if a.matrix:
        print(json.dumps(matrix(a.matrix), separators=(",", ":")))
        return 0
    if a.tag:
        print(tag(a.tag))
        return 0
    if not a.variante:
        p.error("--variante fehlt")
    paket = os.path.join(a.ziel, paket_name(a.variante))
    if a.packen:
        if not a.bau:
            p.error("--packen braucht --bau")
        bau_ordner = os.path.abspath(a.bau)
        quelle = quelle_auspacken(bau_ordner)
        paket = packen(bauen(quelle, bau_ordner, a.variante), quelle, a.variante, a.ziel)
        print("[OK] %s (%.1f MB)" % (paket, os.path.getsize(paket) / 1e6))
        print("     Beipack: %s" % beipack_pfad(paket))
    if a.installieren:
        installieren(paket, a.installieren)
        print("[OK] ausgepackt nach %s" % a.installieren)
    return 0


if __name__ == "__main__":
    sys.exit(main())
