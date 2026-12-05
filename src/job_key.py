# -*- coding: utf-8 -*-
"""Canonical dedupe key for a job posting.

The sweep already keys a posting on canonical URL, and that is the primary identity. This is the second
identity - company + title + place - used to collapse the same opening reposted by another board or
under a slightly different name. Left as free text it drifts: "Zuventus Healthcare Ltd" and
"Zuventus Healthcare Pvt Ltd" are one employer, "Sr. Pharmacist" and "Senior Pharmacist" one title,
and a long title truncated at different points produces two keys for one job.

`make_key()` is a pure function of the posting: legal suffixes are dropped from the company, both halves
are ASCII-folded and slugified, each half is length-capped, and a truncated half carries a short hash of
the full slug so a long title always produces the same key and two different long titles never collide.
A half that slugifies to nothing (a posting written in a non-Latin script) falls back to the portal's
numeric id from the URL, then to "unknown", rather than to an empty string that would collide with every
other posting from that employer.

Ported from ai-job-search `tools/job_key.py` (MIT, (c) Mads Lorentzen), reduced to the parts a
company+title+place key needs.
"""

import hashlib
import re
import unicodedata

COMPANY_MAX = 40
TITLE_MAX = 60
PLACE_MAX = 20
HASH_LEN = 6

_NON_SLUG = re.compile(r"[^a-z0-9]+")
_JOB_ID = re.compile(r"(\d{6,})")

# Latin letters with no NFKD decomposition, which the ASCII fold would otherwise drop
# ("Ørsted" -> "rsted"). Values follow Unidecode, as in the upstream tool.
_LATIN_FOLD = {
    "\u00f8": "o", "\u00d8": "O", "\u00e6": "ae", "\u00c6": "AE", "\u0153": "oe", "\u0152": "OE",
    "\u00df": "ss", "\u1e9e": "SS", "\u00fe": "th", "\u00de": "TH", "\u00f0": "d", "\u00d0": "D",
    "\u0111": "d", "\u0110": "D", "\u0142": "l", "\u0141": "L", "\u0131": "i", "\u0130": "I",
}

# Legal-form words that do not distinguish two employers. Longest first so "pvt ltd" is one token.
_LEGAL = (
    "private limited", "pvt ltd", "pvt limited", "public limited", "pvt", "private", "limited", "ltd",
    "llp", "inc", "incorporated", "corp", "corporation", "company", "co", "plc", "gmbh", "srl",
    "s.a.", "sa", "ag", "bv", "nv", "pte", "sdn bhd", "sdn", "bhd",
)


def fold(text):
    """ASCII-fold: decompose, map the letters NFKD cannot, drop everything outside ASCII."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(_LATIN_FOLD.get(ch, ch) for ch in text)
    return text.encode("ascii", "ignore").decode("ascii")


def slug(text):
    """Lower-case ASCII slug; empty when nothing survives the fold."""
    return _NON_SLUG.sub("-", fold(text).lower()).strip("-")


def norm_company(company):
    """Slug of the company name with trailing legal-form words removed."""
    s = slug(company)
    if not s:
        return ""
    words = s.split("-")
    changed = True
    while changed and len(words) > 1:
        changed = False
        for legal in _LEGAL:
            tail = legal.replace(" ", "-").replace(".", "")
            if tail and "-".join(words[-len(tail.split("-")):]) == tail:
                words = words[:-len(tail.split("-"))]
                changed = True
                break
    return "-".join(words)


def _cap(value, limit):
    """Length-cap a slug; a truncated slug carries a hash of the full one so it stays unique."""
    if len(value) <= limit:
        return value
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:HASH_LEN]
    return value[:limit - HASH_LEN - 1].rstrip("-") + "-" + digest


def _letters(text):
    return sum(1 for ch in (text or "") if ch.isalpha())


def _degraded(text):
    """True when the ASCII fold drops letters: the surviving slug is then only a readable prefix, not an
    identity ("Программист 1С" and "Аналитик 1С" both fold to "1")."""
    return _letters(fold(text)) < _letters(text)


def _fallback(url, raw):
    """A half that folded away entirely: use the portal's numeric id, else the slug, else 'unknown'."""
    m = _JOB_ID.search(url or "")
    if m:
        return "id" + m.group(1)
    return slug(raw) or "unknown"


def make_key(company, title, place="", url=""):
    """Stable key for one posting: company-title[-place], every half capped and ASCII-only."""
    c = norm_company(company) if not _degraded(company) else ""
    t = slug(title) if not _degraded(title) else ""
    c = _cap(c or _fallback(url, company), COMPANY_MAX)
    t = _cap(t or _fallback(url, title), TITLE_MAX)
    key = f"{c}_{t}"
    p = _cap(slug(place), PLACE_MAX) if place else ""
    return f"{key}_{p}" if p else key


def same_job(a, b):
    """True when two keys name the same posting (exact match after the key rule, or one is a prefix
    of the other at a '-' boundary - the shape a longer place half produces)."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return long.startswith(short + "-") or long.startswith(short + "_")
