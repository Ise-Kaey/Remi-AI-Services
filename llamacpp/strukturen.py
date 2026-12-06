"""
llamacpp/strukturen.py -- passt die Python-Bindung zu den C-Koepfen?

llama-cpp-python liest die Strukturen von llama.cpp ueber ctypes. Weicht nur
ein Feld ab, laedt die Bindung trotzdem und liest jeden Parameter dahinter
verschoben -- stiller Unsinn, den kein Anwender bemerkt. Deshalb vergleicht der
Bau, bevor er etwas packt:

  1. sizeof und offsetof jeder gebundenen Struktur: ein kleines C++-Programm
     gegen die Koepfe des Stands gegen ctypes.sizeof/Feld.offset der Bindung;
  2. jede Konstante LLAMA_*/GGML_* der Bindung gegen ihren Wert im Kopf
     (die PrismML-Typen PQ2_0 u. a. sind solche Werte);
  3. ob jede gebundene Funktion in den Koepfen steht -- sonst scheitert schon
     ``import llama_cpp`` an getattr auf die Bibliothek.

C++ STATT C: unter C++ heisst ``struct llama_model_params`` auch blosses
``llama_model_params``, und ``typedef struct {...} mtmd_caps`` geht ebenso.
Anonyme Unions (``llama_model_kv_override``) haben in C keinen Feldnamen; ihr
Offset wird ueber ihr erstes Unterfeld gelesen.

Die Bindung wird OHNE Bibliothek geladen: ein Platzhalter steht fuer die
geteilte Bibliothek, gebunden wird nur der Name. So laeuft die Pruefung vor
dem Packen und auch dort, wo keine Bibliothek liegt.

Nur Standardbibliothek.
"""
import ctypes
import importlib
import json
import re
import sys
import types

_GROSSNAME = re.compile(r"^(LLAMA|GGML)_[A-Z0-9_]+$")


class _Funktion:
    """
    Steht fuer eine Funktion der Bibliothek.

    Liefert 0: die Bindung ruft beim Import ``llama_max_devices()`` und legt
    das Ergebnis als LLAMA_MAX_DEVICES ab. Dieser Wert ist ein Laufzeitwert,
    keine Konstante eines Kopfes -- er steht in den Ausnahmen des Baus.
    """

    def __init__(self, name: str):
        self.__name__ = name
        self.argtypes = None
        self.restype = None

    def __call__(self, *args, **kwargs):
        return 0


class _Bibliothek:
    """Steht fuer ctypes.CDLL: jeder Name ist da."""

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        funktion = _Funktion(name)
        setattr(self, name, funktion)
        return funktion


#: Fremde Pakete, die bindung_laden braucht (pip-Namen). Jeder Lauf, der die
#: Bindung laedt -- Suite und Strukturpruefung --, muss sie installieren;
#: ein Test haelt die Liste gleich mit den Importen der Bindung.
BINDUNG_PAKETE = ("typing-extensions",)


def _llama_module() -> dict:
    return {n: m for n, m in sys.modules.items()
            if n == "llama_cpp" or n.startswith("llama_cpp.")}


def bindung_laden(paket: str, module=("llama_cpp",)) -> list:
    """
    Die Module der Bindung aus ``paket`` (dem Ordner ``llama_cpp/``) laden --
    ohne Bibliothek und ohne ``llama_cpp/__init__.py``, das sofort ``Llama``
    und damit alles Weitere zoege.

    Ein schon geladenes ``llama_cpp`` (Remis eigenes Python hat eines) wird
    danach wiederhergestellt.
    """
    alt = _llama_module()
    for name in alt:
        del sys.modules[name]
    try:
        paket_modul = types.ModuleType("llama_cpp")
        paket_modul.__path__ = [paket]
        paket_modul.__package__ = "llama_cpp"
        sys.modules["llama_cpp"] = paket_modul
        erweiterung = importlib.import_module("llama_cpp._ctypes_extensions")
        setattr(erweiterung, "load_shared_library", lambda *args, **kwargs: _Bibliothek())
        return [importlib.import_module("llama_cpp." + name) for name in module]
    finally:
        for name in _llama_module():
            del sys.modules[name]
        sys.modules.update(alt)


def strukturen(module, ausnahmen=()) -> list:
    """Die Struktur- und Unionklassen mit Feldern, die in ``module``
    definiert sind, nach Namen sortiert."""
    gefunden = {}
    for modul in module:
        for name, wert in vars(modul).items():
            if (isinstance(wert, type)
                    and issubclass(wert, (ctypes.Structure, ctypes.Union))
                    and wert.__module__ == modul.__name__
                    and "_fields_" in vars(wert)
                    and name not in ausnahmen):
                gefunden[name] = wert
    return [gefunden[n] for n in sorted(gefunden)]


def konstanten(module, ausnahmen=()) -> dict:
    """``LLAMA_*``/``GGML_*`` mit ganzzahligem Wert (bool zaehlt nicht)."""
    raus = {}
    for modul in module:
        for name, wert in vars(modul).items():
            if (_GROSSNAME.match(name) and isinstance(wert, int)
                    and not isinstance(wert, bool) and name not in ausnahmen):
                raus[name] = wert
    return dict(sorted(raus.items()))


def nur_in_koepfen(konst: dict, kopftexte) -> tuple:
    """
    (zu pruefen, nicht pruefbar): nur Konstanten, deren Name in einem Kopf
    steht, gehen ins Programm. Die Bindung fuehrt auch Spiegel interner
    Aufzaehlungen (LLAMA_VOCAB_PRE_TYPE_* aus src/) -- die kennt kein
    oeffentlicher Kopf, ein Uebersetzungsfehler saege dort nichts.
    """
    koepfe = "\n".join(kopftexte)
    geprueft, uebrig = {}, []
    for name, wert in konst.items():
        if re.search(r"\b%s\b" % re.escape(name), koepfe):
            geprueft[name] = wert
        else:
            uebrig.append(name)
    return geprueft, sorted(uebrig)


def _felder(klasse, anonym) -> list:
    """(Name in der Bindung, Ausdruck fuer C) je Feld."""
    raus = []
    for feld in klasse._fields_:
        name, typ = feld[0], feld[1]
        if getattr(typ, "__name__", "") in anonym:
            raus.append((name, typ._fields_[0][0]))
        else:
            raus.append((name, name))
    return raus


def ctypes_werte(klassen, konst: dict, anonym=()) -> dict:
    """Was die Bindung annimmt -- in derselben Form, die das Programm ausgibt."""
    raus: dict = {"strukturen": {}, "konstanten": dict(konst)}
    for klasse in klassen:
        raus["strukturen"][klasse.__name__] = {
            "sizeof": ctypes.sizeof(klasse),
            "felder": {name: getattr(klasse, name).offset
                       for name, _c in _felder(klasse, anonym)},
        }
    return raus


def c_programm(klassen, konst: dict, koepfe, anonym=()) -> str:
    """Ein C++-Programm, das dieselbe JSON-Form wie ctypes_werte ausgibt."""
    zeilen = ["#include <cstddef>", "#include <cstdio>"]
    zeilen += ['#include "%s"' % k for k in koepfe]
    zeilen += ["", "int main() {", '    std::printf("{\\"strukturen\\": {");']
    for i, klasse in enumerate(klassen):
        name = klasse.__name__
        zeilen.append('    std::printf("%s\\"%s\\": {\\"sizeof\\": %%zu, \\"felder\\": {", sizeof(%s));'
                      % ("" if i == 0 else ", ", name, name))
        for j, (feld, ausdruck) in enumerate(_felder(klasse, anonym)):
            zeilen.append('    std::printf("%s\\"%s\\": %%zu", offsetof(%s, %s));'
                          % ("" if j == 0 else ", ", feld, name, ausdruck))
        zeilen.append('    std::printf("}}");')
    zeilen.append('    std::printf("}, \\"konstanten\\": {");')
    for i, name in enumerate(konst):
        zeilen.append('    std::printf("%s\\"%s\\": %%lld", (long long)(%s));'
                      % ("" if i == 0 else ", ", name, name))
    zeilen += ['    std::printf("}}\\n");', "    return 0;", "}", ""]
    return "\n".join(zeilen)


def c_ausgabe_lesen(text: str) -> dict:
    """Die JSON-Zeile aus der Ausgabe des Programms."""
    for zeile in reversed(text.splitlines()):
        if zeile.startswith("{"):
            return json.loads(zeile)
    raise ValueError("keine JSON-Zeile in der Ausgabe")


def abweichungen(c: dict, py: dict) -> list:
    """Jede Abweichung als Satz; leer heisst: die Bindung passt."""
    raus = []
    c_strukturen = c.get("strukturen", {})
    for name, soll in py.get("strukturen", {}).items():
        ist = c_strukturen.get(name)
        if ist is None:
            raus.append("Struktur %s fehlt im C-Programm" % name)
            continue
        if ist["sizeof"] != soll["sizeof"]:
            raus.append("Struktur %s: sizeof C %d, Bindung %d"
                        % (name, ist["sizeof"], soll["sizeof"]))
        for feld, offset in soll["felder"].items():
            if feld not in ist["felder"]:
                raus.append("Struktur %s.%s fehlt im C-Programm" % (name, feld))
            elif ist["felder"][feld] != offset:
                raus.append("Struktur %s.%s: Offset C %d, Bindung %d"
                            % (name, feld, ist["felder"][feld], offset))
    c_konst = c.get("konstanten", {})
    for name, wert in py.get("konstanten", {}).items():
        if name not in c_konst:
            raus.append("Konstante %s fehlt im C-Programm" % name)
        elif c_konst[name] != wert:
            raus.append("Konstante %s: C %d, Bindung %d" % (name, c_konst[name], wert))
    return raus


_BINDUNG = re.compile(r'ctypes_function\(\s*"(\w+)"(.*?)\)\s*\n\s*def ', re.DOTALL)


def fehlende_funktionen(quelltexte, kopftexte) -> list:
    """Gebundene Funktionen (ohne ``enabled=False``), die in keinem Kopf
    stehen -- sortiert, ohne Doppelte."""
    koepfe = "\n".join(kopftexte)
    fehlt = set()
    for text in quelltexte:
        for treffer in _BINDUNG.finditer(text):
            name, rest = treffer.group(1), treffer.group(2)
            if "enabled=False" in rest.replace(" ", ""):
                continue
            if not re.search(r"\b%s\s*\(" % re.escape(name), koepfe):
                fehlt.add(name)
    return sorted(fehlt)
