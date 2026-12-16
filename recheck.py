"""
Rechecks open Workday postings one by one: records each posting's application deadline and closes
postings the company has taken down or stopped accepting applications for.

The daily run only reads details for postings it hasn't seen before, so this is how older postings get
their deadline. Run it from a home network (GitHub's servers are rate-limited by Workday):

    .venv/bin/python recheck.py              # open Workday postings with no deadline recorded yet
    .venv/bin/python recheck.py --all        # every open Workday posting
"""
import argparse
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import yaml

import build_site
import merge
from fetchers.base import FetchError, Http

URL = re.compile(r"^(https://([^.]+)\.[^/]+\.myworkdayjobs\.com)/([^/]+)(/job/.+)$")


def detail_api(url):
    m = URL.match(url or "")
    if not m:
        return None
    host, tenant, site, path = m.groups()
    return f"{host}/wday/cxs/{tenant}/{site}{path}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--all", action="store_true", help="recheck postings that already have a deadline too")
    args = ap.parse_args()

    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    store = merge.load()
    todo = [p for p in store["postings"]
            if p.get("status") == "open" and p.get("source") == "workday" and (args.all or not p.get("deadline"))]
    print(f"Rechecking {len(todo)} open Workday postings...")
    http = Http()
    counts = {"deadline": 0, "no deadline": 0, "removed": 0, "not accepting": 0, "error": 0}
    for i, p in enumerate(todo, 1):
        api = detail_api(p["url"])
        if not api:
            counts["error"] += 1
            continue
        try:
            info = http.get(api).get("jobPostingInfo") or {}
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
        deadline = (info.get("endDate") or "")[:10] or None
        if deadline:
            p["deadline"] = deadline
            counts["deadline"] += 1
        else:
            counts["no deadline"] += 1
        if info.get("canApply") is False:
            p["status"], p["closed_reason"] = "closed", "not accepting applications"
            counts["not accepting"] += 1
        elif merge.past_deadline(p, today):
            p["status"], p["closed_reason"] = "closed", "deadline passed"
        if i % 10 == 0:
            print(f"  [{i}/{len(todo)}] checked")

    merge.save(store)
    companies = yaml.safe_load((build_site.ROOT / "companies.yaml").read_text())["companies"]
    old = build_site.OUT.exists() and __import__("json").loads(build_site.OUT.read_text()).get("failed", [])
    build_site.build(store, companies, old or [], today)
    shown = sum(1 for p in store["postings"] if p.get("status") == "open" and not merge.past_deadline(p, today))
    print(", ".join(f"{k}: {v}" for k, v in counts.items()))
    print(f"Board now shows {shown} open postings.")


if __name__ == "__main__":
    main()
