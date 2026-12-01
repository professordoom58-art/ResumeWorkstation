# -*- coding: utf-8 -*-
"""Licence rule (owner, 27 Nov 2026): a Haryana pharmacy registration only works inside Haryana, so a
pharmacist/pharmacy posting elsewhere is dropped. Desk roles (PV, QA, regulatory, clinical research, coding) are not
restricted by it. Pure checks first, then one run of the real sweep() with fake board results."""
import yaml
import role_rules as RR
import find_jobs as F
from test_sweep_offline import _job, offline  # noqa: F401  (fixture reuse)


def test_haryana_cities_are_kept():
    for loc in ("Gurugram, Haryana, India", "Gurgaon", "Faridabad (DL, India)", "Panchkula, Haryana",
                "Manesar, Haryana", "HR, India", "Bahadurgarh"):
        assert RR.check("Pharmacist", loc)[0] is True, loc


def test_other_states_are_dropped():
    for loc in ("New Delhi (India)", "Delhi, India", "Chandigarh", "Mohali, Punjab", "Panchkula district, Punjab",
                "Ghaziabad", "Zirakpur", "Noida", ""):
        ok, name, why = RR.check("Pharmacist", loc)
        assert ok is False, loc
        assert RR.in_haryana(loc) is False, loc
        assert name == "haryana-pharmacist-licence" and "not valid outside Haryana" in why


def test_state_code_never_overrides_a_non_haryana_city():
    # Indeed prints "(HR, India)" on Delhi postings: a real row from 27 Nov ("Marketing Associate")
    assert RR.check("Pharmacist", "New Delhi (HR, India)")[0] is False
    assert RR.check("Pharmacist", "Faridabad (DL, India)")[0] is True  # city evidence wins the other way too


def test_desk_roles_are_not_restricted():
    for role in ("Operational Leader, Pharmacovigilance", "Drug Safety Associate", "Quality Control Executive",
                 "Regulatory Affairs Specialist", "Clinical Research Associate", "Medical Coder",
                 "Purchase Executive (API manufacturing Pharmaceutical)", "Medical Scribe"):
        assert RR.check(role, "New Delhi, Delhi, India")[0] is True, role


def test_rule_is_read_from_the_search_profile():
    cfg = yaml.safe_load(open("profile/search.yaml", encoding="utf-8"))
    rules = cfg.get("role_location_rules")
    assert rules and rules[0]["name"] == "haryana-pharmacist-licence"
    assert RR.check("pharmacy incharge", "New Delhi (India)", cfg)[0] is False
    assert RR.check("pharmacy incharge", "Gurugram", cfg)[0] is True


def test_sweep_drops_a_pharmacist_outside_haryana(offline):
    results, cfg, _ = offline
    cfg["locations"] = ["Delhi"]
    cfg["allow_locations"] = ["delhi"]      # Delhi is inside the search area; the licence rule is what rejects it
    results["pharmacist"] = [_job("d1", "Apollo", "Pharmacist", loc="New Delhi, Delhi")]
    rows, stats, _ = F.sweep(cfg, 60, "balanced")
    assert rows == [] and stats["location_role"] == 1
