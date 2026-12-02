"""Decides each award's status (Eligible / Check / Future / Excluded) from rules.yaml + the private profile.

Private profile: profile_private.yaml (local, gitignored) or the PROFILE_PRIVATE_YAML environment variable
(GitHub Actions secret). Nothing private is returned from here except through `status`; callers must never
publish the profile, an award's `eligibility` block, or the reason for a status.
"""
import os
import re
from datetime import date, datetime
from pathlib import Path

import yaml

HERE = Path(__file__).parent
ROOT = HERE.parent
CLASS_ORDER = ["freshman", "sophomore", "junior", "senior", "grad"]
STATUSES = ("Eligible", "Check", "Future", "Excluded")


def load_yaml(path):
    return yaml.safe_load(Path(path).read_text()) or {}


def load_awards(path=HERE / "scholarships.yaml"):
    return load_yaml(path)["awards"]


def load_rules(path=HERE / "rules.yaml"):
    return load_yaml(path)


def load_private_profile():
    """Returns (profile dict, source). source is 'env', 'file' or 'none'. A missing profile means every field is unknown."""
    raw = os.environ.get("PROFILE_PRIVATE_YAML", "").strip()
    if raw:
        data = yaml.safe_load(raw) or {}
        return (data if isinstance(data, dict) else {}), "env"
    f = ROOT / "profile_private.yaml"
    if f.exists():
        data = yaml.safe_load(f.read_text()) or {}
        return (data if isinstance(data, dict) else {}), "file"
    return {}, "none"


def _bool(v):
    """True / False / None (unknown). Accepts yes/no strings; blank is unknown."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "yes", "y", "1"):
        return True
    if s in ("false", "no", "n", "0"):
        return False
    return None


def _num(v):
    try:
        return None if v is None or str(v).strip() == "" else float(v)
    except ValueError:
        return None


def class_index(name):
    return CLASS_ORDER.index(name)


def _unlock_date(class_years, rules):
    """Date the earliest listed class standing begins, or None."""
    now = class_index(rules["profile"]["class_year_now"])
    later = [c for c in class_years if class_index(c) > now]
    if not later:
        return None
    first = min(later, key=class_index)
    d = (rules.get("class_year_start") or {}).get(first)
    return d if isinstance(d, date) else (datetime.strptime(str(d), "%Y-%m-%d").date() if d else None)


def evaluate(award, rules, private):
    """Returns the status string only. (Reasons are deliberately not returned.)"""
    e = award.get("eligibility") or {}
    prof = rules["profile"]
    now = class_index(prof["class_year_now"])
    check = bool(award.get("conflict"))

    cys = e.get("class_years") or []
    if cys:
        idx = [class_index(c) for c in cys]
        if now not in idx:
            return "Future" if all(i > now for i in idx) else "Excluded"
    elif award.get("unlock"):
        return "Future"

    majors = [m.lower() for m in (e.get("majors") or [])]
    if majors:
        aliases = {a.lower() for a in (rules.get("major_aliases") or {}).get(prof["major"].lower(), [])} | {prof["major"].lower()}
        if not aliases & set(majors):
            return "Excluded"

    floor = _num(e.get("min_gpa"))
    if floor is not None:
        gpa = _num(private.get("gpa"))
        if gpa is None:
            check = True
        elif gpa < floor:
            return "Excluded"

    need_cit = e.get("citizenship")
    if need_cit:
        cit = str(private.get("citizenship") or "").strip().lower()
        if not cit:
            check = True
        elif cit == "other":
            return "Excluded"
        elif need_cit == "us_citizen" and cit != "us_citizen":
            return "Excluded"

    if e.get("need") == "required":
        need = _bool(private.get("financial_need"))
        if need is None:
            check = True
        elif need is False:
            return "Excluded"

    requires_map = rules.get("requires_map") or {}
    public_true = set(rules.get("public_facts_true") or [])
    for token in e.get("requires") or []:
        if token in public_true:
            continue
        how = requires_map.get(token, "plan:unmapped")
        if how == "never":
            return "Excluded"
        if how.startswith("private:"):
            v = _bool(private.get(how.split(":", 1)[1]))
            if v is False:
                return "Excluded"
            if v is None:
                check = True
        else:  # plan:..., or an unmapped token: depends on something not decided yet
            check = True

    return "Check" if check else "Eligible"


def amount_value(text):
    """Largest dollar figure in an amount string (for sorting). 0 when none."""
    nums = [int(n.replace(",", "")) for n in re.findall(r"\$\s?([\d,]+)", text or "")]
    return max(nums) if nums else 0


def interest_score(award, rules):
    hay = f"{award['name']} {award.get('notes', '')} {award.get('sponsor', '')}".lower()
    score = 0
    for weight, words in (rules.get("interest_keywords") or {}).items():
        score += int(weight) * sum(1 for w in words if w.lower() in hay)
    return score


def month_name(d):
    return d.strftime("%b")


def effective_deadline(award, overlay, today):
    """Applies the daily job's auto-updates (overlay) and rolls expired deadlines.

    Returns dict: deadline (date|None), text, closed (bool), auto_updated (bool).
    """
    ov = (overlay or {}).get(award["id"], {})
    d = award.get("deadline")
    auto = False
    if ov.get("deadline"):
        d, auto = datetime.strptime(ov["deadline"], "%Y-%m-%d").date(), True
    text = award.get("deadline_text", "")
    if d and d < today:
        recurs = award.get("recurs")
        if recurs == "annual":
            when = award.get("reopens") or f"{month_name(d)}"
            return {"deadline": None, "text": f"Closed (reopens ~{when}). Last deadline {d.isoformat()}.", "closed": True,
                    "auto_updated": auto}
        return {"deadline": None, "text": f"Closed. Last deadline {d.isoformat()}.", "closed": True, "auto_updated": auto}
    if auto and ov.get("note"):
        text = f"{ov['note']} (auto-updated from the award page; verify) | was: {text}"
    return {"deadline": d, "text": text, "closed": False, "auto_updated": auto}


def evaluate_all(awards, rules, private, overlay=None, today=None):
    """Public-safe rows: only fields that are fine to publish. No eligibility block, no reasons."""
    today = today or rules["profile"].get("today_override") or date.today()
    if isinstance(today, str):
        today = datetime.strptime(today, "%Y-%m-%d").date()
    rows = []
    for a in awards:
        status = evaluate(a, rules, private)
        amount = a.get("amount", "")
        ov_amt = (overlay or {}).get(a["id"], {}).get("amount")
        if ov_amt:
            amount = f"{ov_amt} (auto-updated from the award page; verify) | was: {amount}"
        dl = effective_deadline(a, overlay, today)
        row = {
            "id": a["id"], "name": a["name"], "sponsor": a.get("sponsor", ""), "category": a["category"],
            "amount": amount, "amount_value": amount_value(ov_amt or a.get("amount")),
            "deadline": dl["deadline"].isoformat() if dl["deadline"] else None,
            "deadline_text": dl["text"], "closed": dl["closed"], "auto_updated": dl["auto_updated"],
            "recurs": a.get("recurs", ""), "url": a["url"], "status": status,
            "score": interest_score(a, rules), "verified": str(a.get("verified", "")),
            "notes": a.get("notes", ""), "conflict": a.get("conflict", ""),
        }
        if status == "Future":
            row["unlock"] = a.get("unlock", "")
            if a.get("eligibility", {}).get("class_years"):
                u = _unlock_date(a["eligibility"]["class_years"], rules)
                row["unlock_date"] = u.isoformat() if u else None
        rows.append(row)
    return rows


def days_left(row, today):
    if not row.get("deadline"):
        return None
    return (datetime.strptime(row["deadline"], "%Y-%m-%d").date() - today).days
