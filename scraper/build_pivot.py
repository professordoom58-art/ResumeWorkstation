# -*- coding: utf-8 -*-
"""Add a real Excel PivotTable ('Pivot' sheet) to a Job_Leads_<date>.xlsx.

Why this exists
    The 'Summary' sheet is COUNTIF formulas - live, but not a pivot you can drag
    fields in. This module consolidates the two data sheets ('Leads dd-Mon' and
    'Apply on site') into one hidden 'Pivot Data' sheet, then lets Excel build a
    genuine PivotTable over it (rows Fit / Stage, column Source, filter Site,
    value Count of postings). Rebuilt from scratch on every run.

Requirements
    Excel must be installed (uses COM through pywin32). If it is not, the call
    raises and the caller is expected to carry on with the Summary tab only.

Usage
    .venv/Scripts/python.exe scraper/build_pivot.py              # newest jobs/Job_Leads_*.xlsx
    .venv/Scripts/python.exe scraper/build_pivot.py jobs/Job_Leads_2026-11-27.xlsx
    .venv/Scripts/python.exe scraper/build_pivot.py --all        # every Job_Leads_*.xlsx in jobs/

Note
    openpyxl cannot preserve a PivotTable, so any openpyxl save of the workbook
    strips the 'Pivot' sheet. Always call add_pivot() after the last openpyxl
    write (find_jobs.py -> update_summary(), src/excel_sync.py -> set).
"""
import os
import sys
import glob
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JOBS_DIR = os.path.join(ROOT, "jobs")

DATA_SHEET = "Pivot Data"
PIVOT_SHEET = "Pivot"

SENT_STATUSES = ("Sent", "Followed Up", "Replied", "Interview", "Offer")
PENDING_STATUSES = ("To Send", "Approved", "Drafted", "")
DEAD_STATUSES = ("Rejected", "Bounced", "Expired", "Skipped – not eligible", "Skipped – scam")

DATA_COLUMNS = ("Source", "Fit", "Company", "Role", "Location", "City", "Site",
                "Stage", "Pay / month", "Posted", "Ref")


def _text(v):
    return "" if v is None else str(v).strip()


def _city(v):
    """'New Delhi (HR, India)' and 'New Delhi, India' collapse to 'New Delhi'."""
    s = _text(v)
    return (s.split("(")[0].split(",")[0].strip() or s) if s else ""


def _pay(v):
    if isinstance(v, (int, float)):
        return v
    digits = "".join(ch for ch in _text(v) if ch.isdigit())
    return int(digits) if digits else _text(v)


def _stage_lead(status):
    s = _text(status)
    if s in SENT_STATUSES:
        return "Sent / applied"
    if s in PENDING_STATUSES:
        return "Not applied"
    if s in DEAD_STATUSES:
        return "Skipped / dead"
    return s or "Not applied"


def _stage_portal(applied):
    s = _text(applied).lower()
    if s in ("yes", "y", "applied"):
        return "Sent / applied"
    if s in ("skipped", "skip", "dead"):
        return "Skipped / dead"
    return "Not applied"


def _rows_from_sheet(ws, source, mapping):
    """mapping: {data column -> header name on the sheet}."""
    heads = {}
    for cell in ws[1]:
        if cell.value:
            heads[str(cell.value).strip()] = cell.column
    if not all(h in heads for h in mapping.values()):
        return []
    out = []
    for r in range(2, ws.max_row + 1):
        rec = {}
        for key, head in mapping.items():
            rec[key] = ws.cell(r, heads[head]).value
        if not any(_text(rec.get(k)) for k in ("Company", "Role")):
            continue  # unused row
        out.append([source,
                    _text(rec.get("Fit")),
                    _text(rec.get("Company")),
                    _text(rec.get("Role")),
                    _text(rec.get("Location")),
                    _city(rec.get("Location")),
                    _text(rec.get("Site")),
                    "",  # Stage: patched by the caller, which can see the Status / Applied? column
                    _pay(rec.get("Pay / month")),
                    _text(rec.get("Posted")),
                    _text(rec.get("Ref"))])
    return out


def build_pivot_data(path):
    """(Re)write the hidden 'Pivot Data' sheet from both data sheets. Returns row count."""
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = openpyxl.load_workbook(path)
    leads = next((s for s in wb.worksheets if {"ID", "Status"} <= {str(c.value) for c in s[1] if c.value is not None}),
                 wb.worksheets[0])
    portal = wb["Apply on site"] if "Apply on site" in wb.sheetnames else None
    if portal is None:
        raise RuntimeError("no 'Apply on site' sheet - nothing to consolidate")

    rows = []
    lmap = {"Fit": "Fit", "Company": "Company", "Role": "Role / Opening", "Location": "Location",
            "Site": "Site", "Pay / month": "Pay / month", "Posted": "Posted", "Ref": "ID"}
    lheads = {str(c.value).strip() for c in leads[1] if c.value}
    if all(h in lheads for h in lmap.values()):
        stat_col = next((c.column for c in leads[1] if str(c.value).strip() == "Status"), None)
        lrows = _rows_from_sheet(leads, "Leads", lmap)
        # patch the stage per row (needs the Status cell, which _rows_from_sheet cannot map)
        kept = []
        for i, r in enumerate(range(2, leads.max_row + 1)):
            if not any(_text(leads.cell(r, c).value) for c in (4, 5)):  # Company, Role / Opening
                continue
            kept.append(r)
        for row_vals, sheet_row in zip(lrows, kept):
            row_vals[7] = _stage_lead(leads.cell(sheet_row, stat_col).value if stat_col else "")
            rows.append(row_vals)

    pmap = {"Fit": "Fit", "Company": "Company", "Role": "Role", "Location": "Location",
            "Site": "Site", "Pay / month": "Pay / month", "Posted": "Posted", "Ref": "Link"}
    pheads = {str(c.value).strip() for c in portal[1] if c.value}
    if all(h in pheads for h in pmap.values()):
        app_col = next((c.column for c in portal[1] if str(c.value).strip() == "Applied?"), None)
        pw = _rows_from_sheet(portal, "Apply on site", pmap)
        kept = []
        for r in range(2, portal.max_row + 1):
            if not any(_text(portal.cell(r, c).value) for c in (2, 3)):  # Company, Role
                continue
            kept.append(r)
        for row_vals, sheet_row in zip(pw, kept):
            row_vals[7] = _stage_portal(portal.cell(sheet_row, app_col).value if app_col else "")
            rows.append(row_vals)

    if DATA_SHEET in wb.sheetnames:
        del wb[DATA_SHEET]
    ws = wb.create_sheet(DATA_SHEET)
    ws.append(list(DATA_COLUMNS))
    for c in range(1, len(DATA_COLUMNS) + 1):
        ws.cell(1, c).font = Font(name="Arial", size=10, bold=True)
        ws.column_dimensions[get_column_letter(c)].width = (40 if c in (3, 4, 5, 11) else 15)
    for rec in rows:
        ws.append(rec)
    try:
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from safeio import xl_text
        for rr in range(2, ws.max_row + 1):
            for cc in range(1, len(DATA_COLUMNS) + 1):
                xl_text(ws.cell(rr, cc))
    except ImportError:
        pass
    ws.freeze_panes = "A2"
    ws.sheet_state = "hidden"  # source only; the pivot on 'Pivot' is what you read
    wb.save(path)
    return len(rows)


def _kill_excel(app):
    try:
        app.DisplayAlerts = False
    except Exception:
        pass
    try:
        app.Quit()
    except Exception:
        pass
    del app


def add_pivot(path):
    """Rebuild the 'Pivot' sheet (native PivotTable) over 'Pivot Data'. Returns the pivot name."""
    import win32com.client as win32
    from win32com.client import VARIANT

    path = os.path.abspath(path)
    n = build_pivot_data(path)
    if n == 0:
        raise RuntimeError("Pivot Data is empty")
    src = f"'{DATA_SHEET}'!R1C1:R{n + 1}C{len(DATA_COLUMNS)}"

    app = win32.DispatchEx("Excel.Application")
    app.Visible = False
    app.DisplayAlerts = False
    app.ScreenUpdating = False
    wb = None
    try:
        wb = app.Workbooks.Open(path, UpdateLinks=0, ReadOnly=False)
        if wb.ReadOnly:
            raise RuntimeError("workbook is open in Excel - close it and re-run")
        for ws in list(wb.Worksheets):
            if ws.Name == PIVOT_SHEET:
                ws.Delete()

        pc = wb.PivotCaches().Create(SourceType=1, SourceData=src, Version=5)  # xlDatabase, xlPivotTableVersion15
        pc.MissingItemsLimit = 1  # xlMissingItemsNone - keeps stale items out
        pc.RefreshOnFileOpen = False

        ws = wb.Worksheets.Add(After=wb.Worksheets(wb.Worksheets.Count))
        ws.Name = PIVOT_SHEET
        pt = pc.CreatePivotTable(TableDestination=ws.Range("A5"), TableName="LeadPivot")

        pt.PivotFields("Source").Orientation = 2   # xlColumnField
        pt.PivotFields("Fit").Orientation = 1      # xlRowField
        pt.PivotFields("Stage").Orientation = 1
        pt.PivotFields("Site").Orientation = 3     # xlPageField
        d = pt.PivotFields("Company")
        d.Orientation = 4                          # xlDataField
        d.Function = -4112                         # xlCount
        d.Name = "Postings"
        d.NumberFormat = "#,##0"

        # Fit reads Strong -> Apply -> Maybe, not alphabetically
        try:
            for i, band in enumerate(("Strong", "Apply", "Maybe"), 1):
                pt.PivotFields("Fit").PivotItems(band).Position = i
            for i, stage in enumerate(("Sent / applied", "Not applied", "Skipped / dead"), 1):
                pt.PivotFields("Stage").PivotItems(stage).Position = i
        except Exception:
            pass

        try:
            pt.RowAxisLayout(1)                    # xlTabularRow
            pt.RepeatAllLabels(2)                  # xlRepeatLabels
        except Exception:
            pass
        try:
            pt.TableStyle2 = "PivotStyleMedium9"
            pt.ShowTableStyleRowStripes = True
        except Exception:
            pass

        ws.Range("A1").Value = f"Pivot - {os.path.basename(path)}"
        ws.Range("A1").Font.Size = 14
        ws.Range("A1").Font.Bold = True
        ws.Range("A1").Font.Color = 0x784E1F
        ws.Range("A2").Value = ("Real Excel PivotTable over both data sheets (source: hidden 'Pivot Data'). "
                                "Drag fields in the pane, or change Status / Applied? and press Refresh.")
        ws.Range("A2").Font.Size = 9
        ws.Range("A2").Font.Italic = True
        ws.Range("A2").Font.Color = 0x595959
        ws.Columns.AutoFit()
        ws.Columns(1).ColumnWidth = 22
        pt.RefreshTable()
        wb.Save()
        return pt.Name
    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        _kill_excel(app)


def newest():
    files = sorted(glob.glob(os.path.join(JOBS_DIR, "Job_Leads_*.xlsx")))
    return files[-1] if files else None


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--all" in argv:
        targets = sorted(glob.glob(os.path.join(JOBS_DIR, "Job_Leads_*.xlsx")))
    else:
        args = [a for a in argv if not a.startswith("-")]
        targets = [os.path.abspath(args[0])] if args else [newest()]
    if not targets or not targets[0]:
        sys.exit("no Job_Leads_*.xlsx found")
    for p in targets:
        try:
            name = add_pivot(p)
            print(f"PIVOT {name} -> {os.path.relpath(p, ROOT)}")
        except Exception as e:
            print(f"SKIP {os.path.basename(p)}: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
