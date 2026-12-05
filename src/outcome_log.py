# -*- coding: utf-8 -*-
"""What happened after the message went out - the feedback loop the sweep has been missing.

The sweep, the ranking and the senders all produce work; nothing recorded the result. Without that, every
run repeats the same term x city x site mix and nobody can say whether Naukri walk-ins or Indeed emails
answer, whether "Strong" fit actually converts, or which role family replies. This module closes the loop:

  * `record`  - log one event per application (replied, interview, offer, hired, rejected, no_response,
                withdrawn), append-only in outbox/outcomes.jsonl, so a status can be corrected without
                rewriting history;
  * `list`    - every application with its current status and days quiet;
  * `due`     - applications quiet past the follow-up window (4 working days, CLAUDE.md section 4) that
                have not had their one allowed follow-up;
  * `report`  - funnel and conversion by site, fit band, city and role family -> jobs/Outcomes_<date>.md,
                which is the only honest input for changing profile/search.yaml.

Where the base data comes from: outbox/sent_all.json says what was actually sent (SENT / PARTIAL), and the
day's workbook says who it was sent to (company, role, site, city, fit). An application with no event yet is
`sent`. Statuses follow the vocabulary ported from ai-job-search's /outcome command (MIT, (c) Mads
Lorentzen), minus the stages this repo does not track.
"""

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS = os.path.join(ROOT, "jobs")
OUTBOX = os.path.join(ROOT, "outbox")
OUTCOMES = os.path.join(OUTBOX, "outcomes.jsonl")
SENT = os.path.join(OUTBOX, "sent_all.json")

STATUSES = ["sent", "replied", "interview", "offer", "hired", "rejected", "no_response", "withdrawn"]
FINAL = {"hired", "rejected", "no_response", "withdrawn"}
REPLIED = {"replied", "interview", "offer", "hired"}
INTERVIEWED = {"interview", "offer", "hired"}
# Readers accept the space spellings on input, but only the underscore form is ever written.
_ALIASES = {"no response": "no_response", "offer declined": "withdrawn", "applied": "sent",
            "drafted": "sent", "skip": "withdrawn", "skipped": "withdrawn"}
FOLLOW_UP_WORKING_DAYS = 4      # CLAUDE.md section 4: one follow-up, after 4 working days
MAX_FOLLOW_UPS = 1


def _today():
    return dt.date.today()


def _date(s):
    """Parse an ISO date/datetime, a date object, or a JMMDD- id; None when nothing parses."""
    if isinstance(s, dt.datetime):
        return s.date()
    if isinstance(s, dt.date):
        return s
    s = str(s or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r"^[A-Za-z](\d{2})(\d{2})-", s)   # J1205-03 -> 2026-12-05 (year assumed current)
    if m:
        try:
            return dt.date(_today().year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def working_days_between(start, end):
    """Mon-Fri days from start to end (exclusive of start, inclusive of end). Negative when reversed."""
    start, end = _date(start), _date(end)
    if not start or not end:
        return 0
    step = 1 if end >= start else -1
    days, cur = 0, start
    while cur != end:
        cur += dt.timedelta(days=step)
        if cur.weekday() < 5:
            days += step
    return days


def normalise_status(value):
    s = str(value or "").strip().lower().replace("-", "_")
    s = _ALIASES.get(s, s)
    return s if s in STATUSES else ""


def role_family(title):
    """The same families scraper/common.py uses, kept here so this module has no scraper import."""
    t = str(title or "").lower()
    if "pharmacovigilance" in t or "drug safety" in t or "icsr" in t or "case processing" in t or "patient safety" in t:
        return "PV"
    if "clinical data" in t:
        return "CDM"
    if "clinical research" in t or "clinical trial" in t or re.search(r"\bcr[ac]\b", t):
        return "Clinical Research"
    if "medical cod" in t or "coder" in t:
        return "Med Coding"
    if "medical information" in t or "medical writ" in t:
        return "Medical Info"
    if "regulatory" in t:
        return "Regulatory"
    if "quality" in t or re.search(r"\bqa\b|\bqc\b", t) or "microbiolog" in t:
        return "QA/QC"
    if "pharmac" in t or "dispens" in t:
        return "Pharmacy"
    return "Other"


def city_of(location):
    """First place name in a location string ('Noida, Uttar Pradesh, India' -> 'Noida')."""
    first = re.split(r"[,;(]", str(location or ""))[0].strip()
    return first.title() if first else "(unknown)"


def load_sent(path=None):
    """outbox/sent_all.json -> {id: {to, at, result, note}} for messages that actually went out."""
    path = path or SENT
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    out = {}
    for rid, rec in (data or {}).items():
        if not isinstance(rec, dict):
            continue
        if str(rec.get("result") or "").upper() in ("SENT", "PARTIAL"):
            out[rid] = dict(to=rec.get("to", ""), at=rec.get("at", ""), note=rec.get("note", ""))
    return out


def load_rows(jobs_dir=None):
    """Every lead row from every workbook in jobs/ -> {id: {company, role, location, site, fit, status}}."""
    try:
        import openpyxl
    except Exception:  # pragma: no cover
        return {}
    rows = {}
    for path in sorted(glob.glob(os.path.join(jobs_dir or JOBS, "Job_Leads_*.xlsx"))):
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:
            continue
        for name in wb.sheetnames:
            if not name.lower().startswith("leads"):
                continue
            ws = wb[name]
            header, col = None, {}
            for row in ws.iter_rows(values_only=True):
                if header is None:
                    header = [str(c or "").strip().lower() for c in row]
                    for i, h in enumerate(header):
                        col.setdefault(h, i)
                    continue
                rid = str(row[col.get("id", 0)] or "").strip()
                if not rid:
                    continue
                def get(key, default=""):
                    i = col.get(key)
                    return row[i] if i is not None and i < len(row) and row[i] is not None else default
                rows.setdefault(rid, dict(
                    company=str(get("company")), role=str(get("role / opening") or get("role")),
                    location=str(get("location")), site=str(get("site")), fit=str(get("fit")),
                    status=str(get("status")), sent=_date(get("date sent"))))
        wb.close()
    return rows


def load_events(path=None):
    """outbox/outcomes.jsonl -> [event dicts] in file order (append-only, latest wins)."""
    path = path or OUTCOMES
    events = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return events


def record(rid, status, note="", when=None, path=None):
    """Append one event. Returns the event written. Raises ValueError on an unknown status."""
    status = normalise_status(status)
    if not status:
        raise ValueError("unknown status '" + str(status) + "'; use one of: " + ", ".join(STATUSES))
    event = dict(id=str(rid).strip(), status=status,
                 at=(when or dt.datetime.now()).isoformat(timespec="seconds")
                 if not isinstance(when, str) else when,
                 note=str(note or "")[:400])
    path = path or OUTCOMES
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def build(rows=None, sent=None, events=None, today=None):
    """Merge the three sources into one application list, newest event per id winning."""
    rows = load_rows() if rows is None else rows
    sent = load_sent() if sent is None else sent
    events = load_events() if events is None else events
    today = _date(today) or _today()

    apps = {}
    for rid, rec in sent.items():
        info = rows.get(rid, {})
        started = _date(info.get("sent")) or _date(rec.get("at")) or _date(rid)
        apps[rid] = dict(id=rid, company=info.get("company", ""), role=info.get("role", ""),
                         location=info.get("location", ""), site=info.get("site", ""),
                         fit=info.get("fit", ""), sent=started, status="sent", events=[], note="")

    for ev in events:
        rid = str(ev.get("id") or "").strip()
        if not rid:
            continue
        if rid not in apps:  # an outcome for a row that is not in sent_all.json (manual send, portal apply)
            info = rows.get(rid, {})
            apps[rid] = dict(id=rid, company=info.get("company", ""), role=info.get("role", ""),
                             location=info.get("location", ""), site=info.get("site", ""),
                             fit=info.get("fit", ""), sent=_date(info.get("sent")) or _date(ev.get("at")),
                             status="sent", events=[], note="")
        apps[rid]["events"].append(ev)
        status = normalise_status(ev.get("status"))
        if status:
            apps[rid]["status"] = status
            apps[rid]["note"] = str(ev.get("note") or "")

    for app in apps.values():
        app["quiet"] = working_days_between(app["sent"], today) if app["sent"] else 0
        app["follow_ups"] = sum(1 for ev in app["events"]
                                if "follow" in str(ev.get("note", "")).lower()
                                or normalise_status(ev.get("status")) == "followup")
        app["family"] = role_family(app["role"])
        app["city"] = city_of(app["location"])
        app["open"] = app["status"] not in FINAL
    return apps


def due(apps, today=None, days=FOLLOW_UP_WORKING_DAYS):
    """Open applications quiet past the window with no follow-up yet. Sorted by days quiet, longest first."""
    today = _date(today) or _today()
    out = [a for a in apps.values()
           if a["open"] and a["status"] not in ("offer", "hired")
           and a["quiet"] >= days and a["follow_ups"] < MAX_FOLLOW_UPS]
    return sorted(out, key=lambda a: -a["quiet"])


def _rate(num, den):
    return f"{num}/{den} ({100.0 * num / den:.0f}%)" if den else "0/0 (-)"


def _by(apps, key):
    groups = {}
    for a in apps.values():
        groups.setdefault(a.get(key) or "(unknown)", []).append(a)
    out = []
    for name, items in groups.items():
        n = len(items)
        replied = sum(1 for a in items if a["status"] in REPLIED)
        inter = sum(1 for a in items if a["status"] in INTERVIEWED)
        out.append((name, n, replied, inter))
    return sorted(out, key=lambda x: (-x[1], x[0]))


def report(apps=None, today=None, path=None):
    """Funnel + conversion by site, fit, city and family. Writes jobs/Outcomes_<date>.md."""
    apps = build(today=today) if apps is None else apps
    today = _date(today) or _today()
    items = list(apps.values())
    n = len(items)
    replied = sum(1 for a in items if a["status"] in REPLIED)
    inter = sum(1 for a in items if a["status"] in INTERVIEWED)
    offers = sum(1 for a in items if a["status"] in ("offer", "hired"))
    hired = sum(1 for a in items if a["status"] == "hired")
    open_n = sum(1 for a in items if a["open"])

    lines = [f"# Outcomes - {today.isoformat()}", "",
             f"Applications on record: {n}. Open: {open_n}.", "",
             "## Funnel", "",
             "| Stage | Count |", "|---|---|",
             f"| Sent | {n} |",
             f"| Replied (any) | {replied} |",
             f"| Interview | {inter} |",
             f"| Offer | {offers} |",
             f"| Hired | {hired} |", "",
             f"Reply rate: {_rate(replied, n)}. Interview rate: {_rate(inter, n)}.", ""]

    for key, label in (("site", "By site"), ("fit", "By fit band"), ("city", "By city"), ("family", "By role family")):
        lines += [f"## {label}", "", "| Group | Sent | Replied | Interview |", "|---|---|---|---|"]
        for name, total, rep, itv in _by(apps, key):
            lines.append(f"| {name} | {total} | {rep} | {itv} |")
        lines.append("")

    quiet = due(apps, today)
    lines += [f"## Follow-up due ({len(quiet)})", "",
              f"Open, quiet {FOLLOW_UP_WORKING_DAYS}+ working days, no follow-up sent yet.", ""]
    if quiet:
        lines += ["| ID | Company | Role | Site | Quiet (working days) |", "|---|---|---|---|---|"]
        for a in quiet[:40]:
            lines.append(f"| {a['id']} | {a['company']} | {a['role']} | {a['site']} | {a['quiet']} |")
    else:
        lines.append("None.")
    lines += ["", "## Notes", "",
              "A reply is a recruiter response of any kind. The table is only as good as `outcome_log.py record`",
              "calls: an application with no event is counted as `sent`."]

    text = "\n".join(lines) + "\n"
    path = path or os.path.join(JOBS, f"Outcomes_{today.isoformat()}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path, text


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record and report application outcomes.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    rec = sub.add_parser("record", help="log one outcome event")
    rec.add_argument("--id", required=True)
    rec.add_argument("--status", required=True, help=" | ".join(STATUSES))
    rec.add_argument("--note", default="")
    rec.add_argument("--date", default="", help="ISO date/datetime; default now")

    lst = sub.add_parser("list", help="every application with its current status")
    lst.add_argument("--all", action="store_true", help="include closed applications")

    du = sub.add_parser("due", help="applications quiet past the follow-up window")
    du.add_argument("--days", type=int, default=FOLLOW_UP_WORKING_DAYS)

    rep = sub.add_parser("report", help="write jobs/Outcomes_<date>.md")
    rep.add_argument("--out", default="")

    for p in (lst, du, rep):
        p.add_argument("--since", default="", help="only applications sent on/after this date (YYYY-MM-DD)")

    a = ap.parse_args(argv)
    if a.cmd == "record":
        ev = record(a.id, a.status, a.note, a.date or None)
        print(f"recorded {ev['id']} -> {ev['status']} at {ev['at']}")
        return 0
    apps = build()
    if getattr(a, "since", ""):
        since = _date(a.since)
        if not since:
            print("--since needs a date like 2026-12-01")
            return 2
        apps = {k: v for k, v in apps.items() if v["sent"] and v["sent"] >= since}
    if a.cmd == "list":
        rows = [x for x in apps.values() if a.all or x["open"]]
        rows.sort(key=lambda x: (x["status"] in FINAL, -x["quiet"], x["id"]))
        if not rows:
            print("no applications on record")
            return 0
        print(f"{'ID':12} {'STATUS':12} {'QUIET':>5} {'FU':>2}  {'COMPANY':24} {'ROLE':34} SITE")
        for x in rows:
            print(f"{x['id']:12} {x['status']:12} {x['quiet']:5} {x['follow_ups']:2}  "
                  f"{x['company'][:24]:24} {x['role'][:34]:34} {x['site']}")
        return 0
    if a.cmd == "due":
        rows = due(apps, days=a.days)
        if not rows:
            print(f"nothing due ({a.days} working days)")
            return 0
        for x in rows:
            print(f"{x['id']:12} {x['quiet']:3}d  {x['company'][:26]:26} {x['role'][:38]} {x['site']}")
        return 0
    path, _text = report(apps, path=a.out or None)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
