# -*- coding: utf-8 -*-
"""Experience-gap exemption (owner, 1 Dec 2026): a pharmacovigilance / drug-safety / regulatory posting is applied to
whatever years it asks, so the sweep keeps it and the ranking does not veto it on the experience cap. Everything else
still obeys `max_years_asked` (3 years in the profile)."""
import experience_rules as XR
import find_jobs as F
import rank_leads as RL
from test_sweep_offline import _job, offline  # noqa: F401  (fixture reuse)


def test_exempt_families_by_title():
    for role in ("Pharmacovigilance Associate", "Safety PV I", "Drug Safety Associate",
                 "Regulatory Affairs Executive", "Senior Regulatory Affairs Specialist",
                 "Medical Information Associate", "ICSR Case Processor", "Patient Safety Associate"):
        ok, fam = XR.is_exempt(role)
        assert ok is True, role
        assert fam


def test_other_roles_are_not_exempt():
    for role in ("QC Officer", "Clinical Research Associate", "Hospital Pharmacist", "Medical Coder", ""):
        assert XR.is_exempt(role)[0] is False, role


def test_bare_regulatory_in_a_description_does_not_exempt():
    # every pharma JD says "regulatory requirements"; the description fallback must not latch onto that
    assert XR.is_exempt("QC Chemist", "comply with regulatory requirements; 3-6 years")[0] is False
    assert XR.is_exempt("Associate", "supports pharmacovigilance case intake")[0] is True


def test_exempt_list_comes_from_the_config():
    cfg = {"experience_exempt_roles": [r"quality control"]}
    assert XR.is_exempt("Quality Control Officer", "", cfg)[0] is True
    assert XR.is_exempt("Pharmacovigilance Associate", "", cfg)[0] is False


def test_sweep_keeps_a_pv_job_above_the_cap(offline):
    results, cfg, _ = offline
    cfg = dict(cfg, max_years_asked=3, pay_floor_month=0, min_match=1,
               match_keywords=["pharmacovigilance", "drug safety", "quality control"])
    results["pharmacist"] = [
        _job("pv", "Syneos", "Pharmacovigilance Associate", desc="PV Associate. 4-6 years. Drug safety, ICSR. HR 9876543210"),
        _job("qc", "Acme", "QC Officer", desc="QC Officer. 4-6 years. Quality control, GMP. HR 9876543211"),
    ]
    rows, stats, _ = F.sweep(cfg, 60, "balanced")
    kept = {r["company"] for r in rows}
    assert kept == {"Syneos"}, kept
    assert stats["experience"] == 1 and stats["experience_exempt"] == 1
    pv = rows[0]
    assert "experience gap accepted" in pv["note"] and "4-6 years" in pv["note"]


def test_ranking_does_not_veto_a_pv_job_on_the_cap():
    search = {"max_years_asked": 3, "pay_floor_month": 20000, "allow_locations": ["gurugram"],
              "experience_exempt_roles": None}
    pv = {"role": "Senior Regulatory Affairs Specialist", "experience": "4-8 years", "desc": "regulatory affairs",
          "location": "Gurugram", "pay_month": 40000}
    qc = {"role": "QC Officer", "experience": "4-8 years", "desc": "quality control", "location": "Gurugram",
          "pay_month": 40000}
    assert RL.gates(pv, search)[2][0] == "FLAG"
    assert "exemption" in RL.gates(pv, search)[2][1]
    assert RL.gates(qc, search)[2][0] == "FAIL"

    class R:  # the three attributes exp_score needs
        pass
    r = R()
    r.search, r.years = search, 2.0
    pv_score, pv_note = RL.exp_score(pv, r)
    qc_score, qc_note = RL.exp_score(qc, r)
    assert pv_score == 55 and "gap accepted" in pv_note
    assert qc_score < 55 and "gap accepted" not in qc_note
