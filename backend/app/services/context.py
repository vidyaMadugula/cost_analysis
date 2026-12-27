"""Process-wide singletons: data source, app-state store, effective business rules."""
from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

from ..auth.store import Store
from ..config import settings
from ..engine.rules import merged_rules

log = logging.getLogger("costing")


@lru_cache(maxsize=1)
def store() -> Store:
    s = Store()
    if s.count_users() == 0:
        if settings.bootstrap_admin_username and settings.bootstrap_admin_password:
            s.create_user(settings.bootstrap_admin_username, settings.bootstrap_admin_password, "admin",
                          settings.bootstrap_admin_name, must_change=True)
            log.info("bootstrap administrator created")
        elif settings.data_source == "demo" and settings.app_env != "production":
            # Local demo only: well-known demo accounts. Refused in production.
            for u, role, centres in (("cfo", "cfo", []), ("admin", "admin", []), ("finance", "finance", []),
                                     ("viewer", "viewer", []), ("begumpet.head", "centre_head", ["Begumpet"]),
                                     ("auditor", "auditor", [])):
                s.create_user(u, "Wellness@2026", role, u.replace(".", " ").title(), centres)
            log.warning("DEMO users created (password Wellness@2026) – development only")
    return s


@lru_cache(maxsize=1)
def source():
    if settings.data_source == "postgres":
        from ..data.postgres import PostgresSource

        if not settings.hims_host or not settings.hims_password:
            raise RuntimeError("DATA_SOURCE=postgres needs HIMS_DB_HOST and HIMS_DB_PASSWORD (from AWS SSM).")
        return PostgresSource(settings.hims_dsn, settings.statement_timeout_ms)
    if settings.app_env == "production":
        raise RuntimeError("The DEMO data source is not allowed in production.")
    from ..data.demo import DemoSource

    return DemoSource()


def rules() -> dict:
    overrides, _, _ = store().get_setting("rules_overrides", {})
    return merged_rules(overrides)


def rules_version() -> str:
    _, at, _ = store().get_setting("rules_overrides", {})
    return at or "default"


def today() -> date:
    return date.today()


def to_json(obj):
    """Decimal -> float (2 dp), dates -> ISO; recursive. Used for every API response."""
    if isinstance(obj, Decimal):
        return float(round(obj, 2))
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {(k if isinstance(k, str) else str(k)): to_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_json(v) for v in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return to_json(obj.__dict__)
    return obj


def freshness_view() -> dict:
    """Refresh timestamps + stale status – shown on every dashboard and P&L screen."""
    st = source().status()
    ok_sync, last_sync = store().last_sync()
    now = datetime.now()
    fresh = st.get("freshness") or {}
    bills_at = (fresh.get("bills") or {}).get("updated_at")
    coll_at = (fresh.get("collections") or {}).get("updated_at")
    stale = None
    if isinstance(bills_at, datetime):
        b = bills_at.replace(tzinfo=None)
        stale = (now - b).total_seconds() / 3600 > settings.stale_after_hours
    status = "ERROR" if not st.get("ok") else ("UNKNOWN" if stale is None else "STALE" if stale else "FRESH")
    return {"source": st.get("source"), "demo": source().is_demo, "database": st.get("database"),
            "bills_refreshed_at": bills_at, "collections_refreshed_at": coll_at,
            "status": status, "error": st.get("error"), "action": st.get("action"),
            "stale_after_hours": settings.stale_after_hours,
            "last_successful_sync": ok_sync["at"] if ok_sync else None,
            "last_sync_status": ("OK" if last_sync["ok"] else "FAILED") if last_sync else None,
            "last_sync_detail": last_sync["detail"] if last_sync and not last_sync["ok"] else None,
            "access": st.get("access"), "grants_needed": st.get("grants_needed", []), "checked_at": st.get("checked_at")}
