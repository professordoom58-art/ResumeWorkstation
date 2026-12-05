import job_key as K


def test_legal_suffixes_do_not_split_an_employer():
    assert K.make_key("Zuventus Healthcare Ltd", "Pharmacist") == \
           K.make_key("Zuventus Healthcare Pvt Ltd", "Pharmacist") == \
           K.make_key("Zuventus Healthcare Private Limited", "Pharmacist")
    assert K.make_key("Zuventus Healthcare Ltd", "Pharmacist") == "zuventus-healthcare_pharmacist"


def test_punctuation_and_case_do_not_matter():
    assert K.make_key("IQVIA", "Sr. Pharmacist (Night)") == K.make_key("iqvia", "sr pharmacist night")


def test_place_is_a_separate_half():
    a = K.make_key("Acme", "CRA", "Noida")
    b = K.make_key("Acme", "CRA", "Gurugram")
    assert a != b and a.endswith("_noida") and b.endswith("_gurugram")


def test_long_title_is_capped_and_stable():
    long_title = "Senior Clinical Research Associate Oncology Pharmacovigilance Case Processing Specialist"
    a = K.make_key("Acme", long_title)
    b = K.make_key("Acme", long_title)
    assert a == b
    assert len(a.split("_")[1]) <= K.TITLE_MAX
    assert a != K.make_key("Acme", long_title + " II")  # different long titles never collide


def test_non_latin_title_falls_back_to_the_portal_id():
    key = K.make_key("Sber", "\u041f\u0440\u043e\u0433\u0440\u0430\u043c\u043c\u0438\u0441\u0442 1\u0421",
                     url="https://hh.ru/vacancy/12345678")
    assert key.endswith("id12345678")
    assert K.make_key("Sber", "\u0410\u043d\u0430\u043b\u0438\u0442\u0438\u043a", url="https://hh.ru/1/87654321") != key


def test_unknown_company_and_empty_title_still_produce_a_key():
    assert K.make_key("", "") == "unknown_unknown"
    assert K.make_key("Acme", "") == "acme_unknown"


def test_same_job_matches_a_place_prefix():
    assert K.same_job("acme_cra_noida", "acme_cra_noida")
    assert K.same_job("acme_cra", "acme_cra_noida")
    assert not K.same_job("acme_cra_noida", "acme_cra_gurugram")
