"""
laender/pruefen.py -- prueft die Laenderdatenbank von sapics/ip-location-db
(user-country, PDDL 1.0) und packt sie fuer den Spiegel.

Eingabe: user-country-ipv4.csv und -ipv6.csv (Zeilen ``start,ende,CC``) mit
den .sha256 von sapics (Tag ``checksum``). Ausgabe im Zielordner:

    laender.csv.gz          erst IPv4, dann IPv6, Zeilen unveraendert
    laender.csv.gz.sha256   "<hex>  laender.csv.gz"
    laender.json            {"stand", "zeilen": {"4", "6"}, "quelle"}

Faellt eine Pruefung durch, schreibt das Skript nichts -- der Workflow laesst
dann den alten Stand im Release stehen. Nur Standardbibliothek.

    python3 laender/pruefen.py --v4 user-country-ipv4.csv --v6 user-country-ipv6.csv
        --sha-v4 user-country-ipv4.csv.sha256 --sha-v6 user-country-ipv6.csv.sha256
        --stand 2026-12-21 --ziel dist
"""
import argparse
import gzip
import hashlib
import ipaddress
import json
import os
import re
import sys

#: Weniger Bereiche je IP-Version heisst: die Quelle ist kaputt oder leer
#: (gemessen 21.12.2026: 308 309 IPv4, 300 056 IPv6).
MINDEST = 100_000
QUELLE = ("sapics/ip-location-db user-country (PDDL 1.0, "
          "https://github.com/sapics/ip-location-db)")
NAME = "laender.csv.gz"
_CODE = re.compile(r"^[A-Z]{2}$")


def pruefen(text: str, version: int) -> int:
    """Anzahl der Bereiche; ValueError bei Format, Version, Reihenfolge,
    Ueberlappung, Code oder zu wenigen Zeilen."""
    zuletzt = None
    n = 0
    for nr, zeile in enumerate(text.splitlines(), 1):
        teile = zeile.split(",")
        if len(teile) != 3 or not _CODE.match(teile[2]):
            raise ValueError("Zeile %d: %r" % (nr, zeile[:80]))
        start, ende = (ipaddress.ip_address(teile[0]), ipaddress.ip_address(teile[1]))
        if start.version != version or ende.version != version or ende < start:
            raise ValueError("Zeile %d: %r" % (nr, zeile[:80]))
        if zuletzt is not None and start <= zuletzt:
            raise ValueError("Zeile %d: unsortiert oder ueberlappend" % nr)
        zuletzt = ende
        n += 1
    if n < MINDEST:
        raise ValueError("IPv%d: nur %d Bereiche" % (version, n))
    return n


def _summe_pruefen(daten: bytes, summe: str) -> None:
    erwartet = (summe.split() or [""])[0].lower()
    if hashlib.sha256(daten).hexdigest() != erwartet:
        raise ValueError("Pruefsumme passt nicht")


def bauen(v4: bytes, v6: bytes, sha_v4: str, sha_v6: str, ziel: str, stand: str) -> dict:
    """Prueft beide Dateien und schreibt gz, Summe und Stand nach ``ziel``."""
    _summe_pruefen(v4, sha_v4)
    _summe_pruefen(v6, sha_v6)
    zeilen = {"4": pruefen(v4.decode("ascii"), 4), "6": pruefen(v6.decode("ascii"), 6)}
    inhalt = b"".join(d if d.endswith(b"\n") else d + b"\n" for d in (v4, v6))
    # mtime=0: derselbe Inhalt gibt dasselbe gz -- und forgejo_release.py
    # erkennt an der Summe, dass nichts Neues kam.
    gz = gzip.compress(inhalt, compresslevel=9, mtime=0)
    info = {"stand": stand, "zeilen": zeilen, "quelle": QUELLE}
    os.makedirs(ziel, exist_ok=True)
    with open(os.path.join(ziel, NAME), "wb") as f:
        f.write(gz)
    with open(os.path.join(ziel, NAME + ".sha256"), "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (hashlib.sha256(gz).hexdigest(), NAME))
    with open(os.path.join(ziel, "laender.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, ensure_ascii=True, sort_keys=True)
        f.write("\n")
    return info


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    for name in ("--v4", "--v6", "--sha-v4", "--sha-v6", "--stand", "--ziel"):
        a.add_argument(name, required=True)
    w = a.parse_args(argv)

    def lies(pfad, modus="rb"):
        with open(pfad, modus) as f:
            return f.read()
    try:
        info = bauen(lies(w.v4), lies(w.v6), lies(w.sha_v4, "r"), lies(w.sha_v6, "r"),
                     w.ziel, w.stand)
    except ValueError as e:
        print("laender: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
