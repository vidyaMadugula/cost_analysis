# Wellness Hospitals – Patient Case Cost Analysis & Profitability

One P&L per IP visit, built from the read-only `prodify_analytics` database, with management dashboards, on-bed monitoring, collections, credit, referral and exception reporting, and Excel/PDF exports.

Reference specs: `Wellness_Hospitals_Case_Costing_Context_v1.md` (data context) and `Case_PnL_Prompts_v1.md` (formulas and prompts). Formulas are documented in [docs/CALCULATIONS.md](docs/CALCULATIONS.md). Items that need business confirmation are in [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md).

## Layout

```
backend/   FastAPI + psycopg3 (read-only) – calculation engine, API, exports
  app/engine/    pure calculation engine (no I/O): pnl, referral, consumables, collections,
                 credit, decision, flags, conversion, aggregate, case (orchestrator)
  app/data/      DataSource: postgres.py (live, read-only SQL), demo.py (synthetic), assemble.py (shared)
  app/auth/      SQLite app store: users, sessions, audit log, settings, conversion decisions, exports
  app/services/  patient / batch views, freshness, RBAC scoping
  app/exports/   Excel workbooks (openpyxl) and patient PDF (reportlab)
  tests/         engine reference-case tests + API tests
frontend/  React 18 + Vite + Recharts – 12 screens
docker-compose.yml, */Dockerfile   container build (NOT deployed)
```

## Run locally (demo data)

```bash
# backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
DATA_SOURCE=demo .venv/bin/uvicorn app.main:app --port 8000

# frontend (second terminal)
cd frontend && npm install && npm run dev      # http://localhost:5020
```

Demo logins (password `Wellness@2026`; created only when `DATA_SOURCE=demo` and `APP_ENV` is not production):

| User | Role |
|---|---|
| `cfo` | CFO / management – everything except user admin |
| `admin` | Administrator |
| `finance` | Finance team |
| `begumpet.head` | Centre head – Begumpet only |
| `viewer` | Dashboard only, no patient-level data |
| `auditor` | Read-only + audit history |

Every screen shows a **DEMO DATA** banner while the synthetic source is active. The four documented reference cases (WHB0010239, WHB0009463, WHB0011252, WHB0010722) reproduce the figures in the specs.

## Run against the live database

Set `DATA_SOURCE=postgres` and the `HIMS_DB_*` variables (see `.env.example`). The connection pool sets `default_transaction_read_only=on`; every query is parameterised. **Settings → Data health** shows the privileges and the columns the app found. If `SELECT` on `core.final_table_bill_level` is missing, patient search falls back to the de-identified single-patient path and batch reports are refused with the GRANT statement IT needs to run.

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q tests     # 59 tests
```

They cover the reference cases (WHB0010239 = ₹2,13,987.51 / 53.71% / FINAL), the A6 consistency checks, flags, collections tie-out, decision support, conversions, RBAC and centre scoping, PII exclusion, versioned exports, audit logging and the failure modes (grant lost, refresh failed).

## Security notes

- Read-only DB connection; credentials only in environment/SSM; nothing secret is sent to the browser.
- No patient names, phone numbers, DOB, addresses, PAN, policy or member numbers are selected or shown. Mobile numbers are compared inside SQL for conversion matching and are never returned.
- `pii_config` is never read.
- Cookie sessions (HttpOnly, SameSite=Strict, Secure in production), CSRF header on writes, login lockout, idle and absolute expiry.
- Every patient view, export, settings change and conversion decision is written to the audit log.
- Only the reporting period is kept in the browser's `sessionStorage`; no patient data is stored in the browser.

## Deployment

`docker-compose.yml` follows the docker-deployments pattern: only the UI port is published, the API is internal, and secrets come from SSM. It has **not** been deployed; adding it to docker-deployments needs approval. `APP_ENV=production` refuses the demo source and demo accounts. Set `BOOTSTRAP_ADMIN_PASSWORD` for the first start.

## API

Interactive OpenAPI docs are at `/api/docs` when `APP_ENV` is not production. Main routes:

- `/api/auth/*`
- `/api/patients/search`, `/api/patients/{mr}`
- `/api/dashboard`, `/api/cases/{discharged|loss}`, `/api/onbed`
- `/api/collections`, `/api/credit`, `/api/referrals`, `/api/flags`
- `/api/reconciliation`, `/api/conversions`
- `/api/exports/*`
- `/api/settings`, `/api/users`, `/api/audit`
- `/api/system/status`
