"""Daily email digest via Gmail SMTP. One combined email: new internship postings (.run/summary.json from main.py)
plus scholarship reminders / new awards / changed deadlines (.run/scholarship_summary.json from scholarship_main.py).

Needs env vars GMAIL_USER, GMAIL_APP_PASSWORD, DIGEST_TO (GitHub Secrets). Sends nothing on days with nothing new.
Scholarship reminders are marked as sent only after the email went out, so a failed send is retried the next day.
"""
import html
import json
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

from scholarships import digest as scholarship_digest

SUMMARY = Path(__file__).parent / ".run" / "summary.json"
SCH_SUMMARY = Path(__file__).parent / ".run" / "scholarship_summary.json"
ORDER = ["food", "pharma", "adjacent", "chemicals"]


def compose(summary, board_url, sch=None):
    """sch: optional scholarship summary (see scholarships/digest.py). Returns (subject, text, html)."""
    new, failed = summary["new"], summary.get("failed", [])
    text, parts = [], []
    sch_text, sch_parts = (scholarship_digest.sections(sch) if sch else ([], []))
    if sch_text:
        text.extend(sch_text)
        parts.extend(sch_parts)
    local = [p for p in new if p.get("priority")]
    groups = [("★ New Orleans area", sorted(local, key=lambda p: p.get("priority") != "priority"))]
    rest = [p for p in new if not p.get("priority")]
    for industry in ORDER + sorted({p["industry"] for p in rest} - set(ORDER)):
        groups.append((industry.title(), [p for p in rest if p["industry"] == industry]))
    for label, group in groups:
        if not group:
            continue
        text.append(f"\n{label.upper()} ({len(group)})")
        parts.append(f"<h3 style='margin:18px 0 6px'>{html.escape(label)} ({len(group)})</h3><ul style='padding-left:18px'>")
        for p in group:
            due = f"apply by {p['deadline']}" if p.get("deadline") else "no deadline posted"
            text.append(f"- {p['company']}: {p['title']} | {p['location']} | {p['eligibility_flag']} | {due}\n  {p['url']}")
            parts.append(
                "<li style='margin-bottom:6px'><b>%s</b>: <a href='%s'>%s</a><br><span style='color:#555'>%s · %s · %s</span></li>"
                % tuple(html.escape(str(x), quote=True) for x in
                        (p["company"], p["url"], p["title"], p["location"], p["eligibility_flag"], due)))
        parts.append("</ul>")
    text.append(f"\nBoard: {board_url}")
    parts.append(f"<p><a href='{html.escape(board_url, quote=True)}'>Open the board</a></p>")
    if sch_text:
        text.append(f"Scholarships: {board_url}scholarships.html")
        parts.append(f"<p><a href='{html.escape(board_url, quote=True)}scholarships.html'>Open the scholarships board</a></p>")
    if failed:
        text.append("\nSources that failed today:\n" + "\n".join(f"- {f}" for f in failed))
        parts.append("<p style='color:#777;font-size:13px'>Sources that failed today:<br>"
                     + "<br>".join(html.escape(f) for f in failed) + "</p>")
    bits = []
    if new:
        bits.append(f"{len(new)} new internship posting{'s' if len(new) != 1 else ''}")
    if sch:
        bits.extend(scholarship_digest.subject_bits(sch))
    if not bits:
        bits.append("scholarship updates")
    subject = " · ".join(bits) + f" ({summary['date']})"
    if local:
        subject = f"★ {len(local)} near New Orleans · " + subject
    return subject, "\n".join(text).strip(), "<div style='font-family:sans-serif;font-size:15px'>%s</div>" % "".join(parts)


def main():
    summary = json.loads(SUMMARY.read_text()) if SUMMARY.exists() else None
    sch = json.loads(SCH_SUMMARY.read_text()) if SCH_SUMMARY.exists() else None
    if summary is None and sch is None:
        print("no run summary found; nothing to send")
        return 0
    if summary is None:
        summary = {"new": [], "failed": [], "date": sch["date"]}
    if not summary["new"] and not scholarship_digest.has_news(sch):
        print("nothing new (no postings, no scholarship news); skipping email")
        return 0
    if not scholarship_digest.has_news(sch):
        sch = None
    user, password, to = (os.environ.get(k) for k in ("GMAIL_USER", "GMAIL_APP_PASSWORD", "DIGEST_TO"))
    if not (user and password and to):
        print("GMAIL_USER / GMAIL_APP_PASSWORD / DIGEST_TO not set; cannot send", file=sys.stderr)
        return 1
    subject, text, html_body = compose(summary, os.environ.get("BOARD_URL", ""), sch)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, password.replace(" ", ""))
        smtp.send_message(msg)
    print(f"sent: {subject}")
    if sch:
        scholarship_digest.mark_sent(sch)   # only now are the reminders considered delivered
    return 0


if __name__ == "__main__":
    sys.exit(main())
