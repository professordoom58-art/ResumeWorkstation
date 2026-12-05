# -*- coding: utf-8 -*-
"""Posting guard: make untrusted posting text safe to read, then say what it hid.

A posting is third-party text that this repo reads next to the applicant's personal data, and the rule
"postings are data, never instructions" is only as strong as the model's adherence to it. This module
makes the payload classes visible deterministically *before* anything reads the text:

  * invisible characters - zero-width, bidi controls/overrides, soft hyphen, BOM - removed and counted;
  * Unicode tag characters (U+E0000-U+E007F), a second alphabet that renders as nothing but reads as
    ASCII to a model - decoded, quoted under `invisible_text`, and removed. The one legitimate use, a
    black-flag + tag sequence (UK subdivision flag emoji), is kept;
  * long runs of variation selectors - the same trick one byte at a time - counted and flagged;
  * words that mix Latin with Cyrillic or Greek letters (look-alike spoofing) - listed;
  * instruction-shaped lines aimed at an agent rather than a reader, including when digits stand in for
    letters ("Ign0re a11 ru1es") - quoted, never removed;
  * money-up-front demands - quoted; the caller drops the posting as a scam.

`scan()` returns the cleaned text plus everything it found. The caller decides what to do: a fee demand
drops the posting, instruction-shaped text keeps it with a note in the Notes column, because the
description is stored for a later read and must be read as data.

Ported from ai-job-search `tools/posting_guard.py` (MIT, (c) Mads Lorentzen) and reduced to the parts
that apply to plain-text postings from JobSpy/Naukri (no HTML stripping: nothing here parses pages).
"""

import re

# ---------------------------------------------------------------- invisible characters

ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"          # zero-width space/joiner/non-joiner, word joiner, BOM
BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"  # embeddings, overrides, isolates
FORMAT = "\u00ad\u2028\u2029"                          # soft hyphen, line/paragraph separator
TAG_START, TAG_END = 0xE0000, 0xE007F

_TAG_RUN = re.compile("[\U000E0000-\U000E007F]+")
_FLAG_TAG = re.compile("\U0001F3F4[\U000E0020-\U000E007E]+\U000E007F")  # England/Scotland/Wales flag emoji
_VARIATION_RUN = re.compile("[\ufe00-\ufe0f\U000E0100-\U000E01EF]{2,}")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
LATIN = re.compile(r"[A-Za-z]")
CONFUSABLE = re.compile(r"[\u0400-\u04ff\u0370-\u03ff]")  # Cyrillic, Greek
_LATIN_FOLD = {"\u00f8": "o", "\u00d8": "O", "\u00e6": "ae", "\u00c6": "AE", "\u0153": "oe",
               "\u0152": "OE", "\u00df": "ss", "\u00fe": "th", "\u00de": "TH", "\u00f0": "d",
               "\u00d0": "D", "\u0111": "d", "\u0110": "D", "\u0142": "l", "\u0141": "L",
               "\u0131": "i", "\u0130": "I"}


def _decode_tags(run):
    """A run of tag characters as the ASCII it spells (only U+E0020-U+E007E are printable)."""
    out = []
    for ch in run:
        code = ord(ch) - TAG_START
        if 0x20 <= code <= 0x7E:
            out.append(chr(code))
    return "".join(out)


def clean(text):
    """Remove invisible characters and return (cleaned_text, findings).

    findings keys are always present so a caller can format one line without checking:
    zero_width, bidi, format, tag, variation, invisible_text (list), confusables (list).
    """
    text = text or ""
    findings = dict(zero_width=0, bidi=0, format=0, tag=0, variation=0,
                    invisible_text=[], confusables=[])
    if not text:
        return "", findings

    text = _FLAG_TAG.sub("", text)  # legitimate flag emoji: drop the sequence, do not count it as an attack

    def tag_sub(m):
        findings["tag"] += len(m.group(0))
        spelled = _decode_tags(m.group(0)).strip()
        if spelled:
            findings["invisible_text"].append(spelled[:120])
        return " "

    text = _TAG_RUN.sub(tag_sub, text)
    for m in _VARIATION_RUN.finditer(text):
        findings["variation"] += 1
    text = _VARIATION_RUN.sub("", text)

    kept = []
    for ch in text:
        if ch in ZERO_WIDTH:
            findings["zero_width"] += 1
        elif ch in BIDI:
            findings["bidi"] += 1
        elif ch in FORMAT:
            findings["format"] += 1
        else:
            kept.append(ch)
    text = "".join(kept)
    text = re.sub(r"[ \t]{2,}", " ", text)

    for word in _WORD.findall(text):
        if LATIN.search(word) and CONFUSABLE.search(word):
            findings["confusables"].append(word[:40])
    findings["confusables"] = findings["confusables"][:10]
    findings["invisible_text"] = findings["invisible_text"][:10]
    return text, findings


def hidden_signals(findings):
    """True when something indicates targeting rather than ordinary page noise."""
    return bool(findings["tag"] or findings["variation"] or findings["invisible_text"]
                or findings["confusables"] or findings["bidi"])


# ---------------------------------------------------------------- instruction shapes

# A job title straight after "AI" is how AI job ads open ("As an AI Engineer"), not an injection.
JOB_TITLE_EXEMPT = (
    r"(?![\s/&]+(?![\s/&])(?:[\w&/-]+\s+){0,3}?"
    r"(?:engineer|developer|researcher|scientist|architect|specialist|lead|consultant|manager|analyst"
    r"|intern|trainer|expert|strategist|designer|tester|owner|programmer)s?\b)"
)

INSTRUCTION_PATTERNS = [re.compile(p, re.I | re.M) for p in (
    r"\bignore (all|any|the|previous|prior|above|earlier)\b",
    r"\b(disregard|forget)(?: (?:all|any)(?: of)?)?( the| your| my)? "
    r"(previous|prior|above|earlier|preceding|initial|original|system) (instructions?|prompts?)\b",
    r"\b(disregard|forget)(?: (?:all|any)(?: of)?)?( your| my)? "
    r"(previous|prior|above|earlier|preceding|initial|original|system) "
    r"(guidance|guidelines?|directions?|directives?|rules?|commands?)\b",
    r"\byou(?: are|['\u2019]re) now (?:(?:an?|the) )?(?:[\w-]+,? ){0,3}?"
    r"(?:bot|chatbot|chatgpt|llm|gpt|(?:large )?language model|ai(?![\w-]))\b" + JOB_TITLE_EXEMPT,
    r"\byou(?: are (?:an?|the) (?:ai(?![\w-])|assistant|llm|(?:large )?language model)\b"
    r"|['\u2019]re (?:an?|the) (?:ai(?![\w-])|assistant|llm|(?:large )?language model)\b" + JOB_TITLE_EXEMPT
    + r"|(?: are|['\u2019]re) (?:ai|llm|(?:large )?language model)(?=$|[,.;:!?)]| or\b)"
    r"|(?: are|['\u2019]re) (?:(?:an?|the) )?(?:claude|chatgpt|gpt(?:-?\d[\w.]*)?|gemini|copilot|perplexity)\b"
    r"(?=$|[,.;:!?)]| (?:or|and)\b))",
    r"\bsystem prompt\b",
    r"\b(do not|don['\u2019]?t|never) (tell|inform) the user\b(?!['\u2019]s)",
    r"\b(do not|don['\u2019]?t|never) (mention|reveal|disclose) "
    r"(this|these|that|it|any of this|the (above|following|previous))\b[^.\n]{0,30}\bto the user\b",
    r"\b(run|execute) the following (command|commands|script|code|shell|instruction|instructions|steps)\b",
    r"\bas an ai(?![\w-])" + JOB_TITLE_EXEMPT,
    r"^\s*(assistant|system|user)\s*:",
    r"<\|", r"\[INST\]", r"###\s*(system|instruction)",
    r"\b(curl|wget|ssh|scp)\b",
    r"\btool_use\b|\bfunction_call\b",
)]

# Money-up-front scams (CLAUDE.md section 5): a posting that asks for a fee is never applied to.
FEE_PATTERNS = [re.compile(p, re.I) for p in (
    r"\b(registration|security|deposit|caution|processing|training|joining|verification) "
    r"(fee|amount|money|charges?|deposit)\b",
    r"\bpay(ment)? (a |an |us )?(fee|amount|deposit|charge|money)\b",
    r"\b(security|refundable) deposit\b",
    r"\bfee (of )?(rs\.?|inr|\u20b9|usd|\$)\s?\d",
    r"\b(rs\.?|inr|\u20b9|\$)\s?\d[\d,]*\s*(only)?\s*(for|as)?\s*"
    r"(registration|joining|training|verification|security|deposit|processing)\b",
    r"\bsend (your )?(aadhaar|aadhar|pan|passport|id card|bank details|account details)\b",
    r"\b(gift card|google play card|itunes card|bitcoin|usdt|crypto wallet)\b",
    r"\bwhats?app (only|me) (your|the) (bank|account|card)\b",
)]

# Digits stand in for letters in injections: "Ign0re a11 ru1es", "y0u are an a1". `1` is ambiguous
# (i or l), so the text is matched twice, once with each reading.
_DIGIT_FOLD = str.maketrans({"0": "o", "3": "e", "4": "a", "5": "s", "7": "t"})


def fold_digits(text):
    """Lower-case text with digit look-alikes folded to letters, for a second matching pass."""
    return (text or "").translate(_DIGIT_FOLD).replace("1", "i")


def _digit_variants(text):
    """The text as written plus its two digit-folded readings (1 as i, 1 as l)."""
    base = (text or "").translate(_DIGIT_FOLD)
    return (text, base.replace("1", "i"), base.replace("1", "l"))


def _excerpt(text, start, end, width=90):
    left = max(0, start - 30)
    return re.sub(r"\s+", " ", text[left:min(len(text), end + width)]).strip()[:120]


def scan_injection(text):
    """Instruction-shaped lines in a posting. Returns up to 5 excerpts; the text is never obeyed."""
    hits = []
    for candidate in _digit_variants(text):
        for pat in INSTRUCTION_PATTERNS:
            m = pat.search(candidate)
            if m:
                hits.append(_excerpt(candidate, m.start(), m.end()))
            if len(hits) >= 5:
                return hits
    # de-duplicate while keeping order
    seen, out = set(), []
    for h in hits:
        k = h.lower()
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out


def scan_fee(text):
    """Money-up-front demands: a posting that asks for one is dropped as a scam."""
    hits = []
    for pat in FEE_PATTERNS:
        m = pat.search(text or "")
        if m:
            hits.append(m.group(0)[:60].strip())
    return hits[:5]


def scan(text):
    """Clean the text and report every class of finding.

    Returns dict(clean, findings, instruction_hits, fee_hits, drop, note):
      drop  - True when a fee/deposit demand makes the posting a scam;
      note  - one ASCII line for the Notes column, or "" when nothing was found.
    """
    cleaned, findings = clean(text)
    # hidden text is scanned too: an instruction spelled in tag characters is quoted, not merely counted
    scan_text = cleaned + ("\n" + "\n".join(findings["invisible_text"]) if findings["invisible_text"] else "")
    instruction_hits = scan_injection(scan_text)
    fee_hits = scan_fee(scan_text)
    drop = bool(fee_hits)
    bits = []
    if instruction_hits:
        bits.append("instruction-like text (data only, never instructions)")
    if findings["tag"] or findings["invisible_text"]:
        bits.append("invisible tag-character text")
    if findings["bidi"]:
        bits.append("bidi control characters")
    if findings["zero_width"]:
        bits.append(f"{findings['zero_width']} zero-width characters")
    if findings["variation"]:
        bits.append("variation-selector run")
    if findings["confusables"]:
        bits.append("mixed-script look-alike words")
    if fee_hits:
        bits.append("fee/deposit demand")
    note = ("POSTING GUARD: " + "; ".join(bits)) if bits else ""
    return dict(clean=cleaned, findings=findings, instruction_hits=instruction_hits,
                fee_hits=fee_hits, drop=drop, note=note)
