# -*- coding: utf-8 -*-
"""Indian job boards JobSpy does not cover: Internshala, Shine, Freshersworld.

Each `search_<site>(term, city)` returns rows shaped like a JobSpy DataFrame row (site, id, title, company, location,
description, job_url, date_posted, emails=None), so scraper/find_jobs.py feeds them through the same gates, scoring,
dedupe and posting guard as Indeed/Naukri rows.

Politeness (CLAUDE.md section 5): only public listing pages that robots.txt allows (checked live through
common.robots_ok), common.polite_get spaces requests to one host at least `delay` seconds apart, a normal
User-Agent, no login, no proxies, no block evasion. A site that answers 403/429 twice is dropped for the run.

Checked 26 Nov 2026:
  internshala.com   /jobs/<term>-jobs-in-<city>/ allowed (search and detail paths are disallowed: listing card only)
  shine.com         /job-search/<term>-jobs-in-<city> allowed; jobs are in the Next.js flight data
  freshersworld.com /jobs/jobsearch/<term>-jobs-in-<city> allowed; job pages /jobs/<slug>-<id> allowed
  Not added: foundit.in (403 to scripts), timesjobs (JS-only results), apna.co (jobs load client-side),
             workindia (query pages disallowed, blue-collar), glassdoor/linkedin (JobSpy covers them).
"""
import re, json, datetime, threading
import common as C

BASE = {"internshala": "https://internshala.com", "shine": "https://www.shine.com",
        "freshersworld": "https://www.freshersworld.com"}
# city as written in search.yaml -> slug each site uses (None = site has no page for that city)
CITY = {
    "new delhi": {"internshala": "delhi", "shine": "delhi", "freshersworld": "delhi"},
    "delhi": {"internshala": "delhi", "shine": "delhi", "freshersworld": "delhi"},
    "gurugram": {"internshala": "gurgaon", "shine": "gurgaon", "freshersworld": "gurgaon"},
    "faridabad": {"internshala": "faridabad", "shine": "faridabad", "freshersworld": "faridabad"},
    "ghaziabad": {"internshala": "ghaziabad", "shine": "ghaziabad", "freshersworld": "ghaziabad"},
    "chandigarh": {"internshala": "chandigarh", "shine": "chandigarh", "freshersworld": "chandigarh"},
    "mohali": {"internshala": "mohali", "shine": "mohali", "freshersworld": "mohali"},
    "panchkula": {"internshala": "panchkula", "shine": "panchkula", "freshersworld": None},
    "zirakpur": {"internshala": None, "shine": None, "freshersworld": None},
}
TODAY = datetime.date.today()
_lock = threading.Lock()
_strikes, _dead, _detail_cache = {}, set(), {}


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def city_slug(site, city):
    c = CITY.get(city.lower().split(",")[0].strip())
    return (c or {}).get(site, slug(city.split(",")[0]))


def alive(site):
    with _lock:
        return site not in _dead


def _get(site, url, delay):
    """robots-checked, host-spaced GET. Two 403/429 answers retire the site for this run."""
    if not alive(site) or not C.robots_ok(url):
        return None
    html, st, final = C.polite_get_url(url, delay=delay, timeout=25)
    if html and final.rstrip("/").lower() != url.rstrip("/").lower():
        # Internshala sends unknown terms/cities to a generic "jobs-in-delhi" page: those jobs are not this search
        # (28 Nov: 3,017 repeat postings from that page). Same rule for any board that redirects a listing.
        return None
    if st in (403, 429):
        with _lock:
            _strikes[site] = _strikes.get(site, 0) + 1
            if _strikes[site] >= 2 and site not in _dead:
                _dead.add(site)
                print(f"  [{site}] answered {st} twice: not used for the rest of this run", flush=True)
    return html


def _row(site, jid, title, company, location, desc, url, posted):
    sp = lambda x: re.sub(r"\s*,\s*", ", ", re.sub(r"\s+", " ", x or "")).strip(" ,")
    return dict(site=site, id=f"{site[:3]}-{jid}", title=sp(title), company=sp(company), location=sp(location),
                description=desc or "", job_url=url, job_url_direct=None, date_posted=posted, emails=None)


def _ago(text):
    """'3 weeks ago', 'Posted: 4 months ago', 'Today', 'Just now' -> date (None if unreadable)."""
    t = (text or "").lower()
    if re.search(r"today|just now|few hours|hours? ago|minutes? ago", t):
        return TODAY
    m = re.search(r"(\d+)\+?\s*(day|week|month|year)s?\s*ago", t)  # "ago" required: "0 Years" is experience
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return TODAY - datetime.timedelta(days=n * {"day": 1, "week": 7, "month": 30, "year": 365}[unit])


# ---------- Internshala: listing cards only (detail and search paths are disallowed by robots.txt) ----------
def search_internshala(term, city, delay=3.0, **_):
    cs = city_slug("internshala", city)
    if not cs:
        return []
    url = f"{BASE['internshala']}/jobs/{slug(term)}-jobs-in-{cs}/"
    html = _get("internshala", url, delay)
    if not html:
        return []
    s = C.soup(html)
    out = []
    for card in s.select(".individual_internship[internshipid]"):
        if card.get("employment_type") not in (None, "job"):
            continue
        href = card.get("data-href") or ""
        title = card.select_one(".job-internship-name, .profile, h3")
        comp = card.select_one(".company-name, .company_name, p.company-name, h4")
        loc = card.select_one(".locations, .location_link, #location_names")
        text = re.sub(r"\s+", " ", card.get_text(" ")).strip()
        posted = None
        for el in card.select(".status-inactive, .status-success, .status, .posted_by_container, .color-labels"):
            posted = posted or _ago(el.get_text(" "))
        posted = posted or _ago(text)
        out.append(_row("internshala", card.get("internshipid"), title.get_text(" ") if title else "",
                        comp.get_text(" ") if comp else "", loc.get_text(" ") if loc else city,
                        text, BASE["internshala"] + href if href.startswith("/") else href, posted))
    return out


# ---------- Shine: Next.js flight data carries the job list; detail page for title-matching jobs ----------
def _flight(html):
    parts = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html)
    buf = []
    for p in parts:
        try:
            buf.append(json.loads('"' + p + '"'))
        except Exception:
            pass
    return "".join(buf)


def _json_array_after(text, key):
    i = text.find(f'"{key}":[')
    if i < 0:
        return []
    try:
        arr, _ = json.JSONDecoder().raw_decode(text[i + len(key) + 3:])
        return arr
    except Exception:
        return []


def _shine_detail(url, delay):
    with _lock:
        if url in _detail_cache:
            return _detail_cache[url]
    html = _get("shine", url, delay)
    desc = ""
    if html:
        fl = _flight(html)
        m = re.search(r'"(?:jobDescription|description|jd)":"((?:[^"\\]|\\.){80,})"', fl)
        if m:
            try:
                desc = json.loads('"' + m.group(1) + '"')
            except Exception:
                desc = m.group(1)
            desc = C.soup(desc).get_text("\n") if "<" in desc else desc
        if not desc:
            s = C.soup(html)
            el = s.select_one('[class*="jobDescription"], [class*="JobDescription"], [class*="jdDetail"]')
            desc = el.get_text("\n") if el else ""
    with _lock:
        _detail_cache[url] = desc
    return desc


def search_shine(term, city, delay=3.0, wanted=None, max_details=4, **_):
    cs = city_slug("shine", city)
    if not cs:
        return []
    html = _get("shine", f"{BASE['shine']}/job-search/{slug(term)}-jobs-in-{cs}", delay)
    if not html:
        return []
    out, details = [], 0
    for j in _json_array_after(_flight(html), "jobs"):
        if not isinstance(j, dict) or not j.get("detailUrl"):
            continue
        locs = j.get("locations") or []
        if len(locs) > 6:  # 17-country "Pharmacist" posts are mass spam, not a job in the user's city
            continue
        url = BASE["shine"] + j["detailUrl"]
        title = j.get("title") or ""
        bits = [f"Experience: {j.get('experienceLabel') or ''}", f"Salary: {j.get('salaryLabel') or ''}",
                "Skills: " + ", ".join(j.get("skills") or [])]
        desc = "\n".join(bits)
        if wanted and wanted(title) and details < max_details:
            got = _shine_detail(url, delay)
            if url not in _detail_cache or got:
                details += 1
            desc = (got + "\n" + desc) if got else desc
        posted = None
        try:
            posted = datetime.date.fromisoformat(str(j.get("postedAt"))[:10])
        except Exception:
            pass
        out.append(_row("shine", j.get("id"), title, j.get("companyName"), ", ".join(locs) or city, desc, url, posted))
    return out


# ---------- Freshersworld: listing cards + job page for title-matching jobs (pages often print an email) ----------
def _fw_detail(url, delay):
    with _lock:
        if url in _detail_cache:
            return _detail_cache[url]
    html = _get("freshersworld", url, delay)
    desc = ""
    if html:
        s = C.soup(html)
        el = s.select_one(".job-desc, .job_description, #job_desc, .desc, [itemprop=description]")
        desc = el.get_text("\n") if el else ""
        if not desc:
            for sc in s.select('script[type="application/ld+json"]'):
                try:
                    d = json.loads(sc.string or "")
                except Exception:
                    continue
                if isinstance(d, dict) and d.get("@type") == "JobPosting":
                    desc = C.soup(d.get("description") or "").get_text("\n")
    with _lock:
        _detail_cache[url] = desc
    return desc


def search_freshersworld(term, city, delay=3.0, wanted=None, max_details=4, **_):
    cs = city_slug("freshersworld", city)
    if not cs:
        return []
    html = _get("freshersworld", f"{BASE['freshersworld']}/jobs/jobsearch/{slug(term)}-jobs-in-{cs}", delay)
    if not html:
        return []
    s = C.soup(html)
    out, details = [], 0
    for card in s.select(".job-container[job_id]"):
        url = card.get("job_display_url") or ""
        if not url:
            continue
        text = re.sub(r"\s+", " ", card.get_text(" ")).strip()
        posted = _ago(text)
        if posted and (TODAY - posted).days > 30:  # archive pages keep months-old jobs
            continue
        title = card.select_one(".job-role, .wrap-title, h3, .seo_title")
        comp = card.select_one(".latest-jobs-title, .company-name, h3.latest-jobs-title")
        loc = card.select_one(".job-location, .location")
        t = title.get_text(" ") if title else text.split(" Less ")[0]
        desc = text
        if wanted and wanted(t) and details < max_details:
            got = _fw_detail(url, delay)
            details += 1
            desc = (got + "\n" + text) if got else text
        out.append(_row("freshersworld", card.get("job_id"), t, comp.get_text(" ") if comp else "",
                        loc.get_text(" ") if loc else city, desc, url, posted))
    return out


SEARCH = {"internshala": search_internshala, "shine": search_shine, "freshersworld": search_freshersworld}


def search(site, term, city, **kw):
    try:
        return SEARCH[site](term, city, **kw) if alive(site) else []
    except Exception as e:
        print(f"  [{site}] ERR {term} @ {city}: {str(e)[:100]}", flush=True)
        return []
