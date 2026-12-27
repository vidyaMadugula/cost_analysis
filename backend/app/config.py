"""Runtime configuration – from environment variables only (secrets come from AWS SSM via deploy.sh,
following the org's docker-deployments convention). Nothing secret is ever sent to the frontend."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _b(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    data_source: str = os.getenv("DATA_SOURCE", "demo")  # "postgres" | "demo"
    # Read-only HIMS analytics database (prodify_analytics / read_analytics_user)
    hims_host: str = os.getenv("HIMS_DB_HOST", "")
    hims_port: str = os.getenv("HIMS_DB_PORT", "5432")
    hims_name: str = os.getenv("HIMS_DB_NAME", "prodify_analytics")
    hims_user: str = os.getenv("HIMS_DB_USER", "read_analytics_user")
    hims_password: str = os.getenv("HIMS_DB_PASSWORD", "")
    hims_sslmode: str = os.getenv("HIMS_DB_SSLMODE", "prefer")
    statement_timeout_ms: int = int(os.getenv("HIMS_STATEMENT_TIMEOUT_MS", "60000"))
    # Application state (users, sessions, audit, settings, export register)
    data_dir: Path = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parents[1] / "var")))
    # Sessions
    cookie_secure: bool = _b("COOKIE_SECURE", "0")
    session_hours: int = int(os.getenv("SESSION_HOURS", "10"))
    session_idle_minutes: int = int(os.getenv("SESSION_IDLE_MINUTES", "30"))
    login_max_failed: int = int(os.getenv("LOGIN_MAX_FAILED", "5"))
    login_lockout_minutes: int = int(os.getenv("LOGIN_LOCKOUT_MINUTES", "15"))
    bootstrap_admin_username: str = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "")
    bootstrap_admin_password: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    bootstrap_admin_name: str = os.getenv("BOOTSTRAP_ADMIN_NAME", "Administrator")
    # Batch
    batch_cache_minutes: int = int(os.getenv("BATCH_CACHE_MINUTES", "15"))
    max_range_days: int = int(os.getenv("MAX_RANGE_DAYS", "92"))
    stale_after_hours: float = float(os.getenv("STALE_AFTER_HOURS", "2"))  # HIMS refreshes hourly

    @property
    def hims_dsn(self) -> str:
        from psycopg.conninfo import make_conninfo

        return make_conninfo(host=self.hims_host, port=self.hims_port, dbname=self.hims_name, user=self.hims_user,
                             password=self.hims_password, sslmode=self.hims_sslmode,
                             application_name="case-costing")


settings = Settings()
