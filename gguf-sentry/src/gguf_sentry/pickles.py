"""
gguf_sentry/pickles.py -- was eine PyTorch- oder Pickle-Datei beim Laden aufruft.

Ein Pickle ist ein kleines Programm: es holt sich Funktionen beim Namen und ruft
sie auf. Wer es laedt, fuehrt es aus. Hier wird es nur gelesen: ein Laeufer geht
die Befehle durch, fuehrt Stapel und Gedaechtnis mit und sammelt die Namen.

Drei Stufen (``stufe``):

    erlaubt     was PyTorch im sicheren Modus (weights_only) selbst zulaesst,
                dazu wenige harmlose Bordmittel -- kein Befund
    gefaehrlich alle uebrigen Bordmittel von Python und bekannte Ausbrueche in
                Paketen -- Fund. Eine Verbotsliste einzelner Funktionen liefe
                jedem neuen Trick hinterher (CVE-2025-10157: asyncio.unix_events)
    fremd       Code aus einem anderen Paket -- auffaellig, mit Namen

Der Laeufer darf nie strenger sein als der echte Unpickler: wo er abbricht,
muss auch der abbrechen, sonst versteckt sich Code hinter der Abbruchstelle.
Was sich nicht lesen laesst, steht im Ergebnis (``pickle_offen``).

Namen nach torch/_weights_only_unpickler.py, Ausbrueche nach picklescan
(NOTICE.md).
"""
import builtins
import codecs
import io
import itertools
import mmap
import os
import pickletools
import re
import struct
import sys
import tarfile
import zlib
from _compat_pickle import IMPORT_MAPPING, NAME_MAPPING

from .befund import AUFFAELLIG, FUND, Befund

ENDUNGEN = (".pt", ".pth", ".ckpt", ".bin", ".pkl", ".pickle", ".joblib", ".pth.tar")

#: Budgets je Datei. Ein Modell mit tausend Tensoren braucht um 100.000 Befehle.
MAX_OPCODES = 10_000_000
MAX_ENTPACKT = 128 * 2 ** 20
MAX_EINTRAEGE = 200_000
MAX_TARKOPF = 4 << 20           # Langnamen und pax-Koepfe eines Archivs: tarfile haelt sie im Speicher
MAX_NAMEN = 10_000
MAX_PAKETE = 50
#: Laengere Zeichenketten gelten als berechneter Name.
MAX_NAME = 1000

#: Kein lesbarer Name, aber auch nie ein echtes Modell: Funde.
BERECHNET = ("", "(computed name)")
ZERSCHNITTEN = ("", "(code hidden by a broken frame)")
DUENN = ("", "(code hidden in a sparse tar entry)")
ZU_VIEL = ("", "(padding that hides code)")

#: Fest statt nur sys.stdlib_module_names: die Datei laedt spaeter vielleicht ein
#: anderes Python. Dazu, was mit Python kommt und nie in ein Modell gehoert.
BORDMITTEL = frozenset("""
__future__ _abc _aix_support _android_support _apple_support _ast _asyncio _bisect _blake2 _bootlocale _bootsubprocess
_bz2 _codecs _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr _codecs_tw _collections _collections_abc
_colorize _compat_pickle _compression _contextvars _crypt _csv _ctypes _curses _curses_panel _datetime _dbm _decimal
_elementtree _frozen_importlib _frozen_importlib_external _functools _gdbm _hashlib _heapq _hmac _imp _interpchannels
_interpqueues _interpreters _io _ios_support _json _locale _lsprof _lzma _markupbase _md5 _msi _multibytecodec
_multiprocessing _opcode _opcode_metadata _operator _osx_support _overlapped _pickle _posixshmem _posixsubprocess
_py_abc _py_warnings _pydatetime _pydecimal _pyio _pylong _pyrepl _queue _random _remote_debugging _scproxy _sha1 _sha2
_sha256 _sha3 _sha512 _signal _sitebuiltins _socket _sqlite3 _sre _ssl _stat _statistics _string _strptime _struct
_suggestions _symtable _sysconfig _thread _threading_local _tkinter _tokenize _tracemalloc _types _typing _uuid
_warnings _weakref _weakrefset _winapi _wmi _zoneinfo _zstd
abc aifc annotationlib antigravity argparse array ast asynchat asyncio asyncore atexit audioop base64 bdb binascii
binhex bisect builtins bz2 cProfile calendar cgi cgitb chunk cmath cmd code codecs codeop collections colorsys
compileall compression concurrent configparser contextlib contextvars copy copyreg crypt csv ctypes curses dataclasses
datetime dbm decimal difflib dis distutils doctest email encodings ensurepip enum errno faulthandler fcntl filecmp
fileinput fnmatch formatter fractions ftplib functools gc genericpath getopt getpass gettext glob graphlib grp gzip
hashlib heapq hmac html http idlelib imaplib imghdr imp importlib inspect io ipaddress itertools json keyword lib2to3
linecache locale logging lzma mailbox mailcap marshal math mimetypes mmap modulefinder msilib msvcrt multiprocessing
netrc nis nntplib nt ntpath nturl2path numbers opcode operator optparse os ossaudiodev parser pathlib pdb pickle
pickletools pipes pkgutil platform plistlib poplib posix posixpath pprint profile pstats pty pwd py_compile pyclbr pydoc
pydoc_data pyexpat queue quopri random re readline reprlib resource rlcompleter runpy sched secrets select selectors
shelve shlex shutil signal site smtpd smtplib sndhdr socket socketserver spwd sqlite3 sre_compile sre_constants
sre_parse ssl stat statistics string stringprep struct subprocess sunau symbol symtable sys sysconfig syslog tabnanny
tarfile telnetlib tempfile termios test textwrap this threading time timeit tkinter token tokenize tomllib trace
traceback tracemalloc tty turtle turtledemo types typing unicodedata unittest urllib uu uuid venv warnings wave weakref
webbrowser winreg winsound wsgiref xdrlib xml xmlrpc zipapp zipfile zipimport zlib zoneinfo
_distutils_hack pip pkg_resources setuptools wheel
""".split()) | getattr(sys, "stdlib_module_names", frozenset())

#: Genau diese Namen, sonst nichts aus den Bordmitteln. functools.partial ruft
#: nur auf, was selbst als Name in der Datei steht und dort gemeldet wird.
_ERLAUBT = frozenset("""
collections.OrderedDict collections.Counter collections.defaultdict collections.deque
_codecs.encode builtins.bytearray builtins.set builtins.complex builtins.frozenset builtins.list builtins.dict
builtins.tuple builtins.int builtins.float builtins.str builtins.bytes builtins.bool builtins.object builtins.slice
builtins.range copyreg._reconstructor copyreg.__newobj__ copyreg.__newobj_ex__ functools.partial re._compile
array._array_reconstructor argparse.Namespace types.SimpleNamespace typing.Any uuid.UUID decimal.Decimal
fractions.Fraction datetime.datetime datetime.date datetime.time datetime.timedelta datetime.timezone
torch.nn.parameter.Parameter torch.serialization._get_layout torch.Size torch.Tensor torch.device
torch.storage.TypedStorage torch.storage.UntypedStorage torch.storage._LegacyStorage
torch.per_tensor_affine torch.per_tensor_symmetric torch.per_channel_affine torch.per_channel_symmetric
torch.per_channel_affine_float_qparams torch._tensor._rebuild_from_type_v2
array.array builtins.Ellipsis builtins.NotImplemented collections.ChainMap collections.UserDict logging.getLogger
random.Random time.struct_time types.GenericAlias
""".split()) | frozenset("builtins." + n for n, w in vars(builtins).items()
                        if isinstance(w, type) and issubclass(w, BaseException))
_ERLAUBT_MUSTER = re.compile(
    # Rechnen, vergleichen, Typangaben; attrgetter, methodcaller und call bleiben Funde.
    r"math\.[a-z]\w*|_?operator\.(?:add|sub|mul|matmul|truediv|floordiv|mod|pow|neg|pos|abs|invert|index|and_|or_|xor"
    r"|not_|truth|eq|ne|lt|le|gt|ge|contains|getitem|itemgetter)"
    r"|typing\.(?:Any|Union|Optional|Literal|Callable|Tuple|List|Dict|Set|FrozenSet|Type|Sequence|Mapping"
    r"|MutableMapping|Iterable|Iterator|Generic|ClassVar|Final|Annotated|OrderedDict|DefaultDict|Counter|Deque)|"
    r"pathlib\.(?:_local\.)?(?:Pure)?(?:Posix|Windows)?Path"
    r"|torch\.(?:cuda\.|sparse\.|cuda\.sparse\.)?(?:Byte|Char|Short|Int|Long|Half|Float|Double|BFloat16|Bool"
    r"|ComplexFloat|ComplexDouble|QInt8|QUInt8|QInt32|QUInt4x2|QUInt2x4|Typed|Untyped)(?:Storage|Tensor)"
    r"|torch\.(?:u?int(?:[1-8]|16|32|64)|float(?:16|32|64)|bfloat16|bool|complex(?:32|64|128)|float8_e\w+|float4_e\w+"
    r"|q(?:u?int8|int32|uint4x2|uint2x4))"
    r"|torch\._utils\._rebuild_(?:parameter|parameter_with_state|qtensor|tensor|tensor_v2|tensor_v3|sparse_tensor"
    r"|meta_tensor_no_storage|wrapper_subclass|device_tensor_from_numpy|device_tensor_from_cpu_tensor)"
    r"|torch\.jit\._pickle\.(?:build_(?:intlist|tensorlist|doublelist|boollist|tensor_from_id)|restore_type_tag)")

#: Bekannte Wege aus Paketen heraus; gilt auch fuer alles darunter.
_AUSBRUCH = tuple("""
torch.load torch.serialization.load torch.serialization._load torch.serialization._legacy_load
torch.storage._load_from_bytes torch.hub torch.jit.load torch.jit.unsupported_tensor_ops torch.package torch.ops
torch.classes torch._ops torch._classes torch._dynamo torch._inductor torch.fx.experimental.symbolic_shapes
torch.fx.graph_module.reduce_graph_module torch.fx.graph_module.reduce_package_graph_module
torch.fx.graph_module._forward_from_src torch.fx.graph_module._exec_with_source torch.testing torch.utils.benchmark
torch.utils._config_module torch.utils.bottleneck torch.utils.collect_env torch.utils.cpp_extension
torch.utils.model_zoo torch.utils.data.datapipes torch.distributed.rpc torch.distributed.run
torch.distributed.launch torch.distributed.elastic
numpy.f2py numpy.testing numpy.distutils numpy.ctypeslib numpy.load numpy.lib.npyio numpy.save numpy.savez
numpy.savez_compressed numpy.savetxt numpy.memmap torch.save torch.serialization.save fsspec
aiohttp cloudpickle dill requests httpx urllib3 IPython pandas.eval pandas.read_pickle pandas.io.pickle joblib.load
joblib.numpy_pickle.load six future past jinja2 mako numexpr sympy.sympify sympy.core.sympify sympy.parsing
sympy.S sympy.core.singleton sympy.lambdify sympy.utilities.lambdify yaml.load yaml.unsafe_load yaml.full_load
""".split())
_AUSBRUCH_MUSTER = re.compile(r"(?:^|\.)(?:%s)(?:\.|$)" % "|".join(
    re.escape(a) + ("" if "." in a else r"(?=\.)") for a in _AUSBRUCH))
#: Die Huelle von torch.compile, in jedem so gespeicherten Modell.
_DOCH_FREMD = frozenset(["torch._dynamo.eval_frame.OptimizedModule"])
#: Harmlos nur in genau einer Form (``Lauf._sonder``), sonst ein Fund: Protokoll 2
#: speichert Klasse.methode als getattr(Klasse, "methode"), pickle.dump einen
#: Tensor als Bytes, die torch.load dann noch einmal laedt.
_GETATTR, _TYPE, _INNEN = _SONDER = (
    ("builtins", "getattr"), ("builtins", "type"), ("torch.storage", "_load_from_bytes"))
#: Solche Namen fuehren aus, was man ihnen gibt -- in welchem Paket auch immer.
_RUFE = frozenset("eval exec execfile system popen Popen check_output check_call getoutput import_module run_module "
                  "run_path runstring execWrapper load_library exec_".split())


def _uebersetzt(modul: str, name: str) -> tuple:
    """Python-2-Namen wie im Unpickler: __builtin__ -> builtins, commands -> subprocess."""
    if (modul, name) in NAME_MAPPING:
        return NAME_MAPPING[(modul, name)]
    return IMPORT_MAPPING.get(modul, modul), name


def stufe(modul: str, name: str) -> str:
    """"" (erlaubt), FUND oder AUFFAELLIG fuer das, was ``modul.name`` waere."""
    modul, name = _uebersetzt(modul, name)
    voll = modul + "." + name
    if voll in _ERLAUBT or _ERLAUBT_MUSTER.fullmatch(voll):
        return ""
    # Ab Protokoll 4 folgt der Unpickler Punkten im Namen: ("foo", "os.system")
    # nimmt das os, das foo importiert hat.
    teile = name.split(".")
    if (modul.split(".")[0] in BORDMITTEL or not BORDMITTEL.isdisjoint(teile[:-1])
            or any(t.startswith("__") and t.endswith("__") for t in teile)
            or teile[-1] in _RUFE):
        return FUND
    if voll in _DOCH_FREMD:
        return AUFFAELLIG
    return FUND if _AUSBRUCH_MUSTER.match(voll) or _AUSBRUCH_MUSTER.search(name) else AUFFAELLIG


class _Global(tuple):
    """(modul, name) auf dem Stapel."""


class _Roh(tuple):
    """(von, bis) einer Bytefolge auf dem Stapel."""


#: None auf dem Stapel; ein echtes None heisst dort "unbekannt".
_KEINS = object()


class _TarKopfZuGross(tarfile.ReadError):
    pass


class _TarInfo(tarfile.TarInfo):
    def _proc_member(self, archiv):
        if self.type in (tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK,
                         tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE):
            summe = getattr(archiv, "koepfe", 0) + self.size
            if summe > MAX_TARKOPF:
                raise _TarKopfZuGross
            setattr(archiv, "koepfe", summe)
        return getattr(super(), "_proc_member")(archiv)


class PickleFehler(Exception):
    """Hier kaeme auch der Unpickler nicht weiter, oder ein Budget ist verbraucht."""


def _befehle() -> dict:
    """Opcode -> (Name, Laenge oder Art der Laenge, vom Stapel, bis zur Marke, auf den Stapel)."""
    tafel = {}
    for op in pickletools.opcodes:
        marke = pickletools.markobject in op.stack_before
        vor = op.stack_before.index(pickletools.markobject) if marke else len(op.stack_before)
        tafel[ord(op.code)] = (op.name, op.arg.n if op.arg else 0, vor, marke, len(op.stack_after))
    return tafel


_BEFEHLE = _befehle()
#: Art der Laenge -> (Bytes der Laengenangabe, Format), wie in pickletools.
_LAENGEN = {pickletools.TAKEN_FROM_ARGUMENT1: (1, "<B"), pickletools.TAKEN_FROM_ARGUMENT4: (4, "<i"),
            pickletools.TAKEN_FROM_ARGUMENT4U: (4, "<I"), pickletools.TAKEN_FROM_ARGUMENT8U: (8, "<Q")}
_TEXTE = {"SHORT_BINUNICODE": "utf-8", "BINUNICODE": "utf-8", "BINUNICODE8": "utf-8", "UNICODE": "raw-unicode-escape",
          "BINSTRING": "latin-1", "SHORT_BINSTRING": "latin-1", "STRING": ""}
_BYTES = ("SHORT_BINBYTES", "BINBYTES", "BINBYTES8", "BYTEARRAY8")
_ABLEGEN = {"PUT": "", "BINPUT": "<B", "LONG_BINPUT": "<I"}
_HOLEN = {"GET": "", "BINGET": "<B", "LONG_BINGET": "<I"}
#: Der erste Wert im alten Format von torch.save; danach vier Pickles und Rohdaten.
_TORCH_ALT = b"\x8a\nl\xfc\x9cF\xf9 j\xa8P\x19"


def _text(roh: bytes, art: str) -> "str | None":
    try:
        if art:
            return roh.decode(art, "surrogatepass" if art == "utf-8" else "strict")
        return codecs.escape_decode(roh.strip()[1:-1])[0].decode("latin-1")     # type: ignore[attr-defined]
    except ValueError:
        return None


def _namensteil(d, von: int, bis: int) -> "str | None":
    if bis - von > MAX_NAME:
        return None
    text = _text(d[von:bis], "utf-8")
    if text is None:
        raise PickleFehler("name is not UTF-8")
    return text


def _nummer(roh: bytes, art: str):
    """Als Text zaehlt sie nur bis zum Null-Byte, wie im C-Unpickler."""
    try:
        return struct.unpack(art, roh)[0] if art else int(roh.split(b"\0")[0])
    except ValueError:
        return roh


def _zeile(d, von: int, ende: int) -> int:
    """Ende der Zeile; ohne Zeilenende nimmt der Unpickler den Rest."""
    bis = d.find(b"\n", von, ende)
    return ende if bis < 0 else bis


class Lauf:
    """Alle Pickles einer Datei: ``namen`` und was offen blieb."""

    def __init__(self, groesse: int = 0):
        self.namen: "dict[tuple, str]" = {}     # (modul, name) -> Stufe
        self.streng = False                     # sicher von torch.save, nichts Zufaelliges
        self.tiefe = 0
        self.innen = 2 * max(groesse, MAX_ENTPACKT)
        self.gruende: "list[str]" = []
        self.befehle = MAX_OPCODES
        self.bytes = MAX_ENTPACKT

    def _offen(self, grund: str) -> None:
        if len(self.gruende) < 20 and grund not in self.gruende:
            self.gruende.append(grund)

    def _name(self, modul, name) -> None:
        ganz = (modul, name) if isinstance(modul, str) and isinstance(name, str) else BERECHNET
        if ganz not in self.namen:
            if len(self.namen) >= MAX_NAMEN:
                ganz = ZU_VIEL
            self.namen[ganz] = stufe(*ganz) if ganz[0] else FUND

    def _global(self, modul, name) -> "_Global | None":
        if not isinstance(modul, str) or not isinstance(name, str) or len(name) > MAX_NAME:
            return self._name(*BERECHNET)
        g = _Global(_uebersetzt(modul, name))
        if g not in _SONDER:
            self._name(modul, name)
        return g

    def _sonder(self, was, werte, d, gelesen: set) -> "_Global | None":
        """``was(*werte)`` in der harmlosen Form; alles andere ist ein Fund."""
        werte = werte if type(werte) is tuple else ()
        erster = werte[0] if werte else None
        if was == _GETATTR and len(werte) == 2 and type(erster) is _Global and erster not in _SONDER \
                and isinstance(werte[1], str):
            return self._global(erster[0], erster[1] + "." + werte[1])
        if was == _TYPE and len(werte) == 1 and (
                erster is _KEINS or type(erster) is _Global
                and erster in (("builtins", "Ellipsis"), ("builtins", "NotImplemented"))):
            return None
        if was == _INNEN and len(werte) == 1 and type(erster) is _Roh and self.tiefe < 4:
            if erster not in gelesen:
                gelesen.add(erster)
                self._innen(d, *erster)
            return None
        return self._name(*was)

    def _innen(self, d, von: int, bis: int) -> None:
        self.innen -= bis - von
        if self.innen < 0:
            return self._name(*ZU_VIEL)
        daten, streng = bytes(d[von:bis]), self.streng
        self.tiefe, self.streng = self.tiefe + 1, False
        if not daten or not self.datei(daten, io.BytesIO(daten), True):
            self._offen("a tensor inside the pickle cannot be read")
        self.tiefe, self.streng = self.tiefe - 1, streng

    def _fund(self) -> bool:
        return FUND in self.namen.values()

    def lies(self, d, pos: int, ende: int) -> int:
        """Ein Pickle von ``pos`` bis zum Schlussbefehl; die Position danach."""
        stapel: list = []
        marken: "list[int]" = []
        merke: dict = {}
        rahmen = 0
        sonder, gelesen, teile = False, set(), []

        def oben(anzahl=1):
            if len(stapel) - anzahl < (marken[-1] if marken else 0):
                raise PickleFehler("stack underflow")

        while pos < ende:
            befehl = _BEFEHLE.get(d[pos])
            if befehl is None:
                raise PickleFehler("unknown instruction 0x%02x" % d[pos])
            self.befehle -= 1
            if self.befehle < 0:
                if self.streng:
                    self._name(*ZU_VIEL)
                raise PickleFehler("too many instructions")
            was, laenge, vor, marke, nach = befehl
            start, von = pos, pos + 1
            if laenge >= 0:
                pos = bis = von + laenge
            elif laenge == pickletools.UP_TO_NEWLINE:
                bis = _zeile(d, von, ende)
                pos = bis + 1
            else:
                n, art = _LAENGEN[laenge]
                if von + n > ende:
                    raise PickleFehler("ends in the middle of an instruction")
                menge = struct.unpack(art, d[von:von + n])[0]
                von += n
                pos = bis = von + menge
                if menge < 0:
                    raise PickleFehler("negative length")
            if bis > ende:
                raise PickleFehler("ends in the middle of an instruction")

            if was in ("GLOBAL", "INST"):
                zweite = min(pos, ende)
                pos = _zeile(d, zweite, ende) + 1
                teile = [_namensteil(d, a, b) for a, b in ((von, bis), (zweite, pos - 1))]
                if was == "INST":
                    self._name(*teile)
            # Schneidet ein Rahmen einen Befehl durch, wirft der C-Unpickler beim Lesen
            # aus einer Datei den Rest des Rahmens weg und liest dahinter anderen Code.
            # Nach einem Schluss vor dem Rahmenende faengt das naechste Laden dahinter an.
            if start < rahmen < pos or was in ("FRAME", "STOP") and pos < rahmen:
                self._name(*ZERSCHNITTEN)
            if was == "FRAME":
                rahmen = pos + struct.unpack("<Q", d[von:bis])[0]
                continue
            if was == "MARK":
                marken.append(len(stapel))
                continue
            if was == "POP" and marken and marken[-1] == len(stapel):
                marken.pop()
                continue
            if was == "STOP":
                oben()
                if type(stapel[-1]) is _Global and stapel[-1] in _SONDER:
                    self._name(*stapel[-1])
                return pos
            if was == "GLOBAL":
                stapel.append(self._global(*teile))
                sonder = sonder or stapel[-1] in _SONDER
                continue
            if was in _BYTES:
                stapel.append(_Roh((von, bis)))
                continue
            if was == "NONE":
                stapel.append(_KEINS)
                continue
            if was == "REDUCE":
                oben(2)
                ruf, werte = stapel[-2:]
                if type(ruf) is _Global and ruf in _SONDER:
                    stapel[-2:] = [self._sonder(ruf, werte, d, gelesen)]
                    continue
            if was in _TEXTE:
                stapel.append(_text(d[von:bis], _TEXTE[was]) if bis - von <= MAX_NAME else None)
                continue
            if was in _HOLEN:
                stapel.append(merke.get(_nummer(d[von:bis], _HOLEN[was])))
                continue
            if was in _ABLEGEN or was in ("MEMOIZE", "DUP"):
                oben()
                if was == "DUP":
                    stapel.append(stapel[-1])
                else:
                    merke[len(merke) if was == "MEMOIZE" else _nummer(d[von:bis], _ABLEGEN[was])] = stapel[-1]
                continue
            neu = None
            if was == "STACK_GLOBAL":
                oben(2)
                neu = self._global(*stapel[-2:])
            elif was in ("EXT1", "EXT2", "EXT4"):
                self._offen("uses the extension registry")
            if marke:
                if not marken:
                    raise PickleFehler("no mark on the stack")
                ab = marken.pop()
            else:
                ab = len(stapel)
            if vor:
                ab -= vor
                if ab < (marken[-1] if marken else 0):
                    raise PickleFehler("stack underflow")
            if sonder and was != "POP":
                for x in stapel[ab:]:
                    if type(x) is _Global and x in _SONDER:
                        self._name(*x)
            if was in ("TUPLE", "TUPLE1", "TUPLE2") and len(stapel) - ab < 3:
                neu = tuple(stapel[ab:])
            del stapel[ab:]
            if nach:
                stapel += [neu] * nach
                sonder = sonder or neu in _SONDER
        raise PickleFehler("ends without a stop instruction")

    def _versuch(self, d, pos: int, ende: int) -> tuple:
        """
        Dort steht vielleicht kein Pickle. Dann zaehlt nur ein Fund: Zufall
        ergibt leicht einen Paketnamen, aber kein os.system.
        """
        vorher, gruende = len(self.namen), list(self.gruende)
        try:
            return self.lies(d, pos, ende), ""
        except PickleFehler as e:
            self.gruende = gruende
            for k in list(itertools.islice(reversed(self.namen), len(self.namen) - vorher)):
                if self.namen[k] != FUND or not k[0]:
                    del self.namen[k]
            return -1, str(e)

    def folge(self, d, pos: int, ende: int) -> bool:
        """Alle Pickles hintereinander. False, wenn schon das erste nicht bis zum Schluss geht."""
        anfang, nr, alt, streng = pos, 0, False, self.streng
        while pos < ende:
            if nr == 0 or alt:
                try:
                    pos = self.lies(d, pos, ende)
                except PickleFehler as e:
                    self._offen(str(e))
                    self.streng = streng
                    return nr > 0
                if nr == 0:
                    alt = _TORCH_ALT in d[anfang:min(pos, anfang + 64)]
                    self.streng = streng or alt
            else:
                neu, grund = self._versuch(d, pos, ende)
                if neu < 0:
                    self._offen("%d bytes after the end of the pickle" % (ende - pos))
                    break
                pos = neu
            nr += 1
            if alt and nr == 5:         # der Rest sind Gewichte
                break
        self.streng = streng
        return nr > 0

    # -- ZIP ------------------------------------------------------------------

    def _entpackt(self, d, von: int, bis: int) -> bytes:
        """Deflate mit Budget; bei einem Fehler, was bis dahin herauskam."""
        aus, z = bytearray(), zlib.decompressobj(-15)
        try:
            while von < bis and not z.eof:
                stueck = d[von:min(von + 65536, bis)]
                von += len(stueck)
                while stueck and not z.eof:
                    neu = z.decompress(stueck, 2 ** 20)
                    stueck = z.unconsumed_tail
                    self.bytes -= len(neu)
                    aus += neu
                    if self.bytes < 0:
                        self._offen("unpacks to too much data")
                        return bytes(aus)
            aus += z.flush()
        except zlib.error:
            self._offen("damaged ZIP entry")
        return bytes(aus)

    def zip(self, d, erwartet: bool) -> bool:
        eintraege = _verzeichnis(d)
        kaputt = not eintraege
        if kaputt:
            eintraege = _lokale_koepfe(d)
        if not erwartet and not any(e[0].endswith(b"data.pkl") for e in eintraege):
            return False
        gelesen, self.streng = False, True
        # Benanntes zuerst: ein leeres Budget soll nicht data.pkl treffen.
        for name, methode, zeichen, gepackt, roh, ort in sorted(eintraege, key=lambda e: not e[0].endswith(_PKL)):
            benannt = name.endswith(_PKL)
            if name == _ZU_VIELE or benannt and (self.bytes < 0 or self.befehle < 0):
                self._name(*ZU_VIEL)
                return True
            if self.bytes < 0:
                self._offen("unpacks to too much data")
                break
            if zeichen & 1 or methode not in (0, 8) or d[ort:ort + 4] != b"PK\x03\x04" or ort + 30 > len(d):
                if benannt:
                    gelesen = True
                    self._offen("a ZIP entry cannot be unpacked")
                continue
            von = ort + 30 + sum(struct.unpack("<HH", d[ort + 26:ort + 30]))
            # Ohne Verzeichnis steht die Groesse oft nicht fest.
            bis = len(d) if kaputt else min(len(d), von + (max(gepackt, roh) if methode == 0 else gepackt))
            if methode == 8 and not benannt and not ist_anfang(_vorschau(d[von:min(bis, von + 1024)])):
                continue
            daten, a, b = (d, von, bis) if methode == 0 else (self._entpackt(d, von, bis), 0, -1)
            b = len(daten) if b < 0 else b
            if benannt and self.bytes < 0:
                self._name(*ZU_VIEL)
            if benannt:
                gelesen = True
                if kaputt:              # dahinter steht der naechste Eintrag
                    b = self._eines(daten, a, b)
                else:
                    self.folge(daten, a, b)
            elif ist_anfang(daten[a:a + 2]):
                # Gewichte fangen auch einmal mit 80 02 an.
                gelesen = self._versuch(daten, a, b)[0] >= 0 or gelesen or self._fund()
        if kaputt and gelesen:
            self._offen("damaged ZIP archive")
        return gelesen

    def _eines(self, d, von: int, bis: int) -> int:
        try:
            return self.lies(d, von, bis)
        except PickleFehler as e:
            self._offen(str(e))
            return bis

    # -- tar (torch vor 0.1.10) -----------------------------------------------

    def tar(self, d, f, erwartet: bool) -> bool:
        try:
            tarfile.TarInfo.frombuf(d[:512], "utf-8", "surrogateescape")
        except (tarfile.TarError, ValueError):
            return False
        teile, erkannt = [], erwartet
        try:
            f.seek(0)
            archiv = tarfile.open(fileobj=f, mode="r:", tarinfo=_TarInfo)
            while True:
                m = archiv.next()
                if m is None:
                    break
                setattr(archiv, "members", [])  # sonst merkt tarfile sich jeden Teil
                erkannt = erkannt or m.name == "pickle"
                if len(teile) >= MAX_EINTRAEGE:
                    self._name(*ZU_VIEL)
                    break
                # Unbekannte Arten packt tarfile wie gewoehnliche Dateien aus.
                if not (m.isdir() or m.issym() or m.islnk() or m.isdev()):
                    teile.append((m.issparse(), m.offset_data, m.size))
        except _TarKopfZuGross:                 # dahinter laese torch weiter
            erkannt = True
            self._name(*ZU_VIEL)
        except (tarfile.TarError, ValueError, OSError, OverflowError, RecursionError):
            pass                                # was bis hier kam, zaehlt
        if not erkannt:
            self.namen.clear()
            return False
        gelesen = False
        for duenn, von, menge in teile:
            if duenn:                           # Reihenfolge in der Datei und beim Auspacken verschieden
                self._name(*DUENN)
            elif menge > 0 and 0 <= von < len(d):
                gelesen = self.folge(d, von, min(len(d), von + menge)) or gelesen
        return gelesen or self._fund()

    def datei(self, d, f, erwartet: bool) -> bool:
        """Den Inhalt lesen wie torch.load; False, wenn er kein Pickle ist."""
        if d[:4] == b"PK\x03\x04":
            return self.zip(d, erwartet)
        # Eine Datei kann beides sein: torch versucht zuerst tar, bei einem Fehler darin ab 0.
        gelesen = self.tar(d, f, erwartet)
        sicher = ist_anfang(d[:2])
        if sicher or gelesen and self._versuch(d, 0, len(d))[0] >= 0 or erwartet and not gelesen:
            ganz = self.folge(d, 0, len(d))
            gelesen = gelesen or ganz or self._fund() or (sicher and (erwartet or bool(self.namen)))
        return gelesen

    # -- Ergebnis -------------------------------------------------------------

    def befunde(self) -> list:
        boese, pakete = [], {}
        for (modul, name), s in self.namen.items():
            modul, name = _uebersetzt(modul, name)
            if s == FUND:
                boese.append((modul + "." + name).lstrip("."))
            elif s:
                pakete.setdefault(modul.split(".")[0], []).append(modul + "." + name)
        aus = [Befund("pickle_gefaehrlich", FUND, {"namen": boese[:5]})] if boese else []
        for paket, namen in list(pakete.items())[:MAX_PAKETE]:
            aus.append(Befund("pickle_fremdpaket", AUFFAELLIG, {"paket": paket, "namen": namen[:3]}))
        if len(pakete) > MAX_PAKETE:
            self._offen("code from more than %d packages" % MAX_PAKETE)
        if self.gruende:
            aus.append(Befund("pickle_offen", AUFFAELLIG, {"grund": self.gruende[0]}))
        return aus


#: Endungen der Eintraege, die torch.load ausfuehrt (data.pkl, constants.pkl).
_PKL = (b".pkl", b".pickle")
#: Steht im Verzeichnis statt der Eintraege jenseits der Grenze.
_ZU_VIELE = b"\0zu viele"


def ist_anfang(daten: bytes) -> bool:
    return len(daten) > 1 and daten[0] == 0x80 and daten[1] <= 5


def _vorschau(daten: bytes) -> bytes:
    try:
        return zlib.decompressobj(-15).decompress(daten, 2)
    except zlib.error:
        return b""


def _zip64(extra: bytes, werte: list) -> list:
    """Ersetzt die Werte 0xFFFFFFFF (roh, gepackt, Ort) aus dem Zusatzfeld 1."""
    i = 0
    while i + 4 <= len(extra):
        kennung, n = struct.unpack_from("<HH", extra, i)
        if kennung == 1:
            i += 4
            for k, w in enumerate(werte):
                if w == 0xFFFFFFFF and i + 8 <= len(extra):
                    werte[k] = struct.unpack_from("<Q", extra, i)[0]
                    i += 8
            break
        i += 4 + n
    return werte


def _verzeichnis(d) -> list:
    """
    (Name klein, Methode, Kennzeichen, gepackt, roh, Ort) je Eintrag. Nicht ueber
    zipfile: das bricht bei falscher Pruefsumme oder abweichendem Namen ab, torch
    nicht (CVE-2025-10156). Nennt das Ende zwei verschiedene Anfaenge, werden
    beide gelesen -- die Programme sind sich da nicht einig. Pythons zipfile
    verschiebt mit dem Anfang auch die Orte der Eintraege.
    """
    ende = d.rfind(b"PK\x05\x06", max(0, len(d) - 70_000), max(0, len(d) - 18))
    if ende < 0:
        return []
    groesse, ort = struct.unpack("<LL", d[ende + 12:ende + 20])
    anfaenge = {ort: 0, ende - groesse: ende - groesse - ort}
    if ende >= 20 and d[ende - 20:ende - 16] == b"PK\x06\x07":
        ende64 = struct.unpack("<Q", d[ende - 12:ende - 4])[0]
        if ende64 + 56 <= len(d) and d[ende64:ende64 + 4] == b"PK\x06\x06":
            groesse, ort = struct.unpack("<QQ", d[ende64 + 40:ende64 + 56])
            anfaenge.update({ort: 0, ende64 - groesse: ende64 - groesse - ort})
    gefunden: dict = {}
    schritte = 10 * MAX_EINTRAEGE
    for pos, versatz in anfaenge.items():
        while 0 <= pos <= len(d) - 46 and d[pos:pos + 4] == b"PK\x01\x02":
            schritte -= 1
            if schritte < 0 or len(gefunden) > 2 * MAX_EINTRAEGE:
                gefunden[(_ZU_VIELE, 0, 0, 0, 0, 0)] = None
                break
            zeichen, methode = struct.unpack("<HH", d[pos + 8:pos + 12])
            gepackt, roh, n, x, k = struct.unpack("<LLHHH", d[pos + 20:pos + 34])
            wo = struct.unpack("<L", d[pos + 42:pos + 46])[0]
            zusatz = d[pos + 46 + n:pos + 46 + n + x]
            roh, gepackt, wo = _zip64(zusatz, [roh, gepackt, wo])
            name = _namensende(d, pos + 46, n)
            if len(gefunden) < MAX_EINTRAEGE or name.endswith(_PKL):
                orte = [o for o in {wo: 0, wo + versatz: 0} if d[o:o + 4] == b"PK\x03\x04"] or [wo]
                gefunden.update(((name, methode, zeichen, gepackt, roh, o), None) for o in orte)
            pos += 46 + n + x + k
    return list(gefunden)


def _namensende(d, von: int, n: int) -> bytes:
    """Mehr als die Endung braucht niemand; ein Name darf 64 KB lang sein."""
    return d[max(von, von + n - 32):von + n].lower()


def _lokale_koepfe(d) -> list:
    """Ohne lesbares Verzeichnis: was vor den Eintraegen selbst steht."""
    aus, pos = [], d.find(b"PK\x03\x04")
    while pos >= 0 and pos + 30 <= len(d):
        if len(aus) >= MAX_EINTRAEGE:
            aus.append((_ZU_VIELE, 0, 0, 0, 0, 0))
            break
        zeichen, methode = struct.unpack("<HH", d[pos + 6:pos + 10])
        n = struct.unpack("<H", d[pos + 26:pos + 28])[0]
        aus.append((_namensende(d, pos + 30, n), methode, zeichen, 0, 0, pos))
        pos = d.find(b"PK\x03\x04", pos + 4)
    return aus


def befunde(pfad: str) -> "list | None":
    """
    Was die Datei beim Laden aufruft; None, wenn sie kein Pickle ist. Erkannt
    wird sie am Inhalt; nur Protokoll 0 und 1 haben kein Kennzeichen, da zaehlt
    die Endung.
    """
    if os.path.getsize(pfad) == 0:
        return None
    erwartet = pfad.lower().endswith(ENDUNGEN)
    with open(pfad, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as d:
        lauf = Lauf(len(d))
        return lauf.befunde() if lauf.datei(d, f, erwartet) else None
