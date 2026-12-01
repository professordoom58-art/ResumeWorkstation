import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("scraper", "src"):
    p = os.path.join(ROOT, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

SAMPLE_PROFILE = """# Applicant profile - Test Person

## Identity and preferences

| Total experience | 2 years (Jan 2024 - Jan 2026, full-time) |

## Education

| B.Sc Life Sciences | Example University | 2019-2022 |

## Registration and certification

- **Good Clinical Practice** certificate, Example Trials Network

## Fact bank

- Reviewed 120+ medical records a day against source documents.

**NEVER claim:** hands-on clinical trials or site work · PV case processing (ICSR, Argus, ArisG) ·
SAS, SQL or programming · team management · astrology readings · any invented metric, date or employer.

## Base resumes
"""
