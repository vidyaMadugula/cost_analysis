"""Cash -> credit conversion matching (agreed 15-Dec-2026).

Link rule: same 10-digit mobile, credit admission date = cash discharge date, same gender, age within
2 years. Matching runs only in the backend; the mobile number is compared inside SQL and NEVER
returned to the application – candidates arrive here as booleans/differences only.

    strong   – all four conditions met                      -> merged automatically (documented rule)
    probable – mobile + date match, gender or age unknown   -> review queue; merged only once confirmed
    anything else is not a match.
"""
from __future__ import annotations

from typing import Optional


def classify_candidate(mobile_match: bool, date_match: bool, gender_match: Optional[bool],
                       age_diff_years: Optional[float]) -> Optional[str]:
    if not (mobile_match and date_match):
        return None
    if gender_match is False:
        return None
    if age_diff_years is not None and abs(age_diff_years) > 2:
        return None
    if gender_match is True and age_diff_years is not None:
        return "strong"
    return "probable"


def review_status(confidence: str, decision: Optional[str]) -> str:
    """decision: stored reviewer decision for a probable match ('confirmed' | 'rejected' | None)."""
    if confidence == "strong":
        return "rejected" if decision == "rejected" else "auto"
    return decision or "pending"
