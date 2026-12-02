"""Writes docs/scholarships.json, the single file docs/scholarships.html reads.

Only public-safe fields are written: no eligibility block, no private profile, no reason for any status.
Excluded awards are left out entirely.
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "scholarships.json"
VISIBLE = ("Eligible", "Check", "Future")
PUBLIC_FIELDS = ("id", "name", "sponsor", "category", "amount", "amount_value", "deadline", "deadline_text", "closed",
                 "auto_updated", "recurs", "url", "status", "score", "verified", "notes", "conflict", "unlock",
                 "unlock_date", "page_gone")


def build(rows, state, updated, highlight_days=30, path=OUT):
    pages = state.get("pages", {})
    out = []
    for r in rows:
        if r["status"] not in VISIBLE:
            continue
        r = dict(r)
        r["page_gone"] = pages.get(r["url"], {}).get("status") == "gone"
        out.append({k: r[k] for k in PUBLIC_FIELDS if k in r})
    counts = {s: sum(1 for r in out if r["status"] == s) for s in VISIBLE}
    data = {"updated": updated, "highlight_days": highlight_days, "counts": counts, "awards": out}
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False) + "\n")
    return data
