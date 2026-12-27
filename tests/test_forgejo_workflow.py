"""
tests/test_forgejo_workflow.py -- vorhandene Releases auf das Forgejo nachtragen.

Der Veroeffentlichungslauf in qwentts.yml bricht bei einem vorhandenen Tag ab,
bevor er das Forgejo erreicht -- und neu gebaute Archive waeren nicht bitgleich,
waehrend Remi AI ihre Pruefsummen festhaelt. forgejo.yml traegt deshalb die
Anhaenge des GITHUB-Release nach, Byte fuer Byte dieselben.
"""
import os
import re
import unittest
from typing import Any

import yaml

from tests import ACTIONS, WURZEL, pgbau

DATEI = os.path.join(WURZEL, ".github", "workflows", "forgejo.yml")
QWENTTS = os.path.join(WURZEL, ".github", "workflows", "qwentts.yml")


def _laden(pfad: str) -> Any:
    with open(pfad, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _text() -> str:
    with open(DATEI, encoding="utf-8") as f:
        return f.read()


def _ausloeser(wf) -> dict:
    return wf.get("on", wf.get(True))


def _schritte(wf) -> list:
    return [s for job in wf["jobs"].values() for s in job.get("steps", [])]


def _laeufe(wf) -> str:
    return "\n".join(s.get("run", "") for s in _schritte(wf))


class TestForgejoWorkflow(unittest.TestCase):

    def setUp(self):
        self.wf = _laden(DATEI)
        self.text = _text()
        self.job = self.wf["jobs"]["nachtragen"]

    def test_nur_von_hand_mit_tag_oder_allen(self):
        an = _ausloeser(self.wf)
        self.assertEqual(list(an), ["workflow_dispatch"])
        tag = an["workflow_dispatch"]["inputs"]["tag"]
        self.assertEqual(tag["type"], "string")
        self.assertEqual(tag["default"], "")

    def test_nur_lesen_bei_github(self):
        # Er legt bei GitHub nichts an -- Schreibrecht braucht nur das Forgejo.
        self.assertEqual(self.wf["permissions"], {})
        self.assertEqual(self.job["permissions"], {"contents": "read"})

    def test_hinter_derselben_variable_wie_der_bau(self):
        self.assertIn("vars.FORGEJO_AKTIV == 'ja'", self.job["if"])

    def test_kein_ausdruck_in_einer_shellzeile(self):
        for schritt in _schritte(self.wf):
            if "run" in schritt:
                self.assertNotIn("${{", schritt["run"], schritt.get("name"))

    def test_laedt_die_github_anhaenge_statt_neu_zu_bauen(self):
        laeufe = _laeufe(self.wf)
        self.assertIn("gh release download", laeufe)
        self.assertNotIn("bau.py", laeufe)
        self.assertNotIn("gh release create", laeufe)
        self.assertNotIn("gh release upload", laeufe)

    def test_ruft_forgejo_release_mit_der_gesamtsumme(self):
        laeufe = _laeufe(self.wf)
        self.assertIn("werkzeug/forgejo_release.py", laeufe)
        self.assertIn('--summe "$tag.sha256"', laeufe)
        # Der Commit, auf dem der Tag BEI GITHUB steht -- den bringt der Spiegel.
        self.assertIn('git ls-remote origin "refs/tags/$tag"', laeufe)

    def test_ein_fremder_tag_wird_abgewiesen(self):
        # Die Eingabe ist frei; nur Dienst-Tags der Form <dienst>-<commit7>-<system>.
        laeufe = _laeufe(self.wf)
        muster = re.search(r"\[\[ \"\$tag\" =~ (\S+) \]\]", laeufe)
        self.assertIsNotNone(muster)
        assert muster is not None
        regel = re.compile(muster.group(1).strip("'\""))
        # b1 ohne Baunummer, ab b2 mit (qwentts/bau.py, BAU).
        for gut in ("qwentts-2edb35f-windows", "qwentts-2edb35f-macos",
                    "qwentts-2edb35f-b2-linux", "qwentts-2edb35f-b12-windows"):
            self.assertRegex(gut, regel)
        for schlecht in ("stable", "../x", "qwentts-2edb35f-windows; rm -rf /",
                         "qwentts-2edb35-linux", "qwentts-2edb35f-b-linux",
                         "qwentts-2edb35f-bx2-linux"):
            self.assertIsNone(regel.search(schlecht), schlecht)

    def test_llamacpp_tag_wird_nachgetragen(self):
        from tests import _laden as _modul
        bau = _modul("llamacpp_bau_fj", "llamacpp", "bau.py")
        muster = re.search(r"\[\[ \"\$tag\" =~ (\S+) \]\]", _laeufe(self.wf))
        assert muster is not None
        regel = re.compile(muster.group(1).strip("'\""))
        for system in bau.SYSTEME:
            self.assertRegex(bau.tag(system), regel)

    def test_postgresql_tag_wird_nachgetragen(self):
        # Hier steht die Versionsnummer statt des Commits.
        muster = re.search(r"\[\[ \"\$tag\" =~ (\S+) \]\]", _laeufe(self.wf))
        assert muster is not None
        regel = re.compile(muster.group(1).strip("'\""))
        for system in pgbau.SYSTEME:
            self.assertRegex(pgbau.tag(system), regel)
        for schlecht in ("postgresql-18.7", "postgresql-18-windows", "v1.2",
                         "postgresql-18.7-b1-windows; rm -rf /"):
            self.assertIsNone(regel.search(schlecht), schlecht)

    def test_ein_fehler_haelt_die_anderen_tags_nicht_auf(self):
        # Jeder Tag wird versucht; der Lauf wird erst am Ende rot.
        laeufe = _laeufe(self.wf)
        self.assertIn("fehler=1", laeufe)
        self.assertIn('exit "$fehler"', laeufe)

    def test_dasselbe_forgejo_repo_wie_der_bau(self):
        bau = _laden(QWENTTS)["jobs"]["veroeffentlichen"]["env"]["FORGEJO_REPO"]
        self.assertEqual(self.job["env"]["FORGEJO_REPO"], bau)

    def test_adresse_und_token_nur_aus_secrets(self):
        self.assertEqual(self.job["env"]["FORGEJO_URL"], "${{ secrets.FORGEJO_URL }}")
        self.assertEqual(self.job["env"]["FORGEJO_TOKEN"], "${{ secrets.FORGEJO_TOKEN }}")
        self.assertEqual(set(re.findall(r"https://([A-Za-z0-9.-]+)", self.text)), set())

    def test_checkout_kann_sha256(self):
        for schritt in _schritte(self.wf):
            if schritt.get("uses", "").startswith("actions/checkout"):
                self.assertEqual(schritt["uses"], ACTIONS["actions/checkout"])
                self.assertIs(schritt["with"]["persist-credentials"], False)

    def test_hat_eine_frist(self):
        self.assertLessEqual(int(self.job["timeout-minutes"]), 60)


if __name__ == "__main__":
    unittest.main()
