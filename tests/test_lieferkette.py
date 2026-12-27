"""
tests/test_lieferkette.py -- was die Bauten von aussen holen, steht fest.

Ein Tag (actions/checkout@v7, manylinux:latest) laesst sich auf anderen Inhalt
umhaengen; ein Commit, ein Digest und eine Pruefsumme nicht.
"""
import glob
import os
import re
import unittest

import yaml

from tests import ACTIONS, WURZEL, _laden

ORDNER = os.path.join(WURZEL, ".github", "workflows")
PAKETE = os.path.join(WURZEL, "werkzeug", "bau-pakete.txt")

#: Was Programme ausliefert, die jemand startet: (Workflow, Job, Schritt).
MIT_NACHWEIS = (("llamacpp.yml", "veroeffentlichen", "Release anlegen"),
                ("qwentts.yml", "veroeffentlichen", "Release anlegen"),
                ("postgresql.yml", "veroeffentlichen", "Release anlegen"),
                ("gguf-sentry.yml", "bauen", "Veroeffentlichen"))


def _text(name: str) -> str:
    with open(os.path.join(ORDNER, name), encoding="utf-8") as f:
        return f.read()


class TestFestgenagelt(unittest.TestCase):
    def test_actions_nur_ueber_ihren_commit(self):
        for pfad in glob.glob(os.path.join(ORDNER, "*.yml")):
            for zeile in _text(os.path.basename(pfad)).splitlines():
                if "uses:" not in zeile:
                    continue
                treffer = re.search(r"uses: ((actions/[\w-]+)@([0-9a-f]{40})) # v\d+$", zeile)
                assert treffer, "%s: %s" % (os.path.basename(pfad), zeile)
                self.assertEqual(ACTIONS[treffer.group(2)], treffer.group(1))

    def test_bauwerkzeuge_mit_summe(self):
        with open(PAKETE, encoding="utf-8") as f:
            zeilen = [z for z in f.read().replace("\\\n", "").splitlines()
                      if z and not z.startswith("#")]
        self.assertEqual([z.split("==")[0] for z in zeilen],
                         ["meson", "ninja", "setuptools", "typing-extensions"])
        for zeile in zeilen:
            self.assertRegex(zeile, r"^[\w-]+==[\d.]+(\s+--hash=sha256:[0-9a-f]{64})+\s*$")
        for name in ("llamacpp.yml", "qwentts.yml", "postgresql.yml"):
            laeufe = [s["run"] for job in yaml.safe_load(_text(name))["jobs"].values()
                      for s in job["steps"] if "pip install" in s.get("run", "")]
            self.assertEqual(laeufe, ["python -m pip install --require-hashes --only-binary "
                                      ":all: -r werkzeug/bau-pakete.txt"], name)
        # Ohne --no-build-isolation holte pip ein eigenes setuptools dazu.
        sentry = _text("gguf-sentry.yml")
        self.assertIn("-r werkzeug/bau-pakete.txt", sentry)
        self.assertIn("--no-build-isolation", sentry)

    def test_container_ueber_den_digest(self):
        llama = _laden("llamacpp_bau_l", "llamacpp", "bau.py").CONTAINER_LINUX
        self.assertRegex(llama, r"^quay\.io/pypa/manylinux_2_28_x86_64@sha256:[0-9a-f]{64}$")
        self.assertEqual(_laden("pg_bau_l", "postgresql", "bau.py").CONTAINER_LINUX, llama)

    def test_nvidias_schluessel_mit_summe(self):
        # Danach prueft die Paketverwaltung jedes Paket gegen diesen Schluessel.
        for name, erst in (("llamacpp.yml", "dnf install -y -q cuda"),
                           ("qwentts.yml", "sudo dpkg -i")):
            text = _text(name)
            self.assertIn("sha256sum -c", text[:text.index(erst)], name)


class TestHerkunftsnachweis(unittest.TestCase):
    def test_vor_dem_release_ueber_alle_anhaenge(self):
        for name, jobname, release in MIT_NACHWEIS:
            job = yaml.safe_load(_text(name))["jobs"][jobname]
            self.assertEqual(job["permissions"], {"contents": "write", "id-token": "write",
                                                  "attestations": "write"}, name)
            namen = [s.get("name") for s in job["steps"]]
            i = namen.index("Herkunftsnachweis")
            self.assertLess(i, namen.index(release), name)
            # Und nur fuer Dateien, die auch veroeffentlicht werden: ein zweiter
            # Lauf bescheinigte sonst andere Dateien unter demselben Namen.
            self.assertIn("gh release view", job["steps"][i - 1]["run"], name)
            schritt = job["steps"][i]
            self.assertEqual(schritt["uses"], ACTIONS["actions/attest"], name)
            self.assertEqual(schritt["with"], {"subject-path": "dist/*"}, name)
            # Ohne Nachweis kein Release.
            self.assertNotIn("continue-on-error", schritt, name)

    def test_sonst_darf_kein_job_nachweise_ausstellen(self):
        erlaubt = {(n, j) for n, j, _s in MIT_NACHWEIS}
        for pfad in glob.glob(os.path.join(ORDNER, "*.yml")):
            name = os.path.basename(pfad)
            for jobname, job in yaml.safe_load(_text(name))["jobs"].items():
                if (name, jobname) not in erlaubt:
                    self.assertNotIn("id-token", job.get("permissions") or {}, name)


if __name__ == "__main__":
    unittest.main()
