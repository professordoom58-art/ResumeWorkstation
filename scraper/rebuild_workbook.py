# -*- coding: utf-8 -*-
"""Rebuild a day's lead workbook as a NEW file, with the licence rule applied and every status/note carried over.

Why this exists: a rule can be added after the sweep already ran (27 Nov 2026: pharmacist/pharmacy roles are only
valid in Haryana, because a Haryana State Pharmacy Council registration does not work in another state). find_jobs.py
enforces the rule from now on, but the workbook built earlier in the day still lists those rows. This script reads
the old workbook, keeps the user's Status / Resume file / Date Sent / Notes / Applied? values, and writes a clean new
workbook with the offending rows moved to a "Dropped - licence rule" sheet instead of silently vanishing.

Usage (PowerShell):
    .venv\\Scripts\\python.exe scraper/rebuild_workbook.py
    .venv\\Scripts\\python.exe scraper/rebuild_workbook.py --src jobs/Job_Leads_2026-11-27.xlsx --out jobs/Job_Leads_2026-11-27_haryana.xlsx

The source file is never modified. PivotTable / Summary sheets are NOT copied (a fresh workbook has no pivot cache);
the counts they showed are reproduced in the "Run info" sheet.
"""
import os, re, sys, datetime, argparse
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import yaml
import role_rules as RR
from safeio import xl_text

LEAD_COLS = [("ID", 11), ("Match", 7), ("Fit", 7), ("Company", 26), ("Role / Opening", 36), ("Location", 20),
             ("Experience asked", 13), ("Pay / month", 11), ("HR Email", 30), ("Phone / WhatsApp", 15), ("HR Name", 18),
             ("Matched keywords", 34), ("Search term", 20), ("Site", 9), ("Posted", 11), ("Source URL", 40),
             ("Status", 14), ("Resume file", 28), ("Date Sent", 11), ("Follow-up Due", 12), ("Notes", 34)]
PORTAL_COLS = [("Fit", 8), ("Company", 28), ("Role", 38), ("Location", 24), ("Experience", 14), ("Pay / month", 12),
               ("Site", 8), ("Posted", 11), ("Link", 50), ("Applied?", 10), ("Notes", 36)]
DROP_COLS = [("Sheet", 18), ("ID", 11), ("Company", 26), ("Role / Opening", 38), ("Location", 24),
             ("Was", 44), ("Rule", 26), ("Why", 52), ("Source URL", 46)]
STATUSES = ("To Send,Approved,Drafted,Sent,Followed Up,Replied,Interview,Offer,Rejected,Bounced,Expired,"
            "Unverified,Skipped – not eligible,Skipped – scam")


def find_sheets(wb):
    leads = next((s for s in wb.worksheets
                  if {"ID", "Status"} <= {str(c.value) for c in s[1] if c.value is not None}), None)
    portal = wb["Apply on site"] if "Apply on site" in wb.sheetnames else None
    return leads, portal


def read_rows(ws):
    """Every data row as {header: value}, in sheet order."""
    hdr = {str(c.value): c.column for c in ws[1] if c.value is not None}
    rows = []
    for r in range(2, ws.max_row + 1):
        row = {h: ws.cell(r, c).value for h, c in hdr.items()}
        if any(v not in (None, "") for v in row.values()):
            row["_row"] = r
            rows.append(row)
    return hdr, rows


def sent_ledger():
    """outbox/sent_all.json keyed by id: {id: (result, date, to)}. A dropped row must never still say 'To Send'
    when the ledger shows it was contacted - that is how a duplicate message gets sent."""
    import json
    p = os.path.join(ROOT, "outbox", "sent_all.json")
    if not os.path.exists(p):
        return {}
    try:
        raw = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for k, v in raw.items():
        base = k[:-3] if k.endswith("-WA") else k
        out.setdefault(base, []).append((str(v.get("result") or ""), str(v.get("at") or "")[:10],
                                         str(v.get("to") or "")))
    return out


def contacted_note(rid, ledger):
    recs = ledger.get(str(rid or "")) or []
    if not recs:
        return ""
    parts = []
    for result, day, to in recs:
        parts.append(f"{result} {day}".strip() + (f" to {to}" if to else ""))
    return "contacted: " + "; ".join(parts)


def header_row(ws, cols, fill, height=28):
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    thin = Side(style="thin", color="D0D0D0")
    for c, (h, w) in enumerate(cols, 1):
        cell = ws.cell(1, c, h)
        cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=fill)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        ws.column_dimensions[cell.column_letter].width = w
    ws.row_dimensions[1].height = height


def build(src, out, cfg):
    import openpyxl
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.utils import get_column_letter

    wb0 = openpyxl.load_workbook(src)
    ws_lead, ws_portal = find_sheets(wb0)
    if ws_lead is None:
        sys.exit(f"no leads sheet (ID + Status headers) in {src}")
    date_s = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(src))
    day = date_s.group(1) if date_s else datetime.date.today().isoformat()
    label = datetime.date.fromisoformat(day).strftime("%d-%b")

    _, leads = read_rows(ws_lead)
    _, portal = read_rows(ws_portal) if ws_portal is not None else ([], [])
    ledger = sent_ledger()

    keep_l, drop_l, keep_p, drop_p = [], [], [], []
    for r in leads:
        ok, rule, why = RR.check(r.get("Role / Opening"), r.get("Location"), cfg)
        (keep_l if ok else drop_l).append((r, rule, why))
    for r in portal:
        ok, rule, why = RR.check(r.get("Role"), r.get("Location"), cfg)
        (keep_p if ok else drop_p).append((r, rule, why))

    thin = Side(style="thin", color="D0D0D0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Leads {label}"
    header_row(ws, LEAD_COLS, "1F4E78")
    ws.freeze_panes = "D2"
    col = {h: i for i, (h, _) in enumerate(LEAD_COLS, 1)}
    L = {h: get_column_letter(i) for h, i in col.items()}
    for i, (r, _rule, _why) in enumerate(keep_l, start=2):
        for h, c in col.items():
            v = r.get(h)
            cell = xl_text(ws.cell(i, c, v))
            cell.font = Font(name="Arial", size=10)
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=h in ("Role / Opening", "Matched keywords", "Notes"))
        if r.get("Source URL"):
            ws.cell(i, col["Source URL"]).hyperlink = r["Source URL"]
        for h in ("Posted", "Date Sent", "Follow-up Due"):
            ws.cell(i, col[h]).number_format = "dd-mmm-yyyy"
        fu = r.get("Follow-up Due")
        if not fu and r.get("Date Sent"):
            ws.cell(i, col["Follow-up Due"]).value = f'=IF({L["Date Sent"]}{i}="","",WORKDAY({L["Date Sent"]}{i},4))'
        else:
            ws.cell(i, col["Follow-up Due"]).value = fu
    last = max(2, len(keep_l) + 1)
    st, sent_c, fu_c = L["Status"], L["Date Sent"], L["Follow-up Due"]
    dv = DataValidation(type="list", formula1=f'"{STATUSES}"', allow_blank=True)
    dv.add(f"{st}2:{st}{last + 100}")
    ws.add_data_validation(dv)
    end = get_column_letter(len(LEAD_COLS))
    rng = f"A2:{end}{last + 100}"
    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'OR(${st}2="Replied",${st}2="Interview",${st}2="Offer")'],
                                                   fill=PatternFill("solid", fgColor="C6EFCE")))
    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'OR(${st}2="Bounced",${st}2="Rejected",LEFT(${st}2,7)="Skipped")'],
                                                   fill=PatternFill("solid", fgColor="D9D9D9")))
    ws.conditional_formatting.add(rng, FormulaRule(
        formula=[f'AND(${st}2="Sent",${fu_c}2<>"",${fu_c}2<=TODAY())'], fill=PatternFill("solid", fgColor="FFEB9C")))
    ws.auto_filter.ref = f"A1:{end}{last}"

    wp = wb.create_sheet("Apply on site")
    header_row(wp, PORTAL_COLS, "1E7F45")
    wp.freeze_panes = "C2"
    for i, (r, _rule, _why) in enumerate(keep_p, start=2):
        for c, (h, _w) in enumerate(PORTAL_COLS, 1):
            cell = xl_text(wp.cell(i, c, r.get(h)))
            cell.font = Font(name="Arial", size=10)
            cell.alignment = Alignment(vertical="top", wrap_text=c in (3, 11))
        if r.get("Link"):
            wp.cell(i, 9).hyperlink = r["Link"]
    dvp = DataValidation(type="list", formula1='"No,Yes,Skipped"', allow_blank=True)
    dvp.add(f"J2:J{len(keep_p) + 200}")
    wp.add_data_validation(dvp)
    wp.auto_filter.ref = f"A1:K{len(keep_p) + 1}"

    wd = wb.create_sheet("Dropped - licence rule")
    header_row(wd, DROP_COLS, "9C2A2A")
    wd.freeze_panes = "A2"
    n = 2
    for r, rule, why in [(x, ru, wy) for x, ru, wy in drop_l]:
        note = contacted_note(r.get("ID"), ledger)
        was = " | ".join(x for x in (str(r.get("Status") or ""), note) if x)
        vals = ["Leads", r.get("ID"), r.get("Company"), r.get("Role / Opening"), r.get("Location"),
                was, rule, why, r.get("Source URL")]
        for c, v in enumerate(vals, 1):
            xl_text(wd.cell(n, c, v)).font = Font(name="Arial", size=10)
            wd.cell(n, c).alignment = Alignment(vertical="top", wrap_text=c in (4, 8))
        if r.get("Source URL"):
            wd.cell(n, 9).hyperlink = r["Source URL"]
        n += 1
    for r, rule, why in drop_p:
        vals = ["Apply on site", "", r.get("Company"), r.get("Role"), r.get("Location"),
                f"Applied?: {r.get('Applied?') or 'No'}", rule, why, r.get("Link")]
        for c, v in enumerate(vals, 1):
            xl_text(wd.cell(n, c, v)).font = Font(name="Arial", size=10)
            wd.cell(n, c).alignment = Alignment(vertical="top", wrap_text=c in (4, 8))
        if r.get("Link"):
            wd.cell(n, 9).hyperlink = r["Link"]
        n += 1
    wd.auto_filter.ref = f"A1:I{max(2, n - 1)}"

    info = wb.create_sheet("Run info")
    rule = (cfg.get("role_location_rules") or [{}])[0]
    lines = [
        ("Source workbook", os.path.relpath(src, ROOT)),
        ("Built", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Rule applied", f"{rule.get('name', 'none')} - {rule.get('reason', 'no role_location_rules in config')}"),
        ("Rule scope", "pharmacist / pharmacy / dispensing titles only; pharmacovigilance, QA/QC, regulatory, "
                       "clinical research and coding are NOT restricted"),
        ("Leads kept", len(keep_l)),
        ("Leads dropped", len(drop_l)),
        ("Apply on site kept", len(keep_p)),
        ("Apply on site dropped", len(drop_p)),
        ("Statuses", "copied from the source workbook (Sent / Skipped / Notes / Resume file / Date Sent / Applied?)"),
        ("Not copied", "Pivot and Summary sheets (a fresh workbook has no pivot cache); rebuild them if you want them"),
    ]
    for k, v in lines:
        info.append([k, v])
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 22, 110

    wb.calculation.fullCalcOnLoad = True
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    wb.save(out)
    return dict(leads=len(keep_l), leads_dropped=len(drop_l), portal=len(keep_p), portal_dropped=len(drop_p),
                dropped=[(r.get("Company"), r.get("Role / Opening") or r.get("Role"), r.get("Location"))
                         for r, _ru, _wy in (drop_l + drop_p)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    today = datetime.date.today().isoformat()
    ap.add_argument("--src", default=os.path.join("jobs", f"Job_Leads_{today}.xlsx"))
    ap.add_argument("--out", default=os.path.join("jobs", f"Job_Leads_{today}_haryana.xlsx"))
    ap.add_argument("--config", default=os.path.join("profile", "search.yaml"))
    a = ap.parse_args()
    src = a.src if os.path.isabs(a.src) else os.path.join(ROOT, a.src)
    out = a.out if os.path.isabs(a.out) else os.path.join(ROOT, a.out)
    if not os.path.exists(src):
        sys.exit(f"source workbook not found: {src}")
    cfg = yaml.safe_load(open(a.config if os.path.isabs(a.config) else os.path.join(ROOT, a.config),
                              encoding="utf-8"))
    res = build(src, out, cfg)
    print(f"WROTE {os.path.relpath(out, ROOT)}")
    print(f"  leads kept {res['leads']} (dropped {res['leads_dropped']}) | "
          f"apply-on-site kept {res['portal']} (dropped {res['portal_dropped']})")
    for company, role, loc in res["dropped"]:
        print(f"  dropped: {str(role)[:44]:44} | {str(loc)[:26]:26} | {company}")


if __name__ == "__main__":
    main()
