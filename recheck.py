"""
Rechecks open Workday and SmartRecruiters postings one by one: records each posting's application
deadline (the company's end date, or one written in the description) and closes postings the company
has taken down or stopped accepting applications for.

The daily run only reads details for postings it hasn't seen before, so this is how older postings get
their deadline. Run it from a home network (GitHub's servers are rate-limited by Workday):

    .venv/bin/python recheck.py              # open postings with no deadline that weren't checked this week
    .venv/bin/python recheck.py --all        # every open posting
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import yaml

import build_site
import merge
from deadlines import parse_deadline
from fetchers import base
from fetchers.base import FetchError, Http, strip_html
from fetchers.smartrecruiters import API as SR_API

URL = re.compile(r"^(https://([^.]+)\.[^/]+\.myworkdayjobs\.com)/([^/]+)(/job/.+)$")


def detail_api(url):
    m = URL.match(url or "")
    if not m:
        return None
    host, tenant, site, path = m.groups()
    return f"{host}/wday/cxs/{tenant}/{site}{path}"


def fetch_detail(p, http, sr_ids):
    """Returns (end_date, description, can_apply) for a stored posting, or None if its source isn't supported."""
    if p.get("source") == "workday":
        api = detail_api(p["url"])
        if not api:
            return None
        info = http.get(api).get("jobPostingInfo") or {}
        return info.get("endDate"), strip_html(info.get("jobDescription")), info.get("canApply") is not False
    if p.get("source") == "smartrecruiters" and p["company"] in sr_ids:
        d = http.get(f"{SR_API}/{sr_ids[p['company']]}/postings/{p['job_id']}")
        text = " ".join(strip_html(x.get("text")) for x in ((d.get("jobAd") or {}).get("sections") or {}).values())
        return None, text, d.get("active", True) is not False
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--all", action="store_true", help="recheck postings that already have a deadline too")
    args = ap.parse_args()

    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    store = merge.load()
    companies = yaml.safe_load((build_site.ROOT / "companies.yaml").read_text())["companies"]
    sr_ids = {c["name"]: c["company_id"] for c in companies if c.get("ats") == "smartrecruiters"}
    week_ago = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    todo = [p for p in store["postings"]
            if p.get("status") == "open" and p.get("source") in ("workday", "smartrecruiters")
            and (args.all or (not p.get("deadline") and (p.get("deadline_checked") or "") < week_ago))]
    print(f"Rechecking {len(todo)} open postings...")
    base.WORKDAY_GAP = 6  # slower than the daily run: this is many requests in a row to the same hosts
    http = Http()
    counts = {"deadline": 0, "no deadline": 0, "removed": 0, "not accepting": 0, "error": 0}
    for i, p in enumerate(todo, 1):
        try:
            got = fetch_detail(p, http, sr_ids)
            if got is None:
                counts["error"] += 1
                continue
        except FetchError as e:
            msg = str(e)
            if msg.startswith("HTTP 404") or msg.startswith("HTTP 410"):
                p["status"], p["closed_reason"] = "closed", "removed from company site"
                counts["removed"] += 1
                print(f"  [{i}/{len(todo)}] removed: {p['company']} · {p['title']}")
                continue
            counts["error"] += 1
            print(f"  [{i}/{len(todo)}] could not check {p['company']} · {p['title']}: {msg}")
            if msg.startswith("skipped:"):
                print("Workday is rate-limiting this network; saving what was checked so far.")
                break
            continue
        end_date, text, can_apply = got
        deadline = (end_date or "")[:10] or parse_deadline(text, p.get("posted") or p.get("first_seen") or today)
        p["deadline_checked"] = today
        if deadline:
            p["deadline"] = deadline
            counts["deadline"] += 1
        else:
            counts["no deadline"] += 1
        if not can_apply:
            p["status"], p["closed_reason"] = "closed", "not accepting applications"
            counts["not accepting"] += 1
        elif merge.past_deadline(p, today):
            p["status"], p["closed_reason"] = "closed", "deadline passed"
        if i % 10 == 0:
            merge.save(store)  # keep progress if the run is interrupted
            print(f"  [{i}/{len(todo)}] checked")

    merge.save(store)
    old = build_site.OUT.exists() and json.loads(build_site.OUT.read_text()).get("failed", [])
    build_site.build(store, companies, old or [], today)
    shown = sum(1 for p in store["postings"] if p.get("status") == "open" and not merge.past_deadline(p, today))
    print(", ".join(f"{k}: {v}" for k, v in counts.items()))
    print(f"Board now shows {shown} open postings.")


if __name__ == "__main__":
    main()
