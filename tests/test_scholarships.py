"""Run with:  python -m unittest discover -s tests"""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scholarships import checker, digest, match, site  # noqa: E402

RULES = match.load_rules()
AWARDS = {a["id"]: a for a in match.load_awards()}
TODAY = date(2026, 12, 1)


def status(award_id, private):
    return match.evaluate(AWARDS[award_id], RULES, private)


class Matching(unittest.TestCase):
    def test_blank_private_fields_mean_check_not_excluded(self):
        self.assertEqual(status("goldwater", {}), "Check")          # citizenship + GPA unknown
        self.assertEqual(status("gilman", {}), "Check")             # Pell unknown
        self.assertEqual(status("unico-marconi", {"gpa": 3.5}), "Check")

    def test_gpa_floor_excludes_when_known(self):
        self.assertEqual(status("phikappaphi-abroad", {"gpa": 3.49}), "Excluded")
        self.assertNotEqual(status("phikappaphi-abroad", {"gpa": 3.9}), "Excluded")

    def test_citizenship(self):
        self.assertEqual(status("goldwater", {"gpa": 3.5, "citizenship": "us_citizen"}), "Eligible")
        self.assertEqual(status("goldwater", {"gpa": 3.5, "citizenship": "permanent_resident"}), "Eligible")
        self.assertEqual(status("astronaut", {"citizenship": "permanent_resident"}), "Excluded")

    def test_false_private_requirement_excludes(self):
        self.assertEqual(status("gilman", {"citizenship": "us_citizen", "pell_grant": False, "financial_need": True}), "Excluded")
        self.assertEqual(status("unico-alessio", {"gpa": 3.5, "citizenship": "us_citizen", "southern_italian_heritage": False}), "Excluded")

    def test_future_when_class_year_is_later(self):
        self.assertEqual(status("truman", {}), "Future")
        self.assertEqual(status("nsf-grfp", {}), "Future")
        self.assertEqual(status("tbp-scholarship", {}), "Future")

    def test_never_requirements_exclude(self):
        self.assertEqual(status("tops", {}), "Excluded")             # Louisiana institutions only
        self.assertEqual(status("1931e", {}), "Excluded")            # freshmen only

    def test_public_fact_counts_as_met(self):
        self.assertEqual(status("dg-merit", {}), "Eligible")         # Delta Gamma member is public

    def test_conflict_forces_check(self):
        self.assertEqual(status("astronaut", {"citizenship": "us_citizen"}), "Check")

    def test_every_requires_token_is_mapped(self):
        mapped = set(RULES["requires_map"]) | set(RULES["public_facts_true"])
        used = {t for a in AWARDS.values() for t in a["eligibility"].get("requires", [])}
        self.assertEqual(used - mapped, set())

    def test_ids_unique_and_fields_present(self):
        awards = match.load_awards()
        self.assertEqual(len({a["id"] for a in awards}), len(awards))
        for a in awards:
            for f in ("id", "name", "category", "url", "eligibility", "verified", "recurs"):
                self.assertIn(f, a, a["id"])
            self.assertIn(a["category"], ("External", "U-M", "Louisiana", "Org"))


class Deadlines(unittest.TestCase):
    def test_expired_annual_deadline_rolls_to_closed(self):
        a = {"id": "x", "deadline": date(2026, 3, 15), "deadline_text": "Mar 15", "recurs": "annual"}
        r = match.effective_deadline(a, {}, TODAY)
        self.assertTrue(r["closed"])
        self.assertIsNone(r["deadline"])
        self.assertIn("Closed (reopens ~Mar)", r["text"])

    def test_future_deadline_untouched_and_overlay_applies(self):
        a = {"id": "x", "deadline": date(2027, 3, 15), "deadline_text": "Mar 15", "recurs": "annual"}
        self.assertEqual(match.effective_deadline(a, {}, TODAY)["deadline"], date(2027, 3, 15))
        r = match.effective_deadline(a, {"x": {"deadline": "2027-04-01", "note": "Deadline now 2027-04-01"}}, TODAY)
        self.assertEqual(r["deadline"], date(2027, 4, 1))
        self.assertTrue(r["auto_updated"])

    def test_amount_value(self):
        self.assertEqual(match.amount_value("Up to $7,500 per year (also $1,000)"), 7500)
        self.assertEqual(match.amount_value("NOT STATED"), 0)


class Checker(unittest.TestCase):
    def test_key_fields(self):
        text = "Apply by March 15, 2027 for $2,500 awards. Opens 1 Dec 2026. Also due May 1."
        dates, money = checker.key_fields(text, TODAY)
        self.assertEqual(dates, ["2026-12-01", "2027-03-15"])   # "May 1" has no year: ignored
        self.assertEqual(money, ["$2,500"])

    def test_text_and_links_skip_nav_and_scripts(self):
        text, links = checker.page_text_and_links(
            "<nav>MENU</nav><script>var a=1</script><p>Hello <a href='/x'>Scholarship X</a></p>")
        self.assertEqual(text, "Hello Scholarship X")
        self.assertEqual(links, [("/x", "Scholarship X")])

    def test_deadline_auto_update_and_gone_flag(self):
        awards = [{"id": "a", "name": "A", "url": "https://e.test/a", "deadline": date(2027, 3, 15), "amount": "$1,000"}]
        state = {"pages": {"https://e.test/a": {"dates": ["2027-03-15"], "money": ["$1,000"], "fails": 0}}}
        pages = iter([("ok", "Deadline April 1, 2027. Award $1,500.", [], ""), ("gone", "", [], "HTTP 404"), ("gone", "", [], "HTTP 404")])
        orig = checker.fetch
        checker.fetch = lambda url, s, timeout=25: next(pages)
        try:
            ev = checker.check_awards(awards, state, TODAY, session=object(), delay=0)
            self.assertEqual(state["overlay"]["a"]["deadline"], "2027-04-01")
            self.assertEqual(ev[0]["deadline_update"]["new"], "2027-04-01")
            self.assertEqual(state["overlay"]["a"].get("amount"), "$1,500")
            self.assertEqual(checker.check_awards(awards, state, TODAY, session=object(), delay=0), [])  # 1st failure: not flagged yet
            ev = checker.check_awards(awards, state, TODAY, session=object(), delay=0)
            self.assertEqual(ev[0]["type"], "page_gone")                                              # 2nd in a row: flagged
        finally:
            checker.fetch = orig

    def test_shared_pages_are_not_auto_updated(self):
        awards = [{"id": "a", "name": "A", "url": "https://e.test/u", "deadline": date(2027, 3, 15), "amount": "$1,000"},
                  {"id": "b", "name": "B", "url": "https://e.test/u", "deadline": date(2027, 3, 15), "amount": "$2,000"}]
        state = {"pages": {"https://e.test/u": {"dates": ["2027-03-15"], "money": [], "fails": 0}}}
        orig = checker.fetch
        checker.fetch = lambda url, s, timeout=25: ("ok", "Deadline April 1, 2027", [], "")
        try:
            ev = checker.check_awards(awards, state, TODAY, session=object(), delay=0)
            self.assertNotIn("deadline_update", ev[0])
            self.assertFalse(state.get("overlay"))
        finally:
            checker.fetch = orig

    def test_index_links_baseline_then_queue(self):
        with tempfile.TemporaryDirectory() as d:
            q = Path(d) / "q.yaml"
            q.write_text("leads:\n")
            src = [{"url": "https://e.test/i", "role": "index", "status": "read", "category": "Org"}]
            state = {}
            orig = checker.fetch
            try:
                checker.fetch = lambda u, s, timeout=25: ("ok", "", [("https://e.test/a", "Old Scholarship")], "")
                self.assertEqual(checker.check_indexes(src, [], state, q, TODAY, session=object(), delay=0), [])   # baseline
                checker.fetch = lambda u, s, timeout=25: ("ok", "", [("https://e.test/a", "Old Scholarship"), ("https://e.test/b", "New Fellowship"), ("https://e.test/c", "About us")], "")
                leads = checker.check_indexes(src, [], state, q, TODAY, session=object(), delay=0)
            finally:
                checker.fetch = orig
            self.assertEqual([l["name"] for l in leads], ["New Fellowship"])
            parsed = yaml.safe_load(q.read_text())["leads"]
            self.assertEqual(parsed[0]["name"], "New Fellowship")


class Reminders(unittest.TestCase):
    def row(self, rid, deadline, status="Eligible"):
        return {"id": rid, "name": rid, "status": status, "closed": False, "deadline": deadline, "category": "Org",
                "amount": "$1", "deadline_text": "", "url": "https://e.test", "sponsor": "", "auto_updated": False}

    def test_reminders_fire_once(self):
        rows = [self.row("a", "2026-12-31"), self.row("b", "2027-01-30"), self.row("c", "2026-12-31", "Future"),
                self.row("d", "2026-12-04", "Check")]
        due = digest.due_reminders(rows, {}, TODAY, [30, 14, 3])
        self.assertEqual([x["row"]["id"] for x in due], ["d", "a"])          # b is 60 days out; c is Future
        self.assertEqual(due[0]["days"], 3)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            summary = {"date": "2026-12-01", "reminders": [{"row": x["row"], "days": x["days"], "keys": x["keys"]} for x in due]}
            digest.mark_sent(summary, path)
            state = digest.load_state(path)
        self.assertEqual(digest.due_reminders(rows, state, TODAY, [30, 14, 3]), [])      # no duplicates
        later = date(2026, 12, 17)                                                        # 14 days before Dec 31: a already covered by "30"? no, new key
        again = digest.due_reminders(rows, state, later, [30, 14, 3])
        self.assertEqual([x["row"]["id"] for x in again], ["a"])
        self.assertTrue(any(k.endswith("|14") for k in again[0]["keys"]))

    def test_new_deadline_gets_new_reminders(self):
        rows = [self.row("a", "2027-02-01")]
        state = {"reminders_sent": {"a|2026-12-31|30": "x", "a|2026-12-31|14": "x", "a|2026-12-31|3": "x"}}
        self.assertEqual(digest.due_reminders(rows, state, date(2027, 1, 20), [30, 14, 3])[0]["days"], 12)

    def test_first_run_does_not_announce_everything_as_new(self):
        rows = [dict(self.row("a", "2027-06-01"), status="Eligible")]
        s = digest.build_summary(rows, [], [], {}, TODAY, RULES)
        self.assertTrue(s["baseline"])
        self.assertEqual(s["new"], [])
        s2 = digest.build_summary(rows + [self.row("z", "2027-06-02")], [], [], {"known_ids": ["a"]}, TODAY, RULES)
        self.assertEqual([r["id"] for r in s2["new"]], ["z"])

    def test_changed_deadline_reported(self):
        rows = [self.row("a", "2027-04-01")]
        s = digest.build_summary(rows, [], [], {"known_ids": ["a"], "last_deadlines": {"a": "2027-03-15"}}, TODAY, RULES)
        self.assertEqual(s["changed"][0]["old"], "2027-03-15")

    def test_no_news_means_no_email_text(self):
        s = digest.build_summary([self.row("a", "2027-09-01")], [], [], {"known_ids": ["a"]}, TODAY, RULES)
        self.assertFalse(digest.has_news(s))
        self.assertEqual(digest.sections(s), ([], []))


class Privacy(unittest.TestCase):
    PRIVATE = {"gpa": 3.4912345, "citizenship": "us_citizen", "financial_need": True, "pell_grant": True,
               "woman": True, "italian_heritage": True, "other_notes": "SENTINEL-PRIVATE-NOTE"}

    def test_published_json_has_no_private_data_or_reasons(self):
        rows = match.evaluate_all(match.load_awards(), RULES, self.PRIVATE, {}, TODAY)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "s.json"
            site.build(rows, {}, "2026-12-01T06:00", 30, out)
            blob = out.read_text()
        data = json.loads(blob)
        for needle in ("3.4912345", "SENTINEL-PRIVATE-NOTE", '"eligibility"', '"requires"', "profile_private", "financial_need"):
            self.assertNotIn(needle, blob)
        self.assertNotIn("Excluded", {a["status"] for a in data["awards"]})
        for a in data["awards"]:
            self.assertNotIn("min_gpa", a)

    def test_email_has_no_private_data(self):
        rows = match.evaluate_all(match.load_awards(), RULES, self.PRIVATE, {}, TODAY)
        s = digest.build_summary(rows, [], [], {}, TODAY, RULES)
        text = "\n".join(digest.sections(s)[0]) + json.dumps(s)
        for needle in ("3.4912345", "SENTINEL-PRIVATE-NOTE", "eligibility"):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
