"""Run with:  python -m unittest discover -s tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filter import evaluate, hits, is_us, location_tier, parse_eligibility, parse_term  # noqa: E402
import merge  # noqa: E402

CFG = yaml.safe_load((ROOT / "keywords.yaml").read_text())
FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "postings.json").read_text())


class FilterFixtures(unittest.TestCase):
    def test_fixtures(self):
        for fx in FIXTURES:
            with self.subTest(fx["name"]):
                result = evaluate(fx["posting"], CFG)
                for field, expected in fx["expect"].items():
                    self.assertEqual(result.get(field), expected, f"{fx['name']}: {field}")


class Keywords(unittest.TestCase):
    def test_whole_words(self):
        self.assertEqual(hits("Internal Audit Lead", ["intern"]), [])
        self.assertEqual(hits("Summer Interns - R&D", ["intern", "R&D"]), ["intern", "R&D"])
        self.assertEqual(hits("Co-Op, Process Engineering", ["co-op"]), ["co-op"])
        self.assertEqual(hits("Coop student", ["co-op"]), ["co-op"])

    def test_short_caps_are_case_sensitive(self):
        self.assertEqual(hits("Make it happen intern", ["IT"]), [])
        self.assertEqual(hits("IT Intern", ["IT"]), ["IT"])


class Eligibility(unittest.TestCase):
    def check(self, text, expected):
        self.assertEqual(parse_eligibility(text, CFG), expected, text)

    def test_ok(self):
        self.check("Open to rising juniors and seniors", "rising junior OK")
        self.check("Must have completed sophomore year", "rising junior OK")
        self.check("Expected graduation between December 2028 and June 2029", "rising junior OK")
        self.check("Graduating in May 2028 or later", "rising junior OK")
        self.check("Must be enrolled in an advanced degree program if graduating before May 2027", "rising junior OK")

    def test_seniors_only(self):
        self.check("Must be a rising senior", "seniors only")
        self.check("Anticipated graduation date of December 2027 - May 2028", "seniors only")
        self.check("Juniors and seniors pursuing a BS in engineering", "seniors only")
        self.check("Rising seniors and master's students. Expected graduation date after August 2027.", "seniors only")

    def test_split_digits_in_html(self):
        from fetchers.base import strip_html
        text = strip_html("<p>graduation date between December 202<span>7</span> and May 202<b>9</b>.</p><p>Next</p>")
        self.assertIn("December 2027 and May 2029.", text)
        self.check(text, "rising junior OK")

    def test_unclear(self):
        self.check("Currently enrolled in a bachelor's program. The company was founded in 2030.", "unclear")


class Terms(unittest.TestCase):
    def test_terms(self):
        self.assertEqual(parse_term("Summer 2027 R&D Intern", ""), "Summer 2027")
        self.assertEqual(parse_term("Internship '27: R&D", ""), "Summer 2027")
        self.assertEqual(parse_term("2026 Summer Intern", ""), "other")
        self.assertEqual(parse_term("Fall Co-op, Process Development", ""), "other")
        self.assertEqual(parse_term("2027 Co-Op: R&D Packaging (6 months, Jan. start)", ""), "other")
        self.assertEqual(parse_term("2027 Analytical Development Co-Op (June - Dec)", ""), "Summer 2027")
        self.assertEqual(parse_term("R&D Intern", "This is a 12-week Summer 2027 internship."), "Summer 2027")
        self.assertEqual(parse_term("R&D Intern", "Our summer 2026 program runs May to August."), "other")
        self.assertEqual(parse_term("R&D Intern", "Join us."), "unspecified")


class Locations(unittest.TestCase):
    def test_us(self):
        for loc in ["Cambridge, MA", "US - Illinois - Chicago", "Remote", "United States - Remote", "Rahway, New Jersey"]:
            self.assertTrue(is_us(loc, None, tuple(CFG["non_us_hints"])), loc)
        for loc in ["Toronto, Canada", "Basel", "Dublin, Ireland"]:
            self.assertFalse(is_us(loc, None, tuple(CFG["non_us_hints"])), loc)
        self.assertFalse(is_us("Cambridge", "United Kingdom"))


class FoodQuality(unittest.TestCase):
    def test_quality_titles_kept_only_at_food_companies(self):
        base = {"location": "Chicago, IL", "description": "Support the plant team this summer."}
        for title in ["Quality Intern", "Food Safety Intern", "FSQA Intern", "QA Co-op"]:
            self.assertTrue(evaluate({**base, "title": title, "industry": "food"}, CFG)["keep"], title)
            self.assertFalse(evaluate({**base, "title": title, "industry": "pharma"}, CFG)["keep"], title)

    def test_exclusions_and_term_still_apply(self):
        base = {"location": "Chicago, IL", "description": "", "industry": "food"}
        for title in ["Software Quality Intern", "Quality Intern Fall 2027", "Quality Engineer"]:
            self.assertFalse(evaluate({**base, "title": title}, CFG)["keep"], title)


class NewOrleansPriority(unittest.TestCase):
    def test_location_tier(self):
        cases = {
            "New Orleans, LA": "priority",
            "Hahnville (LA, USA)": "priority",
            "US - Louisiana - Norco": "priority",
            "Belle Chasse, Louisiana, United States": "priority",
            "Chicago, IL; New Orleans, LA": "priority",
            "Baton Rouge, Louisiana": "nearby",
            "US - Geismar, LA": "nearby",
            "Norco, CA": "",
            "Covington, KY": "",
            "Orleans, France": "",
            "Houston, TX": "",
        }
        for loc, expected in cases.items():
            self.assertEqual(location_tier(loc, CFG), expected, loc)

    def test_looser_keywords_and_boost_near_new_orleans(self):
        posting = {"title": "Quality Intern", "description": "Support the plant team this summer."}
        kept = evaluate({**posting, "location": "Chalmette, LA"}, CFG)
        self.assertTrue(kept["keep"])
        self.assertEqual(kept["priority"], "priority")
        self.assertGreaterEqual(kept["score"], 15)
        dropped = evaluate({**posting, "location": "Chicago, IL"}, CFG)
        self.assertEqual(dropped["reason"], "no R&D keywords")

    def test_exclusions_still_apply_near_new_orleans(self):
        result = evaluate({"title": "Marketing Intern", "location": "New Orleans, LA", "description": ""}, CFG)
        self.assertFalse(result["keep"])

    def test_email_puts_new_orleans_first(self):
        import notify
        base = {"location": "x", "eligibility_flag": "unclear", "url": "https://example.com"}
        summary = {"date": "2026-11-28", "failed": [], "new": [
            {**base, "company": "A", "title": "R&D Intern", "industry": "food", "priority": ""},
            {**base, "company": "B", "title": "Process Intern", "industry": "chemicals", "priority": "priority"}]}
        subject, text, _ = notify.compose(summary, "https://board")
        self.assertTrue(subject.startswith("★ 1 near New Orleans"))
        self.assertLess(text.index("NEW ORLEANS AREA"), text.index("FOOD"))


class Merge(unittest.TestCase):
    def kept(self, job_id="1", title="R&D Intern"):
        return {"company": "Acme", "job_id": job_id, "title": title, "industry": "food", "location": "Ann Arbor, MI",
                "remote": False, "url": "u", "posted": None, "term": "unspecified", "eligibility_flag": "unclear",
                "source": "greenhouse", "feed": "Acme", "matched": [], "score": 3}

    def test_new_then_closed_then_never_deleted(self):
        store, new = merge.merge({"postings": []}, [self.kept()], set(), {"Acme"}, "2026-11-01")
        self.assertEqual(len(new), 1)
        store, new = merge.merge(store, [], {"Acme::1"}, {"Acme"}, "2026-11-02")
        self.assertEqual((new, store["postings"][0]["last_seen"], store["postings"][0]["status"]), ([], "2026-11-02", "open"))
        store, _ = merge.merge(store, [], set(), {"Acme"}, "2026-11-03")
        p = store["postings"][0]
        self.assertEqual((p["status"], p["last_seen"], p["first_seen"]), ("closed", "2026-11-02", "2026-11-01"))

    def test_failed_feed_does_not_close(self):
        store, _ = merge.merge({"postings": []}, [self.kept()], set(), {"Acme"}, "2026-11-01")
        store, _ = merge.merge(store, [], set(), set(), "2026-11-02")
        self.assertEqual(store["postings"][0]["status"], "open")

    def test_fallback_dedupe_on_title_and_location(self):
        store, _ = merge.merge({"postings": []}, [self.kept("1")], set(), {"Acme"}, "2026-11-01")
        store, new = merge.merge(store, [self.kept("99")], set(), {"Acme"}, "2026-11-02")
        self.assertEqual((len(store["postings"]), new, store["postings"][0]["id"]), (1, [], "Acme::99"))

    def test_deadline_passed_closes_even_if_still_listed(self):
        k = dict(self.kept(), deadline="2026-12-10")
        store, _ = merge.merge({"postings": []}, [k], set(), {"Acme"}, "2026-12-10")
        self.assertEqual(store["postings"][0]["status"], "open")  # the deadline day itself is still open
        store, _ = merge.merge(store, [], {"Acme::1"}, {"Acme"}, "2026-12-11")
        p = store["postings"][0]
        self.assertEqual((p["status"], p["closed_reason"]), ("closed", "deadline passed"))

    def test_refetch_without_details_keeps_known_deadline(self):
        store, _ = merge.merge({"postings": []}, [dict(self.kept(), deadline="2027-01-31")], set(), {"Acme"}, "2026-12-01")
        store, _ = merge.merge(store, [self.kept()], set(), {"Acme"}, "2026-12-02")
        self.assertEqual(store["postings"][0]["deadline"], "2027-01-31")

    def test_board_leaves_out_past_deadlines(self):
        import build_site
        store = {"postings": [dict(self.kept("1"), id="Acme::1", status="open", deadline="2026-12-01"),
                              dict(self.kept("2"), id="Acme::2", status="open", deadline="2027-01-15"),
                              dict(self.kept("3"), id="Acme::3", status="open", deadline=None)]}
        real_out, build_site.OUT = build_site.OUT, Path(tempfile.mkdtemp()) / "data.json"
        try:
            data = build_site.build(store, [], today="2026-12-16")
        finally:
            build_site.OUT = real_out
        self.assertEqual([p["id"] for p in data["postings"]], ["Acme::2", "Acme::3"])
        self.assertEqual(data["counts"], {"food": 2})

    def test_recheck_builds_detail_url(self):
        import recheck
        self.assertEqual(recheck.detail_api("https://pg.wd5.myworkdayjobs.com/1000/job/Mason/RD-Intern_R1"),
                         "https://pg.wd5.myworkdayjobs.com/wday/cxs/pg/1000/job/Mason/RD-Intern_R1")


class Deadlines(unittest.TestCase):
    def test_reads_deadline_phrases(self):
        from deadlines import parse_deadline as P
        ref = "2026-11-20"
        self.assertEqual(P("Applications close on January 15, 2027.", ref), "2027-01-15")
        self.assertEqual(P("Application Deadline: Jan. 31", ref), "2027-01-31")  # no year: next Jan 31
        self.assertEqual(P("Please submit your application by 2/1/2027.", ref), "2027-02-01")
        self.assertEqual(P("We are accepting applications until February 28th.", ref), "2027-02-28")
        self.assertEqual(P("Applications will be accepted through 3/15/27.", ref), "2027-03-15")

    def test_ignores_dates_that_are_not_deadlines(self):
        from deadlines import parse_deadline as P
        ref = "2026-11-20"
        self.assertIsNone(P("Must meet deadlines. Internship runs May 26 - August 14, 2027.", ref))
        self.assertIsNone(P("Graduating by May 2029. Start date June 1, 2027.", ref))
        self.assertIsNone(P("Applications may close early due to volume.", ref))
        self.assertIsNone(P("Application deadline: January 15, 2024.", ref))  # stale boilerplate


if __name__ == "__main__":
    unittest.main()
