"""
tests/ -- die Suite dieses Repos. Kein Netz, kein Compiler, kein Modell.

    python -m unittest discover -s tests -t .
"""
import importlib.util
import os

WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _laden(name: str, *teile: str):
    pfad = os.path.join(WURZEL, *teile)
    spec = importlib.util.spec_from_file_location(name, pfad)
    assert spec is not None and spec.loader is not None, pfad
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


#: qwentts/bau.py -- als Modul, ohne dass qwentts/ ein Paket sein muss.
bau = _laden("qwentts_bau", "qwentts", "bau.py")

#: postgresql/bau.py und die Startprobe dazu.
pgbau = _laden("postgresql_bau", "postgresql", "bau.py")
pgprobe = _laden("postgresql_probe", "postgresql", "probe.py")
