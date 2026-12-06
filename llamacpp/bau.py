"""
llamacpp/bau.py -- llama-server und das llama-cpp-python-Rad aus EINEM Bau.

Gebaut wird der PrismML-Stand von llama.cpp (Bonsai 1, 2, 2.5: die Typen
PQ2_0 u. a. kennt Upstream nicht oder rechnet sie falsch). Je Variante ein
CMake-Lauf mit geteilten Bibliotheken; dieselben Bibliotheken gehen ZWEIMAL
in den Versand: ins Server-Archiv und ins Rad (``llama_cpp/lib/``). Die
Python-Bindung ist der reine Python-Teil von llama-cpp-python, angepasst an
PrismMLs ``llama.h`` (bindung.patch); ob sie passt, prueft der Bau, nicht der
Anwender.

Zwei Herkuenfte der Bibliotheken:

    prism   Schritt 1: aus PrismMLs fertigen Release-Paketen, ohne Compiler.
            Nur Messraeder (Bau 0), nie veroeffentlicht.
    eigen   Schritt 2: eigener CMake-Lauf aus llamacpp/quelle/.

    python llamacpp/bau.py --matrix windows --herkunft prism   (fuer die CI)
    python llamacpp/bau.py --tag linux
    python llamacpp/bau.py --erneuern     (Quellkopien neu holen; braucht git)

DER VERTRAG MIT DEN NUTZERN DER PAKETE: Tag ``llamacpp-<commit7>-b<bau>-<system>``,
Archiv ``llamacpp-<commit7>-b<bau>-<variante>.zip|.tar.gz``, Rad
``llama_cpp_python-<bindung>+prism.<nummer>.<commit7>.<art>.b<bau>-py3-none-<plattform>.whl``.
Remi AI liest genau diese Namen (install/modelle.py und shared/llama_rad.py
dort); wer sie aendert, bricht jede Installation.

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
QUELLE = os.path.join(HIER, "quelle")
BINDUNG = os.path.join(HIER, "bindung")

DIENST = "llamacpp"

#: Der PrismML-Release, dessen Stand gebaut wird -- derselbe wie Remis
#: LLAMA_STAND. Die Nummer (b12303) geht ins Rad, der Commit in alle Namen.
PRISM_RELEASE = "prism-b12303-ba8becb"
QUELLE_URL = "https://github.com/PrismML-Eng/llama.cpp"

#: Der Stand in llamacpp/quelle/ (volle SHA, gesetzt mit --erneuern). Ein
#: neuer Stand heisst neuer Tag.
QUELLE_COMMIT = "ba8becbe83fc7026ead9775f9f9696b576f64417"

#: Die Bindung in llamacpp/bindung/: llama-cpp-python, nur der Python-Teil.
BINDUNG_URL = "https://github.com/abetlen/llama-cpp-python"
#: v0.3.38 (23.11.2026) bindet llama.cpp f5e6915c; PrismMLs llama.h weicht davon
#: ab -- die Anpassung steht in bindung.patch.
BINDUNG_VERSION = "0.3.38"
BINDUNG_COMMIT = "12b4de4141a7419080b451b8254a21abc99fb97f"

#: Was aus llama-cpp-python hierher gehoert: der Python-Teil und die
#: Lizenz. pyproject.toml nur zum Nachlesen (Abhaengigkeiten, Version) --
#: gebaut wird das Rad von rad.py, nicht von scikit-build.
BINDUNG_TEILE = ("llama_cpp", "LICENSE.md", "pyproject.toml")

#: Was von PrismMLs Stand NICHT in quelle/ kommt: die Vokabel-GGUFs der Tests
#: (77 MB, nur tests/CMakeLists.txt liest sie) und die Doku (42 MB). Alles
#: andere ist unveraendert; wer nachpruefen will, vergleicht mit dem Commit
#: und dieser Liste.
WEGGELASSEN = ("models", "docs")

#: Die Anpassung der Bindung an PrismMLs llama.h -- EIN Patch gegen bindung/
#: (Pfade ``llama_cpp/...``), er aendert nur llama_cpp.py: PrismMLs
#: Prism-Typen, dspark_head_source, defrag_thold, path_kv_mean_center statt
#: moe_cache_cpu_share, ohne die 21 Funktionen, die dort fehlen (NextN-/
#: DFlash-API, llama_model_meta_arr_*).
PATCH = os.path.join(HIER, "bindung.patch")

#: Dateien der Bindung, die NICHT ins Rad kommen -- als Liste statt im Patch,
#: der sonst 2400 Zeilen geloeschten Text truege.
#:   llama_cpp_ext.py  reicht nur Funktionen weiter, die PrismML nicht hat.
#:   mtmd_cpp.py       die Multimodal-Bindung von 0.3.38 ist PrismMLs mtmd.h
#:                     weit voraus (20 Funktionen fehlen dort). Remi nutzt sie
#:                     nicht; ohne sie meldet ein Multimodal-Chat klar
#:                     "No module named llama_cpp.mtmd_cpp" statt verschoben
#:                     zu lesen. libmtmd selbst bleibt im Rad (dieselben
#:                     Bibliotheken wie das Server-Archiv).
BINDUNG_WEG = ("llama_cpp_ext.py", "mtmd_cpp.py")

#: Die Koepfe, gegen die die Bindung geprueft wird, und wo sie liegen
#: (relativ zu quelle/).
KOEPFE = ("llama.h",)
KOPF_ORDNER = ("include", os.path.join("ggml", "include"))

#: Module der Bindung, die NICHT gegen diesen Stand gebunden werden:
#: llava_cpp.py laedt libllava, die llama.cpp laengst nicht mehr baut (die
#: Bindung importiert es nur auf Verlangen).
BINDUNG_OHNE = ("llava_cpp.py",)

#: Strukturen ohne eigenes C-Gegenstueck. llama_model_kv_override_value ist
#: in C eine ANONYME Union in llama_model_kv_override -- ihr Offset wird ueber
#: ihr erstes Feld gelesen (ANONYM), ihre Groesse steckt in der aeusseren.
ANONYM = ("llama_model_kv_override_value",)
#: LLAMA_MAX_DEVICES ist kein Kopfwert: die Bindung fragt ihn beim Import
#: von der Bibliothek ab (llama_max_devices()).
STRUKTUR_AUSNAHMEN = ANONYM + ("LLAMA_MAX_DEVICES",)

#: Die Baunummer zum selben Stand. Ein veroeffentlichter Tag wird nie
#: ersetzt; ein besserer Bau desselben Stands bekommt die naechste Nummer.
#: Bau 0 ist reserviert: die Messraeder aus PrismMLs Paketen (Schritt 1).
BAU = 1

#: Variante -> System (der Tag-Teil). Dieselben Namen wie Remis LLAMA_PAKETE.
VARIANTEN = {
    "win-cuda": "windows",
    "win-cpu": "windows",
    "linux-cuda": "linux",
    "linux-cpu": "linux",
    "macos-arm64": "macos",
}

#: Nur fuer Schritt 1: PrismML liefert Vulkan fuer Windows und Ubuntu. Die
#: Messung auf einer NVIDIA-Karte entscheidet, ob Vulkan in die eigenen
#: CPU-Varianten kommt (VULKAN_IN_CPU).
PRISM_VARIANTEN = dict(VARIANTEN, **{"win-vulkan": "windows", "linux-vulkan": "linux"})

SYSTEME = ("windows", "linux", "macos")
HERKUENFTE = ("prism", "eigen")

#: Wie qwentts, dazu 75-real (Turing: RTX 20, GTX 16 ohne JIT); Volta faellt
#: weg. Festgeschrieben, damit ein anderes Toolkit auf der Baumaschine nicht
#: still eine andere Kartenauswahl liefert.
CUDA_ARCHITEKTUREN = "61-real;75-real;75-virtual;80-virtual;86-real;89-real;120a-real"

#: Die aelteste macOS-Version, auf der Paket und Rad laufen sollen.
MACOS_ZIEL = "14.0"

#: Vulkan in den CPU-Varianten -- erst nach der Messung mit den
#: Schritt-1-Raedern ("laden ist nicht rechnen").
VULKAN_IN_CPU = False

#: Die Plattform-Teile der Raeder. Linux: PrismMLs Pakete brauchen glibc
#: 2.34; der eigene Bau laeuft im manylinux_2_28-Container.
_PLATTFORM = {
    ("windows", "prism"): "win_amd64",
    ("windows", "eigen"): "win_amd64",
    ("linux", "prism"): "manylinux_2_34_x86_64",
    ("linux", "eigen"): "manylinux_2_28_x86_64",
    ("macos", "prism"): "macosx_14_0_arm64",
    ("macos", "eigen"): "macosx_14_0_arm64",
}


#: Schritt 1: PrismMLs Release-Pakete, Variante -> (Archiv ohne
#: ``llama-<release>-``, sha256). Die fuenf Varianten wie Remis
#: install/modelle.py:LLAMA_PAKETE; Vulkan aus dem ``digest`` der GitHub-API
#: zum Release (06.12.2026).
PRISM_PAKETE = {
    "win-cuda": ("bin-win-cuda-12.4-x64.zip",
                 "bdb165beaef64b4361acf64e52e68c5f1d642e20d101aa49a88fcce57fa13151"),
    "win-cpu": ("bin-win-cpu-x64.zip",
                "495f37680dd4e462391a8ef7feddb1354b743f0eda028448dd56ca8c639b21c5"),
    "macos-arm64": ("bin-macos-arm64.tar.gz",
                    "fa97f26d996db4753cd1851147109f1841083b847c05d6eaa19c010850b73c96"),
    "linux-cuda": ("bin-linux-cuda-12.8-x64.tar.gz",
                   "e370475b3d017e529582770bb544831b967a3e3298816835cea847e2f2a48e67"),
    "linux-cpu": ("bin-ubuntu-x64.tar.gz",
                  "918384b7242d13d73c4bfc2cdadcca41570443728cb20b6cd8e0bb7fb4ad343e"),
    "win-vulkan": ("bin-win-vulkan-x64.zip",
                   "602bfe00df2727161852bbce4cac051b67aa31918bb36cd26c6b305023b514e3"),
    "linux-vulkan": ("bin-ubuntu-vulkan-x64.tar.gz",
                     "7cca9443c0093e86f3fb424586ddf032a651874c0ccb3328eed3cd3c673aa482"),
}

#: Das Rauchtest-Modell: Remis CPU-Stufe des Sub-Agenten, deckt PQ2_0 ab.
RAUCH_MODELL = {
    "repo": "prism-ml/Ternary-Bonsai-2-4B-gguf",
    "datei": "Ternary-Bonsai-2-4B-PQ2_0.gguf",
    "sha": "d406b1e912c0d2a4c124ad10bf38a76ae662fdc4d24b176451403dc7b7f30409",
}
#: Wie llamacpp/pruefen/rauchtest.py (der Test haelt beide gleich).
RAUCH_FRAGE = "What is the capital of France? Answer with one word."
RAUCH_ERWARTET = "paris"
RAUCHTEST = os.path.join(HIER, "pruefen", "rauchtest.py")

#: Die MSVC-Laufzeit: liegt sie im Bauordner, geht sie mit ins Rad (wie qwentts).
MSVC_DLLS = ("msvcp140.dll", "vcomp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")

#: Windows: Laufzeiten, die neben den Bibliotheken liegen muessen, wenn der
#: Bau sie mitbringt -- die MSVC-Laufzeit und libomp.dll (PrismMLs win-cpu
#: baut mit clang und GGML_OPENMP; ggml-base und jede CPU-Variante brauchen
#: sie, auf einem sauberen Windows liegt sie nirgends).
LAUFZEIT_WINDOWS = MSVC_DLLS + ("libomp.dll",)

#: Linux: OpenMP der CPU-Bibliotheken, liegt es im Bauordner.
GOMP = "libgomp.so.1"

#: Ohne dieses Backend ist das Rad nicht, was sein Name sagt. ggml laedt
#: Backends in Release-Bauten STUMM: ein cu-Rad ohne ggml-cuda rechnete
#: wortlos auf der CPU. (Metal steckt bei PrismML in libggml selbst.)
_BACKEND_PFLICHT = (("cu", "ggml-cuda"), ("vulkan", "ggml-vulkan"))

#: Bibliotheken des Rads: llama, ggml* (mit Backends), mtmd -- dieselben wie
#: im Server-Archiv. Programme und ihre Hilfsbibliotheken (llama-common,
#: llama-*-impl) gehoeren nicht hinein.
_LIB_STAEMME = re.compile(r"^(llama|ggml(-[\w-]+)?|mtmd)$")


def kurz() -> str:
    return QUELLE_COMMIT[:7]


def stand() -> str:
    """``ba8becb-b1`` -- Quellstand und Baunummer, der gemeinsame Teil von
    Tag und Archivname."""
    return "%s-b%d" % (kurz(), BAU)


def _herkunft(herkunft: str) -> str:
    if herkunft not in HERKUENFTE:
        raise ValueError("unbekannte Herkunft: %s" % herkunft)
    return herkunft


def _varianten(herkunft: str) -> dict:
    return PRISM_VARIANTEN if _herkunft(herkunft) == "prism" else VARIANTEN


def system(variante: str, herkunft: str = "eigen") -> str:
    varianten = _varianten(herkunft)
    if variante not in varianten:
        raise ValueError("unbekannte Variante: %s" % variante)
    return varianten[variante]


def tag(variante_oder_system: str) -> str:
    """``llamacpp-ba8becb-b1-windows`` -- je System ein Release."""
    welches = (variante_oder_system if variante_oder_system in SYSTEME
               else system(variante_oder_system))
    return "%s-%s-%s" % (DIENST, stand(), welches)


def paket_name(variante: str) -> str:
    endung = ".zip" if system(variante) == "windows" else ".tar.gz"
    return "%s-%s-%s%s" % (DIENST, stand(), variante, endung)


def rad_art(variante: str, herkunft: str) -> str:
    """Was das Rad rechnet: cu124/cu128, cpu, vulkan, metal."""
    welches = system(variante, herkunft)
    if "-cuda" in variante:
        return "cu124" if (herkunft == "prism" and welches == "windows") else "cu128"
    if "-vulkan" in variante:
        return "vulkan"
    if welches == "macos":
        return "metal"
    return "cpu"


def _prism_nummer() -> str:
    """``b12303`` aus PRISM_RELEASE."""
    return PRISM_RELEASE.split("-")[1]


def rad_version(variante: str, herkunft: str) -> str:
    """``0.3.38+prism.b12303.ba8becb.cu128.b1`` -- Bindung, PrismML-Stand,
    Art und Bau. An der Art erkennt Remi auch, ob cuda oder cpu installiert
    ist; Bau 0 sind die Messraeder aus Schritt 1."""
    bau_nr = 0 if _herkunft(herkunft) == "prism" else BAU
    return "%s+prism.%s.%s.%s.b%d" % (BINDUNG_VERSION, _prism_nummer(), kurz(),
                                      rad_art(variante, herkunft), bau_nr)


def rad_plattform(variante: str, herkunft: str) -> str:
    return _PLATTFORM[(system(variante, herkunft), _herkunft(herkunft))]


def rad_name(variante: str, herkunft: str) -> str:
    """Der Dateiname nach PEP 427 -- der ``+`` bleibt im Namen."""
    return "llama_cpp_python-%s-py3-none-%s.whl" % (rad_version(variante, herkunft),
                                                    rad_plattform(variante, herkunft))


def matrix(welches: str, herkunft: str) -> dict:
    """Die Varianten eines Systems (oder ``alle``) fuer strategy.matrix."""
    if welches != "alle" and welches not in SYSTEME:
        raise ValueError("unbekanntes System: %s" % welches)
    return {"include": [{"variante": v, "system": s}
                        for v, s in _varianten(herkunft).items()
                        if welches in ("alle", s)]}


def _lauf(befehl: list, cwd=None, stdout=None, env=None) -> None:
    print("> " + " ".join(befehl), flush=True)
    subprocess.run(befehl, cwd=cwd, check=True, stdout=stdout, env=env)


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


def _leeren(ordner: str) -> None:
    if os.path.isdir(ordner):
        shutil.rmtree(ordner)


def erneuern(ziel_quelle: str = QUELLE, ziel_bindung: str = BINDUNG) -> None:
    """
    llamacpp/quelle/ und llamacpp/bindung/ durch QUELLE_COMMIT und
    BINDUNG_COMMIT ersetzen (nach dem Aendern der Konstanten; braucht git).

    PrismML NUR DER EINE COMMIT: der Fork ist mit Verlauf ueber 450 MB, und
    gebraucht wird genau ein Stand. Von llama-cpp-python nur BINDUNG_TEILE --
    das Submodul vendor/llama.cpp bleibt leer, die Bibliotheken kommen aus
    quelle/ bzw. aus PrismMLs Paketen.
    """
    with tempfile.TemporaryDirectory() as tmp:
        klon = os.path.join(tmp, "llama.cpp")
        _lauf(["git", "init", "-q", klon])
        _lauf(["git", "-C", klon, "fetch", "-q", "--depth", "1",
               QUELLE_URL + ".git", QUELLE_COMMIT])
        _leeren(ziel_quelle)
        _archiv_auspacken(klon, QUELLE_COMMIT, ziel_quelle)
        for teil in WEGGELASSEN:
            _leeren(os.path.join(ziel_quelle, teil))

        bindung = os.path.join(tmp, "llama-cpp-python")
        _lauf(["git", "clone", "-q", "--no-checkout", BINDUNG_URL + ".git", bindung])
        roh = os.path.join(tmp, "bindung-roh")
        _archiv_auspacken(bindung, BINDUNG_COMMIT, roh)
        _leeren(ziel_bindung)
        os.makedirs(ziel_bindung)
        for teil in BINDUNG_TEILE:
            herkunft = os.path.join(roh, teil)
            if os.path.isdir(herkunft):
                shutil.copytree(herkunft, os.path.join(ziel_bindung, teil))
            else:
                shutil.copy2(herkunft, os.path.join(ziel_bindung, teil))


def _nachbar(name: str):
    """Ein Modul neben diesem Skript -- auch wenn bau.py selbst ueber einen
    Dateipfad geladen wurde (die Tests tun das)."""
    import importlib.util

    schluessel = "llamacpp_" + name
    if schluessel in sys.modules:
        return sys.modules[schluessel]
    spec = importlib.util.spec_from_file_location(schluessel, os.path.join(HIER, name + ".py"))
    assert spec is not None and spec.loader is not None
    modul = importlib.util.module_from_spec(spec)
    sys.modules[schluessel] = modul
    spec.loader.exec_module(modul)
    return modul


def bindung_vorbereiten(ziel: str, patchen: bool = True) -> str:
    """
    bindung/llama_cpp nach ``ziel`` kopieren, BINDUNG_WEG entfernen und
    bindung.patch anwenden. Gibt den Pfad des Pakets (``<ziel>/llama_cpp``)
    zurueck. ``patchen=False`` nur fuer die Gegenprobe der Pruefung.

    git DARF NICHT HINAUFSTEIGEN: liegt ``ziel`` in einem Repo (ein Bauordner
    in diesem hier), wendete ``git apply`` die Pfade relativ zu dessen Wurzel
    an und liesse die Kopie still unveraendert.
    """
    paket = os.path.join(ziel, "llama_cpp")
    if os.path.isdir(paket):
        shutil.rmtree(paket)
    shutil.copytree(os.path.join(BINDUNG, "llama_cpp"), paket)
    if patchen:
        for datei in BINDUNG_WEG:
            os.remove(os.path.join(paket, datei))
        env = dict(os.environ)
        env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.abspath(ziel))
        _lauf(["git", "apply", PATCH], cwd=ziel, env=env)
    return paket


def _koepfe_lesen(quelle: str) -> list:
    texte = []
    for ordner in KOPF_ORDNER:
        voll = os.path.join(quelle, ordner)
        for wurzel, _unter, dateien in os.walk(voll):
            for datei in sorted(dateien):
                if datei.endswith(".h"):
                    with open(os.path.join(wurzel, datei), encoding="utf-8") as f:
                        texte.append(f.read())
    return texte


def _bindung_quelltexte(paket: str) -> list:
    texte = []
    for datei in sorted(os.listdir(paket)):
        if datei.endswith(".py") and datei not in BINDUNG_OHNE:
            with open(os.path.join(paket, datei), encoding="utf-8") as f:
                texte.append(f.read())
    return texte


def fehlende_funktionen(paket: str, quelle: str = QUELLE) -> list:
    """Gebundene Funktionen, die in den Koepfen des Stands fehlen."""
    return _nachbar("strukturen").fehlende_funktionen(_bindung_quelltexte(paket),
                                                     _koepfe_lesen(quelle))


def _kompilieren(programm: str, quelle: str, ordner: str) -> str:
    """Das Pruefprogramm uebersetzen; gibt die ausfuehrbare Datei zurueck.
    Unter Windows mit cl (das Skript laeuft in vcvars64), sonst mit c++."""
    datei = os.path.join(ordner, "strukturen.cpp")
    with open(datei, "w", encoding="utf-8", newline="\n") as f:
        f.write(programm)
    einbinden = [os.path.join(quelle, o) for o in KOPF_ORDNER]
    if sys.platform == "win32":
        ziel = os.path.join(ordner, "strukturen.exe")
        _lauf(["cl", "/nologo", "/EHsc", "/std:c++17"] + ["/I" + e for e in einbinden]
              + [datei, "/Fe:" + ziel, "/Fo:" + os.path.join(ordner, "strukturen.obj")],
              cwd=ordner)
    else:
        ziel = os.path.join(ordner, "strukturen")
        _lauf(["c++", "-std=c++17"] + ["-I" + e for e in einbinden] + [datei, "-o", ziel],
              cwd=ordner)
    return ziel


def strukturen_pruefen(ordner: str, quelle: str = QUELLE, patchen: bool = True) -> list:
    """
    Die ganze Bindungspruefung: gebundene Funktionen, Strukturen, Konstanten.
    Gibt die Abweichungen zurueck; leer heisst, die Bindung passt.
    """
    st = _nachbar("strukturen")
    paket = bindung_vorbereiten(ordner, patchen)
    abweichend = ["Funktion %s fehlt in den Koepfen" % n
                  for n in fehlende_funktionen(paket, quelle)]
    module = st.bindung_laden(paket)
    klassen = st.strukturen(module, STRUKTUR_AUSNAHMEN)
    konst, uebrig = st.nur_in_koepfen(st.konstanten(module, STRUKTUR_AUSNAHMEN),
                                      _koepfe_lesen(quelle))
    print("Pruefe %d Strukturen und %d Konstanten; %d Konstanten der Bindung stehen in "
          "keinem Kopf (nicht pruefbar, z. B. %s)"
          % (len(klassen), len(konst), len(uebrig), ", ".join(uebrig[:3]) or "-"), flush=True)
    programm = st.c_programm(klassen, konst, KOEPFE, ANONYM)
    try:
        ausfuehrbar = _kompilieren(programm, quelle, ordner)
    except subprocess.CalledProcessError:
        return abweichend + ["Pruefprogramm uebersetzt nicht (Ausgabe oben): ein Name "
                             "der Bindung fehlt in den Koepfen"]
    ausgabe = subprocess.run([ausfuehrbar], check=True, capture_output=True, text=True).stdout
    c = st.c_ausgabe_lesen(ausgabe)
    return abweichend + st.abweichungen(c, st.ctypes_werte(klassen, konst, ANONYM))


def _sha256(pfad: str) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _lib_teile(name: str, welches: str):
    """(Stamm, Versionsteile) einer Bibliothek -- oder None.
    ``libggml.so.0.9.4`` -> (ggml, 3), ``libggml.0.dylib`` -> (ggml, 1)."""
    if welches == "windows":
        m = re.match(r"^(.+)\.dll$", name, re.IGNORECASE)
        return (m.group(1).lower(), 0) if m else None
    if welches == "linux":
        m = re.match(r"^lib(.+?)\.so((?:\.\d+)*)$", name)
    else:
        m = re.match(r"^lib(.+?)((?:\.\d+)*)\.dylib$", name)
    if not m:
        return None
    return m.group(1), len([t for t in m.group(2).split(".") if t])


def _llama_name(welches: str) -> str:
    """Der Name, den ctypes in ``llama_cpp/lib/`` oeffnet."""
    return {"windows": "llama.dll", "linux": "libllama.so", "macos": "libllama.dylib"}[welches]


def lib_paare(ordner: str, variante: str) -> list:
    """
    (Datei auf der Platte, Name im Rad) fuer alles, was nach
    ``llama_cpp/lib/`` gehoert. Linux und macOS: jede Bibliothek EINMAL als
    echte Datei unter ihrem SONAME (``libggml.so.0``) -- ein Rad kennt keine
    Links. libllama liegt unter dem Namen, den ctypes oeffnet; ihr SONAME
    braucht nur mtmd, und den loest der Lader ueber die schon geladene
    Bibliothek auf. Entschieden wird am Namen, nicht am Link: auch nach einem
    Auspacken ohne Links kommt dasselbe heraus.
    """
    welches = system(variante, "prism")
    paare, gruppen = [], {}
    for name in sorted(os.listdir(ordner)):
        voll = os.path.join(ordner, name)
        if not os.path.isfile(voll):
            continue
        if (welches == "windows" and name.lower() in LAUFZEIT_WINDOWS) or (
                welches == "linux" and name == GOMP):
            paare.append((os.path.realpath(voll), name))
            continue
        teile = _lib_teile(name, welches)
        if teile is None or not _LIB_STAEMME.match(teile[0]):
            continue
        gruppen.setdefault(teile[0], {})[teile[1]] = name
    for stamm, namen in gruppen.items():
        quelle = os.path.join(ordner, namen[max(namen)])
        if stamm == "llama":
            paare.append((os.path.realpath(quelle), _llama_name(welches)))
            continue
        wahl = namen.get(1, namen.get(0, namen[max(namen)]))
        paare.append((os.path.realpath(quelle), wahl))
    return sorted(paare, key=lambda p: p[1])


def lib_dateien(ordner: str, variante: str) -> list:
    """Die Namen in ``llama_cpp/lib/`` (ohne Lizenzen und Hinweis)."""
    return [name for _pfad, name in lib_paare(ordner, variante)]


def prism_url(variante: str) -> str:
    return "%s/releases/download/%s/llama-%s-%s" % (QUELLE_URL, PRISM_RELEASE, PRISM_RELEASE,
                                                    PRISM_PAKETE[variante][0])


def _herunterladen(url: str, ziel: str) -> None:
    """Eigene Stelle, damit die Tests ohne Netz laufen."""
    import urllib.request

    print("> laden " + url, flush=True)
    with urllib.request.urlopen(url, timeout=120) as antwort, open(ziel, "wb") as f:
        shutil.copyfileobj(antwort, f, 1024 * 1024)


def prism_laden(variante: str, ablage: str) -> str:
    """
    Schritt 1: PrismMLs Paket der Variante laden (nur in der CI), die
    Pruefsumme gegen PRISM_PAKETE pruefen und auspacken. Gibt den Ordner
    zurueck, in dem die llama-Bibliothek liegt. Links (Linux, macOS) bleiben
    Links; lib_paare macht daraus echte Dateien.
    """
    archiv, summe = PRISM_PAKETE[variante]
    os.makedirs(ablage, exist_ok=True)
    paket = os.path.join(ablage, "llama-%s-%s" % (PRISM_RELEASE, archiv))
    _herunterladen(prism_url(variante), paket)
    ist = _sha256(paket)
    if ist != summe:
        raise RuntimeError("Pruefsumme von %s: %s statt %s" % (os.path.basename(paket), ist, summe))
    aus = os.path.join(ablage, variante)
    _leeren(aus)
    os.makedirs(aus)
    if paket.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            z.extractall(aus)
    else:
        with tarfile.open(paket, "r:gz") as tf:
            tf.extractall(aus, filter="data")
    welches = system(variante, "prism")
    for wurzel, unter, dateien in os.walk(aus):
        unter.sort()
        if any((_lib_teile(d, welches) or ("", 0))[0] == "llama" for d in dateien):
            return wurzel
    raise RuntimeError("keine llama-Bibliothek in %s" % os.path.basename(paket))


def _version_setzen(paket: str, version: str) -> None:
    """``__version__`` der Bindung auf die Radversion -- Remi vergleicht sie."""
    pfad = os.path.join(paket, "__init__.py")
    with open(pfad, encoding="utf-8", newline="") as f:
        text = f.read()
    neu, anzahl = re.subn(r'(?m)^__version__ = .*$', '__version__ = "%s"' % version, text)
    if anzahl != 1:
        raise RuntimeError("__version__ nicht genau einmal in %s" % pfad)
    with open(pfad, "w", encoding="utf-8", newline="") as f:
        f.write(neu)


def _hinweis(variante: str, herkunft: str) -> str:
    bibliotheken = ("unveraendert aus PrismMLs Release-Paket %s" % PRISM_PAKETE[variante][0]
                    if herkunft == "prism" else "eigener Bau aus llamacpp/quelle/")
    return (
        "llama-cpp-python mit llama.cpp von PrismML\n"
        "\n"
        "Bindung:      %s @ %s (%s, angepasst: llamacpp/bindung.patch)\n"
        "llama.cpp:    %s @ %s (%s)\n"
        "Bibliotheken: %s\n"
        "Variante:     %s\n"
        "Gebaut:       github.com/Ise-Kaey/Remi-AI-Services (llamacpp/)\n"
        "\n"
        "Gebaut fuer Remi AI und frei auch ohne Remi nutzbar. Die Lizenzen\n"
        "liegen als LICENSE-* daneben.\n"
        % (BINDUNG_URL.replace("https://", ""), BINDUNG_COMMIT, BINDUNG_VERSION,
           QUELLE_URL.replace("https://", ""), QUELLE_COMMIT, PRISM_RELEASE,
           bibliotheken, variante)
    )


def rad_packen(lib_ordner: str, variante: str, herkunft: str, ziel: str) -> str:
    """
    Das Rad einer Variante: gepatchte Bindung nach ``llama_cpp/``, die
    Bibliotheken aus ``lib_ordner`` mit Lizenzen und HINWEIS.txt nach
    ``llama_cpp/lib/``. Danach die Pflichtpruefung (rad.pruefen); ein
    kaputtes Rad wird geloescht, nie liegen gelassen. Daneben ``<rad>.sha256``
    und ``<rad ohne .whl>.json``. Gibt den Pfad des Rads zurueck.
    """
    rad = _nachbar("rad")
    welches = system(variante, herkunft)
    paare = lib_paare(lib_ordner, variante)
    if _llama_name(welches) not in [n for _p, n in paare]:
        raise RuntimeError("%s fehlt in %s" % (_llama_name(welches), lib_ordner))
    art = rad_art(variante, herkunft)
    for praefix, stamm in _BACKEND_PFLICHT:
        if art.startswith(praefix) and not any(
                (_lib_teile(n, welches) or ("", 0))[0] == stamm for _p, n in paare):
            raise RuntimeError("%s-Rad ohne %s in %s" % (art, stamm, lib_ordner))
    # Lizenzen, die der Bau neben die Bibliotheken legt (LICENSE-LLVM-OpenMP)
    fremde_lizenzen = sorted(n for n in os.listdir(lib_ordner)
                             if n.startswith("LICENSE-")
                             and os.path.isfile(os.path.join(lib_ordner, n))
                             and n not in ("LICENSE-llama-cpp-python", "LICENSE-llama.cpp"))
    version = rad_version(variante, herkunft)
    os.makedirs(ziel, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        paket = bindung_vorbereiten(tmp)
        _version_setzen(paket, version)
        dateien = []
        for wurzel, unter, namen in os.walk(paket):
            unter[:] = [u for u in unter if u != "__pycache__"]
            for name in namen:
                voll = os.path.join(wurzel, name)
                rel = os.path.relpath(voll, paket).replace(os.sep, "/")
                dateien.append((voll, "llama_cpp/" + rel))
        dateien += [(p, "llama_cpp/lib/" + n) for p, n in paare]
        dateien += [(os.path.join(lib_ordner, n), "llama_cpp/lib/" + n) for n in fremde_lizenzen]
        beilagen = os.path.join(tmp, "beilagen")
        os.makedirs(beilagen)
        hinweis = os.path.join(beilagen, "HINWEIS.txt")
        with open(hinweis, "w", encoding="utf-8", newline="\n") as f:
            f.write(_hinweis(variante, herkunft))
        dateien += [(os.path.join(BINDUNG, "LICENSE.md"), "llama_cpp/lib/LICENSE-llama-cpp-python"),
                    (os.path.join(QUELLE, "LICENSE"), "llama_cpp/lib/LICENSE-llama.cpp"),
                    (hinweis, "llama_cpp/lib/HINWEIS.txt")]
        pfad = rad.schreiben(ziel, "llama_cpp_python", version, rad_plattform(variante, herkunft),
                             dateien, cuda=art.startswith("cu"))
    funde = rad.pruefen(pfad)
    if funde:
        os.remove(pfad)
        raise RuntimeError("Rad nicht heil: " + "; ".join(funde))
    summe = _sha256(pfad)
    with open(pfad + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (summe, os.path.basename(pfad)))
    beipack = {
        "rad": os.path.basename(pfad),
        "version": version,
        "variante": variante,
        "herkunft": herkunft,
        "build": QUELLE_COMMIT,
        "bindung": BINDUNG_COMMIT,
        "groesse": os.path.getsize(pfad),
        "sha256": summe,
        "bibliotheken": [n for _p, n in paare],
        "erstellt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(pfad[:-len(".whl")] + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(beipack, f, indent=2, sort_keys=True)
        f.write("\n")
    return pfad


def rauchmodell_url() -> str:
    return "https://huggingface.co/%s/resolve/main/%s" % (RAUCH_MODELL["repo"],
                                                          RAUCH_MODELL["datei"])


def rauchmodell_laden(ordner: str) -> str:
    """Das Rauchtest-Modell nach ``ordner`` -- liegt es dort schon mit der
    richtigen Summe (CI-Cache), wird nichts geladen. Falsche Summe: Datei
    weg, RuntimeError. Gibt den Pfad zurueck."""
    os.makedirs(ordner, exist_ok=True)
    pfad = os.path.join(ordner, RAUCH_MODELL["datei"])
    if os.path.isfile(pfad) and _sha256(pfad) == RAUCH_MODELL["sha"]:
        print("Rauchmodell aus dem Cache: %s" % RAUCH_MODELL["datei"], flush=True)
        return pfad
    _herunterladen(rauchmodell_url(), pfad)
    ist = _sha256(pfad)
    if ist != RAUCH_MODELL["sha"]:
        os.remove(pfad)
        raise RuntimeError("Pruefsumme von %s: %s statt %s" % (RAUCH_MODELL["datei"], ist,
                                                             RAUCH_MODELL["sha"]))
    return pfad


def _venv_python(venv: str) -> str:
    if sys.platform == "win32":
        return os.path.join(venv, "Scripts", "python.exe")
    return os.path.join(venv, "bin", "python")


def _probe_umgebung(venv: str, plattform: str, umgebung: dict) -> dict:
    """Die Umgebung des Rauchtests. Unter Windows ein SCHMALER PATH (venv und
    System): sonst faende ein Rad DLLs, die es nicht mitbringt, in fremden
    Ordnern -- der Runner hat z. B. LLVM mit libomp.dll im PATH."""
    neu = dict(umgebung)
    if plattform == "win32":
        system = umgebung.get("SystemRoot", r"C:\Windows")
        neu["PATH"] = ";".join([venv + r"\Scripts", system + r"\System32", system])
    return neu


def _venv_probe_in(rad: str, modell, ordner: str, gpu_schichten: int) -> dict:
    venv = os.path.join(ordner, "venv")
    for befehl in ([sys.executable, "-m", "venv", venv],
                   [_venv_python(venv), "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-input", rad]):
        print("> " + " ".join(befehl), flush=True)
        if subprocess.run(befehl).returncode != 0:
            raise RuntimeError("venv-Probe: %s scheitert" % " ".join(befehl[1:3]))
    befehl = [_venv_python(venv), "-I", RAUCHTEST]
    befehl += (["--modell", modell] if modell else ["--nur-laden"])
    befehl += ["--gpu-schichten", str(gpu_schichten)]
    print("> " + " ".join(befehl), flush=True)
    lauf = subprocess.run(befehl, stdout=subprocess.PIPE, text=True, cwd=ordner,
                          env=_probe_umgebung(venv, sys.platform, dict(os.environ)))
    zeilen = [z for z in (lauf.stdout or "").splitlines() if z.startswith("{")]
    ergebnis = json.loads(zeilen[-1]) if zeilen else {}
    if lauf.returncode != 0 or not ergebnis.get("richtig"):
        raise RuntimeError("Rauchtest scheitert: %s" % (json.dumps(ergebnis, ensure_ascii=False)
                                                       or lauf.stdout))
    return ergebnis


def venv_probe(rad: str, modell, ordner=None, gpu_schichten: int = 0) -> dict:
    """
    Das Rad wie ein Anwender installieren: frische venv, ``pip install <rad>``
    (Abhaengigkeiten aus PyPI -- prueft zugleich die METADATA), dann
    rauchtest.py mit ``-I`` aus einem fremden Arbeitsordner. Ohne ``modell``
    nur Laden und Selbsttest. Gibt die JSON-Zeile des Rauchtests zurueck;
    RuntimeError, wenn etwas scheitert.
    """
    if ordner is not None:
        return _venv_probe_in(rad, modell, ordner, gpu_schichten)
    with tempfile.TemporaryDirectory() as tmp:
        return _venv_probe_in(rad, modell, tmp, gpu_schichten)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "\n").split("\n")[1].strip())
    p.add_argument("--herkunft", choices=HERKUENFTE, default="eigen")
    p.add_argument("--matrix", choices=SYSTEME + ("alle",))
    p.add_argument("--tag", choices=SYSTEME)
    p.add_argument("--erneuern", action="store_true")
    p.add_argument("--strukturen", action="store_true",
                   help="Bindung gegen die Koepfe pruefen (braucht einen C++-Compiler)")
    p.add_argument("--ohne-patch", action="store_true",
                   help="mit --strukturen oder --rad: die ungepatchte Bindung pruefen "
                        "(Gegenprobe; --rad bricht dann vor dem Packen ab)")
    p.add_argument("--bau", help="Bauordner")
    p.add_argument("--rad", action="store_true",
                   help="das Rad einer Variante packen (mit --variante, --aus)")
    p.add_argument("--variante")
    p.add_argument("--lib", help="Ordner mit den Bibliotheken; ohne Angabe bei "
                                 "--herkunft prism: PrismMLs Paket laden (nur CI)")
    p.add_argument("--aus", help="Zielordner fuer Rad, .sha256 und .json")
    p.add_argument("--venv-probe", metavar="RAD",
                   help="das Rad in eine frische venv installieren und den Rauchtest fahren")
    p.add_argument("--modell", help="mit --venv-probe: GGUF fuer den Rauchtest "
                                    "(ohne: nur Laden und Selbsttest)")
    p.add_argument("--gpu-schichten", type=int, default=0)
    p.add_argument("--rauchmodell", metavar="ORDNER",
                   help="das Rauchtest-Modell nach ORDNER laden (Summe geprueft)")
    a = p.parse_args(argv)

    if a.matrix:
        print(json.dumps(matrix(a.matrix, a.herkunft), separators=(",", ":")))
        return 0
    if a.tag:
        print(tag(a.tag))
        return 0
    if a.erneuern:
        erneuern()
        print("[OK] quelle %s, bindung %s (%s)" % (kurz(), BINDUNG_VERSION, BINDUNG_COMMIT[:7]))
        return 0
    if a.strukturen:
        if not a.bau:
            p.error("--strukturen braucht --bau")
        os.makedirs(a.bau, exist_ok=True)
        abweichend = strukturen_pruefen(a.bau, patchen=not a.ohne_patch)
        if abweichend:
            print("[FEHLER] die Bindung passt nicht zu %s:" % kurz())
            for zeile in abweichend:
                print("  " + zeile)
            return 1
        print("[OK] Bindung passt zu %s" % kurz())
        return 0
    if a.rauchmodell:
        # Die letzte Zeile ist NUR der Pfad -- der Workflow liest sie.
        print(rauchmodell_laden(a.rauchmodell))
        return 0
    if a.venv_probe:
        ergebnis = venv_probe(os.path.abspath(a.venv_probe),
                              os.path.abspath(a.modell) if a.modell else None,
                              gpu_schichten=a.gpu_schichten)
        print("[OK] " + json.dumps(ergebnis, ensure_ascii=False))
        return 0
    if a.rad:
        if not (a.variante and a.aus):
            p.error("--rad braucht --variante und --aus")
        # Pflicht vor jedem Rad: passt die Bindung zu den Koepfen?
        with tempfile.TemporaryDirectory() as pruef:
            abweichend = strukturen_pruefen(pruef, patchen=not a.ohne_patch)
        if abweichend:
            print("[FEHLER] kein Rad -- die Bindung passt nicht zu %s:" % kurz())
            for zeile in abweichend:
                print("  " + zeile)
            return 1
        lib = a.lib
        if not lib:
            if a.herkunft != "prism" or not a.bau:
                p.error("ohne --lib nur mit --herkunft prism und --bau")
            lib = prism_laden(a.variante, a.bau)
        pfad = rad_packen(lib, a.variante, a.herkunft, a.aus)
        print("[OK] %s (heil, %d Bibliotheken)" % (os.path.basename(pfad),
                                                     len(lib_dateien(lib, a.variante))))
        return 0
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
