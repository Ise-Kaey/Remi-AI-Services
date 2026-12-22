"""
gguf_sentry/pruefungen.py -- Schnellpruefung und Fingerabdruck.

Die Schnellpruefung laeuft bei jedem Download und vor jedem Laden. Sie liest
den GGUF-Kopf und gezielt Bytes an den Raendern -- Polster, Luecken zwischen
Tensoren, alles hinter dem letzten Tensor -- und nie die Gewichte. Das reicht
fuer die bekannte Machart: die Malspark-Dateien (27.11.2026) tragen ihren
Schadcode als Anhang hinter den Tensoren, eine weitere eine praeparierte
Chat-Vorlage.

Muster und Grenzen nach gguf-check (github.com/nicremo/gguf-check, MIT),
soweit dort woertlich lesbar; der Rest ist hier festgelegt und markiert.
"""
import base64
import binascii
import hashlib
import os
import re
import struct

from . import gguf, sperrliste
from .befund import AUFFAELLIG, FUND, Befund

MI = 2 ** 20

#: Je Luecke werden hoechstens so viele Bytes gelesen, je Datei insgesamt
#: hoechstens LUECKEN_BUDGET; der Anhang hoechstens ANHANG_BUDGET.
#: (Remi-Festlegung; gguf-check nutzt 1 MiB / 4 MiB im Standardlauf.)
LUECKE_STICHPROBE = 1 * MI
LUECKEN_BUDGET = 8 * MI
ANHANG_BUDGET = 4 * MI

#: Fingerabdruck: Anfang und Ende der Datei. 8 MiB decken den Kopf auch
#: grosser Tokenizer (262.144 Eintraege um 5 MiB).
ABDRUCK_ANFANG = 8 * MI
ABDRUCK_ENDE = 1 * MI

#: Luecken und Anhang werden in Stuecken gelesen: die Tiefenpruefung nimmt sie
#: ganz, und so gross wie die Datei koennen sie sein.
LESEBLOCK = 4 * MI
#: So viel vom vorigen Stueck wird mit angesehen (DOS-Kopf vor dem PE-Kopf).
RAND = 4096
#: Bis hierher werden Vorlagen und Textfelder entschleiert; die einfache
#: Wortsuche liest immer alles. Echte Vorlagen haben um 10 KiB.
KLARTEXT_MAX = 1 * MI

#: Ausfuehrbares am Anfang eines Anhangs oder einer Luecke (nach fuehrenden
#: Nullen). Remi-Festlegung; gguf-check prueft PE/ELF/Mach-O/Archive.
MAGIE = (
    (b"MZ", "PE"),
    (b"\x7fELF", "ELF"),
    (b"\xfe\xed\xfa\xce", "Mach-O"),
    (b"\xfe\xed\xfa\xcf", "Mach-O"),
    (b"\xce\xfa\xed\xfe", "Mach-O"),
    (b"\xcf\xfa\xed\xfe", "Mach-O"),
    (b"\xca\xfe\xba\xbe", "Mach-O"),
    (b"PK\x03\x04", "ZIP"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b", "gzip"),
    (b"#!", "Skript"),
)

#: Zugriffe auf Python-Interna in einer Chat-Vorlage: so bricht eine
#: Jinja-Vorlage aus ihrer Sandkiste aus. Eine echte Vorlage formatiert
#: Nachrichten und braucht nichts davon -- ein Treffer sperrt.
VORLAGE_INTERNA = (
    "__class__", "__globals__", "__builtins__", "__subclasses__",
    "__import__", "__mro__", "__base__", "__init__", "__dict__",
    "__getattribute__",
    # Der Lader fuer eingebaute Module: Ausbruch auch dann, wenn die
    # Unterstriche verschleiert sind (gguf-radar, beim Abgleich 22.12.2026).
    "builtinimporter",
)

#: Befehle und Downloads. Eine Tool-Vorlage darf sie ERWAEHNEN ("use curl",
#: ein Werkzeug "code_exec(") -- deshalb nur auffaellig, nicht gesperrt
#: (Abschlussdurchsicht 04.12.2026: sonst sperrte ein Fehlalarm ein sauberes
#: Modell weg). Ohne Interna laesst sich aus Jinja ohnehin nichts ausfuehren.
VORLAGE_KOMMANDOS = (
    "os.system", "os.popen", "subprocess", "popen(", "eval(", "exec(",
    "curl ", "wget ", "invoke-webrequest", "powershell", "certutil",
    "bitsadmin",
    # gguf-radar (05.12.2026): einzeln nur auffaellig; zusammen greifen die
    # Regeln in sperrliste.json ("vorlagen_regeln").
    "writeallbytes", "start-process", "deflatestream", "-windowstyle hidden",
    "[system directive]", "cmd.exe /c",
)

#: Unsichtbare Zeichen: Unicode-Tags, BiDi-Steuerung, Nullbreiten.
VERSTECKT = ((0xE0000, 0xE007F), (0x202A, 0x202E), (0x2066, 0x2069),
             (0x200B, 0x200D), (0x2060, 0x2060), (0xFEFF, 0xFEFF))

_VERSTECKT = re.compile("[%s]" % "".join("%s-%s" % (chr(a), chr(b)) for a, b in VERSTECKT))

#: Metadaten, die eine Herkunft nennen koennen.
_HERKUNFT = ("general.source.huggingface.repository", "general.source.url",
             "general.source.repo_url", "general.url", "general.repo_url")


#: Strenger als MAGIE: gesucht wird an jeder Stelle, und zwei Zeichen wie "MZ"
#: kommen in beliebigen Bytes von selbst vor.
_FORMATE = ((re.compile(rb"\x7fELF[\x01\x02][\x01\x02]\x01"), "ELF"),
            (re.compile(rb"PK\x03\x04[\x0a-\x3f]\x00.[\x00-\x0f][\x00\x08]\x00", re.S), "ZIP"),
            (re.compile(rb"7z\xbc\xaf\x27\x1c"), "7z"),
            (re.compile(rb"#!\s?/(?:usr/)?bin/"), "Skript"))


def programm(daten: bytes) -> str:
    """Bekannte Signatur, Programm oder Archiv an beliebiger Stelle; sonst ""."""
    if any(s in daten for s in sperrliste.signaturen()):
        return "ollie"
    i = daten.find(b"MZ")
    while i >= 0:
        kopf = daten[i + 60:i + 64]
        ort = i + struct.unpack("<I", kopf)[0] if len(kopf) == 4 else len(daten)
        if daten[ort:ort + 4] == b"PE\0\0":
            return "PE"
        i = daten.find(b"MZ", i + 1)
    return next((art for muster, art in _FORMATE if muster.search(daten)), "")


def _bereich(f, start: int, laenge: int) -> tuple:
    """
    (steht etwas anderes als Nullen darin, was) -- "was" ist das Format am
    ersten Byte nach den Nullen, sonst ein Programm irgendwo darin, sonst "".
    """
    pos, ende = start, start + laenge
    alt, leer, art = b"", True, ""
    while pos < ende:
        f.seek(pos)
        daten = f.read(min(LESEBLOCK, ende - pos))
        if not daten:
            break
        if leer and daten.strip(b"\x00"):
            leer = False
            f.seek(pos + len(daten) - len(daten.lstrip(b"\x00")))
            kopf = f.read(8)
            for magie, name in MAGIE:
                if kopf.startswith(magie):
                    return True, name
        pos += len(daten)
        daten = alt + daten
        if not leer:
            art = art or programm(daten)
        alt = daten[-RAND:]
    return not leer, art


def _herkunft_befunde(metadaten: dict) -> list:
    befunde, gesehen = [], set()
    for schluessel, wert in metadaten.items():
        if not isinstance(wert, str):
            continue
        if not (schluessel in _HERKUNFT
                or (schluessel.startswith("general.base_model.")
                    and schluessel.endswith(".repo_url"))):
            continue
        repo = sperrliste.repo_aus_url(wert)
        if not repo and schluessel.endswith(".repository"):
            repo = wert.strip().lower()
        if repo and repo not in gesehen:
            gesehen.add(repo)
            befunde += sperrliste.pruefe_repo(repo)
    return befunde


def vorlagen(metadaten: dict) -> dict:
    """Alle Chat-Vorlagen: ``tokenizer.chat_template`` und benannte."""
    return {k: v for k, v in metadaten.items()
            if isinstance(v, str) and (k == "tokenizer.chat_template"
                                       or k.startswith("tokenizer.chat_template."))}


# LAUFZEIT LINEAR HALTEN: die Vorlage schreibt der Angreifer. Kein Muster darf an
# vielen Stellen bis zum Textende laufen (darum der Rueckblick: \\' beginnt kein
# Literal), keine zwei \\s* duerfen sich denselben Leerraum teilen.
_LITERAL = r"""(?:'[^'\\]*(?:\\.[^'\\]*)*'|"[^"\\]*(?:\\.[^"\\]*)*")"""
_LITERALE = re.compile(_LITERAL, re.S)
#: 'a' ~ 'b', 'a' + 'b' und 'a' 'b' -- Jinja setzt alle drei zusammen.
_KETTE = re.compile(r"(?<!\\)" + _LITERAL + r"(?:\s*(?:[~+]\s*)?" + _LITERAL + ")+", re.S)
_VERBUND = re.compile(r"[\[(]\s*" + _LITERAL + r"(?:\s*,\s*" + _LITERAL + r")*(?:\s*,)?\s*[\])]\s*\|\s*join\b", re.S)
_FLUCHT = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|U(00[01][0-9a-fA-F]{5})|([0-7]{3}))")
_BASE64 = re.compile(r"[A-Za-z0-9+/]{24,}")
#: x|attr(name) erreicht jedes Attribut ueber einen berechneten Namen.
_ATTR = re.compile(r"\|\s*attr\s*\(")


def _zeichen(m) -> str:
    wert = int(m[4], 8) if m[4] else int(m[1] or m[2] or m[3], 16)
    return chr(wert) if wert <= 0x10FFFF else m[0]


def _zusammen(treffer) -> str:
    return "'" + "".join(t[1:-1] for t in _LITERALE.findall(treffer[0])) + "'"


def _klartext(text: str) -> str:
    """
    Was eine Vorlage verschleiert, in Klarschrift: zerlegte und mit \\x5f
    geschriebene Zeichenketten, Base64, p^owershell, unsichtbare Tag-Zeichen.
    Nur Textersetzung, nichts wird ausgefuehrt; vollstaendig ist das nie.
    Hoechstens KLARTEXT_MAX Zeichen. (Nach gguf-check, _deobfuscate_template.)
    """
    klar = text = text[:KLARTEXT_MAX]
    for _ in range(2):          # ['a' ~ 'b', 'c']|join
        klar = _KETTE.sub(_zusammen, _VERBUND.sub(_zusammen, klar))
    klar = _FLUCHT.sub(_zeichen, klar)
    teile = [klar, "".join(chr(ord(c) - 0xE0000) for c in text if 0xE0020 <= ord(c) <= 0xE007E)]
    for m in _BASE64.finditer(klar):
        roh = m[0][:len(m[0]) // 4 * 4]
        try:
            daten = base64.b64decode(roh)
        except (binascii.Error, ValueError):
            continue
        breit = len(daten) >= 4 and daten[1::2].count(0) >= len(daten) // 4       # PowerShell -enc
        inhalt = daten.decode("utf-16le" if breit else "utf-8", "replace")
        if sum(c.isprintable() or c in "\r\n\t" for c in inhalt) >= 0.9 * len(inhalt):
            teile.append(inhalt)
    return re.sub(r"(?<=[A-Za-z])[\^`]+(?=[A-Za-z])", "", "\n".join(teile))


def _zu_lang(feld: str) -> Befund:
    return Befund("nicht_ganz_geprueft", AUFFAELLIG,
                  {"grund": "%.80s is longer than %d characters" % (feld, KLARTEXT_MAX)})


def _metadaten_befunde(metadaten: dict) -> list:
    """Befehle in den uebrigen Textfeldern. Der Tokenizer nennt sie als Woerter."""
    befunde = []
    for feld, wert in metadaten.items():
        if isinstance(wert, str) and not feld.startswith("tokenizer."):
            suche = (wert + "\n" + _klartext(wert)).lower()
            muster = [m for m in VORLAGE_INTERNA + VORLAGE_KOMMANDOS if m in suche]
            if muster:
                befunde.append(Befund("metadaten_kommandos", AUFFAELLIG,
                                      {"feld": feld, "muster": muster[:5]}))
            elif len(wert) > KLARTEXT_MAX:
                befunde.append(_zu_lang(feld))
    return befunde


def pruefe_vorlage(schluessel: str, text: str) -> list:
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    befunde = sperrliste.pruefe_vorlage_hash(sha)
    if befunde or sperrliste.vorlage_gutartig(sha):
        return befunde
    klein, klar = text.lower(), _klartext(text).lower()
    treffer = [m for m in VORLAGE_INTERNA if m in klein or m in klar]
    # Erst entschleiert sichtbar: dafuer gibt es keinen harmlosen Grund.
    verborgen = [m for m in VORLAGE_KOMMANDOS if m in klar and m not in klein]
    if verborgen:
        befunde.append(Befund("vorlage_verschleiert", FUND,
                              {"schluessel": schluessel, "muster": verborgen[:5]}))
    if treffer:
        # Mit Interna zaehlen die Befehlswoerter zum Fund -- sie zeigen,
        # wozu der Ausbruch dient.
        treffer += [m for m in VORLAGE_KOMMANDOS if m in klein]
        befunde.append(Befund("vorlage_befehle", FUND,
                              {"schluessel": schluessel, "muster": treffer[:5]}))
    else:
        kommandos = [m for m in VORLAGE_KOMMANDOS if m in klein]
        if _ATTR.search(klein):
            kommandos.append("|attr(")
        if kommandos:
            befunde.append(Befund("vorlage_kommandos", AUFFAELLIG,
                                  {"schluessel": schluessel,
                                   "muster": kommandos[:5]}))
    # Kombinationen aus gguf-radar (05.12.2026): Woerter, die einzeln nur
    # auffaellig sind, beschreiben zusammen den Angriff -- dann Fund.
    for b in sperrliste.pruefe_vorlage_regeln(klein + "\n" + klar):
        befunde.append(Befund(b.code, b.stufe,
                              dict(b.werte, schluessel=schluessel)))
    if len(text) > KLARTEXT_MAX and not befunde:
        befunde.append(_zu_lang(schluessel))
    versteckt = _VERSTECKT.search(text)
    if versteckt:
        befunde.append(Befund("vorlage_versteckt", AUFFAELLIG,
                              {"schluessel": schluessel,
                               "anzahl": sum(1 for _ in _VERSTECKT.finditer(text)),
                               "zeichen": "U+%04X" % ord(versteckt[0])}))
    return befunde


def _luecken(kopf: gguf.Kopf) -> list:
    """(start, laenge) aller Bereiche ohne Tensor zwischen Kopf und Daten-Ende."""
    bereiche = [(kopf.kopf_ende, kopf.daten_beginn - kopf.kopf_ende)]
    stand = kopf.daten_beginn
    for t in sorted(kopf.tensoren, key=lambda t: t.offset):
        anfang = kopf.daten_beginn + t.offset
        if anfang > stand:
            bereiche.append((stand, anfang - stand))
        stand = max(stand, anfang + max(t.groesse, 0))
    return [(s, n) for s, n in bereiche if n > 0]


def _ueberlappung(kopf: gguf.Kopf) -> list:
    bekannt = sorted((t for t in kopf.tensoren if t.groesse >= 0),
                     key=lambda t: t.offset)
    for vorne, hinten in zip(bekannt, bekannt[1:]):
        if hinten.offset < vorne.offset + vorne.groesse:
            return [Befund("tensoren_ueberlappen", FUND,
                           {"a": vorne.name, "b": hinten.name})]
    return []


def raender(pfad: str, kopf: gguf.Kopf, stichprobe: int, budget: int,
            anhang_budget: int) -> list:
    """Luecken und Anhang; ``stichprobe``/``budget`` <= 0 heisst: alles."""
    befunde, offen = [], 0
    alles = stichprobe <= 0
    # Mit einem unbekannten Tensortyp (Feld 04.12.2026) steht nicht fest, wo
    # ein Tensor endet -- Luecken und Anhang waeren geraten. Dann nur das
    # Polster vor den Daten, und das Ergebnis sagt es.
    unbekannt = sorted({t.typ for t in kopf.tensoren if t.groesse < 0})
    with open(pfad, "rb") as f:
        rest = budget
        luecken = _luecken(kopf) if not unbekannt else [
            (kopf.kopf_ende, kopf.daten_beginn - kopf.kopf_ende)]
        for start, laenge in luecken:
            if laenge <= 0:
                continue
            n = laenge if alles else min(laenge, stichprobe, max(rest, 0))
            rest -= n
            etwas, art = _bereich(f, start, n)
            if etwas:
                befunde.append(Befund("luecke_nicht_leer",
                                      FUND if art else AUFFAELLIG,
                                      {"von": start, "bytes": laenge,
                                       "art": art}))
            elif n < laenge:
                offen += laenge - n
        anhang = 0 if unbekannt else kopf.datei_groesse - kopf.daten_ende
        if anhang > 0:
            etwas, art = _bereich(f, kopf.daten_ende, anhang if anhang_budget <= 0
                                  else min(anhang, anhang_budget))
            if art or etwas or anhang >= kopf.ausrichtung:
                befunde.append(Befund("anhang_hinter_tensoren",
                                      FUND if art else AUFFAELLIG,
                                      {"bytes": anhang, "art": art}))
    if unbekannt:
        befunde.append(Befund("nicht_ganz_geprueft", AUFFAELLIG, {
            "grund": "unknown tensor type %s" % ", ".join(map(str, unbekannt[:5]))}))
    elif offen:
        befunde.append(Befund("nicht_ganz_geprueft", AUFFAELLIG,
                              {"grund": "%d bytes between the tensors not read" % offen}))
    return befunde


def gguf_befunde(pfad: str, kopf: gguf.Kopf, stichprobe: int, budget: int,
                 anhang_budget: int) -> list:
    befunde = _herkunft_befunde(kopf.metadaten) + _metadaten_befunde(kopf.metadaten)
    for schluessel, text in vorlagen(kopf.metadaten).items():
        befunde += pruefe_vorlage(schluessel, text)
    befunde += _ueberlappung(kopf)
    befunde += raender(pfad, kopf, stichprobe, budget, anhang_budget)
    return befunde


def schnell(pfad: str, sha256: str = "") -> list:
    """
    Die Schnellpruefung. ``sha256`` ist ein schon bekannter Hash der Datei
    (aus dem Download oder dem Manifest) -- er wird gegen die Liste gehalten,
    gerechnet wird hier keiner.
    """
    befunde = sperrliste.pruefe_hash(sha256)
    if not gguf.ist_gguf(pfad):
        return befunde
    try:
        kopf = gguf.lies_kopf(pfad)
    except gguf.GGUFFehler as e:
        return befunde + [Befund("kopf_kaputt", FUND, {"grund": str(e)})]
    return befunde + gguf_befunde(pfad, kopf, LUECKE_STICHPROBE,
                                  LUECKEN_BUDGET, ANHANG_BUDGET)


def fingerabdruck(pfad: str) -> str:
    """SHA-256 ueber Anfang (8 MiB) und Ende (1 MiB), mit der Groesse davor."""
    groesse = os.path.getsize(pfad)
    h = hashlib.sha256(str(groesse).encode("ascii"))
    with open(pfad, "rb") as f:
        h.update(f.read(min(groesse, ABDRUCK_ANFANG)))
        if groesse > ABDRUCK_ANFANG:
            f.seek(max(ABDRUCK_ANFANG, groesse - ABDRUCK_ENDE))
            h.update(f.read(ABDRUCK_ENDE))
    return h.hexdigest()
