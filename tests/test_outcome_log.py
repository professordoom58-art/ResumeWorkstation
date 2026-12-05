import datetime as dt
import json

import outcome_log as O


def _rows():
    return {
        "J1205-01": dict(company="Cliniweb", role="Pharmacovigilance Associate", location="Noida, India",
                         site="naukri", fit="Strong", status="Sent", sent=dt.date(2026, 11, 30)),
        "J1205-02": dict(company="IQVIA", role="Clinical Data Coordinator", location="Gurugram, India",
                         site="indeed", fit="Apply", status="Sent", sent=dt.date(2026, 12, 4)),
        "J1205-03": dict(company="Acme Pharma", role="QC Executive", location="Panchkula, India",
                         site="indeed", fit="Maybe", status="Sent", sent=dt.date(2026, 11, 20)),
    }


def _sent():
    return {"J1205-01": dict(to="a@x.com", at="2026-12-01T10:00:00", note=""),
            "J1205-02": dict(to="b@x.com", at="2026-12-04T10:00:00", note=""),
            "J1205-03": dict(to="+919999999999", at="2026-11-20T10:00:00", note="")}


def test_working_days_skip_the_weekend():
    # Fri 2026-12-04 -> Mon 2026-12-07 is one working day
    assert O.working_days_between(dt.date(2026, 12, 4), dt.date(2026, 12, 7)) == 1
    # Fri 2026-12-04 -> Fri 2026-12-11 is five
    assert O.working_days_between(dt.date(2026, 12, 4), dt.date(2026, 12, 11)) == 5
    assert O.working_days_between(dt.date(2026, 12, 7), dt.date(2026, 12, 4)) == -1


def test_status_aliases_are_read_but_never_written():
    assert O.normalise_status("no response") == "no_response"
    assert O.normalise_status("applied") == "sent"
    assert O.normalise_status("nonsense") == ""


def test_build_merges_sources_and_latest_event_wins():
    events = [dict(id="J1205-01", status="interview", at="2026-12-03T10:00:00", note="HR call"),
              dict(id="J1205-01", status="offer", at="2026-12-05T10:00:00", note="offer letter")]
    apps = O.build(rows=_rows(), sent=_sent(), events=events, today=dt.date(2026, 12, 5))
    assert apps["J1205-01"]["status"] == "offer"
    assert apps["J1205-01"]["company"] == "Cliniweb"
    assert apps["J1205-01"]["family"] == "PV"
    assert apps["J1205-02"]["status"] == "sent"
    assert apps["J1205-03"]["city"] == "Panchkula"


def test_due_lists_only_quiet_open_applications():
    apps = O.build(rows=_rows(), sent=_sent(), events=[], today=dt.date(2026, 12, 5))
    ids = [a["id"] for a in O.due(apps, today=dt.date(2026, 12, 5))]
    assert "J1205-01" in ids and "J1205-03" in ids   # 4 and 11 working days quiet
    assert "J1205-02" not in ids                     # sent yesterday


def test_a_follow_up_removes_the_row_from_due():
    apps = O.build(rows=_rows(), sent=_sent(),
                   events=[dict(id="J1205-03", status="sent", at="2026-12-01T10:00:00", note="followed up")],
                   today=dt.date(2026, 12, 5))
    assert "J1205-03" not in [a["id"] for a in O.due(apps, today=dt.date(2026, 12, 5))]


def test_closed_application_is_not_due():
    apps = O.build(rows=_rows(), sent=_sent(),
                   events=[dict(id="J1205-03", status="rejected", at="2026-12-01T10:00:00", note="")],
                   today=dt.date(2026, 12, 5))
    assert "J1205-03" not in [a["id"] for a in O.due(apps, today=dt.date(2026, 12, 5))]


def test_record_appends_and_is_picked_up(tmp_path):
    path = tmp_path / "outcomes.jsonl"
    O.record("J1205-01", "interview", "phone screen booked", when="2026-12-05T09:00:00", path=str(path))
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert lines[0]["status"] == "interview" and lines[0]["id"] == "J1205-01"
    apps = O.build(rows=_rows(), sent=_sent(), events=lines, today=dt.date(2026, 12, 5))
    assert apps["J1205-01"]["status"] == "interview"


def test_record_rejects_an_unknown_status(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        O.record("J1", "hired-ish", path=str(tmp_path / "o.jsonl"))


def test_report_writes_the_funnel_and_breakdowns(tmp_path):
    apps = O.build(rows=_rows(), sent=_sent(),
                   events=[dict(id="J1205-01", status="interview", at="2026-12-03T10:00:00", note="")],
                   today=dt.date(2026, 12, 5))
    path, text = O.report(apps, today=dt.date(2026, 12, 5), path=str(tmp_path / "Outcomes.md"))
    assert "Reply rate: 1/3 (33%)" in text
    assert "| naukri | 1 | 1 | 1 |" in text
    assert "| PV | 1 | 1 | 1 |" in text
    assert (tmp_path / "Outcomes.md").exists()


def test_id_date_fallback():
    d = O._date("J1205-03")
    assert d.month == 12 and d.day == 5
