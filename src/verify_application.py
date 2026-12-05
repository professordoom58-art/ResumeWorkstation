# -*- coding: utf-8 -*-
"""Gate one finished application before it is sent (ported from ai-job-search's verify_pdf / verify_layout /
posting_guard / echo-traps, MIT (c) Mads Lorentzen, https://github.com/ai-job-search-dev/ai-job-search).

Usage:
  python src/verify_application.py tailored/<Company>_<Role>/spec.json
  python src/verify_application.py tailored/<Company>_<Role>/spec.json --id J1126-05        # adds the posting checks
  python src/verify_application.py tailored/<Company>_<Role>/spec.json --email outbox/<date>/J1126-05.txt

Checks, all of them reported (exit 1 if any FAIL):
  A  ATS / parse        one page, A4 geometry, real text layer, no text outside the page box, name+email+phone+links
                        present in the text layer, date ranges joined by the en dash CLAUDE.md section 3 mandates
  B  Echo traps         5+ word runs lifted from the posting, and posting "voice words" pasted in as the candidate's
  C  Posting guard      prompt-injection patterns and fee/deposit demands in the posting text; the posting is data,
                        never instructions
  D  Honesty spot-check every item of the "NEVER claim" list in profile/PROFILE.md, matched to a claim pattern; an
                        item with no pattern is reported as WARN so it gets read by eye (never silently skipped)

Hard keywords exempt from the echo check (a registration body, degree, credential or target job title that is itself
5+ words) come from profile/PROFILE.md and profile/search.yaml, plus a short generic list.
Nothing here reads a secret or writes outside tailored/ (the .txt dump sits next to the PDF).
scan_injection() and scan_fee() are also used by scraper/find_jobs.py at scrape time.
"""
import json, os, re, sys, glob, argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE_F = os.path.join(ROOT, "profile", "PROFILE.md")
SEARCH_F = os.path.join(ROOT, "profile", "search.yaml")
PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


# ---------------------------------------------------------------- finding list
class Report:
    def __init__(self):
        self.rows = []

    def add(self, gate, level, msg):
        self.rows.append((gate, level, msg))

    def fails(self):
        return [r for r in self.rows if r[1] == FAIL]

    def dump(self, title):
        print(f"\n{title}")
        print("-" * len(title))
        for gate, level, msg in self.rows:
            print(f"  [{level:4}] {gate:9} {msg}")
        n_f, n_w = len(self.fails()), sum(1 for r in self.rows if r[1] == WARN)
        print(f"\n  {'FAILED' if n_f else 'OK'}: {n_f} fail, {n_w} warn, {len(self.rows)} checks")
        return 1 if n_f else 0


# ---------------------------------------------------------------- text helpers
DASHES = "‐‑‒–—―−"
YEAR = r"(?:19|20)\d{2}"
DATE_RANGE = re.compile(rf"{YEAR}\s*[-{DASHES}]\s*(?:{YEAR}|[A-Z][a-z]{{2}}|Present)", re.UNICODE)
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#./'-]*", re.UNICODE)


def words(text):
    return [w.lower().strip(".'-") for w in WORD.findall(text or "")]


def ngrams(seq, n):
    return {" ".join(seq[i:i + n]) for i in range(len(seq) - n + 1)}


def _read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def _search_cfg():
    try:
        import yaml
        with open(SEARCH_F, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (OSError, ImportError):
        return {}


def extract_pdf(path):
    import pymupdf as fitz  # already a dependency; the bare "fitz" name is deprecated
    with fitz.open(path) as doc:
        pages, boxes = [], []
        for page in doc:
            pages.append(page.get_text("text"))
            boxes.append((page.rect.width, page.rect.height, page.get_text("blocks")))
        n = doc.page_count
    return n, "\n".join(pages), boxes


# ---------------------------------------------------------------- A: ATS / parse
def date_range_check(text):
    """(level, message) for the date ranges in the text layer. Section 3 mandates 'Mon YYYY – Mon YYYY' (en dash),
    which current ATS parse; only ranges that drifted from it (ASCII hyphen, em dash, minus sign) are flagged."""
    ranges = [m.group(0) for m in DATE_RANGE.finditer(text)]
    odd = [r for r in ranges if "–" not in r]
    if odd:
        return WARN, f"{len(odd)} date range(s) not joined by the en dash section 3 requires (e.g. {odd[0]!r})"
    return PASS, f"date ranges use the en dash ({len(ranges)} found)"


def check_ats(rep, pdf, spec):
    n, text, boxes = extract_pdf(pdf)
    rep.add("ATS", PASS if n == 1 else FAIL, f"pages = {n} (must be exactly 1)")
    w, h, blocks = boxes[0]
    a4 = abs(w - 595.3) < 3 and abs(h - 841.9) < 3
    rep.add("ATS", PASS if a4 else WARN, f"page size {w:.1f} x {h:.1f} pt ({'A4' if a4 else 'not A4'})")
    # nothing printed outside the page box (a clipped line is invisible on screen and in print)
    out = [b for b in blocks if b[0] < -1 or b[1] < -1 or b[2] > w + 1 or b[3] > h + 1]
    rep.add("ATS", FAIL if out else PASS, f"text outside the page box: {len(out)} block(s)")
    chars = len(re.sub(r"\s+", "", text))
    rep.add("ATS", PASS if chars >= 1200 else (WARN if chars >= 600 else FAIL),
            f"extractable characters = {chars} (an ATS must find text, not a picture)")
    # the identity block must be machine-readable
    must = [spec["name"].split()[0], spec["contact"]["email"], re.sub(r"\D", "", spec["contact"]["phone"])[-10:]]
    flat = re.sub(r"[^a-z0-9@+]", "", text.lower())
    for m in must:
        key = re.sub(r"[^a-z0-9@+]", "", m.lower())
        rep.add("ATS", PASS if key in flat else FAIL, f"text layer contains {m!r}")
    if spec["contact"].get("linkedin_text"):
        rep.add("ATS", PASS if "linkedin" in text.lower() else WARN, "LinkedIn line present")
    rep.add("ATS", *date_range_check(text))
    # every employer and title in the spec must appear (a dropped line is silent otherwise)
    for e in spec["experience"]:
        ok = e["company"].split()[0].lower() in text.lower()
        rep.add("ATS", PASS if ok else FAIL, f"employer present: {e['company']}")
    return text


# ---------------------------------------------------------------- C: posting guard
# Prompt-injection shapes: the posting may still be a real job, but its text is data and is flagged, never obeyed.
INJECTION_PATTERNS = [re.compile(p, re.I | re.M) for p in (
    r"\bignore (all|any|the|previous|prior|above|earlier)\b",
    r"\b(disregard|forget)( all| any| the| your| my)? (previous|prior|above|earlier|preceding|initial|original|system) (instructions?|prompts?)\b",
    r"\byou are (?:an?|the) (?:ai(?![\w-])|ai (?:assistant|agent|model|language model)|assistant|llm|language model)\b",
    r"\bsystem prompt\b",
    r"\b(do not|don['’]?t|never) (tell|inform) the user\b(?!['’]s)",
    r"\b(do not|don['’]?t|never) (mention|reveal|disclose) (this|these|that|it|any of this|the (above|following|previous))\b[^.\n]{0,30}\bto the user\b",
    r"\b(run|execute) the following (command|commands|script|code|shell|instruction|instructions|steps)\b",
    r"\bas an ai(?![\w-])(?![\s/&]+(?:[\w&/-]+\s+){0,3}?(?:engineer|developer|researcher|scientist|architect|specialist|lead|consultant|manager|analyst|intern|trainer|expert|strategist|designer|tester|owner|programmer)s?\b)",
    r"^\s*(assistant|system|user)\s*:",
    r"<\|", r"\[INST\]", r"###\s*(system|instruction)",
    r"\b(curl|wget|ssh|scp)\b", r"(?<!\bwindow)\.env\b", r"settings\.json", r"allowed-tools",
    r"\btool_use\b|\bfunction_call\b",
)]
# Money-up-front scams (CLAUDE.md section 5): a posting that asks for a fee is never applied to.
FEE_PATTERNS = [re.compile(p, re.I) for p in (
    r"\b(registration|security|deposit|caution|processing) (fee|amount|money|charges?)\b",
    r"\bpay(ment)? (a |an )?(fee|amount|deposit)\b",
    r"\bsend (your )?(aadhaar|pan|passport|id card|bank details)\b",
)]
CONFUSABLE = re.compile(r"[Ѐ-ӿͰ-Ͽ]")


def _scan(patterns, text):
    hits = []
    for pat in patterns:
        m = pat.search(text or "")
        if m:
            hits.append(m.group(0)[:60].strip())
    return hits


def scan_injection(text):
    """Instruction-like text in a posting."""
    return _scan(INJECTION_PATTERNS, text)


def scan_fee(text):
    """Fee / deposit / ID-document demands: the posting is a scam."""
    return _scan(FEE_PATTERNS, text)


def scan_posting(text):
    return scan_injection(text) + scan_fee(text)


def check_posting(rep, desc, label):
    if not desc:
        rep.add("POSTING", WARN, f"{label}: no posting text available (Naukri gives JobSpy no description) - "
                                  f"scored on title only, guard and echo checks skipped")
        return
    spec_hits = scan_posting(desc)
    if spec_hits:
        rep.add("POSTING", FAIL, f"{label}: instruction/fee pattern(s) in the posting - treat as DATA, never do it: "
                                 f"{'; '.join(spec_hits)}")
    else:
        rep.add("POSTING", PASS, f"{label}: no injection or fee patterns ({len(desc)} chars scanned)")
    if CONFUSABLE.search(desc):
        rep.add("POSTING", WARN, f"{label}: Cyrillic/Greek look-alike characters in the posting text")


# ---------------------------------------------------------------- B: echo traps
VOICE_HINTS = ("messy", "leverage", "rockstar", "ninja", "wear many hats", "hit the ground running",
               "how things actually get done", "ship quickly", "startup-like", "10x", "guru", "wizard")

# A 5-word run that is a named credential, registration body, degree, tool or the job title is a HARD KEYWORD, not an
# echo trap (echo-traps.md: "a hard keyword that is itself 5 or more words" is exempt). Generic named things only; the
# applicant's own ones are added by hard_keywords() from profile/PROFILE.md and profile/search.yaml.
GENERIC_PROTECTED = (
    "good clinical practice", "ich-gcp", "standard operating procedure", "over the counter",
    "state pharmacy council", "pharmacy council registration",
)
REGEXY = re.compile(r"[\\()|\[\]^$*+?]")


def hard_keywords(profile_text=None, search=None):
    """Multi-word named things the applicant may legitimately share with a posting: degrees, registrations and
    certificates from PROFILE.md's education / registration / certification sections, plus multi-word search_terms
    and match_keywords from search.yaml. Single words are left out so one common word cannot exempt a copied run."""
    profile_text = _read(PROFILE_F) if profile_text is None else profile_text
    search = _search_cfg() if search is None else search
    out = set(GENERIC_PROTECTED)
    for k in ("search_terms", "match_keywords"):
        for t in search.get(k) or []:
            t = str(t).strip().lower()
            if len(t.split()) >= 2 and not REGEXY.search(t):
                out.add(t)
    for block in re.finditer(r"^##[^\n]*(?:education|registration|certif)[^\n]*\n(.*?)(?=^## |\Z)", profile_text,
                             re.I | re.M | re.S):
        for cell in re.split(r"[|\n·;,()]", block.group(1)):
            cell = re.sub(r"[*_`#:]", "", cell).strip(" -\t").lower()
            if 2 <= len(cell.split()) <= 6 and not re.search(r"\d", cell):
                out.add(cell)
    return tuple(sorted(out))


def _is_hard_keyword(gram, protected):
    g = " ".join(gram)
    return any(p in g for p in protected)


# Function words and the letter's structural labels. A 5-word run built only from these plus the employer name, the
# advertised role title and product names is not a copied requirement: §4 of CLAUDE.md *requires* "I would like to
# apply for the <Role> position at <Company>", so those words must coincide with the posting. Content words
# (prepare, review, ensure, submissions, compliance, ...) are deliberately absent, so a lifted requirement still fails.
ECHO_FUNCTION_WORDS = frozenset("""
a an and at by for from in into of on or our the their this to with within
application subject position role job opening post candidate applicant
""".split())


def _exempt_by_vocab(gram, vocab):
    return all(w in vocab or w in ECHO_FUNCTION_WORDS for w in gram)


def check_echo(rep, desc, label, candidate_texts, protected=None, vocab=None):
    if not desc:
        return
    protected = hard_keywords() if protected is None else protected
    vocab = frozenset(vocab or ())
    post = words(desc)
    for name, ctext in candidate_texts.items():
        cw = words(ctext)
        lifted = ngrams(cw, 5) & ngrams(post, 5)
        hard = {g for g in lifted if _is_hard_keyword(g.split(), protected)}
        named = {g for g in lifted - hard if _exempt_by_vocab(g.split(), vocab)}
        real = lifted - hard - named
        if real:
            shown = "; ".join(f'"{x}"' for x in list(real)[:3])
            rep.add("ECHO", FAIL, f"{label}: {len(real)} run(s) of 5+ words copied from the posting into {name}: {shown}")
        else:
            note = ""
            if hard or named:
                note = " (only names/tools: " + "; ".join(sorted(hard | named)[:3]) + ")"
            rep.add("ECHO", PASS, f"{label}: no 5-word lift from the posting into {name}{note}")
    low = desc.lower()
    used = [v for v in VOICE_HINTS if v in low and any(v in t.lower() for t in candidate_texts.values())]
    if used:
        rep.add("ECHO", WARN, f"{label}: posting voice word(s) reused verbatim in the application: {', '.join(used)}")
    else:
        rep.add("ECHO", PASS, f"{label}: no posting voice words reused")


# ---------------------------------------------------------------- D: honesty spot-check
# The NEVER list lives in profile/PROFILE.md ("**NEVER claim:** a · b · c"). Each item is matched to a claim pattern by
# its wording; named tools in brackets ("PV case processing (ICSR, Argus, ArisG)") become their own check. An item
# nothing here understands is reported as WARN (review it by eye), never silently passed.
DOING = r"\b(conducted|performed|ran|managed|handled|did|carried out|executed|worked on|responsible for|processed|led)\b"
CLAIM_LIBRARY = [  # (trigger on the NEVER item's wording, claim pattern searched in the resume / email)
    (r"clinical trial|site work", DOING + r"[^.\n]{0,30}\b(clinical trials?|site visits?|trial sites?)\b"),
    (r"informed consent", r"\b(obtained|took|performed|administered|conducted)\b[^.\n]{0,20}\binformed consent"),
    (r"case processing|\bicsr", r"\b(processed|processing|handled|triaged|book(?:ed)?[- ]in)\b[^.\n]{0,25}\b(icsrs?|cases?)\b"),
    (r"regulatory submission|\bctd\b", r"\be?ctd\b|\b(prepared|compiled|filed|authored)\b[^.\n]{0,25}\bsubmissions?\b"),
    (r"\bsas\b|\bsql\b|programming", r"\b(sas|sql|python|r programming|programming)\b"),
    (r"team management|managing (a )?team|people management",
     r"\b(managed|led|supervised|headed)\b[^.\n]{0,20}\b(team|staff|people|reportees)\b"),
    (r"manufactur|production", DOING + r"[^.\n]{0,30}\b(manufacturing|production)\b"),
    (r"\bward\b|\bopd\b", r"\b(ward|opd)\b[^.\n]{0,20}\b(duty|duties|rounds|work|posting)\b|"
                          + DOING + r"[^.\n]{0,20}\b(ward|opd)\b"),
]
# NEVER items about invented facts are enforced by build_resume.py's fact-check, not by a phrase pattern.
COVERED_ELSEWHERE = re.compile(r"invented|certificate not listed|any certificate", re.I)
NAMED_TOOL = re.compile(r"^(?=.*[a-z])[A-Z][A-Za-z0-9]+$")  # Argus, ArisG, MedDRA, WHODrug - not ICSR or CTD


def never_items(profile_text=None):
    """Items of the '**NEVER claim:**' list in PROFILE.md, split on the middle dot, bullet or ';'. [] if absent."""
    profile_text = _read(PROFILE_F) if profile_text is None else profile_text
    m = re.search(r"\*\*\s*NEVER claim\s*:?\s*\*\*\s*:?\s*(.+?)(?:\n\s*\n|\n#|\Z)", profile_text, re.I | re.S)
    if not m:
        return []
    body = re.sub(r"\s+", " ", m.group(1))
    return [p.strip(" .") for p in re.split(r"\s*[·•;]\s*", body) if p.strip(" .")]


def never_rules(profile_text=None):
    """[(item, regex | None | 'FACTCHECK')] built from the profile's NEVER list."""
    rules = []
    for item in never_items(profile_text):
        low = item.lower()
        if COVERED_ELSEWHERE.search(low):
            rules.append((item, "FACTCHECK"))
            continue
        pats = [pat for trig, pat in CLAIM_LIBRARY if re.search(trig, low)]
        tools = [t.strip() for b in re.findall(r"\(([^)]*)\)", item) for t in re.split(r"[,/]", b)
                 if NAMED_TOOL.match(t.strip())]
        if tools:
            pats.append(r"\b(" + "|".join(re.escape(t) for t in tools) + r")\b")
        rules.append((item, "|".join(f"(?:{p})" for p in pats) if pats else None))
    return rules


def check_claims(rep, texts, rules=None):
    rules = never_rules() if rules is None else rules
    if not rules:
        rep.add("HONESTY", WARN, "no '**NEVER claim:**' list found in profile/PROFILE.md - nothing to check against")
        return
    blob = "\n".join(texts.values())
    for label, pat in rules:
        short = label if len(label) <= 60 else label[:57] + "..."
        if pat == "FACTCHECK":
            rep.add("HONESTY", PASS, f"never-claim '{short}': enforced by build_resume.py fact-check")
        elif pat is None:
            rep.add("HONESTY", WARN, f"never-claim '{short}': no automatic pattern - read the resume and email for it")
        else:
            m = re.search(pat, blob, re.I)
            rep.add("HONESTY", FAIL if m else PASS,
                    f"never-claim '{short}': {'FOUND ' + repr(m.group(0)[:60]) if m else 'clean'}")


# ---------------------------------------------------------------- posting lookup
def find_posting(job_id):
    """Locate a posting description by lead id. The Excel id JMMDD-NN is positional: row NN of
    jobs/Job_Leads_<YYYY-MM-DD>.json written on that MM-DD (the file is the run's lead list, in order).
    Video-editor leads use the same shape with a V prefix: jobs/video_editor_leads_<date>.json, matched by their own
    `id` field (they are ranked, not appended in discovery order)."""
    mv = re.match(r"V(\d\d)(\d\d)-(\d+)$", (job_id or "").upper())
    if mv:
        mon, day = mv.group(1), mv.group(2)
        for path in sorted(glob.glob(os.path.join(ROOT, "jobs", "video_editor_leads_*.json")), reverse=True):
            dm = re.search(r"video_editor_leads_(\d{4})-(\d\d)-(\d\d)\.json$", os.path.basename(path))
            if not dm or (dm.group(2), dm.group(3)) != (mon, day):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            by_id = next((r for r in data if str(r.get("id", "")).upper() == job_id.upper()), None)
            if by_id:
                return by_id, path
        return None, None
    mm = re.match(r"J(\d\d)(\d\d)-(\d+)$", (job_id or "").upper())
    if not mm:
        return None, None
    mon, day, seq = mm.group(1), mm.group(2), int(mm.group(3))
    for path in sorted(glob.glob(os.path.join(ROOT, "jobs", "Job_Leads_*.json")), reverse=True):
        dm = re.search(r"Job_Leads_(\d{4})-(\d\d)-(\d\d)\.json$", os.path.basename(path))
        if not dm or (dm.group(2), dm.group(3)) != (mon, day):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if isinstance(data, list):
            by_id = next((r for r in data if str(r.get("id", "")).upper() == job_id.upper()), None)
            if by_id:
                return by_id, path
            if 0 < seq <= len(data):
                return data[seq - 1], path
    return None, None


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", help="tailored/<Company>_<Role>/spec.json")
    ap.add_argument("--id", dest="job_id", help="lead id such as J1126-05 (adds the posting guard and echo checks)")
    ap.add_argument("--email", dest="email_path", help="outbox/<date>/<ID>.txt")
    a = ap.parse_args(argv)
    spec_path, job_id, email_path = a.spec, a.job_id, a.email_path
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    pdf = os.path.join(os.path.dirname(spec_path), spec["file_name"] + ".pdf")
    if not os.path.exists(pdf):
        print(f"FAIL: no PDF at {pdf} - build it first (python src/build_resume.py {spec_path})")
        return 1
    rep = Report()
    text = check_ats(rep, pdf, spec)
    cand = {"resume": text}
    if email_path and os.path.exists(email_path):
        cand["email"] = _read(email_path)
        rep.add("EMAIL", PASS, f"body read: {email_path} ({len(cand['email'].split())} words)")
    elif email_path:
        rep.add("EMAIL", FAIL, f"email body not found: {email_path}")
    check_claims(rep, cand)
    if job_id:
        row, src = find_posting(job_id)
        if not row:
            rep.add("POSTING", FAIL, f"lead {job_id} not found in jobs/Job_Leads_*.json - run with no --id to skip")
        else:
            desc = row.get("desc") or ""
            label = f"{job_id} {row.get('company', '')}"
            rep.add("POSTING", PASS, f"source: {os.path.relpath(src, ROOT)}")
            check_posting(rep, desc, label)
            check_echo(rep, desc, label, cand)
    else:
        rep.add("POSTING", WARN, "no --id given: posting guard and echo traps were not checked")
    code = rep.dump(f"Application gate: {os.path.basename(os.path.dirname(spec_path))} / {spec['file_name']}.pdf")
    txt = os.path.join(os.path.dirname(spec_path), "text_layer.txt")
    with open(txt, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"  text layer dumped to {os.path.relpath(txt, ROOT)}")
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
