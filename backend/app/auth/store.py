"""Application-state store (SQLite file in DATA_DIR). Holds NO patient data – only users, sessions,
audit events, settings overrides, conversion review decisions, the export register and sync log.
Hospital source tables are never written to."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Optional

from ..config import settings

ROLES = {
    "admin": {"label": "Administrator", "perms": ["dashboard", "patient", "batch", "export", "audit", "settings",
                                                   "users", "conversions", "reconciliation"]},
    "cfo": {"label": "CFO / Management", "perms": ["dashboard", "patient", "batch", "export", "audit", "settings",
                                                     "conversions", "reconciliation"]},
    "finance": {"label": "Finance & Accounts", "perms": ["dashboard", "patient", "batch", "export", "reconciliation"]},
    "rcm": {"label": "RCM / Billing & Collections", "perms": ["dashboard", "patient", "batch", "export"]},
    "centre_head": {"label": "Centre / Department Head", "perms": ["dashboard", "patient", "batch"]},
    "viewer": {"label": "Management Viewer (aggregates only)", "perms": ["dashboard"]},
    "auditor": {"label": "Internal Auditor", "perms": ["dashboard", "audit", "reconciliation"]},
}

_lock = threading.Lock()


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()


class Store:
    def __init__(self, path=None):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = path or str(settings.data_dir / "app_state.db")
        self._init()

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def _init(self):
        with self._conn() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT,
                role TEXT NOT NULL, centres TEXT, pw_hash TEXT NOT NULL, pw_salt TEXT NOT NULL, active INTEGER DEFAULT 1,
                failed INTEGER DEFAULT 0, locked_until TEXT, created_at TEXT, must_change INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER, created_at TEXT,
                last_seen TEXT, expires_at TEXT, ip TEXT);
            CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, at TEXT, user TEXT, role TEXT, action TEXT,
                target TEXT, detail TEXT, ip TEXT);
            CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT, updated_by TEXT);
            CREATE TABLE IF NOT EXISTS conversion_decisions(cash_visit_id TEXT, credit_visit_id TEXT, decision TEXT,
                note TEXT, decided_by TEXT, decided_at TEXT, PRIMARY KEY(cash_visit_id, credit_visit_id));
            CREATE TABLE IF NOT EXISTS exports(id INTEGER PRIMARY KEY, kind TEXT, filename TEXT UNIQUE, version INTEGER,
                created_at TEXT, created_by TEXT, params TEXT, size INTEGER);
            CREATE TABLE IF NOT EXISTS sync_log(id INTEGER PRIMARY KEY, at TEXT, kind TEXT, ok INTEGER, detail TEXT,
                freshness TEXT, visits INTEGER, seconds REAL);
            """)

    # ------------------------------------------------------------ users
    def create_user(self, username, password, role, name="", centres=None, must_change=False):
        if role not in ROLES:
            raise ValueError("Unknown role")
        if len(password) < 10:
            raise ValueError("Password must be at least 10 characters.")
        salt = os.urandom(16)
        with _lock, self._conn() as c:
            c.execute("INSERT INTO users(username,name,role,centres,pw_hash,pw_salt,created_at,must_change) VALUES(?,?,?,?,?,?,?,?)",
                      (username.strip().lower(), name, role, ",".join(centres or []), _hash(password, salt), salt.hex(),
                       datetime.now().isoformat(), int(must_change)))

    def update_user(self, uid, *, role=None, centres=None, active=None, password=None, name=None):
        with _lock, self._conn() as c:
            if role is not None:
                if role not in ROLES:
                    raise ValueError("Unknown role")
                c.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
            if centres is not None:
                c.execute("UPDATE users SET centres=? WHERE id=?", (",".join(centres), uid))
            if active is not None:
                c.execute("UPDATE users SET active=? WHERE id=?", (int(active), uid))
                if not active:
                    c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            if name is not None:
                c.execute("UPDATE users SET name=? WHERE id=?", (name, uid))
            if password:
                if len(password) < 10:
                    raise ValueError("Password must be at least 10 characters.")
                salt = os.urandom(16)
                c.execute("UPDATE users SET pw_hash=?, pw_salt=?, failed=0, locked_until=NULL WHERE id=?",
                          (_hash(password, salt), salt.hex(), uid))

    def list_users(self):
        with self._conn() as c:
            return [self._user_dict(r) for r in c.execute("SELECT * FROM users ORDER BY username")]

    def count_users(self):
        with self._conn() as c:
            return c.execute("SELECT count(*) FROM users").fetchone()[0]

    @staticmethod
    def _user_dict(r):
        return {"id": r["id"], "username": r["username"], "name": r["name"], "role": r["role"],
                "role_label": ROLES.get(r["role"], {}).get("label"), "perms": ROLES.get(r["role"], {}).get("perms", []),
                "centres": [x for x in (r["centres"] or "").split(",") if x], "active": bool(r["active"])}

    def authenticate(self, username, password, ip) -> tuple[Optional[dict], str]:
        with _lock, self._conn() as c:
            r = c.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
            if not r or not r["active"]:
                _hash(password, b"0" * 16)  # constant-ish time
                return None, "Invalid username or password."
            if r["locked_until"] and datetime.fromisoformat(r["locked_until"]) > datetime.now():
                return None, "Account temporarily locked after repeated failed sign-ins. Try again later."
            ok = hmac.compare_digest(_hash(password, bytes.fromhex(r["pw_salt"])), r["pw_hash"])
            if not ok:
                failed = r["failed"] + 1
                lock = (datetime.now() + timedelta(minutes=settings.login_lockout_minutes)).isoformat() \
                    if failed >= settings.login_max_failed else None
                c.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0 if lock else failed, lock, r["id"]))
                return None, "Invalid username or password."
            c.execute("UPDATE users SET failed=0, locked_until=NULL WHERE id=?", (r["id"],))
            return self._user_dict(r), ""

    # ------------------------------------------------------------ sessions
    def new_session(self, user_id, ip) -> str:
        token = secrets.token_urlsafe(32)
        now = datetime.now()
        with _lock, self._conn() as c:
            c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)",
                      (hashlib.sha256(token.encode()).hexdigest(), user_id, now.isoformat(), now.isoformat(),
                       (now + timedelta(hours=settings.session_hours)).isoformat(), ip))
        return token

    def session_user(self, token) -> Optional[dict]:
        if not token:
            return None
        th = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now()
        with _lock, self._conn() as c:
            s = c.execute("SELECT * FROM sessions WHERE token_hash=?", (th,)).fetchone()
            if not s:
                return None
            idle = now - datetime.fromisoformat(s["last_seen"]) > timedelta(minutes=settings.session_idle_minutes)
            if idle or datetime.fromisoformat(s["expires_at"]) < now:
                c.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
                return None
            u = c.execute("SELECT * FROM users WHERE id=? AND active=1", (s["user_id"],)).fetchone()
            if not u:
                return None
            c.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now.isoformat(), th))
            return self._user_dict(u)

    def end_session(self, token):
        with _lock, self._conn() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256((token or "").encode()).hexdigest(),))

    # ------------------------------------------------------------ audit
    def audit(self, user: Optional[dict], action: str, target: str = "", detail=None, ip: str = ""):
        with _lock, self._conn() as c:
            c.execute("INSERT INTO audit_log(at,user,role,action,target,detail,ip) VALUES(?,?,?,?,?,?,?)",
                      (datetime.now().isoformat(timespec="seconds"), (user or {}).get("username", "-"),
                       (user or {}).get("role", "-"), action, target, json.dumps(detail, default=str) if detail else None, ip))

    def audit_list(self, limit=200, offset=0, action=None, user=None):
        q, p = "SELECT * FROM audit_log WHERE 1=1", []
        if action:
            q += " AND action=?"; p.append(action)
        if user:
            q += " AND user=?"; p.append(user)
        with self._conn() as c:
            total = c.execute(q.replace("SELECT *", "SELECT count(*)"), p).fetchone()[0]
            rows = [dict(r) for r in c.execute(q + " ORDER BY id DESC LIMIT ? OFFSET ?", p + [limit, offset])]
        return rows, total

    # ------------------------------------------------------------ settings
    def get_setting(self, key, default=None):
        with self._conn() as c:
            r = c.execute("SELECT value, updated_at, updated_by FROM app_settings WHERE key=?", (key,)).fetchone()
        return (json.loads(r["value"]), r["updated_at"], r["updated_by"]) if r else (default, None, None)

    def set_setting(self, key, value, by):
        with _lock, self._conn() as c:
            c.execute("INSERT INTO app_settings VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                      "updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                      (key, json.dumps(value), datetime.now().isoformat(timespec="seconds"), by))

    # ------------------------------------------------------------ conversions
    def conversion_decisions(self) -> dict:
        with self._conn() as c:
            return {(r["cash_visit_id"], r["credit_visit_id"]): r["decision"]
                    for r in c.execute("SELECT * FROM conversion_decisions")}

    def conversion_decision_rows(self):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM conversion_decisions ORDER BY decided_at DESC")]

    def decide_conversion(self, cash, credit, decision, note, by):
        with _lock, self._conn() as c:
            c.execute("INSERT INTO conversion_decisions VALUES(?,?,?,?,?,?) ON CONFLICT(cash_visit_id, credit_visit_id) "
                      "DO UPDATE SET decision=excluded.decision, note=excluded.note, decided_by=excluded.decided_by, "
                      "decided_at=excluded.decided_at", (cash, credit, decision, note, by, datetime.now().isoformat(timespec="seconds")))

    # ------------------------------------------------------------ exports / sync
    def next_export_version(self, kind_stem: str) -> int:
        with self._conn() as c:
            r = c.execute("SELECT max(version) FROM exports WHERE filename LIKE ?", (kind_stem + "_v%",)).fetchone()[0]
        return (r or 0) + 1

    def add_export(self, kind, filename, version, by, params, size):
        with _lock, self._conn() as c:
            c.execute("INSERT INTO exports(kind,filename,version,created_at,created_by,params,size) VALUES(?,?,?,?,?,?,?)",
                      (kind, filename, version, datetime.now().isoformat(timespec="seconds"), by, json.dumps(params, default=str), size))

    def list_exports(self, limit=100):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM exports ORDER BY id DESC LIMIT ?", (limit,))]

    def export_by_name(self, filename):
        with self._conn() as c:
            r = c.execute("SELECT * FROM exports WHERE filename=?", (filename,)).fetchone()
        return dict(r) if r else None

    def log_sync(self, kind, ok, detail, freshness, visits, seconds):
        with _lock, self._conn() as c:
            c.execute("INSERT INTO sync_log(at,kind,ok,detail,freshness,visits,seconds) VALUES(?,?,?,?,?,?,?)",
                      (datetime.now().isoformat(timespec="seconds"), kind, int(ok), detail, freshness, visits, seconds))

    def last_sync(self):
        with self._conn() as c:
            ok = c.execute("SELECT * FROM sync_log WHERE ok=1 ORDER BY id DESC LIMIT 1").fetchone()
            last = c.execute("SELECT * FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()
        return (dict(ok) if ok else None), (dict(last) if last else None)
