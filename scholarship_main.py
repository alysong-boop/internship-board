"""Daily scholarship job: check award pages -> match to your profile -> rebuild docs/scholarships.json.

  python scholarship_main.py                  real run: updates data/scholarship_state.json, docs/scholarships.json,
                                              scholarships/review_queue.yaml, .run/scholarship_summary.json
  python scholarship_main.py --dry-run        prints everything it would do; writes nothing, emails nothing
  python scholarship_main.py --dry-run --offline    same, without fetching any web page (matching only)
  python scholarship_main.py --only goldwater       check just one award's page (id from scholarships.yaml)
  python scholarship_main.py --research-report      what the monthly "refresh research" session should look at

Email is sent by notify.py (one combined email with the internship digest).
"""
import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from scholarships import checker, digest, match, site

ROOT = Path(__file__).parent
SCH = ROOT / "scholarships"
SUMMARY = ROOT / ".run" / "scholarship_summary.json"
QUEUE = SCH / "review_queue.yaml"


def today_et(rules):
    ov = rules["profile"].get("today_override")
    if ov:
        return ov if isinstance(ov, date) else datetime.strptime(str(ov), "%Y-%m-%d").date()
    return datetime.now(ZoneInfo("America/New_York")).date()


def report(rows, summary, events, leads, today):
    groups = {s: [r for r in rows if r["status"] == s] for s in match.STATUSES}
    for s in ("Eligible", "Check", "Future"):
        print(f"\n=== {s.upper()} ({len(groups[s])}) ===")
        key = lambda r: (r["deadline"] or "9999", r["name"])
        for r in sorted(groups[s], key=key):
            left = match.days_left(r, today)
            tag = f"{left:>4}d" if left is not None else "   --"
            print(f"  {tag} {r['deadline'] or '          '} {r['category'][:9]:9} {r['name'][:70]}")
    print(f"\n=== EXCLUDED (hidden): {len(groups['Excluded'])} ===")
    if events:
        print("\n=== PAGE EVENTS ===")
        for e in events:
            extra = e.get("detail") or ", ".join(
                f"{k}={e[k]}" for k in ("added_dates", "removed_dates", "added_money", "removed_money") if e.get(k))
            print(f"  {e['type']}: {e['name'][:60]} {extra[:160]}")
    if leads:
        print("\n=== NEW LEADS (would be queued as Needs review) ===")
        for l in leads:
            print(f"  {l['name'][:70]} <- {l['found_on']}")
    stext, _ = digest.sections(summary)
    print("\n=== EMAIL SECTION PREVIEW (not sent) ===")
    print("\n".join(stext) if stext else "(nothing to send today)")


def research_report(awards, rows, sources, state, today):
    print(f"Research report for {today}\n")
    print("-- Awards whose deadline is unknown or has passed (find the next cycle's dates):")
    for r in rows:
        if r["status"] in ("Eligible", "Check", "Future") and (r["closed"] or not r["deadline"]):
            print(f"  [{r['status']}] {r['name'][:70]} | {r['deadline_text'][:90]}")
    print("\n-- Awards not re-verified for 60+ days:")
    for a in awards:
        v = a.get("verified")
        v = v if isinstance(v, date) else datetime.strptime(str(v), "%Y-%m-%d").date()
        if (today - v).days >= 60:
            print(f"  {a['name'][:70]} (verified {v})")
    print("\n-- Sources that could not be read (try again, or find a new URL):")
    for s in sources:
        if s.get("status") in ("blocked", "not_found"):
            print(f"  [{s['status']}] {s['name']} {s.get('url', '')} | {s.get('note', '')[:100]}")
    print("\n-- Pages flagged as gone by the daily job:")
    for u, p in (state.get("pages") or {}).items():
        if p.get("status") == "gone":
            print(f"  {u}")
    print("\n-- Needs review queue:")
    if QUEUE.exists():
        for l in (yaml.safe_load(QUEUE.read_text()) or {}).get("leads", []):
            print(f"  {l['name'][:80]} <- {l.get('found_on', '')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--offline", action="store_true", help="do not fetch any web page")
    ap.add_argument("--only", help="check only this award id's page")
    ap.add_argument("--research-report", action="store_true")
    args = ap.parse_args()

    awards = match.load_awards()
    rules = match.load_rules()
    sources = match.load_yaml(SCH / "sources.yaml")["sources"]
    private, source = match.load_private_profile()
    today = today_et(rules)
    state = digest.load_state()
    print(f"Profile source: {source}" + ("  (WARNING: no private profile; every dependent award shows Check)" if source == "none" else ""))

    events, leads = [], []
    if not args.offline and not args.research_report:
        only = {args.only} if args.only else None
        events = checker.check_awards(awards, state, today, only=only)
        if not only:
            leads = checker.check_indexes(sources, awards, state, QUEUE, today, dry_run=args.dry_run)

    rows = match.evaluate_all(awards, rules, private, state.get("overlay"), today)
    if args.research_report:
        research_report(awards, rows, sources, state, today)
        return 0
    summary = digest.build_summary(rows, events, leads, state, today, rules)
    counts = Counter(r["status"] for r in rows)
    print(f"{len(rows)} awards: " + ", ".join(f"{counts[s]} {s}" for s in match.STATUSES))

    if args.dry_run:
        report(rows, summary, events, leads, today)
        print("\nDry run: nothing written, nothing emailed.")
        return 0

    digest.commit_state(state, rows, summary, today)
    digest.save_state(state)
    now = datetime.now(ZoneInfo("America/New_York")).isoformat(timespec="minutes")
    site.build(rows, state, now, rules.get("deadline_highlight_days", 30))
    SUMMARY.parent.mkdir(exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=1))
    print("Wrote data/scholarship_state.json, docs/scholarships.json, .run/scholarship_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
