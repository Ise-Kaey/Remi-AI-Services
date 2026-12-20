"""
qwentts/bau.py -- tts-server und qwen-tts aus qwentts.cpp bauen und packen.

Upstream liefert keine fertigen Programme (qwentts.cpp Issue #46). Gebaut
wird der Quellstand, der in diesem Repo unter qwentts/quelle/ liegt: eine
unveraenderte Kopie von qwentts.cpp samt ggml auf den Commits unten. Die CI
(.github/workflows/qwentts.yml) und ein lokaler Bau rufen DIESES Skript.

    python qwentts/bau.py --variante win-cuda12-x64 --bau B --packen
    python qwentts/bau.py --variante linux-cpu-x64 --installieren probe
    python qwentts/bau.py --matrix windows          (fuer die CI)

--packen        baut tts-server und qwen-tts nach B und packt nach dist/
--installieren  packt das fertige Archiv flach in einen Ordner aus
--matrix        gibt die Varianten eines Systems als JSON fuer die CI aus
--tag           gibt den Release-Tag eines Systems aus (fuer die CI)
--erneuern      ersetzt qwentts/quelle/ durch den Stand aus QUELLE_COMMIT und
                GGML_COMMIT (nach dem Aendern beider Konstanten; braucht git)

Unter Windows muss das Skript INNERHALB von vcvars64 laufen: die MSVC-Laufzeit
(msvcp140, vcomp140, vcruntime140, vcruntime140_1) kommt aus
%VCToolsRedistDir% und geht mit ins Paket.

DER VERTRAG MIT DEN NUTZERN DER PAKETE: Tag ``qwentts-<commit7>-b<bau>-<system>``,
Archiv ``qwentts-<commit7>-b<bau>-<variante>.zip|.tar.gz``, darin flach die
Programme, ihre Bibliotheken, LICENSE-*, HINWEIS.txt und .manifest.json
(Pfad -> {groesse, sha256}, dazu "_build"). Remi AI liest genau diese Namen
(install/modelle.py dort); wer sie aendert, bricht jede Installation.

Nur Standardbibliothek.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HIER = os.path.dirname(os.path.abspath(__file__))
WURZEL = os.path.dirname(HIER)
QUELLE = os.path.join(HIER, "quelle")

DIENST = "qwentts"
QUELLE_URL = "https://github.com/ServeurpersoCom/qwentts.cpp"
GGML_URL = "https://github.com/ServeurpersoCom/ggml"

#: Der Stand in qwentts/quelle/. Ein neuer Stand heisst neuer Tag.
QUELLE_COMMIT = "2edb35f87b709a070b2d5379f77e5c52a1daa585"
GGML_COMMIT = "ef4555b7aede4467a5de803b103615e0a5f30dd8"

#: Die Baunummer zum selben Quellstand. Ein veroeffentlichter Tag wird nie
#: ersetzt; ein besserer Bau desselben Stands bekommt die naechste Nummer.
#: b1 (Tags ohne -b) war auf die CPU der Baumaschine zugeschnitten
#: (GGML_NATIVE) und brachte unter Linux libgomp nicht mit. b3 (20.12.2026):
#: Vulkan in den CPU-Varianten (VULKAN_IN_CPU).
BAU = 3

#: Vulkan in den CPU-Varianten, wie im llama-Bau: eine AMD- oder Intel-Grafik
#: rechnet mit, ohne Vulkan-Treiber laedt das Backend nicht und die CPU
#: rechnet. qwentts.cpp bringt Vulkan-Kernel fuer seine eigenen Ops mit
#: (docs/ARCHITECTURE.md dort); ggml_backend_init_best nimmt eine Karte vor
#: der Grafik im Prozessor vor der CPU.
VULKAN_IN_CPU = True

#: Variante -> System (der Tag-Teil). Windows packt .zip, der Rest .tar.gz.
VARIANTEN = {
    "win-cuda12-x64": "windows",
    "win-cpu-x64": "windows",
    "linux-cuda12-x64": "linux",
    "linux-cpu-x64": "linux",
    "macos-arm64": "macos",
}
SYSTEME = ("windows", "linux", "macos")

#: Dieselbe Liste, die qwentts.cpp fuer CUDA 12.8 selbst waehlt -- hier
#: festgeschrieben, damit ein anderes Toolkit auf der Baumaschine nicht still
#: eine andere Kartenauswahl liefert. Pascal bis Blackwell.
CUDA_ARCHITEKTUREN = "61-real;75-virtual;80-virtual;86-real;89-real;120a-real"

#: Die aelteste macOS-Version, auf der das Mac-Paket laufen soll.
MACOS_ZIEL = "14.0"

#: Die MSVC-Laufzeit, die ein Windows-Paket mitbringen MUSS.
MSVC_DLLS = ("msvcp140.dll", "vcomp140.dll", "vcruntime140.dll",
             "vcruntime140_1.dll")

#: Lizenzdatei im Paket -> Pfad im Quellbaum.
LIZENZEN = (
    ("LICENSE-qwentts.cpp", ("LICENSE",)),
    ("LICENSE-ggml", ("ggml", "LICENSE")),
    ("LICENSE-cpp-httplib", ("vendor", "cpp-httplib", "LICENSE")),
)

#: Ohne diese CPU-Varianten ist ein x86-Bau nicht der mit allen Varianten
#: (GGML_CPU_ALL_VARIANTS): x64 laeuft ueberall, haswell ist AVX2.
CPU_PFLICHT = ("x64", "haswell")

#: Die OpenMP-Laufzeit von GCC: ggml-cpu braucht sie, ein schlankes Ubuntu
#: Server hat sie nicht. Lizenz GPLv3 mit GCC Runtime Library Exception.
GOMP = "libgomp.so.1"
GOMP_LIZENZ = "LICENSE-libgomp"
GOMP_COPYRIGHT = "/usr/share/doc/libgomp1/copyright"

#: Was ein Linux-Paket vom System nehmen darf: glibc und die C++-Laufzeit
#: (beide auf jedem Ubuntu), fuer CUDA dazu die Laufzeit aus den
#: pip-Paketen und den Treiber. Alles andere muss im Paket liegen.
LINUX_SYSTEM = ("libc.so.6", "libm.so.6", "libstdc++.so.6", "libgcc_s.so.1",
                "libpthread.so.0", "libdl.so.2", "librt.so.1", "ld-linux-x86-64.so.2")
LINUX_CUDA = ("libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12", "libcuda.so.1")
#: Der Vulkan-Loader kommt vom System (mesa/Treiber), nur fuer CPU-Varianten.
LINUX_VULKAN = ("libvulkan.so.1",)

MANIFEST = ".manifest.json"
ZIEL = os.path.join(WURZEL, "dist")


def kurz() -> str:
    return QUELLE_COMMIT[:7]


def stand() -> str:
    """``2edb35f-b2`` -- Quellstand und Baunummer, der gemeinsame Teil von
    Tag und Archivname."""
    return "%s-b%d" % (kurz(), BAU)


def system(variante: str) -> str:
    if variante not in VARIANTEN:
        raise ValueError("unbekannte Variante: %s" % variante)
    return VARIANTEN[variante]


def tag(variante_oder_system: str) -> str:
    """``qwentts-2edb35f-b2-windows`` -- je System ein Release."""
    welches = (variante_oder_system if variante_oder_system in SYSTEME
               else system(variante_oder_system))
    return "%s-%s-%s" % (DIENST, stand(), welches)


def paket_name(variante: str) -> str:
    endung = ".zip" if system(variante) == "windows" else ".tar.gz"
    return "%s-%s-%s%s" % (DIENST, stand(), variante, endung)


def matrix(welches: str) -> dict:
    """Die Varianten eines Systems (oder ``alle``) fuer strategy.matrix."""
    if welches != "alle" and welches not in SYSTEME:
        raise ValueError("unbekanntes System: %s" % welches)
    return {"include": [{"variante": v, "system": s, "vulkan": vulkan_gewollt(v)}
                        for v, s in VARIANTEN.items()
                        if welches in ("alle", s)]}


def vulkan_gewollt(variante: str) -> bool:
    """Baut diese Variante ggml-vulkan mit (und braucht der Bau das SDK)?"""
    return VULKAN_IN_CPU and system(variante) != "macos" and "-cpu" in variante


def _windows(variante: str) -> bool:
    return system(variante) == "windows"


def cmake_argumente(variante: str) -> list:
    """Die Schalter fuer den Konfigurationslauf, ohne -S/-B/-G."""
    welches = system(variante)
    # NIE FUER DIE BAUMASCHINE: GGML_NATIVE (die Vorgabe von ggml) schnitt b1
    # auf die CPU des Runners zu -- unter Linux mit AVX-512, das ein
    # i5-13600KF nicht hat ("Illegal instruction"). Fuer x86 kommen alle
    # CPU-Varianten als ladbare Backends mit, ggml waehlt beim Start die
    # passende (so bauen auch die Releases von llama.cpp). Auf dem Mac zielt
    # Apples clang ohne -mcpu=native auf den M1; dort rechnet Metal.
    argumente = ["-DCMAKE_BUILD_TYPE=Release", "-DGGML_NATIVE=OFF"]
    if welches != "macos":
        argumente += ["-DGGML_BACKEND_DL=ON", "-DGGML_CPU_ALL_VARIANTS=ON"]
    if "-cuda" in variante:
        argumente += ["-DGGML_CUDA=ON",
                      "-DCMAKE_CUDA_ARCHITECTURES=" + CUDA_ARCHITEKTUREN]
    elif vulkan_gewollt(variante):
        argumente += ["-DGGML_VULKAN=ON"]
    elif welches == "macos":
        argumente += ["-DGGML_METAL=ON"]
    # Die ggml-Bibliotheken liegen neben den Programmen. Ohne relative RPATH
    # suchte tts-server sie im Bauordner der Baumaschine.
    if welches == "linux":
        argumente += ["-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON", "-DCMAKE_INSTALL_RPATH=$ORIGIN"]
    elif welches == "macos":
        argumente += ["-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
                      "-DCMAKE_INSTALL_RPATH=@loader_path",
                      # Ohne festes Ziel naehme CMake die Version der
                      # Baumaschine -- auf macos-26 liefe das Paket erst ab
                      # macOS 26.
                      "-DCMAKE_OSX_DEPLOYMENT_TARGET=" + MACOS_ZIEL,
                      "-DCMAKE_OSX_ARCHITECTURES=arm64"]
    return argumente


def _sha256(pfad: str) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _dateien(ordner: str) -> list:
    """Alles unter ``ordner`` ausser dem Manifest, relativ, mit Schraegstrichen."""
    raus = []
    for wurzel, _unter, dateien in os.walk(ordner):
        for datei in dateien:
            if datei == MANIFEST:
                continue
            voll = os.path.join(wurzel, datei)
            raus.append((voll, os.path.relpath(voll, ordner).replace("\\", "/")))
    return sorted(raus, key=lambda x: x[1])


def _gehoert_ins_paket(name: str, windows: bool) -> bool:
    """Programme, ggml-Bibliotheken und (unter Windows) die MSVC-Laufzeit."""
    klein = name.lower()
    if windows:
        if klein in MSVC_DLLS:
            return True
        if klein in ("tts-server.exe", "qwen-tts.exe"):
            return True
        return klein.startswith("ggml") and klein.endswith(".dll")
    if name in ("tts-server", "qwen-tts", GOMP):
        return True
    return name.startswith("libggml") and (".so" in name or name.endswith(".dylib"))


def needed_aus(text: str) -> list:
    """Die NEEDED-Eintraege aus der Ausgabe von ``readelf -d``."""
    raus = []
    for zeile in text.splitlines():
        if "(NEEDED)" in zeile and "[" in zeile:
            raus.append(zeile[zeile.index("[") + 1:zeile.rindex("]")])
    return raus


def readelf_needed(pfad: str) -> list:
    """Was eine ELF-Datei zum Laden braucht; [] fuer alles andere."""
    with open(pfad, "rb") as f:
        if f.read(4) != b"\x7fELF":
            return []
    ausgabe = subprocess.run(["readelf", "-d", pfad], check=True,
                             capture_output=True, text=True).stdout
    return needed_aus(ausgabe)


def fremde_bibliotheken(ordner: str, variante: str, needed=readelf_needed) -> list:
    """
    (Datei, Bibliothek) fuer alles, was ein Linux-Paket ausserhalb seiner
    selbst braucht und nicht auf jedem System liegt.

    Die Startprobe auf dem Runner findet das nicht: der hat libgomp und mehr
    vorinstalliert. Erlaubt sind die Dateien im Paket, LINUX_SYSTEM und fuer
    CUDA-Varianten LINUX_CUDA.
    """
    eigene = set(os.listdir(ordner))
    erlaubt = set(LINUX_SYSTEM) | (set(LINUX_CUDA) if "-cuda" in variante else set())
    if vulkan_gewollt(variante):
        erlaubt |= set(LINUX_VULKAN)
    raus = []
    for name in sorted(eigene):
        pfad = os.path.join(ordner, name)
        if os.path.islink(pfad) or not os.path.isfile(pfad):
            continue
        for lib in needed(pfad):
            if lib not in eigene and lib not in erlaubt:
                raus.append((name, lib))
    return raus


def _yyjson_lizenz(quelle: str) -> str:
    """yyjson hat keine LICENSE-Datei: die Lizenz ist der Kopfkommentar."""
    with open(os.path.join(quelle, "vendor", "yyjson", "yyjson.h"),
              encoding="utf-8") as f:
        text = f.read()
    anfang = text.find("/*")
    ende = text.find("*/", anfang)
    if anfang < 0 or ende < 0:
        raise RuntimeError("yyjson.h: kein Lizenzkommentar gefunden")
    return text[anfang:ende + 2] + "\n"


def _hinweis(variante: str) -> str:
    return (
        "tts-server und qwen-tts aus qwentts.cpp\n"
        "\n"
        "Quelle:   %s @ %s\n"
        "ggml:     %s @ %s\n"
        "Variante: %s\n"
        "Gebaut:   github.com/Ise-Kaey/Remi-AI-Services (qwentts/)\n"
        "\n"
        "Unveraenderter Quellstand, gebaut fuer Remi AI und frei auch ohne\n"
        "Remi nutzbar. Die Lizenzen liegen als LICENSE-* daneben.\n"
        % (QUELLE_URL.replace("https://", ""), QUELLE_COMMIT,
           GGML_URL.replace("https://", ""), GGML_COMMIT, variante)
    )


def beipack_pfad(paket: str) -> str:
    """Die Beschreibung neben dem Archiv: ``<name>.json`` ohne .zip/.tar.gz."""
    name = paket[:-len(".tar.gz")] if paket.endswith(".tar.gz") else os.path.splitext(paket)[0]
    return name + ".json"


def _cpu_varianten_pruefen(vorhanden: list, windows: bool) -> None:
    """x86: die CPU-Varianten muessen da sein, ein einzelnes ggml-cpu nicht."""
    muster = "ggml-cpu-%s.dll" if windows else "libggml-cpu-%s.so"
    einzeln = "ggml-cpu.dll" if windows else "libggml-cpu.so"
    klein = [n.lower() for n in vorhanden]
    fehlt = [v for v in CPU_PFLICHT if muster % v not in klein]
    if fehlt or einzeln in klein:
        raise RuntimeError("kein Bau mit allen CPU-Varianten: fehlt %s, einzeln %s"
                           % (", ".join(fehlt) or "-", einzeln in klein))


def packen(bau_ordner: str, quelle: str, variante: str, ziel_ordner: str,
           needed=None) -> str:
    """
    Aus einem fertigen Bauordner das flache Archiv machen. Gibt seinen Pfad zurueck.

    Wirft RuntimeError, wenn etwas fehlt, ohne das das Paket beim Nutzer
    nicht startet: tts-server, unter Windows die MSVC-Laufzeit, unter Linux
    libgomp, fuer x86 die CPU-Varianten -- oder wenn ein Linux-Paket eine
    Bibliothek vom System verlangt, die nicht ueberall liegt. ``needed``
    liefert die Abhaengigkeiten einer Datei; ohne Angabe fragt unter Linux
    ``readelf``, anderswo wird das nicht geprueft.
    """
    windows = _windows(variante)
    linux = system(variante) == "linux"
    endung = ".exe" if windows else ""
    vorhanden = sorted(n for n in os.listdir(bau_ordner)
                       if os.path.isfile(os.path.join(bau_ordner, n)))
    if "tts-server" + endung not in vorhanden:
        raise RuntimeError("tts-server%s fehlt in %s" % (endung, bau_ordner))
    if windows:
        fehlt = [d for d in MSVC_DLLS if d not in [n.lower() for n in vorhanden]]
        if fehlt:
            raise RuntimeError("MSVC-Laufzeit fehlt: %s" % ", ".join(fehlt))
    if linux:
        fehlt = [d for d in (GOMP, GOMP_LIZENZ) if d not in vorhanden]
        if fehlt:
            raise RuntimeError("libgomp fehlt: %s" % ", ".join(fehlt))
    if system(variante) != "macos":
        _cpu_varianten_pruefen(vorhanden, windows)
    if vulkan_gewollt(variante):
        # ggml laedt Backends stumm: ohne diese Datei rechnete eine AMD-Karte
        # wortlos auf der CPU.
        name = "ggml-vulkan.dll" if windows else "libggml-vulkan.so"
        if name not in [n.lower() for n in vorhanden]:
            raise RuntimeError("%s fehlt im CPU-Paket (VULKAN_IN_CPU)" % name)
    if needed is None and linux and sys.platform.startswith("linux"):
        needed = readelf_needed

    with tempfile.TemporaryDirectory() as tmp:
        stufe = os.path.join(tmp, "paket")
        os.makedirs(stufe)
        for name in vorhanden:
            if not _gehoert_ins_paket(name, windows):
                continue
            herkunft = os.path.join(bau_ordner, name)
            if os.path.islink(herkunft):
                # SOVERSION-Ketten (libggml.so -> .so.0 -> .so.0.9.4) bleiben
                # Verweise; als Kopien laege jede Bibliothek dreimal im Paket.
                os.symlink(os.readlink(herkunft), os.path.join(stufe, name))
            else:
                shutil.copy2(herkunft, os.path.join(stufe, name))
        for ziel_name, teile in LIZENZEN:
            shutil.copyfile(os.path.join(quelle, *teile), os.path.join(stufe, ziel_name))
        if linux:
            shutil.copyfile(os.path.join(bau_ordner, GOMP_LIZENZ),
                            os.path.join(stufe, GOMP_LIZENZ))
        if needed is not None:
            fremd = fremde_bibliotheken(stufe, variante, needed)
            if fremd:
                raise RuntimeError("Bibliotheken vom System, die nicht ueberall liegen: %s"
                                   % ", ".join("%s braucht %s" % f for f in fremd))
        with open(os.path.join(stufe, "LICENSE-yyjson"), "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(_yyjson_lizenz(quelle))
        with open(os.path.join(stufe, "HINWEIS.txt"), "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(_hinweis(variante))

        dateien = _dateien(stufe)
        eintraege: dict = {rel: {"groesse": os.path.getsize(voll), "sha256": _sha256(voll)}
                           for voll, rel in dateien}
        eintraege["_build"] = QUELLE_COMMIT
        with open(os.path.join(stufe, MANIFEST), "w", encoding="utf-8",
                  newline="\n") as f:
            json.dump(eintraege, f, indent=2, sort_keys=True)
            f.write("\n")

        os.makedirs(ziel_ordner, exist_ok=True)
        paket = os.path.join(ziel_ordner, paket_name(variante))
        alle = dateien + [(os.path.join(stufe, MANIFEST), MANIFEST)]
        if paket.endswith(".zip"):
            with zipfile.ZipFile(paket, "w", zipfile.ZIP_DEFLATED) as z:
                for voll, rel in alle:
                    z.write(voll, rel)
        else:
            with tarfile.open(paket, "w:gz") as tf:
                for voll, rel in alle:
                    tf.add(voll, arcname=rel)

    beipack = {
        "build": QUELLE_COMMIT,
        "bau": BAU,
        "variante": variante,
        "archiv": os.path.basename(paket),
        "groesse": os.path.getsize(paket),
        "sha256": _sha256(paket),
        "dateien": len(dateien),
        "erstellt": datetime.datetime.now(datetime.timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(beipack_pfad(paket), "w", encoding="utf-8", newline="\n") as f:
        json.dump(beipack, f, indent=2, sort_keys=True)
        f.write("\n")
    return paket


def installieren(paket: str, ziel: str) -> None:
    """Das Archiv flach nach ``ziel`` auspacken (fuer die Startprobe)."""
    os.makedirs(ziel, exist_ok=True)
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            z.extractall(ziel)
    else:
        with tarfile.open(paket, "r:gz") as tf:
            tf.extractall(ziel, filter="data")


def _lauf(befehl: list, cwd=None, stdout=None, env=None) -> None:
    print("> " + " ".join(befehl), flush=True)
    subprocess.run(befehl, cwd=cwd, check=True, stdout=stdout, env=env)


def bau_umgebung(quelle: str) -> dict:
    """Die Umgebung fuer cmake: git darf aus quelle/ nicht hinaufsteigen.

    qwentts.cpp schreibt ``git rev-parse --short HEAD`` aus seinem Quellordner
    als Version in die Programme. quelle/ hat kein eigenes .git -- ohne
    Grenze fand git dieses Repo, und tts-server meldete den Commit von
    Remi-AI-Services. Mit der Grenze steht dort "unknown"; der echte Stand
    steht in HINWEIS.txt und im Tag."""
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.abspath(quelle))
    return env


def _archiv_auspacken(repo: str, commit: str, ziel: str) -> None:
    """``git archive`` OHNE Zeilenend-Umwandlung -- mit core.autocrlf=true
    kaemen Textdateien mit CRLF heraus und Binaerdateien beschaedigt."""
    os.makedirs(ziel, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tar_pfad = os.path.join(tmp, "stand.tar")
        with open(tar_pfad, "wb") as f:
            _lauf(["git", "-C", repo, "-c", "core.autocrlf=false", "-c", "core.eol=lf",
                   "archive", "--format=tar", commit], stdout=f)
        with tarfile.open(tar_pfad) as tf:
            tf.extractall(ziel, filter="data")


def erneuern(ziel: str = QUELLE) -> None:
    """qwentts/quelle/ durch QUELLE_COMMIT samt GGML_COMMIT ersetzen."""
    with tempfile.TemporaryDirectory() as tmp:
        klon = os.path.join(tmp, "qwentts.cpp")
        _lauf(["git", "clone", QUELLE_URL + ".git", klon])
        _lauf(["git", "-C", klon, "checkout", "--detach", QUELLE_COMMIT])
        _lauf(["git", "-C", klon, "submodule", "update", "--init"])
        ggml = os.path.join(klon, "ggml")
        _lauf(["git", "-C", ggml, "fetch", "origin", GGML_COMMIT])
        if os.path.isdir(ziel):
            shutil.rmtree(ziel)
        _archiv_auspacken(klon, QUELLE_COMMIT, ziel)
        shutil.rmtree(os.path.join(ziel, "ggml"), ignore_errors=True)
        _archiv_auspacken(ggml, GGML_COMMIT, os.path.join(ziel, "ggml"))


def _msvc_kopieren(bau_ordner: str) -> None:
    """Die MSVC-Laufzeit aus der vcvars-Umgebung neben die Programme legen."""
    redist = os.environ.get("VCToolsRedistDir")
    if not redist:
        raise RuntimeError("VCToolsRedistDir fehlt -- das Skript muss in vcvars64 laufen")
    for unter in ("Microsoft.VC143.CRT", "Microsoft.VC143.OpenMP"):
        ordner = os.path.join(redist, "x64", unter)
        for name in os.listdir(ordner):
            if name.lower() in MSVC_DLLS:
                shutil.copy2(os.path.join(ordner, name), os.path.join(bau_ordner, name))


def _gomp_kopieren(bau_ordner: str) -> None:
    """libgomp und ihre Lizenz vom Bausystem neben die Programme legen --
    die echte Datei, nicht den Verweis, unter dem Namen, den ggml-cpu sucht."""
    pfad = subprocess.run(["gcc", "-print-file-name=" + GOMP], check=True,
                          capture_output=True, text=True).stdout.strip()
    if not os.path.isabs(pfad) or not os.path.isfile(pfad):
        raise RuntimeError("%s nicht gefunden (gcc meldet %r)" % (GOMP, pfad))
    shutil.copyfile(os.path.realpath(pfad), os.path.join(bau_ordner, GOMP))
    shutil.copyfile(GOMP_COPYRIGHT, os.path.join(bau_ordner, GOMP_LIZENZ))


def bauen(quelle: str, bau_ordner: str, variante: str) -> None:
    env = bau_umgebung(quelle)
    _lauf(["cmake", "-S", quelle, "-B", bau_ordner, "-G", "Ninja"]
          + cmake_argumente(variante), env=env)
    # Mit GGML_BACKEND_DL haengen die Backends (CPU-Varianten, CUDA) an
    # ggml, nicht an tts-server -- sie entstehen trotzdem mit.
    _lauf(["cmake", "--build", bau_ordner, "--target", "tts-server", "qwen-tts"], env=env)
    if _windows(variante):
        _msvc_kopieren(bau_ordner)
    if system(variante) == "linux":
        _gomp_kopieren(bau_ordner)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "\n").split("\n")[1].strip())
    p.add_argument("--quelle", default=QUELLE, help="Quellbaum (Vorgabe: qwentts/quelle)")
    p.add_argument("--bau", help="Bauordner")
    p.add_argument("--variante", choices=sorted(VARIANTEN))
    p.add_argument("--ziel", default=ZIEL, help="wohin das Archiv geht")
    p.add_argument("--packen", action="store_true")
    p.add_argument("--installieren", metavar="ORDNER")
    p.add_argument("--matrix", choices=SYSTEME + ("alle",))
    p.add_argument("--tag", choices=SYSTEME)
    p.add_argument("--erneuern", action="store_true")
    a = p.parse_args(argv)

    if a.matrix:
        print(json.dumps(matrix(a.matrix), separators=(",", ":")))
        return 0
    if a.tag:
        print(tag(a.tag))
        return 0
    if a.erneuern:
        erneuern(a.quelle)
        print("[OK] %s auf %s (ggml %s)" % (a.quelle, kurz(), GGML_COMMIT[:7]))
        return 0
    if not a.variante:
        p.error("--variante fehlt")
    paket = os.path.join(a.ziel, paket_name(a.variante))
    if a.packen:
        if not a.bau:
            p.error("--packen braucht --bau")
        bauen(a.quelle, a.bau, a.variante)
        paket = packen(a.bau, a.quelle, a.variante, a.ziel)
        print("[OK] %s" % paket)
        print("     Beipack: %s" % beipack_pfad(paket))
    if a.installieren:
        installieren(paket, a.installieren)
        print("[OK] ausgepackt nach %s" % a.installieren)
    return 0


if __name__ == "__main__":
    sys.exit(main())
