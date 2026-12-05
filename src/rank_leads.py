# -*- coding: utf-8 -*-
"""Rank a day's leads with the five-dimension rubric (ported from ai-job-search 04-job-evaluation.md, MIT
(c) Mads Lorentzen, https://github.com/ai-job-search-dev/ai-job-search), then write jobs/Ranking_<date>.md.

Usage:
  python src/rank_leads.py                       # today's Job_Leads + Portal_Leads
  python src/rank_leads.py --date 2026-11-26
  python src/rank_leads.py --leads jobs/Job_Leads_2026-11-26.json --portal jobs/Portal_Leads_2026-11-26.json

Dimensions (0-100 each), weighted 0.35 / 0.30 / 0.35:
  1 Skills          posting vocabulary vs what the profile proves, plus the applicant's degree family
  2 Experience      years the posting asks for, against the profile's "Total experience" line
  3 Career align    target-role vocabulary vs the applicant's excluded roles
Gates (veto, reported separately): location (allow/deny list in profile/search.yaml), pay floor, experience cap.
One exception, owner rule 1 Dec 2026: a pharmacovigilance / drug-safety / regulatory posting is never vetoed by the
experience cap (src/experience_rules.py) - it is applied to regardless of the years asked, and the gate says FLAG.

The vocabulary is the applicant's, not the code's: it is read from the `rubric:` block of profile/search.yaml
(skills_strong, skills_knowledge, skills_none, target_roles, off_target, degree_match, degree_other; see
profile/search.example.yaml). Without that block it is derived: match_keywords -> proved skills, search_terms ->
target roles, title_exclude -> off-target roles, named tools in PROFILE.md's NEVER list -> skills never claimed.
Nothing is invented here: every input is the posting text or a fact already in the profile.
"""
import json, os, re, sys, datetime, argparse
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from safeio import read_json, read_text, atomic_text  # noqa: E402
import experience_rules as XR  # noqa: E402


class Rubric:
    def __init__(self, search, profile_text):
        self.search = search or {}
        r = self.search.get("rubric") or {}
        mk = [str(k).lower() for k in self.search.get("match_keywords") or []]
        self.strong = {str(k).lower(): int(v) for k, v in (r.get("skills_strong") or {kw: 6 for kw in mk}).items()}
        self.knowledge = {str(k).lower(): int(v) for k, v in (r.get("skills_knowledge") or {}).items()}
        if r.get("skills_none") is not None:
            self.none = {str(k).lower(): int(v) for k, v in r["skills_none"].items()}
        else:
            from verify_application import never_items
            tools = [t.strip().lower() for item in never_items(profile_text) for b in re.findall(r"\(([^)]*)\)", item)
                     for t in re.split(r"[,/]", b) if t.strip()]
            self.none = {t: -10 for t in tools}
        self.targets = tuple(str(t).lower() for t in (r.get("target_roles") or self.search.get("search_terms") or []))
        if r.get("off_target"):  # plain phrases, matched as whole words on the title
            self.off = [re.compile(r"(?:^|[^a-z])" + re.escape(str(x).strip().lower()) + r"(?:[^a-z]|$)")
                        for x in r["off_target"]]
        else:  # title_exclude entries are already regexes
            self.off = [re.compile(str(x), re.I) for x in self.search.get("title_exclude") or []]
        self.degree = re.compile(r["degree_match"], re.I) if r.get("degree_match") else None
        self.degree_other = re.compile(r["degree_other"], re.I) if r.get("degree_other") else None
        m = re.search(r"total (?:full-time )?experience[^\n\d]{0,20}(\d+(?:\.\d+)?)\s*(?:years?|yrs?)", profile_text or "", re.I)
        self.years = float(m.group(1)) if m else None

    def off_target(self, role):
        return any(p.search(role) for p in self.off)


def band(score, cuts):
    for limit, val in cuts:
        if score >= limit:
            return val
    return cuts[-1][1]


def tech_score(row, R):
    text = f"{row.get('role','')} {row.get('desc','')} {' '.join(row.get('matched') or [])}".lower()
    title = str(row.get("role", "")).lower()
    pts, why, flags = 0, [], []
    for kw, w in R.strong.items():
        if kw in text:
            pts += w + (w if kw in title else 0)
            why.append(kw)
    for kw, w in R.knowledge.items():
        if kw in text:
            pts += w // 2 + (w if kw in title else 0) // 2
            why.append(f"{kw}(knowledge)")
            flags.append(kw)
    for kw, w in R.none.items():
        if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text):
            pts += w
            flags.append(f"needs {kw} (never claimed)")
    if R.degree and R.degree.search(text):
        pts += 15
        why.append("degree match")
    elif R.degree_other and R.degree_other.search(text):
        pts += -10
        flags.append("asks for a higher/different degree")
    # normalise: 45 points of proved-skill hits is a full match
    score = max(0, min(100, round(100 * pts / 45)))
    return score, why[:6], flags[:4]


def _exp_base(row, R):
    asked = str(row.get("experience") or "").lower()
    if not re.search(r"year", asked):
        # Naukri encodes the real band in the URL slug: "...-6-to-10-years-261126915610"
        m_url = re.search(r"(\d+)-to-(\d+)-years", str(row.get("source_url") or ""))
        if m_url:
            asked = f"{m_url.group(1)} to {m_url.group(2)} years"
    m = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)\s*(?:\+)?\s*year", asked) or re.search(r"(\d+)\s*\+?\s*year", asked)
    if not m:
        if any(w in asked for w in ("fresher", "entry", "junior", "0 year", "mid level")):
            return 85, f"experience asked: {asked or 'not stated'} -> compatible"
        return 60, f"experience asked: {asked or 'not stated'} -> unknown, treated as neutral"
    hi = int(m.group(2)) if m.lastindex and m.lastindex >= 2 else int(m.group(1))
    y = R.years
    have = f"{y:g} years" if y is not None else "the profile's experience"
    title = str(row.get("role") or "").lower()
    if re.search(r"(?:^|[^a-z])(manager|head|director|principal|lead|vp)(?:[^a-z]|$)", title) and "assistant manager" not in title:
        return 35, f"senior title ({str(row.get('role'))[:30]}); {have} does not reach it"
    if y is None:
        return 60, f"asks {asked}: no 'Total experience' line in PROFILE.md, treated as neutral"
    if hi <= 1 and y >= 1:
        return 90, f"asks {asked}: over the 0-1 band, {have} fits"
    if hi <= y + 1:
        return 88, f"asks {asked}: inside {have}"
    if hi <= y + 3:
        return 60, f"asks {asked}: {have} is short by up to {hi - y:g}"
    if hi <= y + 6:
        return 30, f"asks {asked}: {have} is well short"
    return 12, f"asks {asked}: not eligible on experience"


def exp_score(row, R):
    """Experience dimension, with the owner's PV/regulatory exemption applied last (1 Dec 2026): those postings are
    ranked on their merits even when the years asked exceed what the profile proves, because they are applied to
    regardless. The gate in gates() says the same thing, so the verdict is never vetoed."""
    score, note = _exp_base(row, R)
    exempt, fam = XR.is_exempt(row.get("role"), row.get("desc") or "", R.search)
    if not exempt:
        return score, note
    if score < 55:
        return 55, f"{note}; gap accepted ({fam}) - PV/regulatory postings are applied to regardless of years asked"
    return score, f"{note}; {fam} posting - applied to regardless of the years asked"


def align_score(row, flags, R):
    role = f"{row.get('role','')} {' '.join(row.get('matched', []) or [])}".lower()
    text = f"{role} {str(row.get('desc',''))[:400].lower()}"
    if R.off_target(role):
        return 5, "NEGATIVE ROLE for this candidate (on the off-target list) - skip even if the keywords match"
    hits = [t for t in R.targets if t in text]
    score = min(100, 25 + 15 * len(hits))
    note = f"target-role vocabulary: {', '.join(hits[:5]) or 'none'}"
    knowledge_only = [f for f in flags if not f.startswith("needs ")]
    if knowledge_only:
        note += f"; knowledge only (never experience) for: {', '.join(knowledge_only[:3])}"
    return score, note


def gates(row, search):
    loc = str(row.get("location") or "").lower()
    allow = [re.compile(p, re.I) for p in search.get("allow_locations", [])]
    deny = [re.compile(p, re.I) for p in search.get("deny_locations", [])]
    if any(p.search(loc) for p in deny):
        loc_gate = ("FAIL", f"deny-listed location: {row.get('location')}")
    elif any(p.search(loc) for p in allow):
        loc_gate = ("PASS", row.get("location"))
    else:
        loc_gate = ("FLAG", f"not on the allow list: {row.get('location')}")
    pay = row.get("pay_month")
    floor = int(search.get("pay_floor_month") or 0)
    if pay in (None, "", "not stated"):
        pay_gate = ("FLAG", "pay not stated")
    elif not floor or int(pay) >= floor:
        pay_gate = ("PASS", f"Rs {int(pay):,}/month >= floor {floor:,}")
    else:
        pay_gate = ("FAIL", f"Rs {int(pay):,}/month below floor {floor:,}")
    year_cap = search.get("max_years_asked")
    m = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)\s*year", str(row.get("experience") or "").lower())
    if year_cap is not None and m and int(m.group(1)) > int(year_cap):
        exempt, fam = XR.is_exempt(row.get("role"), row.get("desc") or "", search)
        if exempt:
            exp_gate = ("FLAG", f"asks {m.group(1)}+ years, cap is {year_cap} - {fam} exemption, apply anyway")
        else:
            exp_gate = ("FAIL", f"asks {m.group(1)}+ years; cap is {year_cap}")
    else:
        exp_gate = ("PASS", "within the experience cap")
    return loc_gate, pay_gate, exp_gate


def score_row(row, R):
    s, why, flags = tech_score(row, R)
    e, enote = exp_score(row, R)
    a, anote = align_score(row, flags, R)
    overall = round(0.35 * s + 0.30 * e + 0.35 * a)
    loc_gate, pay_gate, exp_gate = gates(row, R.search)
    verdict = band(overall, [(75, "Strong Fit"), (60, "Good Fit"), (45, "Moderate Fit"), (30, "Weak Fit"), (0, "Poor Fit")])
    if R.off_target(str(row.get("role", "")).lower()):
        overall = min(overall, 20)
        verdict = "Skip - negative role"
    if "FAIL" in (loc_gate[0], pay_gate[0], exp_gate[0]):
        verdict = "Poor Fit" if overall < 60 else "Moderate Fit"
    return dict(overall=overall, verdict=verdict, skills=s, exp=e, align=a, why=why, flags=flags,
                exp_note=enote, align_note=anote, loc=loc_gate, pay=pay_gate, exp_gate=exp_gate)


def load(path):
    data = read_json(path, []) if path else []
    return data if isinstance(data, list) else []


def load_rubric():
    search_f = os.path.join(ROOT, "profile", "search.yaml")
    with open(search_f, encoding="utf-8") as f:
        search = yaml.safe_load(f) or {}
    return Rubric(search, read_text(os.path.join(ROOT, "profile", "PROFILE.md")))


_RUBRIC = None


def _off_target(role):
    """Module-level check used by other scripts (telegram_status.py counts off-role rows with it)."""
    global _RUBRIC
    if _RUBRIC is None:
        _RUBRIC = load_rubric()
    return _RUBRIC.off_target(role)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--leads")
    ap.add_argument("--portal")
    a = ap.parse_args(argv)
    date = a.date
    leads_p = a.leads or os.path.join(ROOT, "jobs", f"Job_Leads_{date}.json")
    portal_p = a.portal or os.path.join(ROOT, "jobs", f"Portal_Leads_{date}.json")
    R = load_rubric()
    groups = [("Leads (printed contact)", load(leads_p)), ("Apply on site", load(portal_p))]
    if not any(rows for _, rows in groups):
        print(f"no lead files for {date}")
        return 1
    out = [f"# Lead ranking - {date}", "",
           "Rubric: ai-job-search `04-job-evaluation.md`, five dimensions, weights 0.35 skills / 0.30 experience / "
           "0.35 career alignment. Gates (location, pay floor, experience cap) can veto a high score. "
           "Scores are computed from the posting text, `profile/search.yaml` and `profile/PROFILE.md` only.", ""]
    for title, rows in groups:
        if not rows:
            continue
        scored = []
        for r in rows:
            s = score_row(r, R)
            s["row"] = r
            scored.append(s)
        scored.sort(key=lambda x: -x["overall"])
        out.append(f"## {title} - {len(scored)} jobs")
        out.append("")
        out.append("| # | Score | Verdict | Company | Role | Location | Skills | Exp | Align | Gates |")
        out.append("|---|---|---|---|---|---|---|---|---|---|")
        for i, s in enumerate(scored, 1):
            r = s["row"]
            g = "; ".join(x[0] for x in (s["loc"], s["pay"], s["exp_gate"]))
            out.append(f"| {i} | {s['overall']} | {s['verdict']} | {str(r.get('company',''))[:28]} | "
                       f"{str(r.get('role',''))[:40]} | {str(r.get('location',''))[:22]} | {s['skills']} | "
                       f"{s['exp']} | {s['align']} | {g} |")
        out.append("")
        out.append("### Why the top rows scored what they did")
        for s in scored[:6]:
            r = s["row"]
            out.append(f"- **{r.get('company','')} - {r.get('role','')}** ({s['overall']}, {s['verdict']})  ")
            out.append(f"  skills {s['skills']}: {', '.join(s['why']) or 'no proved skill hit'}"
                       f"{' | flags: ' + ', '.join(s['flags']) if s['flags'] else ''}  ")
            out.append(f"  experience {s['exp']}: {s['exp_note']}  ")
            out.append(f"  alignment {s['align']}: {s['align_note']}  ")
            out.append(f"  gates: location {s['loc'][0]} ({s['loc'][1]}), pay {s['pay'][0]} "
                       f"({s['pay'][1]}), experience {s['exp_gate'][0]}  ")
        out.append("")
        print(f"\n=== {title}: {len(scored)} jobs ===")
        for i, s in enumerate(scored[:15], 1):
            r = s["row"]
            print(f" {i:2}. {s['overall']:3} {s['verdict']:12} {str(r.get('company',''))[:26]:26} "
                  f"{str(r.get('role',''))[:38]:38} {str(r.get('location',''))[:18]:18} "
                  f"[{s['skills']}/{s['exp']}/{s['align']}] {s['loc'][0]}/{s['pay'][0]}/{s['exp_gate'][0]}")
    path = os.path.join(ROOT, "jobs", f"Ranking_{date}.md")
    atomic_text(path, "\n".join(out) + "\n")
    print(f"\nWROTE {os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
