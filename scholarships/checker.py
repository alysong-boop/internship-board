"""Daily page checks. Deterministic: requests + regex + PyYAML, no paid APIs, no AI extraction.

For every tracked award page:
  * fetch it (politely), reduce it to text, pull out dates and dollar amounts ("key fields")
  * compare with the previous run's key fields (stored in data/scholarship_state.json)
  * a 404/410/DNS failure for a few runs in a row flags the page as gone
  * a changed deadline or amount is reported; when the change is unambiguous the new value goes into an
    overlay (state["overlay"]) that the board shows as "auto-updated, verify". scholarships.yaml itself is never edited.
For every index page in sources.yaml:
  * collect links, and queue NEW scholarship-looking links as "Needs review" (review_queue.yaml). Never auto-published.
"""
import hashlib
import html
import re
import time
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

USER_AGENT = "internship-board/1.0 (personal student scholarship tracker; python-requests)"
GONE_AFTER = 2            # consecutive 404/410/DNS failures before a page is flagged as gone
MAX_NEW_LEADS = 15        # per run, so a redesign cannot flood the review queue
LEAD_WORDS = re.compile(r"scholarship|fellowship|award|grant|prize|stipend|bursary", re.I)
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
_MONTH_NUM = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DATE_RE = re.compile(r"\b(%s)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?" % MONTHS, re.I)
DATE_RE_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(%s)[a-z]*\.?,?\s+(20\d\d)" % MONTHS, re.I)
MONEY_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "header", "form"}

    def __init__(self):
        super().__init__()
        self.parts, self.links, self._skip, self._href, self._atext = [], [], 0, None, []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "a":
            self._href, self._atext = dict(attrs).get("href"), []

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._atext).split())))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._atext.append(data)
        if not self._skip:
            self.parts.append(data)


def page_text_and_links(markup):
    p = _Text()
    p.feed(markup)
    return " ".join(" ".join(p.parts).split()), p.links


def key_fields(text, today):
    """Sorted ISO dates (year guessed as the next occurrence when missing) and dollar amounts found in text."""
    dates = set()
    for m in DATE_RE.finditer(text):
        mon = _MONTH_NUM[m.group(1)[:3].lower()]
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else None
        if year is None:
            continue   # a bare "March 15" is too ambiguous to track; only dated mentions count
        try:
            dates.add(date(year, mon, day).isoformat())
        except ValueError:
            pass
    for m in DATE_RE_DMY.finditer(text):
        try:
            dates.add(date(int(m.group(3)), _MONTH_NUM[m.group(2)[:3].lower()], int(m.group(1))).isoformat())
        except ValueError:
            pass
    money = sorted({m.group(0).replace(" ", "").rstrip(".,") for m in MONEY_RE.finditer(text)})
    return sorted(dates), money


def fetch(url, session, timeout=25):
    """Returns (status, text, links, error). status: 'ok' | 'gone' | 'blocked' | 'error'."""
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
    except requests.exceptions.ConnectionError as e:
        s = str(e)
        if any(k in s for k in ("NameResolutionError", "getaddrinfo", "Name or service not known", "nodename nor servname")):
            return "gone", "", [], "DNS failure"
        return "error", "", [], type(e).__name__
    except requests.RequestException as e:
        return "error", "", [], type(e).__name__
    if r.status_code in (404, 410):
        return "gone", "", [], f"HTTP {r.status_code}"
    if r.status_code in (401, 403, 429, 999) or r.status_code >= 500:
        return "blocked", "", [], f"HTTP {r.status_code}"
    if r.status_code != 200:
        return "error", "", [], f"HTTP {r.status_code}"
    text, links = page_text_and_links(r.text)
    links = [(urljoin(r.url, h), t) for h, t in links if h and not h.startswith(("#", "mailto:", "javascript:", "tel:"))]
    return "ok", text, links, ""


def new_session():
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    return s


def _fmt_variants(iso):
    """How a deadline might be written on a page, for 'is the old deadline still there?'"""
    d = datetime.strptime(iso, "%Y-%m-%d").date()
    return {iso, d.strftime("%B %-d, %Y"), d.strftime("%b %-d, %Y"), d.strftime("%b. %-d, %Y"), f"{d.day} {d.strftime('%B %Y')}"}


def compare(prev, dates, money, text):
    """Returns (added_dates, removed_dates, added_money, removed_money) versus the previous key fields."""
    pd, pm = set(prev.get("dates", [])), set(prev.get("money", []))
    return sorted(set(dates) - pd), sorted(pd - set(dates)), sorted(set(money) - pm), sorted(pm - set(money))


def check_awards(awards, state, today, session=None, delay=0.8, only=None, log=print):
    """Fetches each distinct award URL once. Mutates state['pages'] and state['overlay']. Returns a list of event dicts."""
    session = session or new_session()
    pages = state.setdefault("pages", {})
    overlay = state.setdefault("overlay", {})
    by_url = {}
    for a in awards:
        by_url.setdefault(a["url"], []).append(a)
    events = []
    for url, group in by_url.items():
        if only and not any(a["id"] in only for a in group):
            continue
        time.sleep(delay)
        status, text, links, err = fetch(url, session)
        rec = pages.setdefault(url, {"fails": 0})
        rec["checked"] = today.isoformat()
        names = "; ".join(a["name"] for a in group)
        if status == "gone":
            rec["fails"] = rec.get("fails", 0) + 1
            rec["status"] = "gone" if rec["fails"] >= GONE_AFTER else "failing"
            if rec["fails"] == GONE_AFTER:   # report once when it crosses the line
                events.append({"type": "page_gone", "ids": [a["id"] for a in group], "name": names, "url": url, "detail": err})
            continue
        if status in ("blocked", "error"):
            rec["status"] = status          # cannot check today; not a failure of the award
            continue
        rec["fails"], rec["status"] = 0, "ok"
        dates, money = key_fields(text, today)
        rec["hash"] = hashlib.sha256(text.encode()).hexdigest()[:16]
        if "dates" not in rec:              # first look: store a baseline, report nothing
            rec["dates"], rec["money"] = dates, money
            continue
        add_d, rem_d, add_m, rem_m = compare(rec, dates, money, text)
        rec["dates"], rec["money"] = dates, money
        if not (add_d or rem_d or add_m or rem_m):
            continue
        shared = len(group) > 1
        ev = {"type": "page_changed", "ids": [a["id"] for a in group], "name": names, "url": url,
              "added_dates": add_d, "removed_dates": rem_d, "added_money": add_m, "removed_money": rem_m}
        a = group[0]
        old_dl = (overlay.get(a["id"]) or {}).get("deadline") or (a.get("deadline").isoformat() if a.get("deadline") else None)
        if not shared and old_dl:
            # unambiguous deadline update: the old date left the page and exactly one new future date appeared
            fut = [d for d in add_d if datetime.strptime(d, "%Y-%m-%d").date() >= today
                   and (datetime.strptime(d, "%Y-%m-%d").date() - today).days <= 450]
            if old_dl in rem_d and len(fut) == 1:
                overlay.setdefault(a["id"], {})["deadline"] = fut[0]
                overlay[a["id"]]["note"] = f"Deadline now {fut[0]}"
                ev["deadline_update"] = {"id": a["id"], "old": old_dl, "new": fut[0]}
        if not shared:
            old_vals = [m.replace(",", "") for m in MONEY_RE.findall(a.get("amount", ""))]
            if len(old_vals) == 1 and old_vals[0].replace(",", "") in [m.replace(",", "") for m in rem_m] and len(add_m) == 1:
                overlay.setdefault(a["id"], {})["amount"] = add_m[0]
                ev["amount_update"] = {"id": a["id"], "old": old_vals[0], "new": add_m[0]}
        events.append(ev)
    return events


def check_indexes(sources, awards, state, queue_path, today, session=None, delay=0.8, log=print, dry_run=False):
    """Compares each index page's links with last run's. Returns the new leads (also appended to review_queue.yaml)."""
    session = session or new_session()
    idx = state.setdefault("indexes", {})
    known_urls = {a["url"].rstrip("/") for a in awards} | {a.get("sponsor_url", "").rstrip("/") for a in awards}
    queue_text = Path(queue_path).read_text() if Path(queue_path).exists() else ""
    leads = []
    for src in sources:
        if src.get("role") != "index" or src.get("status") not in ("read", "partial") or not src.get("url"):
            continue
        time.sleep(delay)
        status, text, links, err = fetch(src["url"], session)
        rec = idx.setdefault(src["url"], {})
        if status != "ok":
            rec["last_error"] = err or status
            continue
        rec.pop("last_error", None)
        host = urlparse(src["url"]).netloc
        cands = {}
        for href, label in links:
            u = href.split("#")[0].rstrip("/")
            if not label or not LEAD_WORDS.search(label + " " + u) or len(label) > 160:
                continue
            cands[u] = label
        seen = set(rec.get("links", []))
        rec["links"] = sorted(cands)
        if "baselined" not in rec:          # first look: remember everything, queue nothing
            rec["baselined"] = today.isoformat()
            continue
        for u, label in cands.items():
            if u in seen or u in known_urls or u in queue_text:
                continue
            if len(leads) >= MAX_NEW_LEADS:
                break
            leads.append({"name": label, "found_on": src["url"], "url": u,
                          "why": "newly linked on an index page; not verified", "category": src.get("category", "")})
    if leads and not dry_run:
        with open(queue_path, "a") as f:
            for l in leads:
                f.write('  - {name: %s, found_on: %s, url: %s, why: %s, category: %s, seen: %s}\n' % (
                    _q(l["name"]), _q(l["found_on"]), _q(l["url"]), _q(l["why"]), _q(l["category"]), today.isoformat()))
    return leads


def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
