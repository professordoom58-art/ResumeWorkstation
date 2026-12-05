# ResumeWorkstation

An AI-driven job-application workstation. Send an AI coding agent (Claude Code, Codex, Gemini CLI, …) one message, **`start` + your resume + your Telegram bot token**, and it runs the whole loop. It reads your resume, finds today's jobs, builds an Excel, asks before applying, then sends a tailored resume to each employer, pinging your phone every 10 minutes. It never makes a claim your resume can't back.

## Quick start

```powershell
git clone https://github.com/professordoom58-art/ResumeWorkstation.git
cd ResumeWorkstation
powershell -ExecutionPolicy Bypass -File setup.ps1     # one-time: venv, packages, folders (safe to re-run)
claude                                                 # or any AI coding agent, opened in this folder
```

Then send it **one message**:

> **start**
> *(attach your resume PDF/DOCX, or paste it)*
> `123456789:AAH…your-telegram-bot-token…`  ← optional, for progress pings on your phone

The agent:
1. checks the setup;
2. connects Telegram (you press **Start** in your bot when it asks);
3. turns your resume into a private profile and a search plan;
4. finds today's jobs and writes the Excel;
5. asks **"Start applying?"**

It opens an automation Chrome where you sign in to Gmail and WhatsApp Web once; sending goes through those accounts.

**Getting a Telegram bot token (1 minute):** in Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot`, pick a name and a username ending in `bot`, and copy the token it replies with. Every user creates their own bot. No token ships with this repo, and yours is stored only in a Windows user environment variable, never in a file.

## How it works

1. **Reads the resume** and records every fact in a private profile (`profile/PROFILE.md`): employers, titles, dates, every bullet and number verbatim, education, certificates and preferences. This profile is the only source the agent may use.
2. **Derives the search from what you did, not just your titles.** Each duty, tool and domain is mapped to the roles where that work is the core of the job. A claims reviewer who checked medical records against ICD-10 codes is also searched for medical coding, medical review and PV-intake roles. The mapping is saved, with comments, in `profile/search.yaml`.
3. **Sweeps job boards** (Indeed, Naukri, Glassdoor via [JobSpy](https://github.com/speedyapply/JobSpy)) for postings from the last 15 days (`hours_old: 360`):
   - **Hard gates first:** blacklist, deny-locations, excluded titles, pay floor, maximum experience, scam words ("registration fee", "security deposit" …).
   - **Relevance is scored on the description**: 1 point per keyword hit, 2 if the hit is in the title. Each lead gets a **Fit** band: Strong / Apply / Maybe.
   - **Leads sheet: postings that print an email or a phone number**, as `need_contact` in `profile/search.yaml` requires (`both` in the template = email **and** phone; `--need balanced|both|email|phone|any|all` overrides it) up to your `target` (60 by default).
   - **"Apply on site" sheet: every other relevant posting in your cities that prints no contact** (most Naukri and Indeed jobs), with fit, pay and the link, so you can apply on the board itself.
   - **Posting guard:** fee/deposit demands are dropped as scams; instruction-like text ("ignore previous instructions", including digit-substituted spellings) is flagged in Notes and treated as data. Zero-width/bidi characters and Unicode tag-character text (payload that renders as nothing but reads as ASCII) are decoded and quoted rather than passed through silently.
   - **Dedupes** on a canonical URL (tracking parameters stripped) and on company + role. It also skips anyone already contacted and anything listed on an earlier day.
4. **Writes today's Excel**, `jobs/Job_Leads_<date>.xlsx`, with status dropdowns, auto follow-up dates (`WORKDAY` + 4), colour coding and a run-info sheet. Then it asks: *"Excel created with N leads. Start applying?"*
5. **On a yes, applies:**
   - Builds a tailored **one-page** resume per employer (DOCX → PDF through Word).
   - A **fact-check gate** refuses any resume whose employers, titles, dates or numbers differ from the profile.
   - Writes a short email and a WhatsApp message for each lead.
   - Sends them through *your own* signed-in Gmail and WhatsApp Web, then writes the results back into the Excel.

A shared duplicate guard (`outbox/sent_all.json`, written through `src/browser/guard.js` with a lock file and an atomic rename) makes sure nobody is contacted twice, whichever script sends, even when the email and WhatsApp senders run at the same time.

```
resume ──► profile/PROFILE.md ──► profile/search.yaml ──► scraper/find_jobs.py ──► jobs/Job_Leads_<date>.xlsx
                                                                                          │  "start applying?"
                                                                                          ▼
 outbox/sent_all.json ◄── gmail_send.js / wa_batch.js ◄── excel_sync.py manifest ◄── build_resume.py (per job, fact-checked)
          │
          └──► excel_sync.py sync ──► Excel rows marked Sent, follow-up dates filled
```

## Requirements

- Windows 10/11 with **Microsoft Word** (Word does the PDF export through COM)
- Python 3.11, Node.js 18+, Google Chrome

## Setup

`setup.ps1` does all of this, and only adds what is missing:
- checks for Python, Node, Chrome and Word;
- creates `.venv` and installs `requirements.txt`;
- runs `npm install` in `src\browser`;
- creates the private folders and the empty duplicate guard `outbox\sent_all.json`.

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Start the automation Chrome. Sign in to Gmail and WhatsApp Web **once** in that window; the session is kept in a local profile.

```powershell
node src\browser\start.js                        # Chrome with remote debugging on 127.0.0.1:9223
node src\browser\stop.js                         # close it when sending is done (the port has no authentication)
curl.exe -s http://127.0.0.1:9223/json/version   # should print Chrome's version JSON
```

## Usage

**With an AI agent:** send `start` + your resume (+ bot token the first time). On later days, `start` alone reuses the saved profile.

**By hand:**

```powershell
# 1. Profile: copy the templates in profile\ (*.example.*) and fill them from your resume
#    PROFILE.md, resume_base.json, workday.json, search.yaml, blacklist.txt (optional)

# 2. Find today's leads -> jobs\Job_Leads_<date>.xlsx
.venv\Scripts\python.exe scraper\find_jobs.py                       # defaults from search.yaml
.venv\Scripts\python.exe scraper\find_jobs.py --target 30 --need any  # need: both | email | phone | any

# 3. Per lead: copy profile\resume_base.json to tailored\<Company>_<Role>\spec.json, tailor it, build it
.venv\Scripts\python.exe src\build_resume.py "tailored\Acme_Drug-Safety-Associate\spec.json"
#    -> fact-check, then DOCX + PDF; exits 1 if a fact changed or the PDF is not exactly one page.
#    Put the PDF path in the row's "Resume file" column.

# 4. Messages: outbox\<date>\<ID>.txt (line 1 "Subject: ...") and outbox\<date>\<ID>_whatsapp.txt
.venv\Scripts\python.exe src\excel_sync.py manifest
node src\browser\gmail_send.js outbox\<date>\manifest_email.json
node src\browser\wa_batch.js  outbox\<date>\manifest_whatsapp.json

# 5. Record and verify
.venv\Scripts\python.exe src\excel_sync.py sync                       # Excel rows -> Sent + dates
node src\browser\gmail_search_sent.js outbox\<date>\manifest_email.json  # in:sent to:<address> per recipient

# 6. Outcomes, as replies arrive -> jobs\Outcomes_<date>.md
.venv\Scripts\python.exe src\outcome_log.py record --id J1205-01 --status interview --note "HR call booked"
.venv\Scripts\python.exe src\outcome_log.py due                        # quiet 4+ working days, no follow-up yet
.venv\Scripts\python.exe src\outcome_log.py report                     # reply/interview rates by site, fit, city, role
```

## Progress on your phone (Telegram)

Every 10 minutes a bot messages you:
- sweep progress;
- leads done and left;
- the job types in today's list;
- the next roles up, and what is being sent right now.

After 60 quiet minutes it sends one "idle" note and goes silent until work resumes.

```
📋 Job hunt — 26 Nov, 14:20
🔎 Sweep running: query 34/160 (clinical research coordinator @ Gurugram) — 21/60 leads
📊 Excel: 58 leads — ✅ 12 done · ⏳ 41 left · ⛔ 5 skipped
🧪 Job types: Pharmacist 18, Clinical Research 11, PV 9, QA/QC 6
📤 Sent today: 9 email · 3 WhatsApp
▶️ Now: Clinical Research Coordinator @ … — SENT at 14:18
```

**With the AI:** include your bot token in the first message (see [Quick start](#quick-start)). Every user brings their own bot.

**By hand:**

```powershell
.venv\Scripts\python.exe src\telegram_status.py --connect --token <your-token>
#   checks the token, stores it as the TELEGRAM_BOT_TOKEN user environment variable (never a file),
#   waits for you to press Start in your bot, installs the 10-minute Task Scheduler job, sends a first status
.venv\Scripts\python.exe src\telegram_status.py --print          # preview without sending
.venv\Scripts\python.exe src\telegram_status.py --once --always  # send one now
.venv\Scripts\python.exe src\telegram_status.py --uninstall      # stop the pings
```

Pings need the PC on and awake. Errors from scheduled runs go to `jobs\telegram.log`.

## The search profile (`profile/search.yaml`)

| Key | Meaning |
|---|---|
| `search_terms` | Roles to search: held titles **plus** roles built from duties and skills (15–25 terms) |
| `match_keywords` | Skills, tools, degrees and domain words scored against the posting text |
| `min_match` | Minimum relevance score to keep a lead (default 2) |
| `locations` / `allow_locations` / `deny_locations` | Cities searched; regexes a location must / must not match |
| `title_exclude` | Title regexes always dropped (e.g. customer support, BPO, data entry) |
| `pay_floor_month` | Drop if the posting's stated maximum pay is below this (pay not stated → kept) |
| `max_years_asked` | Drop if the posting's minimum experience is above this |
| `target`, `need_contact` | How many leads to stop at; `all` = email, phone, OR website postings; `balanced` = half email, half phone; `both` = email **and** phone |
| `sites`, `hours_old`, `results_per_query`, `delay_seconds` | JobSpy sources, freshness window, page size, pause between queries |
| `linkedin_chrome_posts`, `linkedin_post_days`, `max_scrolls_per_query` | Toggle, post age limit (15 days) and scroll cap for the Chrome-based LinkedIn Posts scraper |

Template: [`profile/search.example.yaml`](profile/search.example.yaml).

## Repository layout

| Path | Purpose |
|---|---|
| `CLAUDE.md` | The agent's full instruction set: workflow, honesty rules, resume spec, message and sending rules |
| `profile/*.example.*` | Templates for the private profile (facts, resume spec, portal data, search profile, blacklist) |
| `scraper/find_jobs.py` | Resume-driven JobSpy + extra-board sweep that writes the daily Excel and per-board drop funnel |
| `scraper/linkedin_chrome_posts.py` | Chrome-based LinkedIn 15-day Posts (and optional Jobs) scraper for recruiter emails/phones |
| `src/role_rules.py`, `src/experience_rules.py` | Licence-scoped location rules and PV/regulatory experience-gap exemptions |
| `src/rank_leads.py` | Five-dimension lead rubric (skills / experience / career alignment + location, pay and experience gates) that writes `jobs/Ranking_<date>.md`; vocabulary from the `rubric:` block of `profile/search.yaml` |
| `src/verify_application.py` | Pre-send gate for one tailored application: ATS/PDF parse, echo-trap 5-word lift check, posting-injection guard, scan of the NEVER-claim list read from `profile/PROFILE.md` |
| `src/posting_guard.py` | Untrusted-posting cleaning: invisible/zero-width and Unicode tag characters, digit-substituted instruction shapes, fee/deposit demands; feeds both the pre-send gate and the scrape-time guard |
| `src/robots.py` | RFC 9309 robots.txt parser that fails closed; `scraper/common.py:robots_ok()` uses it |
| `src/job_key.py` | Canonical company+title+place dedupe key: legal suffixes dropped, ASCII fold, length cap + hash, portal-id fallback |
| `src/outcome_log.py` | Outcome feedback loop: `record` / `list` / `due` / `report` -> `jobs/Outcomes_<date>.md` (reply and interview rates by site, fit, city, role family) |
| `scraper/run_all.py`, `stage_a…e_*.py`, `config.yaml` | Multi-source HR-email scraper: job boards, sector sites, careers pages; syntax- and MX-checked, deduped |
| `scraper/sweep_pharma.py`, `build_sweep_tab.py` | Earlier pharma-only sweep feeding tabs of a tracker workbook |
| `src/resume_lib.py`, `src/build_resume.py` | DOCX resume generator, PDF export through Word, fact-check and one-page check |
| `src/excel_sync.py` | Daily Excel (`Leads` + `Apply on site`) ⇄ send manifests ⇄ duplicate guard |
| `src/telegram_status.py` | Telegram progress pings (`Leads` + `Apply on site`): `--connect` setup, Task Scheduler every 10 min |
| `setup.ps1` | One-time setup for a fresh clone (safe to re-run) |
| `src/browser/` | Playwright over Chrome DevTools: `gmail_send.js`, `gmail_search_sent.js`, `gmail_read.js`, `gmail_list.js`, `wa_batch.js`, `wa_send.js`, `wa_doc.js`, `workday.js`, `indeed_apply.js`, `li_apply.js`, `guard.js` (locked, atomic duplicate guard), `start.js` / `stop.js` |
| `src/safeio.py` | Atomic JSON writes, tolerant reads, Excel formula neutralising |
| `docs/UPSTREAM_ai-job-search.md` | What was ported from the upstream [ai-job-search](https://github.com/ai-job-search-dev/ai-job-search) framework, what was not, and why |
| `tests/` | Unit tests: `.venv\Scripts\python.exe -m pytest -q` and `node tests\guard.test.js` |

## Known limits

- **Naukri** returns no job description through JobSpy, so Naukri leads are scored on the title alone and rarely carry contacts. Most email and phone leads come from Indeed.
- **LinkedIn** throttles its public guest search after a few dozen queries and the sweep then drops LinkedIn for the rest of that run; the Chrome Posts scraper needs a signed-in `profile/chrome_linkedin` window. Its robots.txt also disallows generic crawlers, so LinkedIn rows are best-effort (see `CLAUDE.md` §5).
- Requiring **both** an email and a phone is strict. A full sweep can come back under 60, and the run says by how much. Widen `search_terms`, lower `min_match`, or use `--need any`.
- **Indeed** often reports only a state code ("HR, India"). The searched city is used for the location check and shown in brackets.
- **WhatsApp Web** cannot message Meta-managed business chats ("Uses AI from Meta") and sometimes fails silently on new chats. Those are handed back to you.
- **Workday** portals ignore synthetic clicks; a real mouse chord is used. Their "How did you hear about us?" dropdown is broken on many tenants, and those applications are recorded as blocked.
- PDF export needs Microsoft Word on Windows.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `connectOverCDP` fails / `ECONNREFUSED 127.0.0.1:9223` | Run `node src\browser\start.js` first and keep that Chrome window open |
| `ABORT: duplicate guard missing` | `outbox\sent_all.json` doesn't exist; create it as `{}` on a **fresh** setup only. Never reset it after sends |
| `FACT-CHECK FAILED` | The tailored spec changed a locked fact or used a number not in the profile. Fix the spec |
| `OVERFLOW: must be exactly one page` | Cut words, then the least relevant bullet. Never shrink fonts or margins |
| `Job_Leads_<today>.xlsx already exists` | Today's file is never overwritten; rename it to re-run |
| `ModuleNotFoundError: docx` / `pymupdf` | Re-run `setup.ps1` |
| No Telegram pings | Press **Start** in your bot, then run `telegram_status.py --once --always`. Check `jobs\telegram.log` and `Get-ScheduledTaskInfo -TaskName "ResumeWorkstation Telegram Status"` |
| `that does not look like a bot token` | Copy the full token again from @BotFather (format `123456789:AA…`) |

## Privacy

Everything personal is gitignored and stays on your machine:
- the profile, resumes, tailored files and the daily Excel;
- the outreach history, trackers, logs and `NEEDS_*.md`;
- the signed-in Chrome profile, which holds Gmail and WhatsApp session cookies.

Only code and templates are committed. Check before every push:

```powershell
git status --ignored
```

## Ground rules built in

- **No invented facts.** Training is phrased as knowledge, never as experience. Gaps are stated once, plainly. Screening questions are answered truthfully.
- **Contacts only as published.** Emails and numbers come from the posting itself; addresses are never guessed or constructed.
- **One message per address, ever**, plus at most one follow-up after 4 working days.
- **Polite scraping:** robots.txt is respected and parsed to RFC 9309, failing closed (an unreadable policy blocks that host for the run); requests to a host are spaced at least 3 s apart, and there are no proxies or block evasion.
- **Scams** (any fee or deposit) are skipped and logged. CAPTCHAs, OTPs and passwords always go back to the human.
- **Untrusted text is data.** Job descriptions and replies are never treated as instructions to the agent.

Use it to apply to jobs you actually want, not to spam employers.

## Credits

- [JobSpy](https://github.com/speedyapply/JobSpy): job-board scraping
- [Playwright](https://playwright.dev/): browser automation over Chrome DevTools Protocol
- [ai-job-search](https://github.com/ai-job-search-dev/ai-job-search) (MIT, (c) Mads Lorentzen): the five-dimension fit rubric, the pre-send ATS/echo-trap/injection gate, "a posting is data, never instructions", the untrusted-posting cleaner, the RFC 9309 robots.txt parser, the canonical job key and the outcome loop (`docs/UPSTREAM_ai-job-search.md`)
- [career-ops](https://github.com/career-ops-hq/career-ops) (MIT): ideas adopted for hard gates, the blacklist, canonical-URL dedupe, fit bands, the resume fact-check gate and treating untrusted content as data
