"""
tests/test_laender_workflow.py -- der Workflow, der die Laenderdatenbank spiegelt.

Festhalten laesst sich vor dem ersten Lauf: woechentlich und von Hand, Rechte
nur im Job, kein Ausdruck in einer Shellzeile, Pruefung durch
laender/pruefen.py, laender.json als letzter Anhang, Forgejo wie bei den
Diensten.
"""
import os
import unittest
from typing import Any

import yaml

from tests import ACTIONS, WURZEL

DATEI = os.path.join(WURZEL, ".github", "workflows", "laender.yml")


def _laden() -> Any:
    with open(DATEI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _schritt(wf, name: str) -> dict:
    return next(s for s in wf["jobs"]["spiegeln"]["steps"] if s.get("name") == name)


class TestLaenderWorkflow(unittest.TestCase):

    def setUp(self):
        self.wf = _laden()

    def test_woechentlich_und_von_hand(self):
        an = self.wf.get("on", self.wf.get(True))
        self.assertEqual(sorted(an), ["schedule", "workflow_dispatch"])
        self.assertEqual(len(an["schedule"]), 1)

    def test_rechte_nur_im_job(self):
        self.assertEqual(self.wf["permissions"], {})
        self.assertEqual(self.wf["jobs"]["spiegeln"]["permissions"], {"contents": "write"})

    def test_kein_ausdruck_in_einer_shellzeile(self):
        for s in self.wf["jobs"]["spiegeln"]["steps"]:
            if "run" in s:
                self.assertNotIn("${{", s["run"], s.get("name"))

    def test_checkout(self):
        uses = [s["uses"] for s in self.wf["jobs"]["spiegeln"]["steps"] if "uses" in s]
        self.assertEqual(uses, [ACTIONS["actions/checkout"]])

    def test_pruefung_vor_dem_hochladen(self):
        self.assertIn("laender/pruefen.py", _schritt(self.wf, "Pruefen")["run"])
        for f in ("user-country-ipv4.csv", "user-country-ipv6.csv"):
            self.assertIn(f, _schritt(self.wf, "Laden")["run"])
        self.assertIn("checksum", _schritt(self.wf, "Laden")["run"])

    def test_vergleich_mit_dem_letzten_stand(self):
        s = _schritt(self.wf, "Pruefen")
        self.assertIn("--alt", s["run"])
        # Nur ein Release ohne Anhang darf ohne Vergleich durch, ein
        # gescheiterter Abruf nicht: kein "|| true", kein "2>/dev/null".
        self.assertNotIn("||", s["run"])
        self.assertNotIn("/dev/null", s["run"])
        # Freigeben geht nur von Hand und steht auf nein.
        an = self.wf.get("on", self.wf.get(True))
        schalter = an["workflow_dispatch"]["inputs"]["grosse_aenderung"]
        self.assertEqual((schalter["type"], schalter["default"]), ("boolean", False))
        self.assertEqual(s["env"]["GROSSE_AENDERUNG"], "${{ inputs.grosse_aenderung }}")
        self.assertIn('[ "$GROSSE_AENDERUNG" = "true" ]', s["run"])

    def test_json_als_letztes(self):
        lauf = _schritt(self.wf, "Veroeffentlichen")["run"]
        gz = lauf.index("dist/laender.csv.gz --clobber")
        summe = lauf.index("dist/laender.csv.gz.sha256 --clobber")
        stand = lauf.index("dist/laender.json --clobber")
        self.assertLess(gz, stand)
        self.assertLess(summe, stand)
        self.assertIn("--latest=false", lauf)

    def test_nur_neuer_inhalt(self):
        self.assertEqual(_schritt(self.wf, "Veroeffentlichen")["if"], "env.NEU == 'ja'")

    def test_halber_upload_wird_nachgeholt(self):
        # Scheiterte zuletzt der Upload von laender.json (oder der erste Lauf),
        # darf die gleiche Summe ihn nicht fuer immer auslassen.
        lauf = _schritt(self.wf, "Vergleichen")["run"]
        self.assertIn("laender.json", lauf)
        self.assertIn("--json assets", lauf)

    def test_forgejo(self):
        s = _schritt(self.wf, "Forgejo")
        self.assertTrue(s["continue-on-error"])
        self.assertEqual(s["if"], "vars.FORGEJO_AKTIV == 'ja'")
        self.assertIn("--summe laender.csv.gz.sha256", s["run"])
        self.assertIn("werkzeug/forgejo_release.py", s["run"])
        self.assertNotIn("http", s["env"]["FORGEJO_URL"])


if __name__ == "__main__":
    unittest.main()
