import os, threading, time
import openpyxl
import pytest
import find_jobs as F
import common as C


def test_canon_url_strips_tracking_and_case():
    a = F.canon_url("https://WWW.Example.com/Jobs/123/?utm_source=x&id=5&ref=abc#top")
    b = F.canon_url("https://www.example.com/jobs/123?id=5")
    assert a == b


def test_monthly_max_from_fields_and_text():
    assert F.monthly_max({"max_amount": 360000, "interval": "yearly"}, "") == 30000
    assert F.monthly_max({}, "Salary: Rs. 18,000 - 25,000 per month") == 25000
    assert F.monthly_max({}, "INR 300000 per annum") == 25000
    assert F.monthly_max({"max_amount": float("nan")}, "no pay here") is None


def test_min_years():
    assert F.min_years("Experience: 2-4 years")[0] == 2
    assert F.min_years("3+ years in QA")[0] == 3
    assert F.min_years("Freshers welcome, fresher")[0] == 0
    assert F.min_years("") == (None, "")


def test_mobile():
    assert F.mobile("+91 98765-43210") == "9876543210"
    assert F.mobile("0120 4567890") == ""
    assert F.mobile(None) == ""


def test_fit_band():
    assert (F.fit_band(7), F.fit_band(4), F.fit_band(3)) == ("Strong", "Apply", "Maybe")


def test_run_info_label_not_shadowed():
    assert F.RUN_INFO_LABELS["naukri_pages"] == "Naukri job page requests"
    assert "posting_guard" in F.RUN_INFO_LABELS


def test_clean_emails_drops_placeholders_and_images():
    got = C.clean_emails("mail hr@acme.in or test@acme.in, logo@2x.png, Careers@Acme.in.")
    assert got == ["careers@acme.in", "hr@acme.in"]


def test_mail_ok_caches_once_across_threads(monkeypatch):
    calls = []

    def fake(dom):
        calls.append(dom)
        time.sleep(0.01)
        return dom != "dead.example"

    monkeypatch.setattr(F, "_resolve_mail", fake)
    monkeypatch.setattr(F, "_MX", {})
    ts = [threading.Thread(target=F.mail_ok, args=("a@live.example",)) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert F.mail_ok("b@live.example") is True
    assert F.split_mail(["x@dead.example", "y@live.example"]) == (["y@live.example"], ["x@dead.example"])
    assert calls.count("live.example") >= 1 and F._MX["live.example"] is True


def test_polite_get_spaces_requests_per_host(monkeypatch):
    hits = []

    class R:
        status_code, text = 200, "ok"

    monkeypatch.setattr(C.requests, "get", lambda *a, **k: hits.append(time.time()) or R())
    monkeypatch.setattr(C, "_last_hit", {})
    ts = [threading.Thread(target=C.polite_get, args=("https://host.example/p", 0.2)) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    hits.sort()
    assert all(b - a >= 0.18 for a, b in zip(hits, hits[1:]))


NETSCAPE = ("# Netscape HTTP Cookie File\n"
            ".naukri.com\tTRUE\t/\tTRUE\t9999999999\tnauk_rt\tSECRET1\n"
            ".naukri.com\tTRUE\t/\tTRUE\t1\tnauk_at\tSECRET2\n"
            ".naukri.com\tTRUE\t/\tTRUE\t1\ttracking\tOLD\n")


def test_load_cookies_keeps_expired_auth_only(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text(NETSCAPE, encoding="utf-8")
    names = [c[2] for c in F.load_cookies(str(f))]
    assert names == ["nauk_rt", "nauk_at"]


def test_root_cookie_export_moves_into_profile(tmp_path, monkeypatch, capsys):
    (tmp_path / "profile").mkdir()
    exp = tmp_path / "www.naukri.com_cookies (1).txt"
    exp.write_text(NETSCAPE, encoding="utf-8")
    other = tmp_path / "cookies.txt"
    other.write_text("# Netscape\n.example.com\tTRUE\t/\tTRUE\t9999999999\tx\ty\n", encoding="utf-8")
    monkeypatch.setattr(F, "ROOT", str(tmp_path))
    monkeypatch.setattr(F, "COOKIE_DIR", str(tmp_path / "profile"))
    path = F.find_cookie_file()
    assert os.path.dirname(path) == str(tmp_path / "profile")
    assert not exp.exists() and other.exists()  # only Naukri exports are moved
    out = capsys.readouterr().out
    assert "SECRET" not in out


def _row(**kw):
    r = dict(score=5, company="Acme", role="QC Executive", location="Delhi", experience="1-2 years", pay_month=None,
             emails=["hr@acme.in"], phones=["9876543210"], hr_name="", matched=["qc"], term="qc", site="indeed",
             date_posted="2026-11-25", source_url="https://in.indeed.com/viewjob?jk=1", note="")
    r.update(kw)
    return r


def test_write_excel_neutralises_scraped_formulas(tmp_path):
    cfg = {"search_terms": ["qc"], "match_keywords": ["qc"], "locations": ["Delhi"]}
    rows = [_row(company='=HYPERLINK("http://x","y")', role="=cmd|' /C calc'!A0", note="@SUM(1)")]
    path = tmp_path / "Job_Leads.xlsx"
    F.write_excel(rows, {"fetched": 1}, cfg, "balanced", str(path))
    ws = openpyxl.load_workbook(path).worksheets[0]
    H = {c.value: c.column for c in ws[1]}
    assert ws.cell(2, H["Company"]).data_type == "s"
    assert ws.cell(2, H["Role / Opening"]).data_type == "s"
    assert ws.cell(2, H["Follow-up Due"]).data_type == "f"  # the script's own formula stays a formula
    F.append_excel([_row(company="=1+1", source_url="https://x.example/2")], str(path))
    ws = openpyxl.load_workbook(path).worksheets[0]
    assert ws.cell(3, H["Company"]).data_type == "s" and ws.cell(3, H["Company"]).value == "=1+1"


def test_already_known_treats_partial_as_contacted(tmp_path, monkeypatch):
    (tmp_path / "outbox").mkdir()
    (tmp_path / "jobs").mkdir()
    (tmp_path / "outbox" / "sent_all.json").write_text(
        '{"J1-WA": {"to": "whatsapp:+919876543210", "result": "PARTIAL"},'
        ' "J2": {"to": "a@b.in", "result": "ERROR"}}', encoding="utf-8")
    monkeypatch.setattr(F, "ROOT", str(tmp_path))
    monkeypatch.setattr(F, "JOBS_DIR", str(tmp_path / "jobs"))
    contacted, _ = F.already_known()
    assert "whatsapp:+919876543210" in contacted and "a@b.in" not in contacted


def test_portal_rows_rechecked_against_current_exclusions(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(F, "JOBS_DIR", str(tmp_path))
    old = [dict(score=5, company="Emcure", role="Medical Representative", location="Delhi", experience="", pay_month=None,
                site="naukri", date_posted="2026-11-26", source_url="https://x.example/mr", matched=[]),
           dict(score=5, company="Acme", role="Pharmacist", location="Gurugram, Haryana", experience="", pay_month=None,
                site="indeed", date_posted="2026-11-26", source_url="https://x.example/ph", matched=[])]
    (tmp_path / f"Portal_Leads_{F.TODAY.isoformat()}.json").write_text(json.dumps(old), encoding="utf-8")
    cfg = {"search_terms": ["x"], "match_keywords": ["x"], "locations": ["Delhi"],
           "title_exclude": ["medical representative"]}
    path = tmp_path / "Job_Leads.xlsx"
    F.write_excel([], {}, cfg, "balanced", str(path))
    assert F.write_portal_sheet([], str(path), cfg) == 1


def test_need_all_counts_portal_postings_toward_target(monkeypatch, tmp_path):
    import pandas as pd
    monkeypatch.setattr(F, "JOBS_DIR", str(tmp_path))
    monkeypatch.setattr(F, "PROGRESS_F", str(tmp_path / "progress.json"))
    monkeypatch.setattr(F, "already_known", lambda include_today=False: (set(), set()))
    monkeypatch.setattr(F, "use_naukri_cookies", lambda: (0, False, "none"))
    monkeypatch.setattr(F, "write_drop_log", lambda d: None)
    calls = []

    def fake_scrape(**kw):
        calls.append((kw["search_term"], kw["location"]))
        return pd.DataFrame([dict(
            site="indeed", job_url=f"https://in.indeed.com/viewjob?jk={len(calls)}",
            company=f"Co{len(calls)}", title="Pharmacovigilance Associate",
            location="Gurugram, Haryana", description="Pharmacovigilance and drug safety role",
            date_posted=F.TODAY.isoformat(), emails="",
        )])

    import jobspy
    monkeypatch.setattr(jobspy, "scrape_jobs", fake_scrape)
    cfg = dict(
        search_terms=["t1", "t2", "t3"], locations=["Gurugram"],
        match_keywords=["pharmacovigilance", "drug safety"], min_match=2,
        allow_locations=["gurugram"], sites=["indeed"], extra_boards=[],
        use_job_sites=False, delay_seconds=0, portal_scan="with_leads",
    )
    rows, stats, portal = F.sweep(cfg, target=2, need="all")
    assert len(rows) == 0 and len(portal) == 2
    assert len(calls) == 2  # stopped early at target=2 instead of running t3

def test_clean_emails_drops_non_hiring_mailboxes():
    # accessibility/accommodation addresses are printed on every Indeed and LinkedIn ad (5 Dec 2026)
    assert C.clean_emails('candidateaccommodation@icf.com') == []
    assert C.clean_emails('applicantaccommodations@gartner.com') == []
    assert C.clean_emails('accessibility@example.org') == []
    assert C.clean_emails('privacy@pharma.com') == []
    assert C.clean_emails('dpo@company.in') == []
    assert C.clean_emails('unsubscribe@list.com') == []
    assert C.clean_emails('press@firm.com') == []
    assert C.clean_emails('ir@company.com') == []


def test_clean_emails_keeps_recruiting_mailboxes():
    for addr in ('career@ddreg.in', 'recruiterlarklab@gmail.com', 'id-hr@igfindia.org',
                 'myhr@precisionmedicinegrp.com', 'talent.acquisition@sunpharma.com'):
        assert C.clean_emails(addr) == [addr], addr
    # 'ir' and 'press' only count as a whole local part, never as a prefix of a name
    assert C.clean_emails('irfan.hr@company.in') == ['irfan.hr@company.in']
    assert C.clean_emails('pressjobs@company.in') == ['pressjobs@company.in']
