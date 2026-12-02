"""State file, reminders, and the scholarship section of the daily email.

State lives in data/scholarship_state.json (committed by the Action). Reminder keys are only written to it by
mark_sent(), after the email actually went out, so a failed send is retried the next day instead of lost.
"""
import html
import json
from datetime import date
from pathlib import Path

from .match import days_left

STATE = Path(__file__).resolve().parent.parent / "data" / "scholarship_state.json"
ACTIVE = ("Eligible", "Check")          # reminders only for these
VISIBLE = ("Eligible", "Check", "Future")


def load_state(path=STATE):
    if Path(path).exists():
        return json.loads(Path(path).read_text())
    return {}


def save_state(state, path=STATE):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def reminder_key(row, n):
    return f"{row['id']}|{row['deadline']}|{n}"


def due_reminders(rows, state, today, thresholds):
    """One reminder per award per deadline per threshold. An award first seen 20 days out gets one "20 days" note
    (covering the 30-day mark too) instead of a late 30-day note followed by a duplicate."""
    sent = state.get("reminders_sent", {})
    out = []
    thresholds = sorted(thresholds, reverse=True)
    for r in rows:
        if r["status"] not in ACTIVE or r["closed"]:
            continue
        left = days_left(r, today)
        if left is None or left < 0:
            continue
        crossed = [n for n in thresholds if left <= n]
        if not crossed:
            continue
        if all(reminder_key(r, n) in sent for n in crossed):
            continue
        out.append({"row": r, "days": left, "keys": [reminder_key(r, n) for n in crossed]})
    return sorted(out, key=lambda x: x["days"])


def build_summary(rows, events, leads, state, today, rules):
    """Everything the email needs. Does NOT touch the state file (see commit_state / mark_sent)."""
    visible = [r for r in rows if r["status"] in VISIBLE]
    known = set(state.get("known_ids", []))
    baseline = not known                      # first ever run: do not announce every award as "new"
    new = [] if baseline else [r for r in visible if r["id"] not in known]
    last = state.get("last_deadlines", {})
    changed = []
    for r in visible:
        old = last.get(r["id"])
        if old and r["deadline"] and old != r["deadline"]:
            changed.append({"name": r["name"], "url": r["url"], "old": old, "new": r["deadline"], "auto": r["auto_updated"]})
    for ev in events:
        du = ev.get("deadline_update")
        if du and not any(c["new"] == du["new"] and c["name"].startswith(ev["name"][:20]) for c in changed):
            r = next((x for x in rows if x["id"] == du["id"]), None)
            if r and r["status"] in VISIBLE:
                changed.append({"name": r["name"], "url": r["url"], "old": du["old"], "new": du["new"], "auto": True})
    reminders = due_reminders(rows, state, today, rules.get("reminder_days", [30, 14, 3]))
    gone = [e for e in events if e["type"] == "page_gone"]
    page_changes = [e for e in events if e["type"] == "page_changed" and not e.get("deadline_update")]
    return {
        "date": today.isoformat(), "baseline": baseline,
        "new": [_slim(r) for r in new], "changed": changed,
        "reminders": [{"row": _slim(x["row"]), "days": x["days"], "keys": x["keys"]} for x in reminders],
        "page_gone": [{"name": e["name"], "url": e["url"], "detail": e["detail"]} for e in gone],
        "page_changes": [{"name": e["name"], "url": e["url"]} for e in page_changes],
        "new_leads": [{"name": l["name"], "url": l.get("url", ""), "found_on": l["found_on"]} for l in leads],
    }


def _slim(r):
    return {k: r[k] for k in ("id", "name", "sponsor", "category", "amount", "deadline", "deadline_text", "status", "url")}


def has_news(summary):
    return bool(summary and (summary["new"] or summary["changed"] or summary["reminders"] or summary["page_gone"]
                             or summary["new_leads"]))


def commit_state(state, rows, summary, today):
    """Writes everything except sent-reminder keys. Called by the daily job on a real run."""
    state["known_ids"] = sorted({r["id"] for r in rows} | set(state.get("known_ids", [])))
    last = dict(state.get("last_deadlines", {}))
    last.update({r["id"]: r["deadline"] for r in rows if r["deadline"]})
    state["last_deadlines"] = last
    state["updated"] = today.isoformat()
    state.setdefault("baselined", today.isoformat())
    return state


def mark_sent(summary, path=STATE):
    """Called by notify.py after the email was sent. Records reminder keys so they are never sent twice."""
    state = load_state(path)
    sent = state.setdefault("reminders_sent", {})
    for r in summary.get("reminders", []):
        for k in r["keys"]:
            sent[k] = summary["date"]
    save_state(state, path)


def _line(r):
    dl = r["deadline"] or r["deadline_text"][:60]
    return f"{r['name']} ({r['category']}, {r['status']}): {r['amount'][:70]} | {dl}\n  {r['url']}"


def sections(summary):
    """Returns (text_lines, html_parts) for the email, or ([], []) when there is nothing to say."""
    if not has_news(summary):
        return [], []
    text, parts = [], []
    esc = lambda s: html.escape(str(s), quote=True)

    def block(title, items, text_fn, html_fn):
        if not items:
            return
        text.append(f"\n{title.upper()} ({len(items)})")
        parts.append(f"<h3 style='margin:18px 0 6px'>{esc(title)} ({len(items)})</h3><ul style='padding-left:18px'>")
        for it in items:
            text.append(text_fn(it))
            parts.append(html_fn(it))
        parts.append("</ul>")

    block("Scholarship deadline reminders", summary["reminders"],
          lambda x: f"- {x['days']} days left: {_line(x['row'])}",
          lambda x: "<li style='margin-bottom:6px'><b>%s day%s left</b>: <a href='%s'>%s</a><br><span style='color:#555'>%s · %s · due %s</span></li>"
          % (x["days"], "" if x["days"] == 1 else "s", esc(x["row"]["url"]), esc(x["row"]["name"]),
             esc(x["row"]["status"]), esc(x["row"]["amount"][:70]), esc(x["row"]["deadline"])))
    block("New scholarships", summary["new"], lambda r: f"- {_line(r)}",
          lambda r: "<li style='margin-bottom:6px'><a href='%s'>%s</a><br><span style='color:#555'>%s · %s · %s · %s</span></li>"
          % (esc(r["url"]), esc(r["name"]), esc(r["category"]), esc(r["status"]), esc(r["amount"][:70]),
             esc(r["deadline"] or r["deadline_text"][:60])))
    block("Changed scholarship deadlines", summary["changed"],
          lambda c: f"- {c['name']}: {c['old']} -> {c['new']}{' (auto-updated from the page; verify)' if c['auto'] else ''}\n  {c['url']}",
          lambda c: "<li style='margin-bottom:6px'><a href='%s'>%s</a>: %s &rarr; <b>%s</b>%s</li>"
          % (esc(c["url"]), esc(c["name"]), esc(c["old"]), esc(c["new"]), " (auto-updated; verify)" if c["auto"] else ""))
    block("Scholarship pages that no longer load", summary["page_gone"],
          lambda g: f"- {g['name']}: {g['detail']}\n  {g['url']}",
          lambda g: "<li><a href='%s'>%s</a>: %s</li>" % (esc(g["url"]), esc(g["name"]), esc(g["detail"])))
    if summary["new_leads"]:
        n = len(summary["new_leads"])
        text.append(f"\n{n} possible new scholarship link{'s' if n != 1 else ''} queued as Needs review (scholarships/review_queue.yaml).")
        parts.append(f"<p style='color:#555'>{n} possible new scholarship link{'s' if n != 1 else ''} queued as "
                     "<i>Needs review</i> (scholarships/review_queue.yaml). Nothing is published until you verify it.</p>")
    return text, parts


def subject_bits(summary):
    bits = []
    if summary["reminders"]:
        n = len(summary["reminders"])
        bits.append(f"{n} scholarship deadline reminder{'s' if n != 1 else ''}")
    if summary["new"]:
        bits.append(f"{len(summary['new'])} new scholarship{'s' if len(summary['new']) != 1 else ''}")
    if summary["changed"]:
        bits.append(f"{len(summary['changed'])} changed deadline{'s' if len(summary['changed']) != 1 else ''}")
    return bits
