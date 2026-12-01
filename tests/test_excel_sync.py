import json, datetime
import openpyxl
import pytest
import excel_sync as X

HEAD = ["ID", "Company", "HR Email", "Phone / WhatsApp", "Status", "Resume file", "Date Sent", "Notes"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for d in ("jobs", "outbox/2026-11-26", "tailored"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "tailored" / "r.pdf").write_bytes(b"%PDF")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD)
    ws.append(["J1126-01", "Acme", "hr@acme.in, jobs@acme.in", "+91 9876543210", "To Send", "tailored/r.pdf", None, ""])
    ws.append(["J1126-02", "Beta", "old@beta.in, new@beta.in", "", "To Send", "tailored/r.pdf", None, ""])
    ws.append(["J1126-03", "Gamma", "", "+91 9000000001", "To Send", "tailored/r.pdf", None, ""])
    wb.save(tmp_path / "jobs" / "Job_Leads_2026-11-26.xlsx")
    for rid in ("J1126-01", "J1126-02"):
        (tmp_path / "outbox" / "2026-11-26" / f"{rid}.txt").write_text("Subject: x\nbody", encoding="utf-8")
    for rid in ("J1126-01", "J1126-03"):
        (tmp_path / "outbox" / "2026-11-26" / f"{rid}_whatsapp.txt").write_text("hi", encoding="utf-8")
    sent = {"OLD": {"to": "old@beta.in", "result": "SENT", "at": "2026-11-20T10:00:00Z"},
            "OLD-WA": {"to": "whatsapp:+919000000001", "result": "PARTIAL", "at": "2026-11-20T10:00:00Z"}}
    (tmp_path / "outbox" / "sent_all.json").write_text(json.dumps(sent), encoding="utf-8")
    monkeypatch.setattr(X, "ROOT", str(tmp_path))
    monkeypatch.setattr(X, "SENT_F", str(tmp_path / "outbox" / "sent_all.json"))
    return tmp_path


def test_manifest_one_address_per_row_and_skips_contacted(repo, capsys):
    X.manifest("2026-11-26")
    em = json.loads((repo / "outbox" / "2026-11-26" / "manifest_email.json").read_text(encoding="utf-8"))
    wa = json.loads((repo / "outbox" / "2026-11-26" / "manifest_whatsapp.json").read_text(encoding="utf-8"))
    assert [(m["id"], m["to"]) for m in em] == [("J1126-01", "hr@acme.in")]  # Beta: an address already emailed
    assert [m["phone"] for m in wa] == ["919876543210"]                     # Gamma: PARTIAL counts as contacted
    out = capsys.readouterr().out
    assert "also printed: jobs@acme.in" in out and "already emailed (old@beta.in)" in out


def test_sync_handles_bad_timestamp_and_partial(repo):
    sent = json.loads((repo / "outbox" / "sent_all.json").read_text(encoding="utf-8"))
    sent["J1126-01"] = {"to": "hr@acme.in", "result": "SENT", "at": "garbage"}
    sent["J1126-01-WA"] = {"to": "whatsapp:+919876543210", "result": "PARTIAL", "at": "2026-11-26T10:00:00Z", "note": "x"}
    sent["J1126-03-WA"] = {"to": "whatsapp:+919000000001", "result": "PARTIAL", "at": "2026-11-26T10:00:00Z",
                           "note": "=cmd|evil"}
    (repo / "outbox" / "sent_all.json").write_text(json.dumps(sent), encoding="utf-8")
    X.sync("2026-11-26")
    ws = openpyxl.load_workbook(repo / "jobs" / "Job_Leads_2026-11-26.xlsx").active
    H = {c.value: c.column for c in ws[1]}
    assert ws.cell(2, H["Status"]).value == "Sent" and ws.cell(2, H["Date Sent"]).value is None
    assert "PDF NOT sent" in ws.cell(2, H["Notes"]).value and "unreadable" in ws.cell(2, H["Notes"]).value
    assert ws.cell(4, H["Status"]).value == "To Send" and ws.cell(4, H["Notes"]).data_type == "s"


def test_first_date():
    assert X.first_date("2026-11-26T10:00:00Z") == datetime.date(2026, 11, 26)
    assert X.first_date("") is None and X.first_date(None) is None
