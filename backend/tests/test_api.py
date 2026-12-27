"""Integration tests: API + services + demo data source (synthetic data)."""
import json
import os
import re
import tempfile
from decimal import Decimal

import pytest

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="costing-test-")
os.environ["DATA_SOURCE"] = "demo"
os.environ["APP_ENV"] = "test"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import batch as B  # noqa: E402

H = {"X-Requested-With": "costing"}
PW = "Wellness@2026"
FORBIDDEN_KEYS = {"patient_name", "name_of_patient", "mobile", "mobile_number", "phone", "dob", "date_of_birth",
                  "address", "pan", "policy_no", "member_id", "amb_paid_by"}


def client(user):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": user, "password": PW}, headers=H)
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def cfo():
    return client("cfo")


def test_login_required_and_csrf():
    c = TestClient(app)
    assert c.get("/api/patients/WHB0010239").status_code == 401
    assert c.post("/api/auth/login", json={"username": "cfo", "password": PW}).status_code == 403  # no CSRF header
    r = c.post("/api/auth/login", json={"username": "cfo", "password": "wrong-password"}, headers=H)
    assert r.status_code == 401 and r.json()["error"]["code"] == "LOGIN_FAILED"


def test_reference_case_via_api(cfo):
    r = cfo.get("/api/patients/WHB0010239")
    assert r.status_code == 200
    d = r.json()["data"]
    v = d["visits"][0]
    assert v["revenue"]["total"] == 398438.0
    assert v["margins"]["fully_loaded"] == 213987.51
    assert v["margins"]["fully_loaded_pct"] == 53.71
    assert len(d["op_memo"]) == 1 and d["patient_total"]["ip_visits"] == 1
    assert d["freshness"]["bills_refreshed_at"] and d["freshness"]["demo"] is True


def test_search_by_visit_and_bill(cfo):
    for q in ("WHB-IP275126", "whbip275126", "BLB-2611-0412"):
        r = cfo.get("/api/patients/search", params={"q": q}).json()
        assert r["data"][0]["mr_no"] == "WHB0010239", q


def test_invalid_input_rejected(cfo):
    r = cfo.get("/api/patients/search", params={"q": "x' OR 1=1 --"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_INPUT"


def test_no_pii_in_patient_payload(cfo):
    text = cfo.get("/api/patients/WHB0009463").text
    keys = set(re.findall(r'"([a-z_]+)":', text))
    assert not (keys & FORBIDDEN_KEYS)
    assert not re.search(r"\b9\d{9}\b", text)  # no 10-digit mobile numbers anywhere


def test_conversion_mobile_never_returned(cfo):
    text = cfo.get("/api/conversions", params={"from": "2026-11-01", "to": "2026-12-31"}).text
    assert "97000000" not in text and "mobile_number" not in text
    cands = json.loads(text)["data"]["candidates"]
    assert {c["confidence"] for c in cands} == {"strong", "probable"}


def test_probable_conversion_needs_confirmation(cfo):
    before = cfo.get("/api/patients/WHB00299011").json()["data"]["visits"][0]["revenue"]["pre_conversion"]
    assert before == 0
    r = cfo.post("/api/conversions/decision", headers=H,
                 json={"cash_visit_id": "WHB-IP299001", "credit_visit_id": "WHB-IP299101", "decision": "confirmed"})
    assert r.status_code == 200
    after = cfo.get("/api/patients/WHB00299011").json()["data"]["visits"][0]["revenue"]["pre_conversion"]
    assert after == 38000.0


def test_viewer_cannot_open_patients_or_see_patient_rows():
    v = client("viewer")
    assert v.get("/api/patients/WHB0010239").status_code == 403
    d = v.get("/api/dashboard", params={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    assert "top_losses" not in d and d["kpis"]["cases"] > 0
    assert v.post("/api/exports/onbed", headers=H).status_code == 403


def test_centre_head_scoped_to_own_centre():
    c = client("begumpet.head")
    d = c.get("/api/dashboard", params={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    assert {g["group"] for g in d["by_centre"]} == {"Begumpet"}
    # a Nizamabad patient is refused
    vis = B.run_batch("discharged", __import__("datetime").date(2026, 11, 1), __import__("datetime").date(2026, 11, 30))
    niz = next(r["mr_no"] for r in vis["rows"] if r["centre"] == "Nizamabad")
    assert c.get(f"/api/patients/{niz}").status_code == 403


def test_dashboard_equals_sum_of_patient_pnls(cfo):
    d = cfo.get("/api/dashboard", params={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    cases = cfo.get("/api/cases/discharged", params={"from": "2026-11-01", "to": "2026-11-30", "size": 500}).json()["data"]
    rows = cases["rows"]
    assert d["kpis"]["cases"] == len(rows) == cases["total"]
    assert abs(sum(r["revenue"] for r in rows) - d["kpis"]["revenue"]) < 1
    assert abs(sum(r["fully_loaded"] for r in rows) - d["kpis"]["fully_loaded"]) < 1
    # spot-check five visits against their individual patient P&L
    for r in rows[:5]:
        p = cfo.get(f"/api/patients/{r['mr_no']}").json()["data"]
        v = next(v for v in p["visits"] if v["visit_id"] == r["visit_id"])
        assert v["margins"]["fully_loaded"] == r["fully_loaded"]


def test_batch_reconciliation_ties_within_one_rupee(cfo):
    d = cfo.get("/api/reconciliation", params={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    assert d["all_ok"], d["checks"]


def test_loss_report_and_onbed(cfo):
    loss = cfo.get("/api/cases/loss", params={"from": "2026-10-01", "to": "2026-12-22"}).json()["data"]
    assert all(r["fully_loaded"] < 0 for r in loss["rows"])
    ob = cfo.get("/api/onbed").json()["data"]
    assert all(r["classification"] == "INTERIM" for r in ob["rows"])
    assert len(ob["stale"]) == 3 and all(s["days"] > 60 for s in ob["stale"])
    assert not ({s["visit_id"] for s in ob["stale"]} & {r["visit_id"] for r in ob["rows"]})
    assert any("WHB-IP275397" == w["visit_id"] for w in ob["watchlist"])


def test_range_cap(cfo):
    r = cfo.get("/api/dashboard", params={"from": "2025-01-01", "to": "2026-12-01"})
    assert r.status_code == 400


def test_settings_change_is_audited_and_formulas_locked(cfo):
    r = cfo.put("/api/settings", headers=H, json={"targets": {"group": {"fully_loaded_margin_pct": 22, "arpob": 28000},
                                                              "centres": {}, "status": "PLACEHOLDER"}})
    assert r.status_code == 200 and r.json()["data"]["effective"]["targets"]["group"]["fully_loaded_margin_pct"] == 22
    assert cfo.put("/api/settings", headers=H, json={"pending_referral": {"rate": 0.5}}).status_code == 400
    log = cfo.get("/api/audit", params={"action": "config_change"}).json()["data"]["rows"]
    assert log and log[0]["user"] == "cfo"
    cfo.put("/api/settings", headers=H, json={"targets": {"group": {"fully_loaded_margin_pct": 20, "arpob": 27500},
                                                          "centres": {}, "status": "PLACEHOLDER – pending CFO confirmation"}})


def test_exports_versioned_never_overwritten(cfo):
    a = cfo.post("/api/exports/discharged", headers=H, json={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    b = cfo.post("/api/exports/discharged", headers=H, json={"from": "2026-11-01", "to": "2026-11-30"}).json()["data"]
    assert a["filename"] != b["filename"] and b["version"] == a["version"] + 1
    r = cfo.get(f"/api/exports/download/{a['filename']}")
    assert r.status_code == 200 and len(r.content) > 5000
    from io import BytesIO

    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "Case_PnL", "Loss_Cases", "Flags", "Referrals", "Notes", "Tie_Out"]
    ws = wb["Case_PnL"]
    assert ws.freeze_panes == "C5" and ws.auto_filter.ref.startswith("A4")
    assert ws["A4"].font.name == "Arial" and ws["A5"].font.color.rgb.endswith("0000FF")
    assert str(ws.cell(row=5, column=19).value).startswith("=")  # Revenue is a formula
    assert "SUMIFS" in "".join(str(c.value) for row in wb["Summary"].iter_rows() for c in row)
    p = cfo.post("/api/exports/patient/WHB0010239", headers=H).json()["data"]
    assert p["filename"].endswith(".pdf")
    o = cfo.post("/api/exports/onbed", headers=H).json()["data"]
    assert o["filename"].startswith("Case_PnL_OnBed_")
    assert cfo.get("/api/exports/download/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_patient_access_is_audited(cfo):
    cfo.get("/api/patients/WHB0010722")
    rows = cfo.get("/api/audit", params={"action": "patient_access"}).json()["data"]["rows"]
    assert any(r["target"] == "WHB0010722" for r in rows)


def test_core_grant_lost(monkeypatch, cfo):
    monkeypatch.setenv("DEMO_NO_CORE_GRANT", "1")
    B.clear_cache()
    p = cfo.get("/api/patients/WHB0010239").json()["data"]
    assert "fallback" in p["source_table"] and any("GRANT SELECT ON core.final_table_bill_level" in n for n in p["notes"])
    assert p["visits"][0]["revenue"]["total"] == 398438.0
    r = cfo.get("/api/dashboard", params={"from": "2026-11-01", "to": "2026-11-30"})
    assert r.status_code == 403 and "GRANT SELECT ON core.final_table_bill_level" in r.json()["error"]["action"]
    B.clear_cache()


def test_insider_grant_lost(monkeypatch, cfo):
    monkeypatch.setenv("DEMO_NO_INSIDER_GRANT", "1")
    p = cfo.get("/api/patients/WHB0009463").json()["data"]
    assert any("tab_cashless_claims" in n for n in p["notes"])


def test_refresh_failure_shows_stale(monkeypatch, cfo):
    monkeypatch.setenv("DEMO_REFRESH_FAILED", "1")
    s = cfo.get("/api/system/status").json()["data"]
    assert s["status"] == "STALE"
