import { createContext, useContext, useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api } from "../api";
import { dt, iso } from "../format";
import { Icon } from "./icons";
import { MultiSelect } from "./ui";

export const AuthCtx = createContext(null);
export const useAuth = () => useContext(AuthCtx);
export const can = (user, p) => !!user?.perms?.includes(p);

export const NAV = [
  { to: "/", label: "Overview Dashboard", icon: "home", perm: "dashboard", sub: "Hospital profitability at a glance" },
  { to: "/patients", label: "Patient Search", icon: "search", perm: "patient", sub: "Find a patient by MR, IP visit or bill number" },
  { to: "/patient", label: "Patient P&L", icon: "file", perm: "patient", sub: "Visit-level financial statement", match: "/patients/" },
  { to: "/discharged", label: "Discharged Cases", icon: "out", perm: "batch", sub: "Final P&L per discharged IP visit" },
  { to: "/onbed", label: "On-bed Cases", icon: "bed", perm: "batch", sub: "Interim P&L for patients currently admitted" },
  { to: "/loss", label: "Loss Cases", icon: "down", perm: "batch", sub: "Visits with fully loaded margin below zero" },
  { to: "/collections", label: "Collections", icon: "wallet", perm: "batch", sub: "Cash received, outstanding and AR ageing" },
  { to: "/credit", label: "Credit & Insurance", icon: "shield", perm: "batch", sub: "Sponsor claims, Insider status and deductions" },
  { to: "/referrals", label: "Referrals", icon: "users", perm: "batch", sub: "Actual, approved, pending and group-level referral cost" },
  { to: "/flags", label: "Financial Flags", icon: "flag", perm: "batch", sub: "Exceptions management should investigate" },
  { to: "/reports", label: "Reports", icon: "chart", perm: "batch", sub: "Excel / PDF exports, reconciliation and conversions" },
  { to: "/settings", label: "Settings & Audit", icon: "gear", perm: null, sub: "Targets, data health, users and audit history" },
];

export function Shell({ children }) {
  const { user, demo, logout } = useAuth();
  const loc = useLocation();
  const cur = NAV.find((n) => (n.match && loc.pathname.startsWith(n.match)) || n.to === loc.pathname) || NAV[0];
  const [fresh, setFresh] = useState(null);
  useEffect(() => {
    const load = () => api("/api/system/status").then(setFresh).catch(() => setFresh({ status: "ERROR" }));
    load();
    const t = setInterval(load, 5 * 60 * 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <div className="brand-mark"><Icon name="heart" size={20} /></div>
          <div><b>Wellness<br />Hospitals</b><small>Finance Hub · Case Costing</small></div>
        </div>
        <div className="nav-label">Cost analysis</div>
        <nav className="nav">
          {NAV.filter((n) => !n.perm || can(user, n.perm)).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/" || n.to === "/patients"}
              className={({ isActive }) => (isActive || (n.match && loc.pathname.startsWith(n.match)) ? "active" : "")}>
              <Icon name={n.icon} />{n.label}
            </NavLink>
          ))}
        </nav>
        <div className="side-foot">
          <div style={{ color: "#fff", fontWeight: 600 }}>{user.name || user.username}</div>
          <div className="xs" style={{ color: "#aaa6dd" }}>{user.role_label}{user.centres?.length ? ` · ${user.centres.join(", ")}` : ""}</div>
          <button onClick={logout}><Icon name="logout" />Logout</button>
        </div>
      </aside>
      <div className="main">
        {demo && <div className="demo-banner">DEMO DATA – synthetic records for testing and review only. Not hospital data. Connect the read-only prodify_analytics source for live figures.</div>}
        <header className="topbar">
          <div className="page-icon"><Icon name={cur.icon} /></div>
          <div><h1>{cur.label}</h1><div className="sub">{cur.sub}</div></div>
          <div className="right">
            <Freshness f={fresh} />
            <div className="avatar" title={user.username}>{(user.name || user.username)[0].toUpperCase()}</div>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

export function Freshness({ f, inline }) {
  if (!f) return <span className="fresh UNKNOWN"><span className="dot" />Checking data…</span>;
  const label = { FRESH: "Data current", STALE: "Data STALE", ERROR: "Data source error", UNKNOWN: "Refresh time unknown" }[f.status] || f.status;
  const title = [`Bills refreshed: ${dt(f.bills_refreshed_at, true)}`, `Collections refreshed: ${dt(f.collections_refreshed_at, true)}`,
    `Last successful app sync: ${dt(f.last_successful_sync, true)}`, f.error ? `Error: ${f.error}` : "",
    ...(f.grants_needed || []).map((g) => `Needs: ${g}`)].filter(Boolean).join("\n");
  return (
    <span className={`fresh ${f.status}`} title={title}>
      <span className="dot" />{label}{!inline && <> · bills {dt(f.bills_refreshed_at, true)}</>}
    </span>
  );
}

/** Refresh-timestamp strip shown on dashboards and P&L screens. */
export function FreshStrip({ f, source }) {
  if (!f) return null;
  return (
    <div className={`alert ${f.status === "FRESH" ? "info" : "bad"}`} style={{ alignItems: "center" }}>
      <Icon name="refresh" />
      <span>
        <b>{f.status === "FRESH" ? "Data as of" : f.status === "STALE" ? "STALE DATA – not live. Last refresh" : "Refresh status unknown"}</b>{" "}
        bills {dt(f.bills_refreshed_at, true)} · collections {dt(f.collections_refreshed_at, true)} ·
        last app sync {dt(f.last_successful_sync, true)}{f.last_sync_status === "FAILED" ? " · LAST SYNC FAILED" : ""}
        {source && <> · source <span className="src">{source}</span></>}
        {f.status === "STALE" && <> · HIMS refreshes hourly; data older than {f.stale_after_hours} h is flagged.</>}
      </span>
    </div>
  );
}

/* ---------- period + filters (period shared across pages) ---------- */
export const PeriodCtx = createContext(null);
export const usePeriod = () => useContext(PeriodCtx);

export function defaultPeriod() {
  const t = new Date();
  const y = new Date(t); y.setDate(t.getDate() - 1);
  const first = new Date(y.getFullYear(), y.getMonth() - 1, 1);
  const last = new Date(y.getFullYear(), y.getMonth(), 0);
  return { from: iso(first), to: iso(last), label: "Last month" };
}

function presets() {
  const t = new Date();
  const y = new Date(t); y.setDate(t.getDate() - 1);
  const mStart = new Date(y.getFullYear(), y.getMonth(), 1);
  const lmStart = new Date(y.getFullYear(), y.getMonth() - 1, 1);
  const lmEnd = new Date(y.getFullYear(), y.getMonth(), 0);
  const d30 = new Date(y); d30.setDate(y.getDate() - 29);
  const q = new Date(y); q.setDate(y.getDate() - 89);
  return [
    { label: "Yesterday", from: iso(y), to: iso(y) },
    { label: "Month to date", from: iso(mStart), to: iso(y) },
    { label: "Last month", from: iso(lmStart), to: iso(lmEnd) },
    { label: "Last 30 days", from: iso(d30), to: iso(y) },
    { label: "Last 90 days", from: iso(q), to: iso(y) },
  ];
}

export function FilterBar({ options = {}, filters, setFilters, keys = ["centre", "department", "payer_category", "case_type", "result"], period = true, children }) {
  const { from, to, setPeriod, label } = usePeriod();
  const labels = { centre: "Centre", department: "Department", doctor: "Doctor", payer_category: "Payer", sponsor: "Sponsor",
    case_type: "Case type", classification: "Final/Interim", result: "Profit/Loss", rag: "RAG" };
  return (
    <div className="card filterbar">
      {period && (
        <>
          <Icon name="calendar" />
          <select className="input" value={label} onChange={(e) => {
            const p = presets().find((x) => x.label === e.target.value);
            if (p) setPeriod(p);
          }}>
            {presets().map((p) => <option key={p.label}>{p.label}</option>)}
            <option value="Custom">Custom</option>
          </select>
          <input className="input" type="date" value={from} max={to} onChange={(e) => setPeriod({ from: e.target.value, to, label: "Custom" })} />
          <span className="faint">to</span>
          <input className="input" type="date" value={to} min={from} onChange={(e) => setPeriod({ from, to: e.target.value, label: "Custom" })} />
          <span className="xs faint">by discharge date</span>
        </>
      )}
      {filters && keys.map((k) => (
        <MultiSelect key={k} label={labels[k] || k} options={options[k] || []} value={filters[k] || []}
          onChange={(v) => setFilters({ ...filters, [k]: v })} />
      ))}
      {filters && Object.values(filters).some((v) => v?.length) && <button className="btn sm ghost" onClick={() => setFilters({})}>Clear filters</button>}
      <div className="spacer" />
      {children}
    </div>
  );
}
