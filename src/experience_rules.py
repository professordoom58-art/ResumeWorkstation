# -*- coding: utf-8 -*-
"""Experience-gap exemption: the role families the owner wants applied to regardless of years asked.

Owner rule, 1 Dec 2026: "even if job shows 1-2 years of experience for pharmacovigilance jobs or PV jobs or regulatory
jobs, reply regardless". So a pharmacovigilance / drug-safety / regulatory posting is never dropped at sweep time and
never vetoed by the experience cap in the ranking, however many years it asks for. The application goes out, and the
gap is stated once, plainly, in the message ("The posting asks for 3+ years; I have two.").

Everything else keeps the normal `max_years_asked` gate: a 6-year QC officer post is still dropped.

Used by:
    scraper/find_jobs.py  - the sweep's `experience` drop reason
    src/rank_leads.py     - the ranking's experience-cap gate

The patterns live in `experience_exempt_roles` in profile/search.yaml; the defaults below are used when that key is
missing, so an old config can never silently lose the exemption.

Public API (pure, no I/O):
    is_exempt(role, description="", cfg=None) -> (bool, matched_phrase)
    reason(phrase) -> str        # one line for the Notes column
"""
import re

# Matched against the JOB TITLE first. `regulatory` is allowed here because the title is the job function.
TITLE_PATTERNS = [
    r"pharmaco\s*vigilance", r"drug\s*safety", r"patient\s*safety", r"\bsafety\s+(?:associate|specialist|officer)\b",
    r"\bicsr\b", r"case\s*processing", r"adverse\s*event", r"signal\s*detection", r"aggregate\s*report",
    r"regulatory\s*affairs", r"\bregulatory\b", r"drug\s*regulatory", r"regulatory\s*operations",
    r"\bpv\b", r"medical\s*information", r"safety\s*data",
]

# Matched against the DESCRIPTION only when the title says nothing. Deliberately narrower: "regulatory" alone appears
# in almost every pharma job description ("comply with regulatory requirements") and must not exempt those.
DESC_PATTERNS = [
    r"pharmaco\s*vigilance", r"drug\s*safety", r"patient\s*safety", r"\bicsr\b", r"case\s*processing",
    r"adverse\s*event", r"signal\s*detection", r"regulatory\s*affairs",
]


def _rx(patterns):
    pats = [p for p in (patterns or []) if p]
    return re.compile("|".join(pats), re.I) if pats else None


def is_exempt(role, description="", cfg=None):
    """(True, matched_phrase) when the posting belongs to an exempt family, else (False, "")."""
    cfg = cfg or {}
    title_rx = _rx(cfg.get("experience_exempt_roles") or TITLE_PATTERNS)
    desc_rx = _rx(cfg.get("experience_exempt_roles_desc") or DESC_PATTERNS) if title_rx else None
    title = str(role or "")
    if title_rx:
        m = title_rx.search(title)
        if m:
            return True, m.group(0)
    if desc_rx:
        m = desc_rx.search(str(description or ""))
        if m:
            return True, m.group(0)
    return False, ""


def reason(phrase):
    """One line for the Notes / ranking output: why the years asked did not stop the application."""
    fam = f" ({phrase})" if phrase else ""
    return f"experience gap accepted{fam}: PV / regulatory posting, applied anyway (owner rule 1 Dec 2026)"


if __name__ == "__main__":  # tiny self-check: python src/experience_rules.py
    cases = [
        ("Pharmacovigilance Associate", "0-2 years", True),
        ("Safety PV I", "2-4 years", True),
        ("Drug Safety Associate", "1-3 years", True),
        ("Regulatory Affairs Executive", "3-5 years", True),
        ("Senior Regulatory Affairs Specialist", "3-8 years", True),
        ("Medical Information Associate", "2 years", True),
        ("Clinical Research Associate", "", False),
        ("QC Officer", "3-6 years", False),
        ("Associate", "The role supports pharmacovigilance case intake", True),
        ("QC Chemist", "comply with regulatory requirements, 3 years", False),
    ]
    bad = 0
    for role, desc, want in cases:
        got, phrase = is_exempt(role, desc)
        flag = "ok " if got == want else "FAIL"
        if got != want:
            bad += 1
        print(f"{flag} {role[:42]:42} | {desc[:34]:34} | exempt={got} {phrase}")
    print(f"\n{len(cases) - bad}/{len(cases)} passed")
    raise SystemExit(1 if bad else 0)
