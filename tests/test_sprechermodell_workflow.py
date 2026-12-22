"""
tests/test_sprechermodell_workflow.py -- die feste Kopie des Sprechermodells.

Nur von Hand, die Summe steht im Workflow, und ein vorhandener Tag wird nie
ueberschrieben: Remi AI haelt genau diese Datei fest.
"""
import os
import unittest

import yaml

from tests import WURZEL


class TestSprechermodell(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(WURZEL, ".github", "workflows", "sprechermodell.yml"), encoding="utf-8") as f:
            self.wf = yaml.safe_load(f)
        self.job = self.wf["jobs"]["kopieren"]
        self.lauf = next(s["run"] for s in self.job["steps"] if s.get("name") == "Veroeffentlichen")

    def test_nur_von_hand_und_nur_main(self):
        self.assertEqual(list(self.wf.get("on", self.wf.get(True))), ["workflow_dispatch"])
        self.assertEqual(self.job["if"], "github.ref == 'refs/heads/main'")
        self.assertEqual(self.wf["permissions"], {})
        for s in self.job["steps"]:
            self.assertNotIn("${{", s.get("run", ""))

    def test_summe_vor_dem_hochladen(self):
        self.assertRegex(self.job["env"]["SUMME"], r"^[0-9a-f]{64}$")
        self.assertLess(self.lauf.index("sha256sum -c"), self.lauf.index("gh release create"))

    def test_nie_ueberschreiben(self):
        self.assertNotIn("--clobber", self.lauf)
        self.assertLess(self.lauf.index("exit 0"), self.lauf.index("curl"))

    def test_halber_lauf_bleibt_nicht_gruen(self):
        self.assertIn("isDraft", self.lauf)
        self.assertIn("exit 1", self.lauf)

    def test_lizenz_reist_mit(self):
        self.assertIn("dist/LICENSE", self.lauf)
        with open(os.path.join(WURZEL, "sprechermodell", "LICENSE"), encoding="utf-8") as f:
            self.assertIn("Apache License", f.read(200))


if __name__ == "__main__":
    unittest.main()
