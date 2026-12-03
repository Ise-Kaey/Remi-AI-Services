"""
werkzeug/forgejo_release.py -- ein Release auf der zweiten Quelle: dem
Forgejo des Betreibers. Kopie aus Remi AI (.github/scripts/ dort), hier mit
--summe fuer die Gesamtsumme je Dienst-Release (qwentts-<commit7>-<system>.sha256).

Das Repo dort ist ein PULL-SPIEGEL dieses Repos: Code und Tags kommen von
GitHub, nur das Release mit seinen Anhaengen legt dieses Skript an. Gemessen
am 30.11.2026 (Forgejo 15) und im
Quelltext nachgelesen (modules/repository/repo.go, pullMirrorReleaseSync):

  - ein Abgleich des Spiegels loescht nur Eintraege, die reine Tags sind; ein
    echtes Release bleibt, und zieht sein Tag weiter, aendert Forgejo nur
    dessen Commit. Ein Release auf einem schon vorhandenen Tag anzulegen
    macht aus dem Tag-Eintrag ein Release.
  - POST /mirror-sync braucht nur Schreibrecht und laeuft im Hintergrund --
    deshalb wird gewartet, bis der Tag auf dem Commit des Laufs steht.
  - Hochladen ERSETZT NICHT: derselbe Name haengt dann zweimal am Release.
    Darum erst alles neu hoch, dann Titel und Text, dann die alten Anhaenge
    weg. Dazwischen gilt beim Updater je Name die hoechste id (update/
    quelle.py) -- das neue Paar aus Archiv und .sha256 ist vollstaendig,
    bevor der Titel die neue Version nennt.
  - die Fehlermeldung eines falschen Tokens enthaelt den Token: von einer
    Antwort wird nur der Status gezeigt, nie ihr Text.

VERGLEICHT SELBST: steht im Forgejo-Release schon dieselbe Pruefsumme unter
demselben Titel, endet der Lauf still. So holt der naechste Lauf nach, was
ein Lauf mit unerreichbarem Forgejo liegen liess -- auch wenn das
GitHub-Release gleich geblieben ist.

  FORGEJO_TOKEN=... python3 forgejo_release.py --api URL --tag nightly
      --sha <commit> --titel "Remi AI Nightly 0.6.7.00015-alpha"
      [--notes notes.md] DATEI...

--sha ist der Commit, auf dem der Tag BEI GITHUB steht (git ls-remote), nicht
GITHUB_SHA: bei gleichem Inhalt verschiebt release.yml den Tag nicht, und der
Spiegel braechte ihn nie dorthin.

Ausgang 0: veroeffentlicht oder schon gleich. 1: etwas ging schief (das
GitHub-Release bleibt davon unberuehrt). Nur Standardbibliothek.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ZEIT_S = 120
ARCHIV_SUMME = "remi.tar.gz.sha256"


class Fehler(Exception):
    pass


class _KeineWeiterleitung(urllib.request.HTTPRedirectHandler):
    """Eine Weiterleitung heisst bei Forgejo "nicht angemeldet" -- und der
    Token soll nirgendwo anders hin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OEFFNER = urllib.request.build_opener(_KeineWeiterleitung())


class Forgejo:

    def __init__(self, api: str, token: str):
        self.api = api.rstrip("/")
        #: Die Weboberflaeche des Repos: .../api/v1/repos/o/r -> .../o/r
        self.web = self.api.replace("/api/v1/repos/", "/", 1)
        self.token = token
        teile = urllib.parse.urlsplit(self.api)
        self.herkunft = (teile.scheme.lower(), teile.netloc.lower())

    def anfrage(self, methode, ziel, daten=None, art=None, erwartet=(200,)):
        url = ziel if ziel.startswith(("http://", "https://")) else self.api + ziel
        teile = urllib.parse.urlsplit(url)
        if (teile.scheme.lower(), teile.netloc.lower()) != self.herkunft:
            raise Fehler("fremder Host: %s" % teile.netloc)
        req = urllib.request.Request(url, data=daten, method=methode)
        req.add_header("Authorization", "token " + self.token)
        req.add_header("User-Agent", "Remi-Release")
        if art:
            req.add_header("Content-Type", art)
        try:
            with _OEFFNER.open(req, timeout=ZEIT_S) as r:
                status, inhalt = r.getcode(), r.read()
        except urllib.error.HTTPError as e:
            status, inhalt = e.code, b""
            e.close()
        except (urllib.error.URLError, OSError) as e:
            raise Fehler("%s %s: %s" % (methode, teile.path, type(e).__name__))
        if status not in erwartet:
            # Nur der Status -- der Text koennte den Token enthalten.
            raise Fehler("%s %s: %s" % (methode, teile.path, status))
        return status, inhalt

    def json(self, methode, pfad, daten=None, erwartet=(200,)):
        roh = json.dumps(daten).encode() if daten is not None else None
        status, inhalt = self.anfrage(methode, pfad, roh,
                                      "application/json" if roh else None, erwartet)
        return status, (json.loads(inhalt.decode("utf-8")) if inhalt.strip() else None)

    def tag_sha(self, tag):
        status, d = self.json("GET", "/tags/" + urllib.parse.quote(tag),
                              erwartet=(200, 404))
        return ((d or {}).get("commit") or {}).get("sha") if status == 200 else None

    def release(self, tag):
        status, d = self.json("GET", "/releases/tags/" + urllib.parse.quote(tag),
                              erwartet=(200, 404))
        return d if status == 200 else None

    def hochladen(self, rel_id, pfad):
        name = os.path.basename(pfad)
        grenze = "remi" + uuid.uuid4().hex
        with open(pfad, "rb") as f:
            inhalt = f.read()
        roh = (("--%s\r\nContent-Disposition: form-data; name=\"attachment\"; "
                "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n")
               % (grenze, name)).encode() + inhalt + ("\r\n--%s--\r\n" % grenze).encode()
        _status, inhalt = self.anfrage(
            "POST", "/releases/%d/assets?name=%s" % (rel_id, urllib.parse.quote(name)),
            roh, "multipart/form-data; boundary=" + grenze, erwartet=(201,))
        return json.loads(inhalt.decode("utf-8"))


def neuester(assets, name):
    """Bei doppeltem Namen der Anhang mit der hoechsten id."""
    passend = [a for a in assets or [] if a.get("name") == name]
    return max(passend, key=lambda a: a.get("id") or 0) if passend else None


def summe_aus(text: str) -> str:
    return (text.split() or [""])[0].lower()


def fuer_forgejo(text: str, github: str, web: str) -> str:
    """
    Die Links des GitHub-Release-Texts auf das Forgejo umschreiben
    (30.11.2026: Commit und CHANGELOG zeigten auf GitHub). Relativ ginge nur
    der Commit -- eine Datei liegt bei GitHub unter ``blob/<ref>/``, bei
    Forgejo unter ``src/commit/<ref>/``.
    """
    github = github.rstrip("/")
    if not github:
        return text
    text = text.replace(github + "/blob/", web + "/src/commit/")
    text = text.replace(github + "/commit/", web + "/commit/")
    return text


def veroeffentlichen(fj: Forgejo, tag, sha, titel, text, dateien,
                     warten_s=300, takt_s=10.0, neu_anstossen_s=60.0,
                     github: str = "", summe: str = ARCHIV_SUMME) -> str:
    """ "gleich", "text" (nur der Text angeglichen) oder "veroeffentlicht";
    Fehler bei jedem Problem. ``github``: die Webadresse des Repos dort --
    ihre Links im Text werden auf das Forgejo umgeschrieben. ``summe``: der
    Name der Pruefsummendatei, deren erstes Wort den Inhalt vertritt (das
    tts-server-Release aus qwentts.yml hat eine eigene)."""
    if text is not None:
        text = fuer_forgejo(text, github, fj.web)
    namen = [os.path.basename(p) for p in dateien]
    if len(set(namen)) != len(namen):
        raise Fehler("doppelte Dateinamen: %s" % namen)
    summe_datei = next((p for p in dateien if os.path.basename(p) == summe), None)
    if not summe_datei:
        raise Fehler("%s fehlt unter den Dateien" % summe)
    with open(summe_datei, encoding="utf-8") as f:
        neu_summe = summe_aus(f.read())

    # Gleich heisst: derselbe Inhalt unter demselben Titel. NICHT der Commit
    # -- bei gleichem Inhalt laesst auch der GitHub-Schritt den Tag stehen.
    rel = fj.release(tag)
    if rel and rel.get("name") == titel:
        alt = neuester(rel.get("assets"), summe)
        if alt:
            _s, inhalt = fj.anfrage("GET", alt.get("browser_download_url") or "")
            if summe_aus(inhalt.decode("utf-8", "replace")) == neu_summe \
                    and all(neuester(rel.get("assets"), n) for n in namen):
                # Gleicher Inhalt, aber ein anderer Text (etwa die Links vor
                # dem 30.11.2026): nur der Text, kein neuer Upload.
                if text is not None and (rel.get("body") or "") != text:
                    fj.json("PATCH", "/releases/%d" % int(rel["id"]), {"body": text})
                    print("Forgejo: Text angeglichen (%s)" % neu_summe[:12])
                    return "text"
                print("Forgejo: gleich (%s)" % neu_summe[:12])
                return "gleich"

    # Der Spiegel muss den Tag erst kennen.
    fj.json("POST", "/mirror-sync")
    print("Forgejo: Spiegel angestossen, warte auf %s bei %s" % (tag, sha[:7]))
    ende = time.monotonic() + warten_s
    angestossen = time.monotonic()
    while fj.tag_sha(tag) != sha:
        if time.monotonic() > ende:
            raise Fehler("Tag %s steht nach %d s nicht auf %s" % (tag, warten_s, sha[:7]))
        if time.monotonic() - angestossen > neu_anstossen_s:
            fj.json("POST", "/mirror-sync")
            angestossen = time.monotonic()
        time.sleep(takt_s)

    rel = fj.release(tag)
    if rel is None:
        _s, rel = fj.json("POST", "/releases", {
            "tag_name": tag, "target_commitish": sha, "name": titel,
            "body": text or "", "draft": False, "prerelease": True},
            erwartet=(201,))
        if not isinstance(rel, dict):
            raise Fehler("Release anlegen: leere Antwort")
        neu_angelegt = True
    else:
        neu_angelegt = False
    rel_id = int(rel["id"])
    vorher = [a.get("id") for a in rel.get("assets") or []]

    for pfad in dateien:
        a = fj.hochladen(rel_id, pfad)
        print("Forgejo: %s hochgeladen (id %s)" % (os.path.basename(pfad), a.get("id")))
    if not neu_angelegt:
        aenderung = {"name": titel, "prerelease": True}
        if text is not None:
            aenderung["body"] = text
        fj.json("PATCH", "/releases/%d" % rel_id, aenderung)
    for alt_id in vorher:
        fj.anfrage("DELETE", "/releases/%d/assets/%d" % (rel_id, alt_id),
                   erwartet=(204, 404))

    rel = fj.release(tag) or {}
    zaehlung = {}
    for a in rel.get("assets") or []:
        zaehlung[a.get("name")] = zaehlung.get(a.get("name"), 0) + 1
    if rel.get("name") != titel or any(zaehlung.get(n) != 1 for n in namen):
        raise Fehler("Nachkontrolle: Titel %r, Anhaenge %s" % (rel.get("name"), zaehlung))
    print("Forgejo: %s veroeffentlicht (%s)" % (titel, neu_summe[:12]))
    return "veroeffentlicht"


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--api", required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--titel", required=True)
    p.add_argument("--notes")
    p.add_argument("--github", default="",
                   help="Webadresse des Repos auf GitHub; ihre Links im Text "
                        "werden auf das Forgejo umgeschrieben")
    p.add_argument("--warten", type=int, default=300)
    p.add_argument("--summe", default=ARCHIV_SUMME,
                   help="Name der Pruefsummendatei unter den Dateien")
    p.add_argument("dateien", nargs="+")
    a = p.parse_args(argv)
    token = os.environ.get("FORGEJO_TOKEN", "").strip()
    if not token:
        print("Forgejo: FORGEJO_TOKEN fehlt", file=sys.stderr)
        return 1
    text = None
    if a.notes and os.path.exists(a.notes):
        with open(a.notes, encoding="utf-8") as f:
            text = f.read()
    try:
        veroeffentlichen(Forgejo(a.api, token), a.tag, a.sha, a.titel, text,
                         a.dateien, warten_s=a.warten, github=a.github,
                         summe=a.summe)
    except (Fehler, OSError, ValueError, KeyError) as e:
        print("Forgejo: %s" % str(e).replace(token, "***"), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
