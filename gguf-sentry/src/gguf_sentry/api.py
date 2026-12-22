"""
gguf_sentry/api.py -- the public interface.

    result = scan("model.gguf")
    if result.blocked:
        print(result.text())

Nothing here loads a model, renders a template or runs anything: files are read
as bytes. A clean result means "nothing known was found", not "safe".
"""
import http.client
import json
import os
import re
import stat
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field

from . import gguf, pickles, pruefungen, rechner, safetensors, sperrliste, tiefe
from .befund import FUND
from .texts import FINDINGS, VALUES

BLOCKLIST_URL = ("https://github.com/Ise-Kaey/Remi-AI-Services/releases/download/"
                 "gguf-sentry-blocklist/blocklist.json")
#: "block": known to be malicious or never legitimate. "warn": unusual, but
#: clean files can look like this too.
BLOCK, WARN = "block", "warn"


class UnsupportedFormat(ValueError):
    """None of the supported formats -- not scanned, and therefore never "clean"."""


class BlockedModel(RuntimeError):
    """Raised by guard(); ``result`` holds the findings."""

    def __init__(self, result: "Result"):
        super().__init__(result.text())
        self.result = result


def _printable(value) -> str:
    """File contents reach terminals and logs through here: no control characters."""
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    return "".join(c if c.isprintable() else "?" for c in text[:300]) or "-"


@dataclass(frozen=True)
class Finding:
    code: str
    level: str
    values: dict = field(default_factory=dict)
    _texts: tuple = field(default=("", ""), repr=False, compare=False)

    def text(self, lang: str = "en") -> str:
        template = self._texts[1 if lang.startswith("de") else 0]
        return template.format(**{k: _printable(v) for k, v in self.values.items()})


@dataclass(frozen=True)
class Result:
    """What was scanned and what was found. ``sha256`` only after a deep scan."""
    target: str
    findings: "tuple[Finding, ...]" = ()
    sha256: str = ""
    #: Only from scan_folder(): why this file could not be read.
    error: str = ""

    @property
    def blocked(self) -> bool:
        return any(f.level == BLOCK for f in self.findings)

    @property
    def clean(self) -> bool:
        return not self.findings and not self.error

    def text(self, lang: str = "en") -> str:
        return "; ".join([_printable(self.error)] * bool(self.error) + [f.text(lang) for f in self.findings])

    def as_dict(self) -> dict:
        d: dict = {"target": self.target, "blocked": self.blocked,
                   "findings": [{"code": f.code, "level": f.level, "text": f.text(), "values": f.values}
                                for f in self.findings]}
        if self.sha256:
            d["sha256"] = self.sha256
        if self.error:
            d["error"] = self.error
        return d


def _result(target: str, found: list, sha256: str = "") -> Result:
    findings = []
    for b in found:
        code, en, de = FINDINGS[b.code]
        names = {**VALUES, "schluessel": "key"} if code == "trojan_registry_key" else VALUES
        findings.append(Finding(code, BLOCK if b.stufe == FUND else WARN,
                                {names.get(k, k): "script" if v == "Skript" else v
                                 for k, v in b.werte.items()}, (en, de)))
    return Result(target, tuple(findings), sha256)


def default_blocklist_path() -> str:
    """Where update_blocklist() keeps the downloaded list (GGUF_SENTRY_HOME overrides it)."""
    home = os.environ.get("GGUF_SENTRY_HOME")
    if not home:
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        elif sys.platform == "darwin":
            base = os.path.expanduser("~/Library/Caches")
        else:
            base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        home = os.path.join(base, "gguf-sentry")
    return os.path.join(home, "blocklist.json")


def _use_downloaded_list() -> None:
    if sperrliste.zusatz() is None:
        sperrliste.zusatz_setzen(default_blocklist_path())


def blocklist_date() -> str:
    """Date of the block list in use (YYYY-MM-DD)."""
    _use_downloaded_list()
    return sperrliste.stand()


def update_blocklist(url: str = BLOCKLIST_URL, path: "str | None" = None, timeout: float = 20,
                     max_age: float = 0) -> "str | None":
    """
    Download the current block list; its date, or None if it has not changed.
    It only ever adds to the list shipped with the package. Raises OSError or
    ValueError and keeps the previous list if anything is wrong with it.

    With ``max_age`` (seconds) you can call this before every scan: it goes
    online only if the last look is older, and after a failure it waits an hour.
    """
    path = path or default_blocklist_path()
    sperrliste.zusatz_setzen(path)          # what is there counts, even without a network
    if not max_age:
        return _download_blocklist(url, path, timeout)
    looked = path + ".checked"
    now = time.time()
    try:
        fresh = 0 <= now - os.path.getmtime(looked) < max_age
    except OSError:
        fresh = False
    if fresh:
        return None
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(looked, "w", encoding="utf-8"):
        pass
    retry = now - max(0, max_age - 3600)
    os.utime(looked, (retry, retry))        # stays like this if the download fails
    stand = _download_blocklist(url, path, timeout)
    os.utime(looked, (now, now))
    return stand


def _download_blocklist(url: str, path: str, timeout: float) -> "str | None":

    def get(address: str, limit: int) -> bytes:
        try:
            with urllib.request.urlopen(address, timeout=timeout) as answer:
                return answer.read(limit)
        except http.client.HTTPException as e:
            raise OSError("%s: %s" % (address, e)) from e

    expected = (get(url + ".sha256", 200).decode("ascii", "replace").split() or [""])[0].lower()
    try:
        with open(path, "rb") as f:
            if sperrliste.sha256(f.read()) == expected:
                return None
    except OSError:
        pass
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    handle, new = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(get(url, sperrliste.MAX_BYTES + 1))
        os.chmod(new, 0o644)        # mkstemp: only the owner; a service may read it too
        return sperrliste.uebernehmen(new, expected, path)
    finally:
        if os.path.exists(new):
            os.remove(new)


def _is_gguf(path: str) -> bool:
    """Unlike gguf.ist_gguf() this raises: unreadable must not look like "no model"."""
    with open(path, "rb") as f:
        return f.read(4) == gguf.SIGNATUR


def _checked(path: str, found: list, sha256: str = "") -> Result:
    result = _result(path, found, sha256)
    if not result.blocked and any(f.code == "onnx_unreadable" for f in result.findings):
        raise UnsupportedFormat("%s: %s" % (path, result.text()))
    return result


def scan(path: "str | os.PathLike[str]", deep: bool = False, sha256: str = "", progress=None) -> Result:
    """
    Scan one GGUF, ONNX, safetensors or PyTorch/pickle file. The format is
    recognised by content, not only by the file name.

    The quick scan reads the header, the gaps and the end of the file and takes
    well under a second. ``deep=True`` reads all of it, compares its SHA-256 with
    the block list and goes through the quantised weights; ``progress(read, total)`` is called
    meanwhile. ``sha256`` is a checksum you already know: the quick scan looks it
    up, the deep scan also compares the file with it.

    One file means one file: a split model (-00001-of-00003.gguf) needs guard()
    or scan_folder(). Raises OSError if the file cannot be read and
    UnsupportedFormat if it is in none of these formats.
    """
    _use_downloaded_list()
    path = os.fspath(path)
    is_gguf = _is_gguf(path)
    is_onnx = not is_gguf and path.lower().endswith(".onnx")
    # Always both: one file can be valid in two formats.
    others = [b for b in (pickles.befunde(path), safetensors.befunde(path)) if b is not None]
    if not is_gguf and not is_onnx and not others:
        raise UnsupportedFormat("%s: not a readable GGUF, ONNX, safetensors or PyTorch/pickle file" % path)
    digest = ""
    if deep:
        found, digest = tiefe.tief(path, progress, sha256)
    else:
        found = pruefungen.schnell(path, sha256)
        if is_onnx:
            found += tiefe.onnx_befunde(path)
    return _checked(path, sum(others, found), digest)


def _stops(finding: Finding, trusted) -> bool:
    """Pickle runs while loading, so there "unknown" is reason enough."""
    if finding.code == "pickle_foreign_code":
        return finding.values["package"] not in trusted
    return finding.level == BLOCK or finding.code == "pickle_not_fully_checked"


def guard(path: "str | os.PathLike[str]", deep: bool = False, sha256: str = "", trusted=()) -> str:
    """
    The path if nothing blocks it, else BlockedModel. For the line before
    loading. Checks every part of a split GGUF model that is there; warnings do
    not stop it, use scan() to see them.

    PyTorch/pickle files run code while loading, so there guard() also stops at
    code from packages that are not in ``trusted`` (package names, for example
    ["ultralytics"]) and at anything that could not be read.
    """
    path = os.fspath(path)
    trusted = (trusted,) if isinstance(trusted, str) else tuple(trusted)
    for part in gguf.teile(path):
        result = scan(part, deep, sha256 if part == path else "")
        if any(_stops(f, trusted) for f in result.findings):
            raise BlockedModel(result)
    return path


#: In a folder these are always reported, readable or not. Everything else is
#: recognised by content; .bin is too common a name for other things.
_MODEL_NAMES = (".gguf", ".onnx", ".safetensors", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".joblib",
                ".pth.tar")


def _maybe_model(path: str) -> bool:
    """A cheap look at the first bytes; scan() decides."""
    with open(path, "rb") as f:
        head = f.read(9)
    return (head[:4] in (gguf.SIGNATUR, b"PK\x03\x04") or pickles.ist_anfang(head) or head[8:] == b"{"
            or path.lower().endswith(".bin"))


def scan_folder(folder: "str | os.PathLike[str]", deep: bool = False):
    """
    Yield a Result for every model file below ``folder``. Files without a known
    ending are recognised by content, for example the unnamed blobs of Ollama. A
    file or subfolder that cannot be read yields a Result with ``error``. Linked
    folders are followed, each folder once.
    """
    folder = os.fspath(folder)
    if not os.path.isdir(folder):
        raise NotADirectoryError(folder)
    unreadable: "list[OSError]" = []
    seen = set()
    for base, folders, names in os.walk(folder, onerror=unreadable.append, followlinks=True):
        real = os.path.realpath(base)
        if real in seen:
            folders.clear()
            continue
        seen.add(real)
        folders.sort()
        for name in sorted(names):
            path = os.path.join(base, name)
            model = name.lower().endswith(_MODEL_NAMES)
            try:
                if not stat.S_ISREG(os.stat(path).st_mode):     # a pipe would block forever
                    continue
                if model or _maybe_model(path):
                    try:
                        yield scan(path, deep)
                    except UnsupportedFormat:
                        if model:
                            raise
            except FileNotFoundError as e:                      # a dead link
                if model:
                    yield failed(path, e)
            except Exception as e:  # noqa: BLE001 -- one broken file must not hide the others
                yield failed(path, e)
    for e in unreadable:
        yield failed(str(e.filename or folder), e)


def failed(path: str, error: BaseException) -> Result:
    return Result(path, error="%s: %s" % (type(error).__name__, error))


def _hub_url(text: str) -> str:
    """Accept owner/repo, owner/repo:tag and addresses without https://."""
    text = text.strip()
    if "://" in text:
        return text
    short = re.fullmatch(r"([\w.-]+)/[\w.-]+(?:[:@][\w.-]+)?", text)
    if short and short[1].lower() not in sperrliste.HF_HOSTS:
        return "https://huggingface.co/" + text
    return "https://" + text


def check_source(url: str, sha256: str = "") -> Result:
    """
    Before a download: is the Hugging Face repo or the checksum on the block
    list? Raises ValueError if there is nothing to look up, because the address
    names no Hugging Face model and there is no checksum.
    """
    _use_downloaded_list()
    address = _hub_url(url)
    if not sperrliste.repo_aus_url(address) and not sha256:
        raise ValueError("not a Hugging Face model: %.200s" % url)
    return _result(url, sperrliste.pruefe_quelle(address, sha256))


def check_template(template: str, name: str = "chat_template") -> Result:
    """A chat template as text, for example from tokenizer_config.json."""
    _use_downloaded_list()
    return _result(name, pruefungen.pruefe_vorlage(name, template))


def check_computer() -> Result:
    """Traces of the ollie trojan that was spread through GGUF files. Read only."""
    _use_downloaded_list()
    return _result("computer", rechner.pruefen())


def as_json(results) -> str:
    return json.dumps([r.as_dict() for r in results], indent=2)
