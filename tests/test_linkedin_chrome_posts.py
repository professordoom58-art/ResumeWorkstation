# -*- coding: utf-8 -*-
import linkedin_chrome_posts as LCP


CFG = {
    "locations": ["Gurugram", "New Delhi", "Noida", "Faridabad", "Chandigarh", "Panchkula", "Remote"],
    "allow_locations": ["delhi", "gurugram", "noida", "faridabad", "chandigarh", "panchkula", "haryana", "remote"],
    "deny_locations": ["ambala", "ludhiana"],
    "title_exclude": ["medical representative", r"\bmr\b", "business development", "telecaller", "nurse"],
    "role_location_rules": [
        {
            "name": "haryana-pharmacist-licence",
            "roles": [r"\bpharmacist\b", r"\bpharmacy\b"],
            "roles_exclude": ["pharmacovigilance", "drug safety", "clinical research", "medical coding"],
            "allow": ["haryana", "gurugram", "faridabad", "panchkula"],
            "deny": ["delhi", "noida", "chandigarh"],
        }
    ],
}


def test_extract_emails_and_phones():
    text = (
        "Hiring Drug Safety Associate in Gurugram! "
        "Send CV to hr.pv@acmehealth.in or careers@example.com. "
        "WhatsApp 98765-43210 or +91 91234 56789."
    )
    assert LCP.extract_emails(text) == ["hr.pv@acmehealth.in"]
    assert LCP.extract_phones(text) == ["+919876543210", "+919123456789"]


def test_extract_role_and_location():
    text = "Urgent opening for Clinical Research Coordinator in Noida / Delhi NCR. Share resume."
    assert LCP.extract_role(text, CFG).lower() == "clinical research coordinator"
    assert LCP.extract_location(text, CFG).lower() in ("noida", "delhi", "delhi ncr")


def test_filter_post_excludes_mr_and_out_of_state_pharmacist():
    mr = LCP.build_post_record({
        "company": "XYZ",
        "description": "Hiring Medical Representative in Gurugram. Call 9876543210",
        "url": "https://www.linkedin.com/feed/update/urn:li:activity:1/",
    }, CFG)
    assert LCP.filter_post(mr, CFG) == (False, "title")

    delhi_ph = LCP.build_post_record({
        "company": "MedShop",
        "description": "Hiring Hospital Pharmacist in New Delhi. Email hr@medshop.in",
        "url": "https://www.linkedin.com/feed/update/urn:li:activity:2/",
    }, CFG)
    assert LCP.filter_post(delhi_ph, CFG) == (False, "location_role")

    noida_pv = LCP.build_post_record({
        "company": "CRO India",
        "description": "Hiring Pharmacovigilance Associate (B.Pharm fresher) in Noida. Send CV to pv@croindia.in",
        "url": "https://www.linkedin.com/feed/update/urn:li:activity:3/",
    }, CFG)
    assert noida_pv["email"] == "pv@croindia.in"
    assert noida_pv["source"] == "linkedin_posts"
    assert LCP.filter_post(noida_pv, CFG) == (True, "")


def test_post_age_days_reads_the_linkedin_header():
    # the card's first line is the author line, then the relative time ("2d", "1w", "3mo")
    assert LCP.post_age_days("Feed post Kartik Sharma - 3rd+ Technical Recruiter 1m - Follow We are hiring") == 0
    assert LCP.post_age_days("Feed post Jai Singh 3d - Follow We are hiring") == 3
    assert LCP.post_age_days("Feed post Soura Debnath 2w - Follow OPEN POSITION") == 14
    assert LCP.post_age_days("Feed post Someone 1mo - Follow OPEN POSITION") == 30
    assert LCP.post_age_days("no age printed here") is None


def test_jobs_url_uses_the_15_day_window():
    # owner rule 5 Dec 2026: 15 days from today, taken from hours_old (360)
    url = LCP.JOBS_URL.format(query="pharmacovigilance", hours=360 * 3600)
    assert url.endswith("f_TPR=r1296000")
    assert "past-month" in LCP.POSTS_URL
