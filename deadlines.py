"""Finds an application deadline written in a job description ("Applications close January 15, 2027")."""
import re
from datetime import date, timedelta

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
           "nov": 11, "dec": 12}
_MONTH = (r"(january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sept|sep|"
          r"october|oct|november|nov|december|dec)")
_DATE = (rf"(?:{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?"       # January 15, 2027 / Jan. 15
         rf"|(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\.?,?(?:\s+(\d{{4}}))?"  # 15 January 2027
         r"|(\d{1,2})/(\d{1,2})/(\d{2,4})"                                             # 1/15/2027
         r"|(\d{4})-(\d{2})-(\d{2}))(?!\d)")                                           # 2027-01-15

# Phrases that clearly introduce a deadline; the date may follow within a short clause.
_STRONG = (r"application deadline|deadline to apply|deadline for (?:all )?applications|applications? (?:are |is )?due"
           r"|applications? (?:will be )?accepted (?:through|until|till)|accepting applications (?:through|until|till)"
           r"|applications? (?:will )?(?:close|closes|closing)|(?:job )?posting (?:will )?(?:close|closes|expires|end date)"
           r"|closing date|close date|apply (?:by|before|no later than)"
           r"|submit (?:your |an |all )?(?:application|materials|resume)s? (?:by|before|no later than)"
           r"|(?:posted|open) (?:through|until)")
_STRONG_RE = re.compile(rf"(?:{_STRONG})[^.\n;]{{0,60}}?{_DATE}", re.I)
# A bare "deadline" only counts with the date right after it ("Deadline: Jan 15"), not "meet deadlines".
_WEAK_RE = re.compile(rf"\bdeadline\b\s*(?::|-|is|of)?\s*(?:on\s+)?{_DATE}", re.I)


def _to_date(g, ref):
    try:
        if g[0]:
            m, d, y = _MONTHS[g[0][:3].lower()], int(g[1]), g[2]
        elif g[4]:
            m, d, y = _MONTHS[g[4][:3].lower()], int(g[3]), g[5]
        elif g[6]:
            m, d, y = int(g[6]), int(g[7]), g[8]
            if y and len(y) == 2:
                y = "20" + y
        else:
            y, m, d = g[9], int(g[10]), int(g[11])
        if y:
            return date(int(y), m, d)
        # No year given: the next time that date comes around after the posting went up.
        guess = date(ref.year, m, d)
        return guess if guess >= ref - timedelta(days=30) else date(ref.year + 1, m, d)
    except (ValueError, KeyError):
        return None


def parse_deadline(text, ref):
    """Returns 'YYYY-MM-DD' or None. ref is the posting/first-seen date (ISO string or date)."""
    if not text:
        return None
    ref = date.fromisoformat(ref[:10]) if isinstance(ref, str) else ref
    for rx in (_STRONG_RE, _WEAK_RE):
        for m in rx.finditer(text):
            d = _to_date(m.groups(), ref)
            # Ignore dates that can't be an application deadline for this posting (start dates, typos, old text).
            if d and ref - timedelta(days=60) <= d <= ref + timedelta(days=420):
                return d.isoformat()
    return None
