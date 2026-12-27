"""
tests/test_gguf_sentry_workflows.py -- gguf-sentry: Sperrliste und Paket.

Der Abgleich liest fremden Text und darf deshalb nichts schreiben ausser dem
Issue; veroeffentlicht wird nur, was auf main gepusht wurde und die Pruefung
besteht.
"""
import os
import unittest
from typing import Any

import yaml

from tests import ACTIONS, WURZEL


def _laden(name) -> Any:
    with open(os.path.join(WURZEL, ".github", "workflows", name), encoding="utf-8") as f:
        return yaml.safe_load(f)


def _an(wf) -> dict:
    return wf.get("on", wf.get(True))


class TestBeide(unittest.TestCase):
    def test_kein_ausdruck_in_einer_shellzeile_und_rechte_nur_im_job(self):
        for name in ("gguf-sentry-blocklist.yml", "gguf-sentry-compare.yml", "gguf-sentry.yml"):
            wf = _laden(name)
            self.assertEqual(wf["permissions"], {}, name)
            for job in wf["jobs"].values():
                self.assertEqual([s["uses"] for s in job["steps"] if "uses" in s and s.get("name") != "Herkunftsnachweis"],
                                 [ACTIONS["actions/checkout"]])
                for s in job["steps"]:
                    self.assertNotIn("${{", s.get("run", ""), name)


class TestVeroeffentlichen(unittest.TestCase):
    def setUp(self):
        self.wf = _laden("gguf-sentry-blocklist.yml")
        self.job = self.wf["jobs"]["veroeffentlichen"]
        self.lauf = {s.get("name"): s.get("run", "") for s in self.job["steps"]}

    def test_nur_main_und_nur_die_liste(self):
        an = _an(self.wf)
        self.assertEqual(sorted(an), ["push", "workflow_dispatch"])
        self.assertEqual(an["push"], {"branches": ["main"], "paths": ["gguf-sentry/src/gguf_sentry/sperrliste.json"]})
        self.assertEqual(self.job["if"], "github.ref == 'refs/heads/main'")
        self.assertEqual(self.job["permissions"], {"contents": "write"})

    def test_pruefen_vor_dem_hochladen_summe_zuletzt(self):
        self.assertIn("gguf-sentry/blocklist/pruefen.py", self.lauf["Pruefen"])
        self.assertIn("--alt alt.json", self.lauf["Pruefen"])
        # Hakt GitHub, darf "nie rueckwaerts" nicht still entfallen.
        self.assertNotIn("2>/dev/null", self.lauf["Pruefen"])
        self.assertIn("release not found", self.lauf["Pruefen"])
        hoch = self.lauf["Veroeffentlichen"]
        self.assertLess(hoch.index("dist/blocklist.json --clobber"),
                        hoch.index("dist/blocklist.json.sha256 --clobber"))
        self.assertIn("--latest=false", hoch)
        namen = [s.get("name") for s in self.job["steps"]]
        self.assertLess(namen.index("Pruefen"), namen.index("Veroeffentlichen"))

    def test_forgejo(self):
        s = next(s for s in self.job["steps"] if s.get("name") == "Forgejo")
        self.assertTrue(s["continue-on-error"])
        self.assertEqual(s["if"], "vars.FORGEJO_AKTIV == 'ja'")
        self.assertIn("--summe blocklist.json.sha256", s["run"])
        self.assertNotIn("http", s["env"]["FORGEJO_URL"])


class TestAbgleich(unittest.TestCase):
    def setUp(self):
        self.wf = _laden("gguf-sentry-compare.yml")
        self.job = self.wf["jobs"]["abgleichen"]
        self.lauf = "\n".join(s.get("run", "") for s in self.job["steps"])

    def test_taeglich_und_von_hand(self):
        self.assertEqual(sorted(_an(self.wf)), ["schedule", "workflow_dispatch"])
        self.assertRegex(_an(self.wf)["schedule"][0]["cron"], r"^\d+ \d+ \* \* \*$")

    def test_darf_nur_issues_schreiben(self):
        self.assertEqual(self.job["permissions"], {"contents": "read", "issues": "write"})

    def test_fremde_datei_wird_nie_ausgefuehrt(self):
        # Als .txt abgelegt und nur an den Abgleich gereicht.
        self.assertNotIn("python3 check", self.lauf)
        self.assertEqual(self.lauf.count("python3 "), 1)
        self.assertIn("--max-filesize", self.lauf)

    def test_ein_issue_das_fortgeschrieben_wird(self):
        for befehl in ("gh issue list --state open", "gh issue create", "gh issue edit", "gh issue close"):
            self.assertIn(befehl, self.lauf)
        self.assertNotIn("--body \"$(", self.lauf)            # fremder Text nur als Datei

    def test_eigenes_label_und_nie_ein_fremdes_issue(self):
        # Das Label trennt sie von echten Issues; angefasst wird nur, was auch
        # den Titel traegt.
        self.assertEqual(self.job["env"]["LABEL"], "block-list")
        self.assertLess(self.lauf.index("gh label create"), self.lauf.index("gh issue list"))
        self.assertIn('gh issue create --title "$TITEL" --label "$LABEL"', self.lauf)
        self.assertIn('gh issue list --state open --label "$LABEL"', self.lauf)
        self.assertIn("select(.title == env.TITEL)", self.lauf)


class TestPaket(unittest.TestCase):
    def setUp(self):
        self.wf = _laden("gguf-sentry.yml")
        self.job = self.wf["jobs"]["bauen"]

    def test_nur_von_hand_und_nur_main(self):
        self.assertEqual(list(_an(self.wf)), ["workflow_dispatch"])
        self.assertEqual(self.job["if"], "github.ref == 'refs/heads/main'")

    def test_gebautes_rad_laeuft_vor_dem_hochladen(self):
        namen = [s.get("name") for s in self.job["steps"]]
        self.assertLess(namen.index("Probe"), namen.index("Veroeffentlichen"))
        hoch = next(s["run"] for s in self.job["steps"] if s.get("name") == "Veroeffentlichen")
        self.assertNotIn("--clobber", hoch)                 # eine Fassung aendert sich nie
        # Steht sie schon, laeuft nur noch der Forgejo-Schritt -- sonst fehlte
        # sie dort fuer immer, wenn Forgejo beim ersten Mal nicht da war.
        schon = next(s["run"] for s in self.job["steps"] if s.get("name") == "Schon da")
        self.assertIn("isDraft", schon)
        self.assertLess(schon.index("exit 0"), schon.index("NEU=ja"))
        for s in self.job["steps"]:
            if s.get("name") in ("Herkunftsnachweis", "Veroeffentlichen"):
                self.assertEqual(s["if"], "env.NEU == 'ja'")

    def test_probe_bricht_bei_jedem_fehler_ab(self):
        # "a && b" haelt eine Shell mit -e nicht an, wenn a falsch ist.
        probe = next(s["run"] for s in self.job["steps"] if s.get("name") == "Probe")
        self.assertNotIn("&&", probe)
        self.assertIn('[ "${rc:-0}" = "1" ]\n', probe)

    def test_lizenz_reist_mit_der_liste(self):
        lauf = "\n".join(s.get("run", "") for s in
                         _laden("gguf-sentry-blocklist.yml")["jobs"]["veroeffentlichen"]["steps"])
        self.assertIn("gguf-sentry/NOTICE.md", lauf)


if __name__ == "__main__":
    unittest.main()
