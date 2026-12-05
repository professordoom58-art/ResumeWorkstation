# -*- coding: utf-8 -*-
"""Chrome-based LinkedIn Pharma Lead Scraper (posts up to linkedin_post_days old, default 20) + optional Jobs.

Connects to an existing Chrome remote-debugging session (CDP ports 9222 / 9223) or launches a
persistent Chrome user-data-dir so you only sign in once and no password is ever stored in code.

Usage:
  .venv/Scripts/python.exe scraper/linkedin_chrome_posts.py [--config profile/search.yaml] [--jobs]
"""
import argparse
import datetime
import json
import os
import random
import re
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import yaml
import common as C
import role_rules as RR

POSTS_URL = (
    "https://www.linkedin.com/search/results/content/"
    "?keywords={query}&datePosted=%22past-month%22&sortBy=%22date_posted%22&origin=FACETED_SEARCH"
)
JOBS_URL = "https://www.linkedin.com/jobs/search/?keywords={query}&location=India&f_TPR=r{hours}"
# LinkedIn's own time buckets are 24 h / past week / past month - it has no "20 days" bucket. The sweep asks for the
# month bucket and then drops any post whose header says it is older than `linkedin_post_days` (default 20, owner rule
# 1 Dec 2026). Jobs take the exact window from `hours_old` in search.yaml.
POST_AGE = re.compile(r"\b(\d+)\s*(mo|month|months|w|week|weeks|d|day|days|h|hour|hours|m|min|mins)\b", re.I)


def post_age_days(text):
    """Days since the post, read from the LinkedIn header ("2d", "1w", "3mo"); None when no age is printed.
    Kept deliberately conservative: "m" is minutes, never months (LinkedIn prints "1mo" for a month)."""
    head = " ".join(str(text or "").split()[:40])
    m = POST_AGE.search(head)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("mo") or unit.startswith("month"):
        return n * 30
    if unit.startswith("w"):
        return n * 7
    if unit.startswith("d"):
        return n
    return 0  # "h"/"hour", "m"/"min": same day

# LinkedIn's content search does NOT support boolean AND/OR/quotes: it returns "No results found".
# Plain keyword phrases work (verified 1 Dec 2026: 3-6 cards each).
DEFAULT_QUERIES = [
    'pharmacovigilance hiring',
    'drug safety associate',
    'clinical research coordinator hiring',
    'clinical trial assistant',
    'medical coding jobs',
    'medical reviewer',
    'regulatory affairs executive',
    'pharmacist hiring Haryana',
    'hospital pharmacist Gurugram',
    'quality control executive pharma',
]

# Ordered from most specific to general so multi-word titles win over bare keywords.
ROLE_PATTERNS = [
    re.compile(r"\b(pharmacovigilance\s+(?:associate|officer|executive|specialist|analyst|trainee|intern))\b", re.I),
    re.compile(r"\b(drug\s+safety\s+(?:associate|officer|specialist|analyst))\b", re.I),
    re.compile(r"\b(patient\s+safety\s+(?:associate|specialist))\b", re.I),
    re.compile(r"\b(case\s+processing\s+(?:associate|executive|specialist))\b", re.I),
    re.compile(r"\b(clinical\s+research\s+(?:coordinator|associate|assistant))\b", re.I),
    re.compile(r"\b(clinical\s+trial\s+assistant)\b", re.I),
    re.compile(r"\b(clinical\s+data\s+(?:coordinator|associate|manager))\b", re.I),
    re.compile(r"\b(medical\s+(?:reviewer|coder|writer|coding\s+executive|information\s+associate))\b", re.I),
    re.compile(r"\b(regulatory\s+affairs\s+(?:executive|associate|specialist|officer))\b", re.I),
    re.compile(r"\b((?:quality\s+control|quality\s+assurance|qa|qc)\s+(?:executive|officer|analyst|associate))\b", re.I),
    re.compile(r"\b((?:hospital|clinical|retail|registered)\s+pharmacist)\b", re.I),
    re.compile(r"\b(pharmacovigilance|drug\s+safety|clinical\s+research|medical\s+coding|regulatory\s+affairs|pharmacist|icsr|meddra|crc|cra)\b", re.I),
]

PHONE_RE = re.compile(r"(?:\+?91[\s\-]?)?([6-9]\d{4}[\s\-]?\d{5}|[6-9]\d{9})(?!\d)")

DEFAULT_CITIES = [
    "New Delhi", "Delhi", "Gurugram", "Gurgaon", "Noida", "Greater Noida",
    "Faridabad", "Ghaziabad", "Chandigarh", "Mohali", "Panchkula", "Zirakpur",
    "Haryana", "Delhi NCR", "NCR", "Remote", "Work from home",
]


def extract_emails(text):
    """Extract normalized non-placeholder emails from post text."""
    return C.clean_emails(text or "")


def extract_phones(text):
    """Extract Indian mobile numbers normalized to +91XXXXXXXXXX."""
    out = []
    seen = set()
    for m in PHONE_RE.finditer(text or ""):
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == 10 and re.fullmatch(r"[6-9]\d{9}", digits) and digits not in seen:
            seen.add(digits)
            out.append(f"+91{digits}")
    return out


def extract_location(text, cfg=None):
    """Match post text against configured locations / allow_locations / Indian cities."""
    t = text or ""
    candidates = list((cfg or {}).get("locations") or []) + DEFAULT_CITIES
    seen = set()
    for city in candidates:
        c = str(city).strip()
        if not c or c.lower() in seen:
            continue
        seen.add(c.lower())
        if re.search(r"(?<![a-z])" + re.escape(c) + r"(?![a-z])", t, re.I):
            return c
    for pat in (cfg or {}).get("allow_locations") or []:
        try:
            m = re.search(str(pat), t, re.I)
            if m:
                return m.group(0).strip()
        except re.error:
            continue
    return ""


def extract_role(text, cfg=None):
    """Extract the most specific pharma/PV/CRC role phrase from the post text."""
    t = re.sub(r"\s+", " ", text or "").strip()
    for rx in ROLE_PATTERNS:
        m = rx.search(t)
        if m:
            return m.group(1).strip()
    for term in (cfg or {}).get("search_terms") or []:
        m = re.search(r"(?<![a-z])" + re.escape(str(term)) + r"(?![a-z])", t, re.I)
        if m:
            return m.group(0).strip()
    return ""


def normalize_url(url):
    """Strip tracking query params from a LinkedIn post/job URL."""
    if not url:
        return ""
    p = urllib.parse.urlsplit(url.strip())
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", ""))


def filter_post(post, cfg):
    """Apply search.yaml title_exclude, location, and role_location_rules. Returns (ok, reason)."""
    role = post.get("title") or ""
    desc = post.get("description") or ""
    loc = post.get("location") or ""
    excl_pats = (cfg or {}).get("title_exclude") or []
    if excl_pats:
        excl = re.compile("|".join(excl_pats), re.I)
        # Check extracted role and first 2 lines of post (headline/title), not casual mentions deep in body
        headline = "\n".join(desc.splitlines()[:3])
        if excl.search(role) or excl.search(headline):
            return False, "title"
    deny_pats = (cfg or {}).get("deny_locations") or []
    allow_pats = (cfg or {}).get("allow_locations") or []
    if loc and deny_pats:
        deny = re.compile("|".join(deny_pats), re.I)
        allow = re.compile("|".join(allow_pats), re.I) if allow_pats else None
        if deny.search(loc) and not (allow and allow.search(loc)):
            return False, "location"
    if role:
        ok, _rule, _why = RR.check(role, loc, cfg)
        if not ok:
            return False, "location_role"
    return True, ""


def build_post_record(raw, cfg):
    """Normalize a raw scraped LinkedIn post dict into the find_jobs / rank_leads schema."""
    desc = re.sub(r"\s+", " ", raw.get("description") or "").strip()
    emails = extract_emails(raw.get("description") or "")
    phones = extract_phones(raw.get("description") or "")
    location = extract_location(raw.get("description") or "", cfg) or raw.get("location") or ""
    role = raw.get("title") or extract_role(raw.get("description") or "", cfg) or "Pharma / Healthcare Opening"
    company = (raw.get("company") or "LinkedIn Poster").strip()[:80]
    url = normalize_url(raw.get("url") or "")
    posted_at = raw.get("posted_at") or datetime.date.today().isoformat()
    phones_10 = [re.sub(r"\D", "", p)[-10:] for p in phones]
    return {
        "title": role[:120],
        "role": role[:120],
        "company": company,
        "location": location[:70] or "India",
        "email": emails[0] if emails else "",
        "emails": emails,
        "phone": phones[0] if phones else "",
        "phones": phones_10,
        "url": url,
        "job_url": url,
        "source": raw.get("source") or "linkedin_posts",
        "site": raw.get("source") or "linkedin_posts",
        "posted_at": str(posted_at)[:10],
        "date_posted": str(posted_at)[:10],
        "description": desc[:4000],
        "hr_name": company[:60],
        "experience": "",
        "pay_month": None,
    }


def _connect_browser(p, cfg):
    """Connect to existing Chrome CDP (9222 or 9223) or launch persistent Chrome context."""
    ports = []
    if cfg.get("linkedin_cdp_port"):
        ports.append(int(cfg["linkedin_cdp_port"]))
    if os.environ.get("CDP_PORT"):
        ports.append(int(os.environ["CDP_PORT"]))
    for port in (9222, 9223):
        if port not in ports:
            ports.append(port)

    for port in ports:
        try:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=4000)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            return browser, ctx, False
        except Exception:
            continue

    user_dir = cfg.get("linkedin_chrome_profile") or os.path.join(ROOT, "profile", "chrome_linkedin")
    os.makedirs(user_dir, exist_ok=True)
    ctx = p.chromium.launch_persistent_context(
        user_dir,
        channel="chrome",
        headless=False,
        args=["--disable-blink-features=AutomationControlled", "--window-size=1440,950"],
    )
    return None, ctx, True


def _is_login_wall(page):
    url = (page.url or "").lower()
    if any(x in url for x in ("/login", "/authwall", "/checkpoint")):
        return True
    try:
        txt = page.locator("body").inner_text(timeout=3000)[:800].lower()
        return "sign in to linkedin" in txt or "join linkedin" in txt and "feed" not in url
    except Exception:
        return False


def _scrape_posts_page(page, query, max_scrolls):
    url = POSTS_URL.format(query=urllib.parse.quote(query))
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(random.uniform(3.0, 5.0))
    if _is_login_wall(page):
        print("  [linkedin_posts] Login wall detected â€” sign in to LinkedIn in Chrome and re-run.", flush=True)
        return [], True

    for _ in range(max_scrolls):
        page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
        time.sleep(random.uniform(3.0, 6.0))

    # Expand truncated "...see more" text inside visible post cards
    try:
        see_more = page.locator(
            'button:has-text("see more"), button:has-text("â€¦more"), button:has-text("...more"), '
            'button.feed-shared-inline-show-more-text__see-more-less-button'
        )
        cnt = min(see_more.count(), 40)
        for i in range(cnt):
            try:
                if see_more.nth(i).is_visible():
                    see_more.nth(i).click(timeout=1500)
            except Exception:
                pass
    except Exception:
        pass
    time.sleep(1.0)

    raw_cards = page.evaluate("""() => {
        // LinkedIn obfuscates class names now; posts are role=listitem inside the lazy-column.
        let cards = [...document.querySelectorAll('div[data-testid="lazy-column"] div[role="listitem"]')];
        if (!cards.length) cards = [...document.querySelectorAll('div[role="listitem"]')];
        if (!cards.length) cards = [...document.querySelectorAll('div.feed-shared-update-v2, div[data-urn*="activity"]')];
        return cards.map(c => {
            const text = (c.innerText || '').trim();
            const linkEl = c.querySelector('a[href*="/feed/update/"], a[href*="/posts/"], a[href*="urn:li:activity"]');
            const profEl = c.querySelector('a[href*="/in/"], a[href*="/company/"]');
            // author: the first line of the card is the actor name ("Feed post" header precedes it)
            const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
            const author = (lines[0] === 'Feed post' ? (lines[1] || '') : (lines[0] || ''))
                .replace(/\\s*[â€¢Â·]\\s*(?:1st|2nd|3rd\\+?|Following).*$/i, '').trim();
            return {
                company: author,
                description: text,
                url: linkEl ? linkEl.href : (profEl ? profEl.href : ''),
            };
        }).filter(x => x.description.length > 40);
    }""")
    return raw_cards or [], False


def _scrape_jobs_page(page, query, max_scrolls, cfg=None):
    hours = int((cfg or {}).get("hours_old") or 480)
    url = JOBS_URL.format(query=urllib.parse.quote(query), hours=hours * 3600)
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(random.uniform(3.0, 5.0))
    if _is_login_wall(page):
        return [], True
    for _ in range(min(3, max_scrolls)):
        page.evaluate("window.scrollBy(0, 900)")
        time.sleep(random.uniform(2.5, 4.5))
    cards = page.evaluate("""() => {
        return [...document.querySelectorAll('li[data-occludable-job-id], div.job-card-container')].slice(0, 20).map(c => {
            const t = c.querySelector('a.job-card-list__title, strong');
            const comp = c.querySelector('.job-card-container__primary-description, .artdeco-entity-lockup__subtitle');
            const loc = c.querySelector('.job-card-container__metadata-wrapper, .artdeco-entity-lockup__caption');
            const a = c.querySelector('a[href*="/jobs/view/"]');
            return {
                title: t ? t.innerText.trim() : '',
                company: comp ? comp.innerText.trim() : '',
                location: loc ? loc.innerText.trim() : '',
                url: a ? a.href : '',
                description: (c.innerText || '').trim(),
                source: 'linkedin_jobs_chrome',
            };
        }).filter(x => x.title && x.url);
    }""")
    return cards or [], False


def scrape_linkedin_posts(cfg=None, include_jobs=False, dump_path=None):
    """Run the Chrome LinkedIn Posts (and optional Jobs) scraper. Returns (kept_rows, stats).
    dump_path: rewritten after every query, so a crash late in a long run never loses the rows already scraped."""
    cfg = cfg or {}
    from playwright.sync_api import sync_playwright

    queries = cfg.get("linkedin_chrome_queries") or DEFAULT_QUERIES
    max_scrolls = int(cfg.get("max_scrolls_per_query", 6))
    include_jobs = bool(include_jobs or cfg.get("linkedin_chrome_jobs", False))

    stats = {"scanned": 0, "with_contact": 0, "passed_filters": 0, "added": 0, "login_blocked": 0}
    kept = []
    seen_urls = set()
    seen_keys = set()

    with sync_playwright() as p:
        browser, ctx, owns_ctx = _connect_browser(p, cfg)
        page = ctx.new_page()
        try:
            for qi, query in enumerate(queries):
                cards, blocked = _scrape_posts_page(page, query, max_scrolls)
                if blocked:
                    stats["login_blocked"] = 1
                    break
                stats["scanned"] += len(cards)
                max_age = int(cfg.get("linkedin_post_days") or 20)
                for raw in cards:
                    age = post_age_days(raw.get("description"))
                    if age is not None and age > max_age:
                        stats["too_old"] = stats.get("too_old", 0) + 1
                        continue
                    rec = build_post_record(raw, cfg)
                    if not (rec["emails"] or rec["phones"]):
                        continue
                    stats["with_contact"] += 1
                    ok, _why = filter_post(rec, cfg)
                    if not ok:
                        continue
                    stats["passed_filters"] += 1
                    ck = rec["url"]
                    contact_key = (rec["email"] or rec["phone"], rec["title"].lower())
                    if (ck and ck in seen_urls) or contact_key in seen_keys:
                        continue
                    if ck:
                        seen_urls.add(ck)
                    seen_keys.add(contact_key)
                    kept.append(rec)
                    stats["added"] += 1

                if dump_path:
                    try:
                        with open(dump_path + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump(kept, fh, ensure_ascii=False, indent=1)
                        os.replace(dump_path + ".tmp", dump_path)
                    except Exception:
                        pass

                if include_jobs:
                    jcards, jblocked = _scrape_jobs_page(page, query, max_scrolls, cfg)
                    if not jblocked:
                        stats["scanned"] += len(jcards)
                        for raw in jcards:
                            rec = build_post_record(raw, cfg)
                            ok, _why = filter_post(rec, cfg)
                            if not ok:
                                continue
                            stats["passed_filters"] += 1
                            ck = rec["url"]
                            if ck and ck in seen_urls:
                                continue
                            if ck:
                                seen_urls.add(ck)
                            kept.append(rec)
                            stats["added"] += 1

                if qi < len(queries) - 1:
                    time.sleep(random.uniform(8.0, 12.0))
        finally:
            try:
                page.close()
            except Exception:
                pass
            if owns_ctx:
                try:
                    ctx.close()
                except Exception:
                    pass
            # When attached over CDP, browser.close() shuts down the owner's whole Chrome.
            # Only close a browser this script launched itself (owns_ctx).

    print(
        f"LinkedIn Chrome Posts: Posts Scanned {stats['scanned']} -> "
        f"With Email/Phone {stats['with_contact']} -> Passed Filters {stats['passed_filters']} -> "
        f"New Leads Added {stats['added']}",
        flush=True,
    )
    return kept, stats


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=os.path.join(ROOT, "profile", "search.yaml"))
    ap.add_argument("--jobs", action="store_true", help="Also scan LinkedIn Jobs (f_TPR=r<hours_old>)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8")) if os.path.exists(a.config) else {}
    rows, _stats = scrape_linkedin_posts(cfg, include_jobs=a.jobs)
    for r in rows[:15]:
        print(f"  + {r['company'][:28]} | {r['title'][:40]} | {r['location']} | {r['email'] or r['phone']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
