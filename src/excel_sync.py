# -*- coding: utf-8 -*-
"""Bridge between the day's Excel (jobs/Job_Leads_<date>.xlsx) and the senders.

  python src/excel_sync.py manifest [--date YYYY-MM-DD]
      For every row whose Status is "To Send" or "Approved" and whose "Resume file" exists, pick up the message files
        outbox/<date>/<ID>.txt            email body; first line "Subject: ..."
        outbox/<date>/<ID>_whatsapp.txt   WhatsApp text (only used when the row has a phone)
      and write outbox/<date>/manifest_email.json (for src/browser/gmail_send.js)
            and outbox/<date>/manifest_whatsapp.json (for src/browser/wa_batch.js).
      One address and one number per row: the first one printed. A row is left out of a channel when ANY of its
      printed addresses (or numbers) is already in outbox/sent_all.json - that employer has heard from us. The other
      printed addresses are listed in the output, never sent to automatically (one message per employer).

  python src/excel_sync.py sync [--date YYYY-MM-DD]
      Copy results from outbox/sent_all.json back into the Excel: Status -> Sent, Date Sent, Notes.

  python src/excel_sync.py set --id J1126-03 [--date YYYY-MM-DD] [--status Approved] [--resume <pdf>] [--notes "..."]
      Update one row. Used by the dashboard and by the AI after it builds a tailored resume.
"""
import os, sys, json, re, datetime, argparse
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from safeio import atomic_json, read_json, xl_text  # noqa: E402
SENT_F = os.path.join(ROOT, "outbox", "sent_all.json")
# results that mean the address/number was contacted (PARTIAL = WhatsApp text sent, PDF not): never message it again
CONTACTED = ("SENT", "SKIP_EXISTING", "UNSURE", "PARTIAL")


def load(date):
    import openpyxl
    path = os.path.join(ROOT, "jobs", f"Job_Leads_{date}.xlsx")
    if not os.path.exists(path):
        sys.exit(f"no Excel for {date}: {path}")
    wb = openpyxl.load_workbook(path)
    # The leads sheet is the one with ID + Status headers. A user-added Pivot / Pivot Data sheet can sit first,
    # so never assume worksheets[0].
    ws = next((s for s in wb.worksheets
               if {"ID", "Status"} <= {str(c.value) for c in s[1] if c.value is not None}), None)
    if ws is None:
        sys.exit(f"no leads sheet (ID + Status headers) in {path}")
    hdr = {str(c.value): c.column for c in ws[1] if c.value is not None}
    return path, wb, ws, hdr


def sent_map():
    s = read_json(SENT_F, {}) or {}
    return s, {str(v.get("to", "")).lower(): (k, v) for k, v in s.items() if v.get("result") in CONTACTED}


def split_list(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def first_date(iso):
    """datetime.date from an ISO timestamp, or None when the record has no usable 'at'."""
    try:
        return datetime.date.fromisoformat(str(iso or "")[:10])
    except ValueError:
        return None


def manifest(date):
    path, wb, ws, H = load(date)
    _, by_to = sent_map()
    box = os.path.join("outbox", date)
    em, wa, missing = [], [], []
    for r in range(2, ws.max_row + 1):
        g = lambda name: ws.cell(r, H[name]).value
        rid, status, resume = g("ID"), str(g("Status") or ""), str(g("Resume file") or "").strip()
        if not rid or status not in ("To Send", "Approved"):
            continue
        if not resume or not os.path.exists(os.path.join(ROOT, resume)):
            missing.append(f"{rid}: resume file missing ({resume or 'blank'})")
            continue
        emails = [e.lower() for e in split_list(g("HR Email"))]
        phones = [re.sub(r"\D", "", p) for p in split_list(g("Phone / WhatsApp"))]
        phones = [p for p in phones if p]
        email, phone = (emails or [""])[0], (phones or [""])[0]
        if any(e in by_to for e in emails):
            email = ""
            missing.append(f"{rid}: an address in the row was already emailed ({', '.join(e for e in emails if e in by_to)})")
        elif len(emails) > 1:
            missing.append(f"{rid}: emailing {email} only; also printed: {', '.join(emails[1:])}")
        if any(f"whatsapp:+{p}" in by_to for p in phones):
            phone = ""
        body_e, body_w = os.path.join(box, f"{rid}.txt"), os.path.join(box, f"{rid}_whatsapp.txt")
        if email:
            if os.path.exists(os.path.join(ROOT, body_e)):
                em.append(dict(id=rid, to=email, file=body_e.replace("\\", "/"), attach=resume.replace("\\", "/")))
            else:
                missing.append(f"{rid}: no email body {body_e}")
        if phone and os.path.exists(os.path.join(ROOT, body_w)):
            wa.append(dict(id=rid + "-WA", phone=phone, file=body_w.replace("\\", "/"), attach=resume.replace("\\", "/")))
    os.makedirs(os.path.join(ROOT, box), exist_ok=True)
    for name, data in (("manifest_email.json", em), ("manifest_whatsapp.json", wa)):
        atomic_json(os.path.join(ROOT, box, name), data, indent=1)
    print(f"email: {len(em)} -> {box}/manifest_email.json\nwhatsapp: {len(wa)} -> {box}/manifest_whatsapp.json")
    for m in missing:
        print("  skipped", m)


STATUSES = ("To Send", "Approved", "Drafted", "Sent", "Followed Up", "Replied", "Interview", "Offer", "Rejected",
            "Bounced", "Expired", "Unverified", "Skipped – not eligible", "Skipped – scam")


def _refresh_pivot(path, had_pivot):
    if not had_pivot:
        return
    try:
        sys.path.insert(0, os.path.join(ROOT, "scraper"))
        from build_pivot import add_pivot
        add_pivot(path)
    except Exception:
        pass


def set_fields(date, rid, fields):
    """fields: {"Status": ..., "Resume file": ..., "Notes": ...}. Raises KeyError for an unknown ID, ValueError for a bad
    status, PermissionError when the workbook is open in Excel."""
    if "Status" in fields and fields["Status"] not in STATUSES:
        raise ValueError(f"unknown status {fields['Status']!r}")
    path, wb, ws, H = load(date)
    had_pivot = "Pivot" in wb.sheetnames
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(r, H["ID"]).value) == rid:
            for col, val in fields.items():
                xl_text(ws.cell(r, H[col], val))
            wb.save(path)
            _refresh_pivot(path, had_pivot)
            return {k: ws.cell(r, c).value for k, c in H.items()}
    raise KeyError(rid)


def cell_text(text, limit=250):
    """Make sender notes safe for Excel: drop terminal colour codes and control characters, flatten whitespace."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", str(text))
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _canon_url(u):
    if not u:
        return ""
    p = urlsplit(str(u).strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "src", "from", "trk", "tracking"))]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/").lower(), urlencode(q), ""))


def _portal_key(portal, company, role):
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()
    p, c, r = norm(portal), norm(company), norm(role)
    return f"{p}:{c}|{r}" if (p and c and r) else ""


def _sync_portal(wb, sent):
    if "Apply on site" not in wb.sheetnames:
        return 0
    ws = wb["Apply on site"]
    H = {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}
    if not {"Link", "Applied?", "Notes"} <= set(H):
        return 0
    by_url, by_key = {}, {}
    for v in sent.values():
        if v.get("result") not in ("SENT", "SKIP_EXISTING"):
            continue
        u = _canon_url(v.get("url") or (v.get("to") if str(v.get("to", "")).startswith("http") else ""))
        if u:
            by_url[u] = v
        pk = v.get("portal_key") or _portal_key(v.get("portal"), v.get("company"), v.get("role"))
        if pk:
            by_key[pk] = v
    n = 0
    for r in range(2, ws.max_row + 1):
        link = ws.cell(r, H["Link"]).value
        comp = ws.cell(r, H["Company"]).value if "Company" in H else ""
        role = ws.cell(r, H["Role"]).value if "Role" in H else ""
        site = ws.cell(r, H["Site"]).value if "Site" in H else ""
        rec = by_url.get(_canon_url(link)) or by_key.get(_portal_key(site, comp, role))
        if not rec:
            continue
        cur = str(ws.cell(r, H["Applied?"]).value or "").strip().lower()
        if cur != "yes":
            ws.cell(r, H["Applied?"]).value = "Yes"
            n += 1
        d = first_date(rec.get("at"))
        tag = f"Applied via {rec.get('portal') or site or 'portal'}" + (f" on {d.isoformat()}" if d else "")
        prev = str(ws.cell(r, H["Notes"]).value or "").strip()
        if tag not in prev:
            merged = f"{prev}; {tag}".strip("; ") if prev else tag
            xl_text(ws.cell(r, H["Notes"], cell_text(merged)))
    return n


def sync(date):
    path, wb, ws, H = load(date)
    had_pivot = "Pivot" in wb.sheetnames
    sent, by_to = sent_map()
    n = 0
    for r in range(2, ws.max_row + 1):
        rid = ws.cell(r, H["ID"]).value
        if not rid:
            continue
        recs = [(k, v) for k, v in sent.items() if k in (rid, rid + "-WA")]
        if not recs:
            recs = [by_to[e.lower()] for e in split_list(ws.cell(r, H["HR Email"]).value) if e.lower() in by_to][:1]
        ok = [(k, v) for k, v in recs if v.get("result") == "SENT"]
        partial = [(k, v) for k, v in recs if v.get("result") == "PARTIAL"]
        if not ok:
            if recs:
                xl_text(ws.cell(r, H["Notes"], cell_text("; ".join(f"{k}: {v.get('result')} {v.get('note', '')}" for k, v in recs))))
            continue
        k, v = ok[0]
        ws.cell(r, H["Status"]).value = "Sent"
        when = first_date(v.get("at"))
        ws.cell(r, H["Date Sent"]).value = when
        ws.cell(r, H["Date Sent"]).number_format = "dd-mmm-yyyy"
        note = "; ".join(f"{kk} -> {vv.get('to')}" for kk, vv in ok)
        if partial:
            note += "; " + "; ".join(f"{kk}: WhatsApp text sent, PDF NOT sent - send it by hand" for kk, _ in partial)
        if when is None:
            note += f"; send time unreadable ({v.get('at')!r}) - fill Date Sent by hand"
        xl_text(ws.cell(r, H["Notes"], cell_text(note)))
        n += 1
    np = _sync_portal(wb, sent)
    wb.save(path)
    _refresh_pivot(path, had_pivot)
    print(f"marked {n} rows Sent and {np} Apply-on-site rows Applied in {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("manifest", "sync", "set"))
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--id")
    ap.add_argument("--status")
    ap.add_argument("--resume")
    ap.add_argument("--notes")
    a = ap.parse_args()
    if a.cmd == "manifest":
        manifest(a.date)
    elif a.cmd == "sync":
        sync(a.date)
    else:
        f = {k: v for k, v in (("Status", a.status), ("Resume file", a.resume), ("Notes", a.notes)) if v is not None}
        if not a.id or not f:
            sys.exit("set needs --id and at least one of --status / --resume / --notes")
        if a.resume and not os.path.exists(os.path.join(ROOT, a.resume)):
            sys.exit(f"resume not found: {a.resume}")
        row = set_fields(a.date, a.id, f)
        print(f"{a.id}: " + ", ".join(f"{k} = {row.get(k)}" for k in f))
