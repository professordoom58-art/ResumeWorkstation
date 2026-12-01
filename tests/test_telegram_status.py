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
