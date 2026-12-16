"""Rebuilds docs/data.json, the single file the static board (docs/index.html) reads."""
import json
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

from merge import past_deadline

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data.json"


def build(store, companies, failed=(), today=None):
    today = today or date.today().isoformat()
    # Postings whose application deadline has passed are left off the board entirely
    # (data/postings.json still keeps them, so they are never re-announced as new).
    shown = [p for p in store["postings"] if not past_deadline(p, today)]
    open_posts = [p for p in shown if p.get("status") == "open"]
    manual = [
        {"name": c["name"], "industry": c.get("industry"), "url": c.get("careers_url"), "note": c.get("note", ""),
         "area": c.get("area", "")}
        for c in companies if c.get("ats") == "manual"
    ]
    data = {
        "updated": store.get("updated"),
        "counts": dict(Counter(p["industry"] for p in open_posts)),
        "postings": shown,
        "manual": manual,
        "failed": sorted(failed),
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False) + "\n")
    return data


if __name__ == "__main__":
    import merge
    cfg = yaml.safe_load((ROOT / "companies.yaml").read_text())
    build(merge.load(), cfg["companies"])
    print(f"wrote {OUT}")
