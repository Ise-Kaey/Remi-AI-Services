"""
postgresql/probe.py -- laeuft das gepackte PostgreSQL auch woanders?

    python postgresql/probe.py <ausgepacktes Paket>

Kopiert das Paket in einen Ordner mit Leerzeichen, Umlauten und fremder
Schrift, richtet dort eine Datenbank ein, schreibt, beendet den Server sauber
und einmal hart und liest nach. Rueckgabe 0 oder 1. Der Server haengt nur an
127.0.0.1.

NICHT ALS ROOT: PostgreSQL verweigert das. In der CI laeuft die Probe unter
Linux deshalb als eigener Nutzer.

Nur Standardbibliothek.
"""
import contextlib
import ctypes
import io
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

EXE = ".exe" if os.name == "nt" else ""
FRIST = 120

#: Umlaute und Zeichen, die in keiner westlichen Codepage stehen.
ORDNER = "probe ä ö ü 日本"


def _programm(paket: str, name: str) -> str:
    return os.path.join(paket, "bin", name + EXE)


def initdb_befehl(paket: str, daten: str, pwdatei: str) -> list:
    """Sortiert wird mit dem eingebauten C.UTF-8: auf jedem System gleich und
    ohne ICU. Das Passwort steht in einer Datei, nicht in der Prozessliste."""
    return [_programm(paket, "initdb"), "--pgdata=" + daten, "--pwfile=" + pwdatei,
            "--username=postgres", "--auth=scram-sha-256", "--encoding=UTF8",
            "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--locale=C"]


def server_optionen(port: int) -> str:
    """Fuer ``pg_ctl -o``: nur dieser Rechner, kein Unix-Socket."""
    return "-c listen_addresses=127.0.0.1 -c port=%d -c unix_socket_directories=" % port


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def server_pid(daten: str):
    """Die Prozess-ID aus postmaster.pid, None ohne laufenden Server."""
    try:
        with open(os.path.join(daten, "postmaster.pid"), encoding="utf-8", errors="replace") as f:
            return int(f.readline())
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def arbeitsordner():
    """Ein eigener Ordner, der danach verschwindet. Unter Windows NICHT ueber
    tempfile: das sperrt seit Python 3.12.4 alle aus ausser Administratoren und
    dem Eigentuemer. initdb legt die Administratorrechte ab, und auf dem
    CI-Runner gehoeren neue Ordner den Administratoren."""
    if os.name != "nt":
        with tempfile.TemporaryDirectory() as ordner:
            yield ordner
        return
    ordner = os.path.join(tempfile.gettempdir(), "pgprobe_" + secrets.token_hex(6))
    os.mkdir(ordner)
    try:
        yield ordner
    finally:
        shutil.rmtree(ordner, ignore_errors=True)


def waisen_uebernehmen() -> None:
    """Der Server ist kein Kind der Probe, denn pg_ctl endet nach dem Start.
    Im CI-Container raeumt niemand solche Prozesse ab: nach dem harten Beenden
    bliebe ein Zombie, und PostgreSQL hielte den alten Server fuer lebendig."""
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)         # PR_SET_CHILD_SUBREAPER


def toeten(pid: int) -> None:
    os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
    if sys.platform == "linux":
        os.waitpid(pid, 0)


def ordner_pruefen(ausgabe: str, paket: str) -> None:
    """Findet PostgreSQL lib/ und share/ nicht neben sich, nimmt es still den
    Pfad aus dem Bau -- und der ist hier meist noch da."""
    for ist, soll in zip(ausgabe.splitlines(), ("lib", "share"), strict=True):
        # samefile: unter Windows kommt der Pfad in der 8.3-Form.
        if not os.path.samefile(ist.strip(), os.path.join(paket, soll)):
            raise RuntimeError("%s kommt aus %s statt aus dem Paket" % (soll, ist))


class Probe:
    def __init__(self, paket: str, ordner: str):
        self.paket = paket
        self.daten = os.path.join(ordner, "daten")
        self.log = os.path.join(ordner, "server.log")
        self.pwdatei = os.path.join(ordner, "passwort")
        self.passwort = secrets.token_urlsafe(24)
        self.port = freier_port()

    def _lauf(self, befehl: list, erwartet: int = 0, env=None) -> str:
        # In eine Datei statt in eine Pipe: der Server erbt die Ausgabe von
        # pg_ctl, und eine Pipe bliebe offen, solange er laeuft.
        with tempfile.TemporaryFile() as aus:
            code = subprocess.run(befehl, stdin=subprocess.DEVNULL, stdout=aus,
                                  stderr=subprocess.STDOUT, env=env, timeout=FRIST).returncode
            aus.seek(0)
            text = aus.read().decode("utf-8", "replace").strip()
        if (code == 0) != (erwartet == 0):
            raise RuntimeError("%s: Rueckgabe %d\n%s"
                               % (os.path.basename(befehl[0]), code, text))
        return text

    def _lauf_bis_gut(self, befehl: list, frist: float = 60) -> None:
        ende = time.monotonic() + frist
        while True:
            try:
                self._lauf(befehl)
                return
            except RuntimeError:
                if time.monotonic() > ende:
                    raise
            time.sleep(0.5)

    def einrichten(self) -> None:
        with open(self.pwdatei, "w", encoding="utf-8") as f:
            f.write(self.passwort + "\n")
        self._lauf(initdb_befehl(self.paket, self.daten, self.pwdatei))
        os.remove(self.pwdatei)

    def starten(self) -> None:
        self._lauf([_programm(self.paket, "pg_ctl"), "start", "-w", "-t", "60",
                    "-D", self.daten, "-l", self.log, "-o", server_optionen(self.port)])
        # -w genuegt unter Windows nicht: nach einem Absturz kurz nach dem Start
        # liest pg_ctl die alte postmaster.pid und meldet zu frueh "bereit".
        self._lauf_bis_gut([_programm(self.paket, "pg_isready"), "-q", "-h", "127.0.0.1",
                            "-p", str(self.port)])

    def stoppen(self) -> None:
        self._lauf([_programm(self.paket, "pg_ctl"), "stop", "-w", "-m", "fast",
                    "-D", self.daten])

    def sql(self, text: str, passwort=None, erwartet: int = 0) -> str:
        env = dict(os.environ, PGPASSWORD=passwort or self.passwort, PGCLIENTENCODING="UTF8",
                   PGCONNECT_TIMEOUT="10")
        # SQL ohne Umlaute auf der Befehlszeile: die kommt unter Windows in
        # der Codepage an. U&'...' schreibt sie als Zeichennummern.
        return self._lauf([_programm(self.paket, "psql"), "-X", "-w", "-A", "-t",
                           "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-p", str(self.port),
                           "-U", "postgres", "-c", text], erwartet, env)

    def hart_beenden(self) -> None:
        """Wie ein Absturz. Beendet wird genau der eigene Server."""
        pid = server_pid(self.daten)
        if pid is None:
            raise RuntimeError("kein laufender Server")
        toeten(pid)
        # Die Kindprozesse merken es selbst; erst danach geht ein neuer Start.
        ende = time.monotonic() + 30
        while True:
            time.sleep(1)
            try:
                self.starten()
                return
            except RuntimeError:
                if time.monotonic() > ende:
                    raise

    def notfalls_beenden(self) -> None:
        if server_pid(self.daten) is not None:
            try:
                self.stoppen()
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                print("[WARNUNG] Server liess sich nicht stoppen: %s" % e)


def _gleich(was: str, ist: str, soll: str) -> None:
    if ist != soll:
        raise RuntimeError("%s: %r statt %r" % (was, ist, soll))
    print("  ok: " + was, flush=True)


def probe(paket: str) -> None:
    waisen_uebernehmen()
    with arbeitsordner() as tmp:
        ordner = os.path.join(tmp, ORDNER)
        kopie = os.path.join(ordner, "postgresql")
        shutil.copytree(paket, kopie)
        p = Probe(kopie, ordner)
        try:
            p.einrichten()
            p.starten()
            print("  ok: eingerichtet und gestartet", flush=True)
            print("  " + p.sql("select version()"))
            ordner_pruefen(p.sql("select setting from pg_config where name in "
                                 "('PKGLIBDIR', 'SHAREDIR') order by name"), kopie)
            print("  ok: lib und share aus dem verschobenen Paket", flush=True)
            _gleich("Kleinschreibung mit Umlauten",
                    p.sql(r"select lower(U&'\00C4\00D6') = U&'\00E4\00F6'"), "t")
            _gleich("nur 127.0.0.1", p.sql("show listen_addresses"), "127.0.0.1")
            _gleich("Passwoerter als SCRAM", p.sql("show password_encryption"), "scram-sha-256")
            p.sql("create table t (n int primary key, w jsonb); "
                  r"""insert into t values (1, U&'{"wort": "\00FC"}'::jsonb)""")
            p.sql("select 1", passwort="falsch", erwartet=1)
            print("  ok: falsches Passwort abgelehnt", flush=True)
            p.stoppen()
            p.starten()
            _gleich("Daten nach dem Neustart", p.sql("select count(*) from t"), "1")
            p.sql("""insert into t values (2, '{}')""")
            p.hart_beenden()
            _gleich("Daten nach dem Absturz", p.sql("select count(*) from t"), "2")
            p.stoppen()
            if server_pid(p.daten) is not None:
                raise RuntimeError("der Server laeuft noch")
        except Exception:
            if os.path.isfile(p.log):
                with open(p.log, encoding="utf-8", errors="replace") as f:
                    print("--- Serverlog\n" + f.read()[-4000:])
            raise
        finally:
            p.notfalls_beenden()


def main(argv=None) -> int:
    argumente = sys.argv[1:] if argv is None else argv
    if len(argumente) != 1:
        print("Aufruf: python postgresql/probe.py <ausgepacktes Paket>")
        return 2
    # Ein Fehlertext mit fremden Zeichen darf nicht an der Konsole scheitern.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        probe(os.path.abspath(argumente[0]))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print("[FEHLER] %s" % e)
        return 1
    print("[OK] das Paket laeuft")
    return 0


if __name__ == "__main__":
    sys.exit(main())
