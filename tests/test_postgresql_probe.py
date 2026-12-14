"""
tests/test_postgresql_probe.py -- die Schalter der Startprobe (postgresql/probe.py).

Gestartet wird hier nichts; das macht die Probe selbst, in der CI je Variante
und lokal gegen das gebaute Paket. Geprueft werden die Befehle, denn dieselben
benutzt Remi AI.
"""
import os
import subprocess
import sys
import tempfile
import unittest

from tests import pgprobe


class TestBefehle(unittest.TestCase):
    PAKET = os.path.join("C:", "Jörg Müller", "pg")

    def test_initdb(self):
        b = pgprobe.initdb_befehl(self.PAKET, "D A", "p w")
        self.assertEqual(os.path.dirname(b[0]), os.path.join(self.PAKET, "bin"))
        for schalter in ("--pgdata=D A", "--pwfile=p w", "--username=postgres",
                         "--auth=scram-sha-256", "--encoding=UTF8",
                         "--locale-provider=builtin", "--builtin-locale=C.UTF-8",
                         "--locale=C"):
            self.assertIn(schalter, b)

    def test_nur_dieser_rechner(self):
        o = pgprobe.server_optionen(54329)
        self.assertIn("listen_addresses=127.0.0.1", o)
        self.assertIn("port=54329", o)
        # Ein Unix-Socket laege in /tmp, fuer jeden Nutzer des Rechners.
        self.assertRegex(o, r"unix_socket_directories=(\s|$)")

    def test_freier_port(self):
        self.assertTrue(1024 < pgprobe.freier_port() < 65536)

    def test_prozess_aus_der_pid_datei(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(pgprobe.server_pid(tmp))
            with open(os.path.join(tmp, "postmaster.pid"), "w", encoding="utf-8") as f:
                f.write("4711\n/daten\n1765690000\n54329\n")
            self.assertEqual(pgprobe.server_pid(tmp), 4711)

    @unittest.skipUnless(os.name == "nt", "Rechte gibt es so nur unter Windows")
    def test_ordner_erbt_seine_rechte(self):
        # tempfile sperrt seit Python 3.12.4 alle aus ausser Administratoren
        # und dem Eigentuemer. initdb legt die Administratorrechte ab und kaeme
        # auf dem CI-Runner nicht mehr an sein eigenes Programm.
        with pgprobe.arbeitsordner() as ordner:
            rechte = subprocess.run(["icacls", ordner], capture_output=True, text=True,
                                    errors="replace").stdout
            self.assertIn("(I)", rechte)
        self.assertFalse(os.path.exists(ordner))

    @unittest.skipUnless(sys.platform == "linux", "prctl gibt es nur unter Linux")
    def test_beendeter_server_bleibt_kein_zombie(self):
        # Im CI-Container raeumt PID 1 nicht auf; kill(pid, 0) gelaenge weiter,
        # und PostgreSQL hielte seinen alten Server fuer lebendig.
        pgprobe.waisen_uebernehmen()
        code = ("import subprocess; print(subprocess.Popen(['sleep', '60'], "
                "stdout=subprocess.DEVNULL).pid)")
        pid = int(subprocess.run([sys.executable, "-c", code], capture_output=True,
                                 text=True).stdout)
        pgprobe.toeten(pid)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_wo_der_server_seine_dateien_sucht(self):
        with tempfile.TemporaryDirectory() as tmp:
            paket = os.path.join(tmp, "paket")
            fremd = os.path.join(tmp, "bau")
            for wurzel in (paket, fremd):
                for teil in ("share", "lib"):
                    os.makedirs(os.path.join(wurzel, teil))
            gut = "%s\n%s" % (os.path.join(paket, "lib"), os.path.join(paket, "share"))
            pgprobe.ordner_pruefen(gut, paket)
            with self.assertRaisesRegex(RuntimeError, "share"):
                pgprobe.ordner_pruefen(gut.replace(os.path.join(paket, "share"),
                                                   os.path.join(fremd, "share")), paket)


if __name__ == "__main__":
    unittest.main()
