"""
tests/test_postgresql_workflow.py -- der Workflow, der PostgreSQL baut.

Dasselbe Geruest wie bei qwentts: nur von Hand, Varianten und Tags aus
postgresql/bau.py, kein Ausdruck in einer Shellzeile, ein Release je System,
das nie ersetzt wird. Dazu, was hier eigen ist: glibc 2.28 aus dem Container,
die Startprobe fuer jede Variante, unter Linux nicht als root.
"""
import os
import re
import unittest
from typing import Any

import yaml

from tests import ACTIONS, WURZEL, pgbau

DATEI = os.path.join(WURZEL, ".github", "workflows", "postgresql.yml")


def _schritte(wf) -> list:
    return [s for job in wf["jobs"].values() for s in job.get("steps", [])]


class TestPostgresqlWorkflow(unittest.TestCase):

    def setUp(self):
        with open(DATEI, encoding="utf-8") as f:
            self.text = f.read()
        self.wf: Any = yaml.safe_load(self.text)
        self.bauen = self.wf["jobs"]["bauen"]
        self.release = self.wf["jobs"]["veroeffentlichen"]

    def _schritt(self, job: dict, name: str) -> dict:
        return next(s for s in job["steps"] if s.get("name") == name)

    def test_nur_von_hand(self):
        an = self.wf.get("on", self.wf.get(True))       # YAML 1.1: "on" ist True
        self.assertEqual(list(an), ["workflow_dispatch"])
        eingaben = an["workflow_dispatch"]["inputs"]
        self.assertIs(eingaben["veroeffentlichen"]["default"], False)
        self.assertEqual(sorted(eingaben["system"]["options"]),
                         sorted(pgbau.SYSTEME + ("alle",)))

    def test_matrix_und_tag_kommen_aus_dem_skript(self):
        self.assertIn('postgresql/bau.py --matrix "$SYSTEM"',
                      self.wf["jobs"]["auswahl"]["steps"][-1]["run"])
        self.assertIn('postgresql/bau.py --tag "$SYSTEM"',
                      self._schritt(self.release, "Tag")["run"])
        self.assertNotIn(pgbau.VERSION, self.text)

    def test_runner_und_container(self):
        self.assertEqual(self.bauen["container"], "${{ matrix.container }}")
        for runner in ("'windows-2022'", "'ubuntu-22.04'", "'macos-26'"):
            self.assertIn(runner, self.bauen["runs-on"])

    def test_kein_ausdruck_in_einer_shellzeile(self):
        for schritt in _schritte(self.wf):
            self.assertNotIn("${{", schritt.get("run", ""), schritt.get("name"))

    def test_rechte_nur_im_veroeffentlichungsjob(self):
        self.assertEqual(self.wf["permissions"], {})
        for name, job in self.wf["jobs"].items():
            erwartet = ({"contents": "write", "id-token": "write", "attestations": "write"}
                        if name == "veroeffentlichen" else {"contents": "read"})
            self.assertEqual(job["permissions"], erwartet, name)

    def test_veroeffentlichen_nur_nach_dem_bauen_und_nur_auf_wunsch(self):
        self.assertEqual(self.release["needs"], "bauen")
        self.assertIn("inputs.veroeffentlichen", self.release["if"])

    def test_winflexbison_mit_fester_summe(self):
        lauf = self._schritt(self.bauen, "Bison und Flex (Windows)")["run"]
        self.assertRegex(lauf, r'"[0-9a-f]{64}"')
        self.assertIn("Get-FileHash", lauf)
        self.assertIn("throw", lauf)

    def test_probe_fuer_jede_variante(self):
        # Zwei Schritte, die sich gegenseitig ausschliessen: einer gilt immer.
        linux = self._schritt(self.bauen, "Startprobe (Linux)")
        rest = self._schritt(self.bauen, "Startprobe (Windows, Mac)")
        self.assertEqual(linux["if"], "runner.os == 'Linux'")
        self.assertEqual(rest["if"], "runner.os != 'Linux'")
        for schritt in (linux, rest):
            self.assertIn("--installieren", schritt["run"])
            self.assertIn("probe.py", schritt["run"])
            self.assertNotIn("|| true", schritt["run"])
        # PostgreSQL verweigert root, und im Container ist alles root.
        self.assertRegex(linux["run"], r"runuser -u \w+ -- .*probe\.py")

    def test_ein_veroeffentlichter_stand_wird_nie_ueberschrieben(self):
        zeilen = "\n".join(s.get("run", "") for s in _schritte(self.wf))
        self.assertNotIn("--clobber", zeilen)
        self.assertNotIn("gh release upload", zeilen)
        vorher, _, nachher = zeilen.partition("gh release create")
        self.assertIn('gh release view "$TAG"', vorher)
        self.assertIn("exit 1", vorher)
        self.assertIn("--prerelease --latest=false", nachher)

    def test_forgejo_hinter_variable_und_nie_blockierend(self):
        schritt = self._schritt(self.release, "Forgejo")
        self.assertIn("vars.FORGEJO_AKTIV == 'ja'", schritt["if"])
        self.assertIs(schritt["continue-on-error"], True)
        self.assertEqual(schritt["env"]["FORGEJO_URL"], "${{ secrets.FORGEJO_URL }}")
        self.assertIn('--summe "$TAG.sha256"', schritt["run"])

    def test_keine_fremde_adresse(self):
        # Die Adresse der Forgejo-Instanz kommt nur aus dem Secret.
        hosts = set(re.findall(r"https://([A-Za-z0-9.-]+)", self.text))
        self.assertEqual(hosts, {"github.com"})

    def test_checkout_kann_sha256(self):
        for schritt in _schritte(self.wf):
            if schritt.get("uses", "").startswith("actions/checkout"):
                self.assertEqual(schritt["uses"], ACTIONS["actions/checkout"])
                self.assertIs(schritt["with"]["persist-credentials"], False)


if __name__ == "__main__":
    unittest.main()
