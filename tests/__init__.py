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


#: Die Actions der Workflows, je auf einen Commit festgelegt (test_lieferkette.py).
#: Anheben: Commit des neuen Tags hier und in .github/workflows/*.yml.
ACTIONS = {n: "%s@%s" % (n, c) for n, c in (
    ("actions/checkout", "3d3c42e5aac5ba805825da76410c181273ba90b1"),  # v7
    ("actions/setup-python", "ece7cb06caefa5fff74198d8649806c4678c61a1"),  # v6
    ("actions/cache", "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"),  # v6
    ("actions/upload-artifact", "cf430e030ddbb5b0abf93d22962f4752f3646cd9"),  # v7
    ("actions/download-artifact", "9000827ccba6bdab643e8b6fd33ac0654aef8333"),  # v8
    ("actions/attest", "1e69f48acb82d1966a394da916b4c1698aa569d6"),  # v4
)}

#: qwentts/bau.py -- als Modul, ohne dass qwentts/ ein Paket sein muss.
bau = _laden("qwentts_bau", "qwentts", "bau.py")

#: postgresql/bau.py und die Startprobe dazu.
pgbau = _laden("postgresql_bau", "postgresql", "bau.py")
pgprobe = _laden("postgresql_probe", "postgresql", "probe.py")
