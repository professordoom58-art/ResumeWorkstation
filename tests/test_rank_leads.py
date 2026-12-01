import pytest
import rank_leads as RL
from conftest import SAMPLE_PROFILE

SEARCH = {
    "search_terms": ["medical coder", "medical reviewer"],
    "match_keywords": ["icd-10", "medical records"],
    "title_exclude": [r"customer (support|service)", r"\bbpo\b"],
    "allow_locations": ["delhi", "remote"], "deny_locations": ["noida"],
    "pay_floor_month": 20000, "max_years_asked": 3,
}


def test_derived_rubric_without_rubric_block():
    R = RL.Rubric(SEARCH, SAMPLE_PROFILE)
    assert R.strong == {"icd-10": 6, "medical records": 6}
    assert set(R.none) == {"icsr", "argus", "arisg"}
    assert R.targets == ("medical coder", "medical reviewer")
    assert R.years == 2
    assert R.off_target("customer support executive") and not R.off_target("medical coder")


def test_explicit_rubric_block_wins():
    s = dict(SEARCH, rubric={"skills_strong": {"pharmacist": 10}, "off_target": ["sales executive"],
                             "degree_match": r"b\.?\s?pharm"})
    R = RL.Rubric(s, SAMPLE_PROFILE)
    assert R.strong == {"pharmacist": 10}
    assert R.off_target("pharma sales executive") and not R.off_target("salesforce admin")
    assert RL.tech_score({"role": "Pharmacist", "desc": "B.Pharm required"}, R)[0] > 50


@pytest.mark.parametrize("asked,score", [("0-1 years", 90), ("1-3 years", 88), ("3-5 years", 60),
                                         ("5-8 years", 30), ("10-15 years", 12), ("", 60), ("Fresher", 85)])
def test_exp_score_relative_to_profile_years(asked, score):
    R = RL.Rubric(SEARCH, SAMPLE_PROFILE)
    assert RL.exp_score({"experience": asked, "role": "Medical Coder"}, R)[0] == score


def test_exp_score_neutral_without_profile_years():
    R = RL.Rubric(SEARCH, "no experience line here")
    assert RL.exp_score({"experience": "1-3 years", "role": "Coder"}, R)[0] == 60


def test_gates():
    loc, pay, exp = RL.gates({"location": "Noida", "pay_month": 15000, "experience": "5-7 years"}, SEARCH)
    assert (loc[0], pay[0], exp[0]) == ("FAIL", "FAIL", "FAIL")
    loc, pay, exp = RL.gates({"location": "New Delhi", "pay_month": "not stated", "experience": "1-2 years"}, SEARCH)
    assert (loc[0], pay[0], exp[0]) == ("PASS", "FLAG", "PASS")


def test_negative_role_capped():
    R = RL.Rubric(SEARCH, SAMPLE_PROFILE)
    s = RL.score_row({"role": "Customer Support Executive", "desc": "icd-10 medical records", "location": "Delhi"}, R)
    assert s["overall"] <= 20 and s["verdict"] == "Skip - negative role"


def test_cli_rejects_flag_without_value():
    with pytest.raises(SystemExit) as e:
        RL.main(["--date"])
    assert e.value.code == 2
