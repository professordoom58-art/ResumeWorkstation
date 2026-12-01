# -*- coding: utf-8 -*-
"""Licence-scoped location rules: some role families may only be worked inside one state.

Owner rule, 27 Nov 2026: a Haryana State Pharmacy Council registration is valid only inside Haryana, so every
role that actually practises pharmacy (pharmacist, pharmacy in-charge, clinical/hospital pharmacist, dispensing)
must be located in Haryana. Desk roles - pharmacovigilance, QA/QC, regulatory, clinical research, medical coding
or medical writing - are NOT restricted: they never dispense, so the state of registration is irrelevant to them.

Used by scraper/find_jobs.py (drop at sweep time, and re-check rows already on "Apply on site") and by
scraper/rebuild_workbook.py. The rules live in `role_location_rules` in profile/search.yaml; the defaults below are
used when that key is missing, so an old config can never silently lose the rule.

Public API (pure, no I/O):
    check(role, location, cfg=None) -> (ok, rule_name, reason)
    is_pharmacy_practice(role)      -> bool
    in_haryana(location)            -> bool
"""
import re

# Haryana: state name, every district/city the boards actually print, and the common misspellings.
HARYANA_PLACES = (
    "haryana", "gurugram", "gurgaon", "faridabad", "panchkula", "ambala", "ambala cantt", "karnal",
    "kurukshetra", "hisar", "hissar", "rohtak", "sonipat", "sonepat", "yamuna nagar", "yamunanagar",
    "panipat", "rewari", "bhiwani", "sirsa", "jind", "kaithal", "palwal", "narnaul", "jhajjar", "nuh",
    "mewat", "fatehabad", "mahendragarh", "charkhi dadri", "bahadurgarh", "manesar", "sohna", "dharuhera",
    "bawal", "tohana", "thanesar", "pinjore", "kalka", "naraingarh", "shahabad", "pehowa", "safidon",
    "gohana", "hansi", "samalkha", "ganaur", "tauru", "punhana", "hathin", "kosli", "ateli", "kanina",
    "pataudi", "badshahpur", "taoru", "nangal chaudhry", "sadhaura", "jagadhri", "chhachhrauli", "raipur rani",
    "morni", "barwala", "ujhana", "ellenabad", "dabwali", "mandi dabwali", "ratia", "jakhal", "narwana",
    "safidon", "assandh", "gharaunda", "nilokheri", "indri", "ladwa", "shahbad", "babain", "ismailabad",
)

# Any of these in the location string means "not Haryana", and they win over a bare state code such as "(HR, India)",
# which Indeed prints on Delhi postings too ("New Delhi (HR, India)" is a real row from 27 Nov).
NOT_HARYANA = (
    "delhi", "new delhi", "noida", "greater noida", "ghaziabad", "chandigarh", "mohali",
    "sahibzada ajit singh nagar", "zirakpur", "panchkula district, punjab", "punjab", "uttar pradesh",
    "rajasthan", "uttarakhand", "himachal", "madhya pradesh", "gujarat", "maharashtra", "karnataka",
    "telangana", "tamil nadu", "west bengal", "kerala", "andhra pradesh", "odisha", "bihar", "jharkhand",
    "chhattisgarh", "goa", "assam", "jammu", "kashmir", "ladakh", "puducherry", "sikkim", "tripura",
    "manipur", "meghalaya", "nagaland", "mizoram", "arunachal",
)

# role title -> it practises pharmacy, so a state registration is required and it must be Haryana's
PHARMACY_ROLE = re.compile(r"\bpharmacist\b|\bpharmacy\b|\bdispens(?:er|ing|ary)\b|"
                           r"\bclinical pharmacist\b|\bhospital pharmacist\b", re.I)

DEFAULT_RULES = [
    dict(
        name="haryana-pharmacist-licence",
        roles=[PHARMACY_ROLE.pattern],
        roles_exclude=[],
        allow=list(HARYANA_PLACES),
        deny=list(NOT_HARYANA),
        reason="Haryana pharmacy registration is not valid outside Haryana",
    ),
]


def _rx(patterns):
    pats = [p for p in (patterns or []) if p]
    return re.compile("|".join(pats), re.I) if pats else None


def is_pharmacy_practice(role, rules=None):
    """True when the title is a role that dispenses/practises pharmacy (not PV, QA, regulatory, coding)."""
    role = str(role or "")
    for rule in (rules or DEFAULT_RULES):
        inc = _rx(rule.get("roles"))
        exc = _rx(rule.get("roles_exclude"))
        if inc and inc.search(role) and not (exc and exc.search(role)):
            return True
    return False


def in_haryana(location):
    """True only when the location proves Haryana. Non-Haryana evidence (e.g. 'Panchkula district, Punjab',
    'New Delhi (HR, India)') beats a substring match or bare 2-letter state code."""
    loc = " ".join(str(location or "").lower().split())
    if not loc:
        return False
    if any(p in loc for p in NOT_HARYANA):
        return False
    if any(p in loc for p in HARYANA_PLACES):
        return True
    if re.search(r"\bhr\b", loc):  # state code alone: "HR, India"
        return True
    return False


def check(role, location, cfg=None):
    """(ok, rule_name, reason). ok=False means: drop this posting, the licence rule forbids it there."""
    rules = (cfg or {}).get("role_location_rules") or DEFAULT_RULES
    role = str(role or "")
    for rule in rules:
        inc = _rx(rule.get("roles"))
        if not inc or not inc.search(role):
            continue
        exc = _rx(rule.get("roles_exclude"))
        if exc and exc.search(role):
            continue
        allow = [p for p in (rule.get("allow") or []) if p]
        deny = [p for p in (rule.get("deny") or []) if p]
        loc = " ".join(str(location or "").lower().split())
        if not loc or any(p in loc for p in deny):
            reason = rule.get("reason") or f"{rule['name']}: location not allowed"
            return False, rule["name"], f"{reason} (location: {location or 'not stated'})"
        if any(p in loc for p in allow) or re.search(r"\bhr\b", loc):
            return True, rule["name"], ""
        reason = rule.get("reason") or f"{rule['name']}: location not allowed"
        return False, rule["name"], f"{reason} (location: {location or 'not stated'})"
    return True, "", ""


if __name__ == "__main__":  # tiny self-check: python src/role_rules.py
    cases = [
        ("pharmacy incharge", "New Delhi (India)", False),
        ("Pharmacist- Delhi Registered", "New Delhi (India)", False),
        ("Pharmacist", "Delhi, India", False),
        ("Pharmacist", "Gurugram, Haryana, India", True),
        ("Junior Pharmacist", "Faridabad (DL, India)", True),
        ("Pharmacist", "Chandigarh", False),
        ("Pharmacist", "Mohali district, India", False),
        ("Pharmacist", "Panchkula, Haryana, India", True),
        ("Pharmacist", "HR, India", True),
        ("Pharmacist", "", False),
        ("Operational Leader, Pharmacovigilance", "New Delhi, Delhi, India", True),
        ("Marketing Associate", "New Delhi (HR, India)", True),
        ("Quality Control Executive", "Chandigarh", True),
        ("Purchase Executive (API manufacturing Pharmaceutical)", "New Delhi (India)", True),
    ]
    bad = 0
    for role, loc, want in cases:
        ok, name, why = check(role, loc)
        flag = "ok " if ok == want else "FAIL"
        if ok != want:
            bad += 1
        print(f"{flag} {role[:42]:42} | {loc[:30]:30} | keep={ok} {name}")
    print(f"\n{len(cases) - bad}/{len(cases)} passed")
    raise SystemExit(1 if bad else 0)
