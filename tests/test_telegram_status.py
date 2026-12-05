import datetime, json, os
import pytest
import telegram_status as T


def test_once_survives_empty_state_file(tmp_path, monkeypatch):
    sent = []
    state = tmp_path / "state.json"
    state.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(T, "STATE_F", str(state))
    monkeypatch.setattr(T, "build_status", lambda: ("hello", "fp1"))
    monkeypatch.setattr(T, "send", sent.append)
    T.once()
    st = json.loads(state.read_text(encoding="utf-8"))
    assert sent == ["hello"] and st["fp"] == "fp1" and "changed" in st


def test_once_same_fp_without_changed_key(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text('{"fp": "fp1"}', encoding="utf-8")  # old/partial state: fp matches but no timestamp
    monkeypatch.setattr(T, "STATE_F", str(state))
    monkeypatch.setattr(T, "build_status", lambda: ("hello", "fp1"))
    monkeypatch.setattr(T, "send", lambda t: None)
    T.once()
    assert "changed" in json.loads(state.read_text(encoding="utf-8"))


def test_build_status_running_without_updated(tmp_path, monkeypatch):
    (tmp_path / "jobs").mkdir()
    today = datetime.date.today().isoformat()
    (tmp_path / "jobs" / "progress.json").write_text(json.dumps({"date": today, "state": "running"}), encoding="utf-8")
    monkeypatch.setattr(T, "ROOT", str(tmp_path))
    text, _ = T.build_status()  # used to raise KeyError: 'updated'
    assert "🔎" in text and "silent" not in text


@pytest.mark.skipif(not os.path.exists(os.path.join(T.ROOT, "profile", "search.yaml")), reason="needs a private profile")
def test_rank_leads_off_target_helper_still_importable():
    from rank_leads import _off_target  # telegram_status.py imports this name
    assert _off_target("telecaller - customer support") is True
    assert _off_target("hospital pharmacist") is False


def test_build_status_includes_apply_on_site_counts(tmp_path, monkeypatch):
    import openpyxl
    (tmp_path / "jobs").mkdir()
    today = datetime.date.today().isoformat()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ID", "Company", "Role / Opening", "HR Email", "Status"])
    ws.append(["J1", "Acme", "PV Associate", "a@b.in", "To Send"])
    ps = wb.create_sheet("Apply on site")
    ps.append(["Fit", "Company", "Role", "Location", "Experience", "Pay / month", "Site", "Posted", "Link", "Applied?", "Notes"])
    ps.append(["Strong", "C1", "R1", "Delhi", "", "", "indeed", today, "https://x/1", "Yes", ""])
    ps.append(["Good", "C2", "R2", "Noida", "", "", "linkedin", today, "https://x/2", "No", ""])
    ps.append(["Apply", "C3", "R3", "Gurugram", "", "", "naukri", today, "https://x/3", "Skipped", ""])
    wb.save(tmp_path / "jobs" / f"Job_Leads_{today}.xlsx")
    monkeypatch.setattr(T, "ROOT", str(tmp_path))
    text, _ = T.build_status()
    assert "Apply on site" in text and "3 · 1 applied · 1 left · 1 skipped" in text
