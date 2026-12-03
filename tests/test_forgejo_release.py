"""
tests/test_forgejo_release.py -- das Release auf der zweiten Quelle
(werkzeug/forgejo_release.py, Kopie aus Remi AI samt seiner Tests).

Ein nachgebautes Forgejo auf 127.0.0.1 (kein Netz) mit dem, was die Proben
vom 30.11.2026 gezeigt haben: der Spiegel bringt den Tag erst nach ein paar
Abfragen, Hochladen ersetzt nicht (gleicher Name zweimal), /releases/tags/
gibt 404, solange am Tag kein Release haengt, und die Antwort auf einen
falschen Token enthaelt den Token.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

from tests import WURZEL

SKRIPT = os.path.join(WURZEL, "werkzeug", "forgejo_release.py")

#: Erfunden -- nie ein echter Schluessel in einem Test.
TOKEN = "forgejo_probe_nicht_echt_5555"
SHA = "a" * 40
ALT_SHA = "b" * 40
TITEL = "Remi AI Nightly 0.6.7.00015-alpha"


def _laden():
    import importlib.util
    spec = importlib.util.spec_from_file_location("forgejo_release", SKRIPT)
    assert spec is not None and spec.loader is not None
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


class _Spiegel:
    """Der Zustand eines Forgejo-Spiegels, so weit das Skript ihn sieht."""

    def __init__(self):
        self.tags = {"nightly": ALT_SHA}
        self.oben = SHA                 # der Tag bei GitHub
        self.abfragen_bis_da = 2        # so oft GET /tags, bis der Abgleich durch ist
        self.angestossen = 0
        self.releases = {}              # tag -> dict
        self.dateien = {}               # id -> bytes
        self.naechste_id = 100
        self.protokoll = []             # (methode, pfad)
        self.koepfe = set()
        self.token_echo = False
        self.basis = ""                 # setzt _server()

    def id(self):
        self.naechste_id += 1
        return self.naechste_id


def _multipart(kopf, roh: bytes) -> bytes:
    grenze = kopf.split("boundary=", 1)[1].encode()
    teil = roh.split(b"--" + grenze)[1]
    inhalt = teil.split(b"\r\n\r\n", 1)[1]
    return inhalt[:-2] if inhalt.endswith(b"\r\n") else inhalt


def _server(s: _Spiegel):
    import http.server

    class Antwort(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            pass

        def _senden(self, code, daten=None, roh=None):
            inhalt = roh if roh is not None else (
                json.dumps(daten).encode() if daten is not None else b"")
            self.send_response(code)
            self.send_header("Content-Length", str(len(inhalt)))
            self.end_headers()
            self.wfile.write(inhalt)

        def _rel_nach_id(self, rid):
            return next((r for r in s.releases.values() if r["id"] == rid), None)

        def _bearbeiten(self, methode):
            teile = urllib.parse.urlsplit(self.path)
            pfad = teile.path
            s.protokoll.append((methode, pfad))
            s.koepfe.add(self.headers.get("Authorization"))
            laenge = int(self.headers.get("Content-Length") or 0)
            roh = self.rfile.read(laenge) if laenge else b""
            if self.headers.get("Authorization") != "token " + TOKEN:
                text = "access token does not exist [sha: %s]" % (
                    self.headers.get("Authorization") or "")
                return self._senden(401, {"message": text})
            if s.token_echo:
                return self._senden(500, {"message": "kaputt: " + TOKEN})
            basis = "/api"
            if pfad == basis + "/mirror-sync" and methode == "POST":
                s.angestossen += 1
                return self._senden(200)
            if pfad.startswith(basis + "/tags/") and methode == "GET":
                tag = pfad.rsplit("/", 1)[1]
                if s.angestossen and tag in s.tags:
                    s.abfragen_bis_da -= 1
                    if s.abfragen_bis_da <= 0:
                        s.tags[tag] = s.oben
                if tag not in s.tags:
                    return self._senden(404)
                return self._senden(200, {"name": tag, "commit": {"sha": s.tags[tag]}})
            if pfad.startswith(basis + "/releases/tags/") and methode == "GET":
                rel = s.releases.get(pfad.rsplit("/", 1)[1])
                return self._senden(200, rel) if rel else self._senden(404)
            if pfad == basis + "/releases" and methode == "POST":
                d = json.loads(roh)
                rel = {"id": s.id(), "tag_name": d["tag_name"], "name": d["name"],
                       "body": d["body"], "prerelease": d["prerelease"], "assets": []}
                s.releases[d["tag_name"]] = rel
                return self._senden(201, rel)
            if pfad.startswith(basis + "/releases/") and pfad.endswith("/assets") \
                    and methode == "POST":
                rel = self._rel_nach_id(int(pfad.split("/")[3]))
                if rel is None:
                    return self._senden(404)
                name = urllib.parse.parse_qs(teile.query)["name"][0]
                aid = s.id()
                s.dateien[aid] = _multipart(self.headers["Content-Type"], roh)
                a = {"id": aid, "name": name, "size": len(s.dateien[aid]),
                     "browser_download_url": "%s/dl/%d" % (s.basis, aid)}
                rel["assets"].append(a)
                return self._senden(201, a)
            if pfad.startswith(basis + "/releases/") and methode == "PATCH":
                rel = self._rel_nach_id(int(pfad.split("/")[3]))
                if rel is None:
                    return self._senden(404)
                rel.update(json.loads(roh))
                return self._senden(200, rel)
            if "/assets/" in pfad and methode == "DELETE":
                rel = self._rel_nach_id(int(pfad.split("/")[3]))
                aid = int(pfad.rsplit("/", 1)[1])
                if rel is None or not any(a["id"] == aid for a in rel["assets"]):
                    return self._senden(404)
                rel["assets"] = [a for a in rel["assets"] if a["id"] != aid]
                return self._senden(204)
            if pfad.startswith("/dl/") and methode == "GET":
                aid = int(pfad.rsplit("/", 1)[1])
                return self._senden(200, roh=s.dateien[aid]) if aid in s.dateien \
                    else self._senden(404)
            return self._senden(404)

        def do_GET(self):
            self._bearbeiten("GET")

        def do_POST(self):
            self._bearbeiten("POST")

        def do_PATCH(self):
            self._bearbeiten("PATCH")

        def do_DELETE(self):
            self._bearbeiten("DELETE")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    s.basis = "http://127.0.0.1:%d" % server.server_address[1]
    return server


class _Fall(unittest.TestCase):

    def setUp(self):
        self.m = _laden()
        self.s = _Spiegel()
        server = _server(self.s)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.o = tempfile.mkdtemp(prefix="forgejo release ")
        self.addCleanup(shutil.rmtree, self.o, ignore_errors=True)
        self.dateien = self.bauen(b"NEU")
        self.fj = self.m.Forgejo(self.s.basis + "/api", TOKEN)
        # Die Fortschrittszeilen des Skripts gehoeren ins Log der Action,
        # nicht in die Ausgabe der Suite.
        still = contextlib.redirect_stdout(io.StringIO())
        still.__enter__()
        self.addCleanup(still.__exit__, None, None, None)

    def bauen(self, archiv: bytes):
        pfade = []
        for name, inhalt in (
                ("remi.tar.gz", archiv),
                ("remi.tar.gz.sha256",
                 ("%s  remi.tar.gz\n" % hashlib.sha256(archiv).hexdigest()).encode()),
                ("run.bat", b"runner"), ("Remi-AI.sb", b"sb")):
            pfad = os.path.join(self.o, name)
            with open(pfad, "wb") as f:
                f.write(inhalt)
            pfade.append(pfad)
        return pfade

    def los(self, **kw):
        kw.setdefault("warten_s", 5)
        kw.setdefault("takt_s", 0.01)
        return self.m.veroeffentlichen(self.fj, "nightly", SHA, TITEL, "Text",
                                       self.dateien, **kw)

    def namen(self):
        rel = self.s.releases["nightly"]
        return sorted(a["name"] for a in rel["assets"])

    def alt_ablegen(self):
        """Ein Release vom letzten Lauf: alter Titel, alte Anhaenge."""
        self.s.tags["nightly"] = ALT_SHA
        rel = {"id": self.s.id(), "tag_name": "nightly", "name": "Remi AI Nightly alt",
               "body": "alt", "prerelease": True, "assets": []}
        for name in ("remi.tar.gz", "remi.tar.gz.sha256", "run.bat", "Remi-AI.sb"):
            aid = self.s.id()
            self.s.dateien[aid] = b"ALT"
            rel["assets"].append({"id": aid, "name": name, "size": 3,
                                  "browser_download_url": "%s/dl/%d" % (self.s.basis, aid)})
        self.s.releases["nightly"] = rel
        return [a["id"] for a in rel["assets"]]


class TestVeroeffentlichen(_Fall):

    def test_erstes_release_auf_dem_spiegel(self):
        self.assertEqual(self.los(), "veroeffentlicht")
        rel = self.s.releases["nightly"]
        self.assertEqual(rel["name"], TITEL)
        self.assertEqual(rel["body"], "Text")
        self.assertTrue(rel["prerelease"])
        self.assertEqual(self.namen(), sorted(["remi.tar.gz", "remi.tar.gz.sha256",
                                               "run.bat", "Remi-AI.sb"]))
        self.assertEqual(self.s.tags["nightly"], SHA)
        self.assertEqual(self.s.koepfe, {"token " + TOKEN})

    def test_bestehendes_release_alte_anhaenge_weg(self):
        alte = self.alt_ablegen()
        self.assertEqual(self.los(), "veroeffentlicht")
        rel = self.s.releases["nightly"]
        self.assertEqual(rel["name"], TITEL)
        self.assertEqual(len(rel["assets"]), 4, "jeder Name genau einmal")
        self.assertFalse({a["id"] for a in rel["assets"]} & set(alte))
        neu = next(a for a in rel["assets"] if a["name"] == "remi.tar.gz")
        self.assertEqual(self.s.dateien[neu["id"]], b"NEU")

    def test_erst_hochladen_dann_titel_dann_loeschen(self):
        """Dazwischen sieht der Updater je Name die hoechste id -- das neue
        Paar ist vollstaendig, bevor der Titel die neue Version nennt."""
        self.alt_ablegen()
        self.los()
        schritte = [m for m, p in self.s.protokoll if m in ("POST", "PATCH", "DELETE")
                    and "mirror-sync" not in p]
        self.assertEqual(schritte, ["POST"] * 4 + ["PATCH"] + ["DELETE"] * 4)
        hoch = [p for m, p in self.s.protokoll if m == "POST" and p.endswith("/assets")]
        self.assertEqual(len(hoch), 4)

    def test_archiv_vor_seiner_pruefsumme(self):
        self.los()
        namen = [a["name"] for a in self.s.releases["nightly"]["assets"]]
        self.assertLess(namen.index("remi.tar.gz"), namen.index("remi.tar.gz.sha256"))

    def test_wartet_auf_den_spiegel(self):
        self.s.abfragen_bis_da = 4
        self.los()
        self.assertGreaterEqual(self.s.angestossen, 1)
        erstes_hochladen = next(i for i, (m, p) in enumerate(self.s.protokoll)
                                if p.endswith("/assets") and m == "POST")
        abfragen = [i for i, (m, p) in enumerate(self.s.protokoll)
                    if p == "/api/tags/nightly"]
        self.assertGreaterEqual(len(abfragen), 4)
        self.assertLess(max(abfragen[:4]), erstes_hochladen)

    def test_tag_kommt_nie_nichts_hochgeladen(self):
        self.s.abfragen_bis_da = 10 ** 9
        with self.assertRaises(self.m.Fehler):
            self.los(warten_s=0.2, neu_anstossen_s=0.05)
        self.assertNotIn("nightly", self.s.releases)
        self.assertGreater(self.s.angestossen, 1, "neu angestossen")

    def test_gleich_tut_nichts(self):
        self.los()
        self.s.protokoll.clear()
        self.assertEqual(self.los(), "gleich")
        self.assertFalse([p for m, p in self.s.protokoll if m != "GET"])

    def test_gleich_auch_wenn_der_tag_anderswo_steht(self):
        """Bei gleichem Inhalt laesst release.yml den GitHub-Tag stehen."""
        self.los()
        self.s.protokoll.clear()
        self.assertEqual(self.m.veroeffentlichen(
            self.fj, "nightly", "c" * 40, TITEL, "Text", self.dateien,
            warten_s=0.1, takt_s=0.01), "gleich")

    def test_neuer_inhalt_gleicher_titel_wird_veroeffentlicht(self):
        self.los()
        self.dateien = self.bauen(b"NOCH NEUER")
        self.assertEqual(self.los(), "veroeffentlicht")
        neu = next(a for a in self.s.releases["nightly"]["assets"]
                   if a["name"] == "remi.tar.gz")
        self.assertEqual(self.s.dateien[neu["id"]], b"NOCH NEUER")

    def test_fremder_host_im_anhang(self):
        self.alt_ablegen()
        self.s.releases["nightly"]["name"] = TITEL
        for a in self.s.releases["nightly"]["assets"]:
            a["browser_download_url"] = "https://anderswo.example/x"
        with self.assertRaises(self.m.Fehler):
            self.los()

    def test_ohne_pruefsumme_kein_lauf(self):
        with self.assertRaises(self.m.Fehler):
            self.m.veroeffentlichen(self.fj, "nightly", SHA, TITEL, "", self.dateien[:1])
        self.assertEqual(self.s.protokoll, [])

    def test_eigene_pruefsummendatei(self):
        """Das tts-server-Release (qwentts.yml) hat keine remi.tar.gz.sha256,
        sondern eine Gesamtsumme ueber seine Archive."""
        pfade = []
        for name, inhalt in (("qwentts-2edb35f-win-cpu-x64.zip", b"ZIP"),
                             ("qwentts-2edb35f-windows.sha256", b"abc123  alle\n")):
            pfad = os.path.join(self.o, name)
            with open(pfad, "wb") as f:
                f.write(inhalt)
            pfade.append(pfad)
        self.s.tags["qwentts-2edb35f-windows"] = SHA
        los = dict(warten_s=5, takt_s=0.01, summe="qwentts-2edb35f-windows.sha256")
        self.assertEqual(self.m.veroeffentlichen(
            self.fj, "qwentts-2edb35f-windows", SHA, "tts-server", "", pfade, **los),
            "veroeffentlicht")
        self.assertEqual(self.m.veroeffentlichen(
            self.fj, "qwentts-2edb35f-windows", SHA, "tts-server", "", pfade, **los), "gleich")

    def test_summe_auf_der_kommandozeile(self):
        with mock.patch.object(self.m, "veroeffentlichen") as v, \
                mock.patch.dict(os.environ, {"FORGEJO_TOKEN": TOKEN}):
            self.m.main(["--api", self.s.basis + "/api", "--tag", "qwentts-2edb35f-windows",
                         "--sha", SHA, "--titel", "t", "--summe", "x.sha256", "a.zip"])
        self.assertEqual(v.call_args.kwargs["summe"], "x.sha256")


GH = "https://github.com/Ise-Kaey/Remi-AI-Stream-Companion"
FUSS = ("**Stand:** `v` · Commit [`aaaaaaa`](%s/commit/%s) · 2026-11-30\n"
        "Alle Änderungen im Detail: [CHANGELOG](%s/blob/%s/CHANGELOG.md)"
        % (GH, SHA, GH, SHA))


class TestLinksAufDemForgejo(_Fall):
    """30.11.2026: Commit und CHANGELOG im Forgejo-Release zeigten auf GitHub."""

    def test_umschreiben(self):
        web = self.s.basis + "/o/r"
        neu = self.m.fuer_forgejo(FUSS, GH, web)
        self.assertNotIn("github.com", neu)
        self.assertIn("(%s/commit/%s)" % (web, SHA), neu)
        self.assertIn("(%s/src/commit/%s/CHANGELOG.md)" % (web, SHA), neu)

    def test_ohne_github_adresse_unveraendert(self):
        self.assertEqual(self.m.fuer_forgejo(FUSS, "", "x"), FUSS)

    def test_die_weboberflaeche_aus_der_api(self):
        fj = self.m.Forgejo("https://git.example.de/api/v1/repos/o/r", TOKEN)
        self.assertEqual(fj.web, "https://git.example.de/o/r")

    def test_das_release_traegt_die_forgejo_links(self):
        self.m.veroeffentlichen(self.fj, "nightly", SHA, TITEL, FUSS, self.dateien,
                                warten_s=5, takt_s=0.01, github=GH)
        body = self.s.releases["nightly"]["body"]
        self.assertNotIn("github.com", body)
        self.assertIn("/src/commit/%s/CHANGELOG.md" % SHA, body)

    def test_gleicher_inhalt_anderer_text_nur_der_text(self):
        """So wird das Release vom 30.11. beim naechsten Lauf korrigiert --
        ohne Spiegel anzustossen und ohne neuen Upload."""
        self.los()
        self.s.releases["nightly"]["body"] = FUSS
        self.s.protokoll.clear()
        ergebnis = self.m.veroeffentlichen(self.fj, "nightly", SHA, TITEL, FUSS,
                                           self.dateien, warten_s=5, takt_s=0.01,
                                           github=GH)
        self.assertEqual(ergebnis, "text")
        schreibend = [(m, p) for m, p in self.s.protokoll if m != "GET"]
        self.assertEqual(len(schreibend), 1)
        self.assertEqual(schreibend[0][0], "PATCH")
        self.assertNotIn("github.com", self.s.releases["nightly"]["body"])
        self.assertEqual(self.m.veroeffentlichen(
            self.fj, "nightly", SHA, TITEL, FUSS, self.dateien, warten_s=5,
            takt_s=0.01, github=GH), "gleich", "danach wieder still")


class TestMain(_Fall):

    def lauf(self, *args, token=TOKEN):
        fehler, aus = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FORGEJO_TOKEN": token}), \
                contextlib.redirect_stderr(fehler), contextlib.redirect_stdout(aus):
            code = self.m.main(["--api", self.s.basis + "/api", "--tag", "nightly",
                                "--sha", SHA, "--titel", TITEL, "--warten", "5",
                                *args, *self.dateien])
        return code, aus.getvalue() + fehler.getvalue()

    def test_falscher_token_steht_nirgends(self):
        """Forgejo schreibt einen falschen Token in seine Antwort."""
        code, text = self.lauf(token="falsch_" + TOKEN)
        self.assertEqual(code, 1)
        self.assertIn("401", text)
        self.assertNotIn(TOKEN, text)

    def test_antworttext_mit_token_steht_nirgends(self):
        self.s.token_echo = True
        code, text = self.lauf()
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, text)

    def test_ohne_token(self):
        code, text = self.lauf(token="")
        self.assertEqual(code, 1)
        self.assertIn("FORGEJO_TOKEN", text)
        self.assertEqual(self.s.protokoll, [])

    def test_notes_fehlen_leerer_text(self):
        code, _ = self.lauf("--notes", os.path.join(self.o, "gibts-nicht.md"))
        self.assertEqual(code, 0)
        self.assertEqual(self.s.releases["nightly"]["body"], "")


# Nur die Unterklassen laufen; die Basis saehe unittest sonst als Test.
del _Fall


if __name__ == "__main__":
    unittest.main()
