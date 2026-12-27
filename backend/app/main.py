"""Wellness Hospitals – Patient Case Cost Analysis API (FastAPI, internal-only service).

Every response: {"ok": true, "data": ...} or {"ok": false, "error": {"code", "message", "action"}}.
Every route except login requires a session; sensitive routes check a permission on the backend.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from .auth.store import ROLES
from .config import settings
from .data.base import AccessDenied, DataSourceError, InvalidInput, SchemaMismatch
from .engine.rules import DEFAULT_RULES
from .services import batch as B
from .services import context as ctx
from .services.patient import Forbidden, patient_view, search

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("costing.api")
app = FastAPI(title="Wellness Hospitals – Case Cost Analysis API", version="1.0.0",
              docs_url="/api/docs" if settings.app_env != "production" else None, redoc_url=None,
              openapi_url="/api/openapi.json" if settings.app_env != "production" else None)
COOKIE = "wh_costing_session"
EXPORT_DIR = settings.data_dir / "exports"


def ok(data, status=200):
    return JSONResponse({"ok": True, "data": ctx.to_json(data)}, status_code=status)


def err(code, message, action="", status=400, detail=None):
    return JSONResponse({"ok": False, "error": {"code": code, "message": message, "action": action,
                                                "detail": ctx.to_json(detail) if detail else None}}, status_code=status)


@app.exception_handler(DataSourceError)
async def ds_error(_, e: DataSourceError):
    status = 403 if isinstance(e, AccessDenied) else 400 if isinstance(e, InvalidInput) else 503
    if isinstance(e, SchemaMismatch):
        status = 502
    return err(e.code, e.message, e.action, status, e.detail)


@app.exception_handler(HTTPException)
async def http_error(_, e: HTTPException):
    codes = {401: "UNAUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND", 400: "BAD_REQUEST", 409: "CONFLICT"}
    return err(codes.get(e.status_code, "ERROR"), str(e.detail), "", e.status_code)


@app.exception_handler(Exception)
async def unexpected(_, e: Exception):
    ref = uuid.uuid4().hex[:8]
    log.exception("unhandled error ref=%s type=%s", ref, type(e).__name__)  # no request data logged
    return err("INTERNAL", f"Unexpected error (reference {ref}).", "Retry; if it persists, report the reference.", 500)


@app.middleware("http")
async def security(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "costing":
        return err("CSRF", "Missing request header.", "", 403)
    resp: Response = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    if settings.cookie_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


# ------------------------------------------------------------------ auth
def ip_of(req: Request) -> str:
    return (req.headers.get("x-forwarded-for") or (req.client.host if req.client else "")).split(",")[0].strip()


def current_user(request: Request) -> dict:
    u = ctx.store().session_user(request.cookies.get(COOKIE))
    if not u:
        raise HTTPException(401, "Please sign in.")
    return u


def need(perm: str):
    def dep(request: Request, user: dict = Depends(current_user)):
        if perm not in user["perms"]:
            ctx.store().audit(user, "access_denied", request.url.path, {"perm": perm}, ip_of(request))
            raise HTTPException(403, "Your role does not allow this.")
        return user
    return dep


@app.post("/api/auth/login")
def login(request: Request, body: dict = Body(...)):
    username, password = str(body.get("username", ""))[:64], str(body.get("password", ""))[:256]
    user, msg = ctx.store().authenticate(username, password, ip_of(request))
    if not user:
        ctx.store().audit({"username": username[:64]}, "login_failed", "", None, ip_of(request))
        return err("LOGIN_FAILED", msg, "", 401)
    token = ctx.store().new_session(user["id"], ip_of(request))
    ctx.store().audit(user, "login", "", None, ip_of(request))
    resp = ok({"user": user})
    resp.set_cookie(COOKIE, token, httponly=True, secure=settings.cookie_secure, samesite="strict",
                    max_age=settings.session_hours * 3600, path="/")
    return resp


@app.post("/api/auth/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE)
    user = ctx.store().session_user(token)
    ctx.store().end_session(token)
    if user:
        ctx.store().audit(user, "logout", "", None, ip_of(request))
    resp = ok({})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return ok({"user": user, "roles": {k: v["label"] for k, v in ROLES.items()}, "demo": ctx.source().is_demo,
               "app_env": settings.app_env})


# ------------------------------------------------------------------ system
@app.get("/api/system/status")
def system_status(user=Depends(current_user)):
    return ok(ctx.freshness_view())


@app.get("/api/system/schema")
def system_schema(user=Depends(need("reconciliation"))):
    return ok({"schema": ctx.source().schema_report(), "status": ctx.freshness_view()})


@app.get("/api/methodology")
def methodology(user=Depends(current_user)):
    return ok({"rules": ctx.rules(), "limitations": LIMITATIONS})


LIMITATIONS = [
    "Nizamabad cath-lab consumables (Inventory Item lines) may have no cost in the final costing table; estimated at purchase rate × qty, else 40% of billed value, and labelled ESTIMATE.",
    "Doctor fees billed to patients (Surgeon/Doctor, Anesthetist, Cross Consultation, IP Doctor Visit) are not costed per case; doctors are costed only through bed-day overheads. True margin may be lower.",
    "copay_payment_status is unreliable at source (shows Unpaid on paid rows); copay_paid_amount is used.",
    "Target margin (20%) and ARPOB (₹27,500) are placeholders pending CFO confirmation; editable in Settings.",
    "Some referral items still need confirmation of case-level vs group-level treatment (₹15,000 freelancer payment; ₹26,531 ESI batch payment).",
    "Permanent SELECT grants on core.final_table_bill_level and Insider are pending with IT; grants can drop on rebuild/hourly.",
    "Discount approval integration is a future consideration; discount figures here are decision support only.",
    "A live dashboard via a local connector could not be shared with viewers; this application uses a server-side scheduled/cached refresh instead.",
]


# ------------------------------------------------------------------ patients
@app.get("/api/patients/search")
def patient_search(request: Request, q: str = Query(..., max_length=40), user=Depends(need("patient"))):
    hits = search(q, user)
    ctx.store().audit(user, "patient_search", q.strip().upper()[:40], {"hits": len(hits)}, ip_of(request))
    mrs = {}
    for h in hits:
        m = mrs.setdefault(h["mr_no"], {"mr_no": h["mr_no"], "visits": []})
        m["visits"].append(h)
    return ok(list(mrs.values()))


@app.get("/api/patients/{mr_no}")
def patient(request: Request, mr_no: str, user=Depends(need("patient"))):
    try:
        view = patient_view(mr_no, user)
    except Forbidden as e:
        ctx.store().audit(user, "patient_access_denied", mr_no.upper()[:40], None, ip_of(request))
        raise HTTPException(403, str(e))
    ctx.store().audit(user, "patient_access", view["mr_no"], {"visits": [v["visit_id"] for v in view["visits"]]}, ip_of(request))
    return ok(view)


# ------------------------------------------------------------------ batch / dashboard
def period(date_from: Optional[date], date_to: Optional[date]) -> tuple[date, date]:
    t = ctx.today()
    if not date_to:
        date_to = t - timedelta(days=1)
    if not date_from:
        date_from = date_to.replace(day=1)
    return date_from, date_to


def filters(request: Request) -> dict:
    f = {}
    for k in B.FILTER_KEYS + ["severity", "code"]:
        vals = [v for v in request.query_params.getlist(k) if v]
        if vals:
            f[k] = vals
    q = request.query_params.get("q")
    if q:
        f["q"] = re.sub(r"[^A-Za-z0-9\-]", "", q)[:40]
    return f


def strip_patient_level(user, data: dict, keys) -> dict:
    if "patient" in user["perms"]:
        return data
    return {k: v for k, v in data.items() if k not in keys}


@app.get("/api/dashboard")
def dashboard(request: Request, date_from: Optional[date] = Query(None, alias="from"),
              date_to: Optional[date] = Query(None, alias="to"), user=Depends(need("dashboard"))):
    f, t = period(date_from, date_to)
    flt = filters(request)
    data = B.dashboard(f, t, user, flt)
    ctx.store().audit(user, "dashboard_view", f"{f}..{t}", flt or None, ip_of(request))
    return ok(strip_patient_level(user, data, {"top_losses"}))


@app.get("/api/cases/{kind}")
def cases(request: Request, kind: str, date_from: Optional[date] = Query(None, alias="from"),
          date_to: Optional[date] = Query(None, alias="to"), page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500),
          sort: Optional[str] = None, desc: bool = True, user=Depends(need("batch"))):
    if kind not in ("discharged", "loss"):
        raise HTTPException(404, "Unknown report.")
    f, t = period(date_from, date_to)
    B.check_range(f, t)
    b = B.run_batch("discharged", f, t, user)
    flt = filters(request)
    rows = B.apply_filters(b["rows"], user, flt)
    if kind == "loss":
        rows = [r for r in rows if r["fully_loaded"] < 0]
        sort = sort or "fully_loaded"
        desc = False if sort == "fully_loaded" and request.query_params.get("desc") is None else desc
    from .engine.aggregate import summarise
    ctx.store().audit(user, "report_view", f"{kind} {f}..{t}", flt or None, ip_of(request))
    return ok({"period": {"from": f, "to": t, "basis": "date_of_discharge"}, "totals": summarise(rows),
               **B.paged(rows, page, size, sort or "revenue", desc), "filter_options": B.filter_options(B.apply_filters(b["rows"], user, {})),
               "errors": b["errors"], "freshness": ctx.freshness_view()})


@app.get("/api/onbed")
def onbed(request: Request, user=Depends(need("batch"))):
    data = B.onbed(user, filters(request))
    ctx.store().audit(user, "report_view", "onbed", None, ip_of(request))
    return ok(data)


def _period_report(fn, name):
    def route(request: Request, date_from: Optional[date] = Query(None, alias="from"),
              date_to: Optional[date] = Query(None, alias="to"), user=Depends(need("batch"))):
        f, t = period(date_from, date_to)
        data = fn(f, t, user, filters(request))
        ctx.store().audit(user, "report_view", f"{name} {f}..{t}", None, ip_of(request))
        return ok({"period": {"from": f, "to": t}, **data, "freshness": ctx.freshness_view()})
    return route


app.get("/api/collections")(_period_report(B.collections, "collections"))
app.get("/api/credit")(_period_report(B.credit, "credit"))
app.get("/api/referrals")(_period_report(B.referrals, "referrals"))


@app.get("/api/flags")
def flags(request: Request, scope: str = "discharged", date_from: Optional[date] = Query(None, alias="from"),
          date_to: Optional[date] = Query(None, alias="to"), user=Depends(need("batch"))):
    f, t = period(date_from, date_to)
    data = B.flags("onbed" if scope == "onbed" else "discharged", f, t, user, filters(request))
    ctx.store().audit(user, "report_view", f"flags {scope} {f}..{t}", None, ip_of(request))
    return ok({"period": {"from": f, "to": t, "scope": scope}, **data})


@app.get("/api/reconciliation")
def reconciliation(request: Request, date_from: Optional[date] = Query(None, alias="from"),
                   date_to: Optional[date] = Query(None, alias="to"), user=Depends(need("reconciliation"))):
    f, t = period(date_from, date_to)
    ctx.store().audit(user, "report_view", f"reconciliation {f}..{t}", None, ip_of(request))
    return ok(B.reconciliation(f, t, user))


@app.post("/api/refresh")
def refresh(request: Request, user=Depends(need("batch"))):
    B.clear_cache()
    ctx.store().audit(user, "cache_refresh", "", None, ip_of(request))
    return ok(ctx.freshness_view())


# ------------------------------------------------------------------ settings / conversions / audit / users
@app.get("/api/settings")
def get_settings(user=Depends(current_user)):
    ov, at, by = ctx.store().get_setting("rules_overrides", {})
    return ok({"effective": ctx.rules(), "overrides": ov, "defaults": DEFAULT_RULES, "updated_at": at, "updated_by": by,
               "can_edit": "settings" in user["perms"]})


EDITABLE = {"targets", "centre_firms", "amber_band_points", "referral_proposed_vs_approved_gap",
            "package_consumable_alert_pct", "large_deduction_pct", "ar_days_alert", "deposit_coverage_alert_pct"}


@app.put("/api/settings")
def put_settings(request: Request, body: dict = Body(...), user=Depends(need("settings"))):
    bad = set(body) - EDITABLE
    if bad:
        raise HTTPException(400, f"Not editable here: {', '.join(sorted(bad))}. Documented formulas cannot be changed in the app.")
    t = body.get("targets")
    if t:
        for scope in [t.get("group", {})] + list((t.get("centres") or {}).values()):
            m, a = scope.get("fully_loaded_margin_pct"), scope.get("arpob")
            if m is not None and not (-100 <= float(m) <= 100):
                raise HTTPException(400, "Margin target must be between -100 and 100.")
            if a is not None and not (0 < float(a) < 10_000_000):
                raise HTTPException(400, "ARPOB target must be positive.")
    old, _, _ = ctx.store().get_setting("rules_overrides", {})
    new = {**old, **body}
    ctx.store().set_setting("rules_overrides", new, user["username"])
    ctx.store().audit(user, "config_change", "rules_overrides", {"before": old, "after": new}, ip_of(request))
    B.clear_cache()
    return get_settings(user)


@app.get("/api/conversions")
def conversions(request: Request, date_from: Optional[date] = Query(None, alias="from"),
                date_to: Optional[date] = Query(None, alias="to"), user=Depends(need("conversions"))):
    f, t = period(date_from, date_to)
    B.check_range(f, t)
    cands = ctx.source().conversion_candidates(f, t)
    dec = {(d["cash_visit_id"], d["credit_visit_id"]): d for d in ctx.store().conversion_decision_rows()}
    for c in cands:
        d = dec.get((c["cash_visit_id"], c["credit_visit_id"]))
        c["decision"] = d["decision"] if d else None
        c["decided_by"] = d["decided_by"] if d else None
        c["status"] = ("auto-merged" if c["confidence"] == "strong" and not d else (d["decision"] if d else "pending review"))
    ctx.store().audit(user, "report_view", f"conversions {f}..{t}", None, ip_of(request))
    return ok({"period": {"from": f, "to": t}, "candidates": cands,
               "rule": "Same 10-digit mobile (compared in the database only), credit admission = cash discharge date, "
                       "same gender, age within 2 years. Strong = all four; probable = gender/age unknown – merged only after confirmation."})


@app.post("/api/conversions/decision")
def conversion_decision(request: Request, body: dict = Body(...), user=Depends(need("conversions"))):
    cash, credit, decision = body.get("cash_visit_id"), body.get("credit_visit_id"), body.get("decision")
    if decision not in ("confirmed", "rejected") or not cash or not credit:
        raise HTTPException(400, "decision must be 'confirmed' or 'rejected' with both visit ids.")
    ctx.store().decide_conversion(str(cash)[:40], str(credit)[:40], decision, str(body.get("note", ""))[:500], user["username"])
    ctx.store().audit(user, "conversion_decision", f"{cash}->{credit}", {"decision": decision}, ip_of(request))
    B.clear_cache()
    return ok({"saved": True})


@app.get("/api/audit")
def audit(action: Optional[str] = None, username: Optional[str] = Query(None, alias="user"), page: int = 1,
          size: int = Query(100, le=500), user=Depends(need("audit"))):
    rows, total = ctx.store().audit_list(size, (max(page, 1) - 1) * size, action, username)
    ok_sync, last = ctx.store().last_sync()
    return ok({"rows": rows, "total": total, "page": page, "size": size, "last_successful_sync": ok_sync, "last_sync": last})


@app.get("/api/users")
def users(user=Depends(need("users"))):
    return ok({"users": ctx.store().list_users(), "roles": {k: v for k, v in ROLES.items()}})


@app.post("/api/users")
def create_user(request: Request, body: dict = Body(...), user=Depends(need("users"))):
    try:
        ctx.store().create_user(str(body["username"])[:64], str(body["password"]), body["role"], str(body.get("name", ""))[:80],
                                body.get("centres") or [], must_change=True)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(409, "Username already exists.")
    ctx.store().audit(user, "permission_change", body.get("username"), {"created_role": body.get("role"),
                                                                         "centres": body.get("centres")}, ip_of(request))
    return users(user)


@app.patch("/api/users/{uid}")
def update_user(request: Request, uid: int, body: dict = Body(...), user=Depends(need("users"))):
    if uid == user["id"] and (body.get("role") not in (None, "admin") or body.get("active") is False):
        raise HTTPException(400, "You cannot remove your own administrator access.")
    try:
        ctx.store().update_user(uid, role=body.get("role"), centres=body.get("centres"), active=body.get("active"),
                                password=body.get("password"), name=body.get("name"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    safe = {k: v for k, v in body.items() if k != "password"} | ({"password": "reset"} if body.get("password") else {})
    ctx.store().audit(user, "permission_change", str(uid), safe, ip_of(request))
    return users(user)


# ------------------------------------------------------------------ exports
def _versioned(stem: str, ext: str) -> tuple[str, int]:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    v = ctx.store().next_export_version(stem)
    while (EXPORT_DIR / f"{stem}_v{v}.{ext}").exists():  # never overwrite
        v += 1
    return f"{stem}_v{v}.{ext}", v


@app.post("/api/exports/discharged")
def export_discharged(request: Request, body: dict = Body(...), user=Depends(need("export"))):
    from .exports.excel import build_discharged

    f, t = period(_date(body.get("from")), _date(body.get("to")))
    B.check_range(f, t)
    b = B.run_batch("discharged", f, t, user)
    rows = B.apply_filters(b["rows"], user, {})
    fl = B.flags("discharged", f, t, user, {})["flags"]
    refs = B.referrals(f, t, user, {})
    recon = B.reconciliation(f, t, user)
    stem = f"Case_PnL_Discharges_{f:%d%b%Y}" + (f"_to_{t:%d%b%Y}" if t != f else "")
    name, v = _versioned(stem, "xlsx")
    ptext = f"IP visits discharged {f:%d-%b-%Y} to {t:%d-%b-%Y}"
    build_discharged(str(EXPORT_DIR / name), b, rows, recon, fl, refs, ctx.freshness_view(), ctx.rules(), ptext)
    return _register(request, user, "discharged_xlsx", name, v, {"from": f, "to": t})


@app.post("/api/exports/onbed")
def export_onbed(request: Request, user=Depends(need("export"))):
    from .exports.excel import build_onbed

    ob = B.onbed(user, {})
    b = B.run_batch("onbed", None, None, user)
    src = ctx.source()
    sql = src.sql_totals(b["visit_ids"], b["leg_ids"]) if hasattr(src, "sql_totals") else {}
    from decimal import Decimal
    an = b["analyses"]
    eng = {"visits": Decimal(len(an)), "net_billed": sum((a["revenue"]["net_billed"] for a in an), Decimal(0)),
           "direct_cost": sum((a["direct"]["total"] for a in an), Decimal(0)),
           "bed_day": sum((a["bed_day"]["total"] for a in an), Decimal(0)),
           "referral_incl_group_level": sum((a["acquisition"]["referral"] + a["referral"]["group_level_incentive_removed"] for a in an), Decimal(0)),
           "collected_bills_total_paid": sum((a["collections"]["tie_out"]["bills_total_paid"] for a in an), Decimal(0))}
    checks = [{"measure": k, "engine": v, "sql": sql.get(k)} for k, v in eng.items()]
    now = datetime.now()
    name, v = _versioned(f"Case_PnL_OnBed_{now:%d%b%Y_%H%M}", "xlsx")
    build_onbed(str(EXPORT_DIR / name), ob, ctx.freshness_view(), ctx.rules(), f"Patients on bed as at {now:%d-%b-%Y %H:%M}", checks)
    return _register(request, user, "onbed_xlsx", name, v, {"as_at": now})


@app.post("/api/exports/patient/{mr_no}")
def export_patient(request: Request, mr_no: str, user=Depends(need("export"))):
    from .exports.pdf import build_patient_pdf

    if "patient" not in user["perms"]:
        raise HTTPException(403, "Your role does not allow patient-level exports.")
    try:
        view = patient_view(mr_no, user)
    except Forbidden as e:
        raise HTTPException(403, str(e))
    name, v = _versioned(f"Case_PnL_{view['mr_no']}_{datetime.now():%d%b%Y}", "pdf")
    build_patient_pdf(str(EXPORT_DIR / name), view, user["username"])
    return _register(request, user, "patient_pdf", name, v, {"mr_no": view["mr_no"]})


def _register(request, user, kind, name, v, params):
    size = (EXPORT_DIR / name).stat().st_size
    ctx.store().add_export(kind, name, v, user["username"], params, size)
    ctx.store().audit(user, "export_generate", name, params, ip_of(request))
    return ok({"filename": name, "version": v, "size": size})


@app.get("/api/exports")
def list_exports(user=Depends(need("export"))):
    return ok(ctx.store().list_exports())


@app.get("/api/exports/download/{filename}")
def download(request: Request, filename: str, user=Depends(need("export"))):
    rec = ctx.store().export_by_name(filename)
    if not rec or not re.fullmatch(r"[A-Za-z0-9_\-]+\.(xlsx|pdf)", filename):
        raise HTTPException(404, "File not found.")
    if rec["kind"] == "patient_pdf" and "patient" not in user["perms"]:
        raise HTTPException(403, "Your role does not allow patient-level exports.")
    path = (EXPORT_DIR / filename).resolve()
    if path.parent != EXPORT_DIR.resolve() or not path.exists():
        raise HTTPException(404, "File not found.")
    ctx.store().audit(user, "export_download", filename, None, ip_of(request))
    media = "application/pdf" if filename.endswith(".pdf") else \
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return FileResponse(str(path), media_type=media, filename=filename)


def _date(v):
    if not v:
        return None
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD.")


@app.get("/api/health")
def health():
    return {"ok": True, "service": "case-costing-api", "time": datetime.now().isoformat()}
