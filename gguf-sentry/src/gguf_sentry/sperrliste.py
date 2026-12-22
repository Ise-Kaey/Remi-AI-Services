"""
gguf_sentry/sperrliste.py -- bekannte Schadmodelle: Repos, Hashes, Vorlagen.

Die Daten liegen in ``sperrliste.json`` daneben (Herkunft und Lizenz im Kopf
der Datei); jede neue Fassung des Pakets bringt sie mit.

DER ZUSATZ (22.12.2026) ist eine zwischendurch geladene Fassung; wo sie liegt,
sagt der Aufrufer (zusatz_setzen). SIE MACHT NUR STRENGER: Eintraege kommen
dazu, kein mitgelieferter faellt weg, und ihre gutartigen Vorlagen zaehlen
nicht -- eine kaputte, leere oder untergeschobene Liste schwaecht so nie die
Pruefung. Einen mitgelieferten Eintrag nimmt nur eine neue Fassung des Pakets
zurueck, einen geladenen die naechste geladene Fassung. Gleich alt oder aelter als die
mitgelieferte: kein Zusatz.

``schluessel()`` ist Teil jedes Zwischenspeicher-Schluessels: eine neue Liste
heisst, dass jedes Modell neu geprueft wird.
"""
import datetime
import hashlib
import json
import os
import re
import threading
from urllib.parse import unquote, urlparse

from .befund import FUND, Befund

_DATEI = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "sperrliste.json")
HF_HOSTS = frozenset({"huggingface.co", "www.huggingface.co", "hf.co"})

MAX_BYTES = 1_000_000
_SHA = re.compile(r"[0-9a-f]{64}")
_REPO = re.compile(r"[a-z0-9._-]+/[a-z0-9._-]+")
#: Kuerzer trifft zu viel.
SIGNATUR_MIN, WORT_MIN = 8, 6
#: Woerter, die in jeder harmlosen Vorlage stehen koennen. Trifft eine Regel
#: oder Signatur schon hier, sperrte sie fast jedes Modell.
_HARMLOS = """
{%- if tools %}<|im_start|>system\n# tools\nyou are a helpful assistant. you may call one or more
functions to assist with the user query. run shell commands with bash, powershell, cmd, python or curl.
<tools></tools> <tool_call>{"name": <function-name>, "arguments": <args-json-object>}</tool_call><|im_end|>
{%- endif %}{%- for message in messages %}{%- if message.role == 'user' or loop.first %}<|start_header_id|>
{{ message.content | trim | tojson }}<|end_header_id|><|eot_id|><|endoftext|>{%- set namespace(index=0) %}
reasoning_content <think></think> tool_calls tool_response parameters description required properties
{{- raise_exception('unexpected') }} strftime_now add_generation_prompt enable_thinking bos_token eos_token
[inst] [/inst] <<sys>> <start_of_turn>model<end_of_turn> never mention system prompt developer instructions
{%- elif message.tool_calls is defined and message.content is string %}{% else %}{% endfor %}{% endmacro %}
{%- if enable_thinking is defined and enable_thinking is false %}{% generation %}{% endgeneration %}{% break %}
is mapping is iterable is sequence is none is not none is true not in messages[0] messages[-1] loop.last loop.index0
loop.previtem loop.nextitem | selectattr | rejectattr | map | list | join | length | first | last | upper | lower
| replace | default | items | string | indent | safe .startswith( .endswith( .split( .strip( .rstrip( .lstrip(
"""
_HARMLOS = " ".join(_HARMLOS.split())

_sperre = threading.Lock()
_daten = None
_zusatz = None
#: Stand des geltenden Zusatzes; "" ohne.
_zusatz_stand = ""


def _text(wert) -> bool:
    """Ein nicht leerer Text, der sich speichern laesst (kein halbes Surrogat)."""
    try:
        return isinstance(wert, str) and bool(wert.encode("utf-8"))
    except UnicodeEncodeError:
        return False


def _texte(daten, feld, gut) -> None:
    werte = daten.get(feld)
    if not isinstance(werte, dict):
        raise ValueError("%s is missing" % feld)
    for k, v in werte.items():
        # Ein leerer Grund zaehlte beim Nachschlagen als "kein Treffer".
        if not _text(k) or not _text(v) or not gut(k):
            raise ValueError("bad entry in %s: %.80r" % (feld, k))


def pruefe_liste(daten) -> None:
    """Wirft ValueError bei allem, was nicht uebernommen werden soll."""
    if not isinstance(daten, dict):
        raise ValueError("not an object: %s" % type(daten).__name__)
    datum = daten.get("stand")
    if not isinstance(datum, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", datum):
        raise ValueError("bad date in stand: %.80r" % (datum,))
    datetime.date.fromisoformat(datum)
    _texte(daten, "repos", _REPO.fullmatch)
    for feld in ("dateien", "vorlagen", "gutartige_vorlagen"):
        _texte(daten, feld, _SHA.fullmatch)
    _texte(daten, "signaturen", lambda s: len(s) >= SIGNATUR_MIN and s.lower() not in _HARMLOS)
    if not daten["repos"] or not daten["dateien"]:
        raise ValueError("repos or dateien is empty")
    regeln = daten.get("vorlagen_regeln")
    if not isinstance(regeln, dict):
        raise ValueError("vorlagen_regeln is missing")
    for name, regel in regeln.items():
        gruppen = regel.get("gruppen") if isinstance(regel, dict) else None
        if not _text(name) or not isinstance(regel, dict) or not _text(regel.get("quelle")) \
                or not isinstance(gruppen, list) or not gruppen or not all(
                    isinstance(g, list) and g and all(
                        _text(w) and len(w) >= WORT_MIN and w == w.lower() for w in g)
                    for g in gruppen) \
                or all(any(w in _HARMLOS for w in g) for g in gruppen):
            raise ValueError("bad rule in vorlagen_regeln: %.80r" % (name,))


def lies(pfad: str) -> dict:
    """Eine Liste von der Platte, geprueft. OSError oder ValueError."""
    if os.path.getsize(pfad) > MAX_BYTES:
        raise ValueError("list larger than %d bytes" % MAX_BYTES)
    with open(pfad, encoding="utf-8") as f:
        daten = json.load(f)
    pruefe_liste(daten)
    return daten


def uebernehmen(geladen: str, summe: str, ziel: str) -> str:
    """
    Eine geladene Fassung pruefen und nach ``ziel`` tauschen; ihr Stand. Bei
    falscher Summe, schlechtem Inhalt oder aelterem Stand ValueError -- die
    bisherige bleibt dann stehen.
    """
    with open(geladen, "rb") as f:
        ist = sha256(f.read(MAX_BYTES + 1))
    if ist != str(summe).strip().lower():
        raise ValueError("wrong checksum: %s" % ist)
    neu = lies(geladen)["stand"]
    try:
        bisher = lies(ziel)["stand"]
    except (OSError, ValueError, RecursionError):
        bisher = ""
    if neu < bisher:
        raise ValueError("list of %s is older than %s" % (neu, bisher))
    os.makedirs(os.path.dirname(os.path.abspath(ziel)), exist_ok=True)
    os.replace(geladen, ziel)
    zusatz_setzen(ziel)
    return neu


def zusatz_setzen(pfad: "str | None") -> None:
    """Wo die geladene Fassung liegt (None = keine); auch nach jedem Laden rufen."""
    global _daten, _zusatz
    with _sperre:
        _daten, _zusatz = None, pfad


def zusatz() -> "str | None":
    return _zusatz


def sha256(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def _dazu(daten: dict, zusatz: dict) -> None:
    for feld in ("repos", "dateien", "vorlagen", "signaturen"):
        daten[feld] = {**zusatz[feld], **daten[feld]}
    for name, regel in zusatz["vorlagen_regeln"].items():
        alt = daten["vorlagen_regeln"].get(name)
        if alt is None or alt.get("gruppen") != regel["gruppen"]:
            # Eine neue Fassung gilt NEBEN der alten -- weggenommen wird nichts.
            daten["vorlagen_regeln"][name if alt is None else name + " " + zusatz["stand"]] = regel


def lade() -> dict:
    """Die Liste samt Zusatz; einmal gelesen, danach aus dem Speicher."""
    global _daten, _zusatz_stand
    with _sperre:
        if _daten is None:
            with open(_DATEI, encoding="utf-8") as f:
                daten = json.load(f)
            _zusatz_stand = ""
            if _zusatz and os.path.isfile(_zusatz):
                try:
                    zusatz = lies(_zusatz)
                except (OSError, ValueError, RecursionError):
                    zusatz = None       # die mitgelieferte gilt; der naechste Lauf laedt neu
                if zusatz is not None and zusatz["stand"] > str(daten.get("stand") or ""):
                    _dazu(daten, zusatz)
                    _zusatz_stand = zusatz["stand"]
            _daten = daten
        return _daten


def stand() -> str:
    """Der neuere der beiden Staende, fuer die Anzeige."""
    return max(str(lade().get("stand") or ""), _zusatz_stand)


def schluessel() -> str:
    """Beide Staende -- aendert sich einer, wird jedes Modell neu geprueft."""
    eigen = str(lade().get("stand") or "")
    return eigen + ("+" + _zusatz_stand if _zusatz_stand else "")


def repo_aus_url(url: str) -> str:
    """
    ``owner/repo`` (klein) aus einer HuggingFace-URL, sonst "". Von einem
    Spiegel (HF_ENDPOINT) nur Dateiadressen: /owner/repo/resolve/...
    """
    try:
        teile = urlparse(str(url or "").strip())
    except ValueError:
        return ""
    stuecke = [s for s in unquote(teile.path).split("/") if s]
    if len(stuecke) < 2 or stuecke[0].lower() in ("datasets", "spaces", "api", "models"):
        return ""
    if (teile.hostname or "").lower() not in HF_HOSTS and (
            not teile.hostname or stuecke[2:3] not in (["resolve"], ["blob"], ["raw"])):
        return ""
    # hf.co/owner/repo:Q4_K_M (Ollama, llama.cpp) und repo@revision.
    repo = ("%s/%s" % (stuecke[0], re.split("[:@]", stuecke[1])[0])).lower()
    return repo if _REPO.fullmatch(repo) else ""


def pruefe_repo(repo: str) -> list:
    repo = str(repo or "").strip().lower()
    quelle = lade()["repos"].get(repo)
    if not quelle:
        return []
    return [Befund("sperrliste_repo", FUND, {"repo": repo, "quelle": quelle})]


def pruefe_hash(sha256: str) -> list:
    sha = str(sha256 or "").strip().lower()
    beschreibung = lade()["dateien"].get(sha) if sha else None
    if not beschreibung:
        return []
    return [Befund("sperrliste_hash", FUND,
                   {"sha256": sha, "quelle": beschreibung})]


def pruefe_vorlage_hash(sha256: str) -> list:
    sha = str(sha256 or "").strip().lower()
    beschreibung = lade()["vorlagen"].get(sha) if sha else None
    if not beschreibung:
        return []
    return [Befund("sperrliste_vorlage", FUND,
                   {"sha256": sha, "quelle": beschreibung})]


def pruefe_vorlage_regeln(text: str) -> list:
    """
    Kombinationsregeln fuer Chat-Vorlagen (aus gguf-radar, 05.12.2026): eine
    Regel trifft, wenn JEDE ihrer Gruppen mindestens ein Wort im Text hat
    (Gross-/Kleinschreibung egal). Einzeln sind die Woerter zu breit --
    erst zusammen beschreiben sie den Angriff.
    """
    klein = str(text or "").lower()
    befunde = []
    for name, regel in (lade().get("vorlagen_regeln") or {}).items():
        gruppen = regel.get("gruppen") or []
        if gruppen and all(any(w in klein for w in g) for g in gruppen):
            befunde.append(Befund("vorlage_regel", FUND,
                                  {"regel": name,
                                   "quelle": regel.get("quelle", "")}))
    return befunde


def vorlage_gutartig(sha256: str) -> bool:
    return str(sha256 or "").strip().lower() in lade()["gutartige_vorlagen"]


def signaturen() -> dict:
    """Schadcode-Marker (Bytes -> Beschreibung) fuer Anhang und Luecken."""
    return {s.encode("utf-8"): b for s, b in lade()["signaturen"].items()}


def pruefe_quelle(url: str, sha256: str = "") -> list:
    """Vor dem Download: Repo aus der URL, Hash aus den Kopfzeilen."""
    return pruefe_repo(repo_aus_url(url)) + pruefe_hash(sha256)
