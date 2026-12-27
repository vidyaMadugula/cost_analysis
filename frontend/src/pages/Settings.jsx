import { useEffect, useState } from "react";
import { api } from "../api";
import { can, useAuth } from "../components/Layout";
import { Card, DataTable, ErrorState, Loading, Tabs, useAsync } from "../components/ui";
import { dt } from "../format";

export default function Settings() {
  const { user } = useAuth();
  const tabs = [{ key: "targets", label: "Targets & thresholds" }, { key: "method", label: "Methodology & limitations" }];
  if (can(user, "reconciliation")) tabs.push({ key: "health", label: "Data health" });
  if (can(user, "users")) tabs.push({ key: "users", label: "Users & roles" });
  if (can(user, "audit")) tabs.push({ key: "audit", label: "Audit history" });
  const [tab, setTab] = useState("targets");
  return (
    <>
      <Card flush><Tabs tabs={tabs} value={tab} onChange={setTab} /></Card>
      {tab === "targets" && <Targets />}
      {tab === "method" && <Method />}
      {tab === "health" && <Health />}
      {tab === "users" && <Users />}
      {tab === "audit" && <Audit />}
    </>
  );
}

function Targets() {
  const { data, loading, error, reload } = useAsync(() => api("/api/settings"), []);
  const [form, setForm] = useState(null);
  const [msg, setMsg] = useState(null);
  useEffect(() => {
    if (!data) return;
    const e = data.effective;
    setForm({
      margin: e.targets.group.fully_loaded_margin_pct, arpob: e.targets.group.arpob, status: e.targets.status,
      centres: Object.entries(e.targets.centres || {}).map(([c, v]) => ({ c, m: v.fully_loaded_margin_pct ?? "", a: v.arpob ?? "" })),
      firms: Object.entries(e.centre_firms || {}).map(([c, f]) => ({ c, f })),
      amber: e.amber_band_points, gap: e.referral_proposed_vs_approved_gap, pkg: e.package_consumable_alert_pct,
      ded: e.large_deduction_pct, ar: e.ar_days_alert, dep: e.deposit_coverage_alert_pct,
    });
  }, [data]);
  if (error) return <Card><ErrorState error={error} onRetry={reload} /></Card>;
  if (loading || !form) return <Card><Loading /></Card>;
  const edit = data.can_edit;
  const save = async () => {
    setMsg(null);
    const centres = {};
    form.centres.filter((x) => x.c).forEach((x) => {
      centres[x.c] = {};
      if (x.m !== "") centres[x.c].fully_loaded_margin_pct = Number(x.m);
      if (x.a !== "") centres[x.c].arpob = Number(x.a);
    });
    const firms = {};
    form.firms.filter((x) => x.c && x.f).forEach((x) => { firms[x.c] = x.f.toUpperCase(); });
    try {
      await api("/api/settings", { method: "PUT", body: {
        targets: { group: { fully_loaded_margin_pct: Number(form.margin), arpob: Number(form.arpob) }, centres, status: form.status },
        centre_firms: firms, amber_band_points: Number(form.amber), referral_proposed_vs_approved_gap: Number(form.gap),
        package_consumable_alert_pct: Number(form.pkg), large_deduction_pct: Number(form.ded), ar_days_alert: Number(form.ar),
        deposit_coverage_alert_pct: Number(form.dep),
      } });
      setMsg({ ok: true, t: "Saved and audit-logged. Cached batch results were cleared." });
      reload();
    } catch (e) { setMsg({ ok: false, t: e.message }); }
  };
  const F = (k, label, step = "any") => (
    <label className="f">{label}<input className="input" type="number" step={step} value={form[k]} disabled={!edit} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></label>
  );
  return (
    <div className="grid g2">
      <Card title="Profitability targets" sub="group level, with optional centre overrides">
        <div className="alert warn" style={{ marginBottom: 12 }}>20% fully loaded margin and ₹27,500 ARPOB are placeholders until the CFO confirms them. They are never hard-coded into formulas.</div>
        <div className="grid g2">{F("margin", "Target fully loaded margin %")}{F("arpob", "Target ARPOB (₹ per bed-day)")}</div>
        <label className="f" style={{ marginTop: 10 }}>Status<input className="input" value={form.status} disabled={!edit} onChange={(e) => setForm({ ...form, status: e.target.value })} /></label>
        <h4 style={{ margin: "16px 0 8px" }}>Centre overrides</h4>
        {form.centres.map((x, i) => (
          <div className="row" key={i} style={{ marginBottom: 6 }}>
            <input className="input" placeholder="Centre" value={x.c} disabled={!edit} onChange={(e) => { const c = [...form.centres]; c[i] = { ...x, c: e.target.value }; setForm({ ...form, centres: c }); }} />
            <input className="input" placeholder="Margin %" type="number" value={x.m} disabled={!edit} onChange={(e) => { const c = [...form.centres]; c[i] = { ...x, m: e.target.value }; setForm({ ...form, centres: c }); }} />
            <input className="input" placeholder="ARPOB ₹" type="number" value={x.a} disabled={!edit} onChange={(e) => { const c = [...form.centres]; c[i] = { ...x, a: e.target.value }; setForm({ ...form, centres: c }); }} />
            {edit && <button className="btn sm ghost" onClick={() => setForm({ ...form, centres: form.centres.filter((_, j) => j !== i) })}>Remove</button>}
          </div>
        ))}
        {edit && <button className="btn sm" onClick={() => setForm({ ...form, centres: [...form.centres, { c: "", m: "", a: "" }] })}>+ Add centre override</button>}
      </Card>
      <div className="stack" style={{ gap: 16 }}>
        <Card title="Warning thresholds">
          <div className="grid g2">
            {F("amber", "Amber band (points below target)")}{F("gap", "Referral proposed vs approved gap (fraction)")}
            {F("pkg", "Package consumables alert (% of package)")}{F("ded", "Large deduction (% of claim)")}
            {F("ar", "AR ageing alert (days)", 1)}{F("dep", "Deposit coverage alert (%)")}
          </div>
          <p className="note">Approved formulas (revenue, direct, acquisition, bed-day, 20% pending referral, 40% consumable fallback, ₹2 lakh cash limit) are locked and cannot be edited here.</p>
        </Card>
        <Card title="Hospital firm by centre" sub="used for the inter-company check">
          <div className="alert info" style={{ marginBottom: 8 }}>Only Begumpet = SWHPL and Lalbungalow = SMA are documented. Please confirm the others (data context file §1.1 was not supplied).</div>
          {form.firms.map((x, i) => (
            <div className="row" key={i} style={{ marginBottom: 6 }}>
              <input className="input" placeholder="Centre" value={x.c} disabled={!edit} onChange={(e) => { const f = [...form.firms]; f[i] = { ...x, c: e.target.value }; setForm({ ...form, firms: f }); }} />
              <input className="input" placeholder="Firm code" value={x.f} disabled={!edit} onChange={(e) => { const f = [...form.firms]; f[i] = { ...x, f: e.target.value }; setForm({ ...form, firms: f }); }} />
            </div>
          ))}
          {edit && <button className="btn sm" onClick={() => setForm({ ...form, firms: [...form.firms, { c: "", f: "" }] })}>+ Add centre</button>}
        </Card>
        {edit ? <button className="btn primary" onClick={save}>Save settings</button> : <div className="alert info">Read-only: your role cannot change settings.</div>}
        {msg && <div className={`alert ${msg.ok ? "good" : "bad"}`}>{msg.t}</div>}
        <div className="note">Last changed {dt(data.updated_at, true)} by {data.updated_by || "–"}.</div>
      </div>
    </div>
  );
}

function Method() {
  const { data, loading, error } = useAsync(() => api("/api/methodology"), []);
  if (error) return <Card><ErrorState error={error} /></Card>;
  if (loading) return <Card><Loading /></Card>;
  return (
    <div className="grid g2">
      <Card title="Approved definitions" sub="09-Dec-2026, extended 10–15 Dec">
        <dl className="kv">
          <dt>Unit of analysis</dt><dd>One IP visit (all its bills; cancelled excluded). OP visits shown as memo.</dd>
          <dt>Revenue</dt><dd>Σ bill_amt (net of discount) + Σ copay_paid_amount + pre-conversion pay</dd>
          <dt>Direct cost</dt><dd>cost_pharma + cost_pharma_return + cost_lab + cost_radiology + cost_blood</dd>
          <dt>Acquisition</dt><dd>cost_total_referral_paid_amount (less target incentives) + cost_amb_amount</dd>
          <dt>Bed-day overhead</dt><dd>dept doctors + other doctors + admin salaries + other indirect + rental = days × discharge-month rate</dd>
          <dt>Fully loaded</dt><dd>Revenue − direct − acquisition − bed-day; % on revenue (N/A when revenue is zero)</dd>
          <dt>Never used</dt><dd>cost_ip, stored cost_total, cost_bd_salary, cost_lab_cost, cost_doctor_payout_*, cost_total_approved_referral_amount, cost_total_referral_count</dd>
          <dt>Pending referral</dt><dd>{(data.rules.pending_referral.rate * 100).toFixed(0)}% × (revenue − pharmacy billed) – estimate, kept separate</dd>
          <dt>Interim vs final</dt><dd>Interim when the primary IP bill is Open and there is no discharge date</dd>
          <dt>ARPOB</dt><dd>Revenue ÷ bed-days (minimum 1 per visit)</dd>
        </dl>
      </Card>
      <Card title="Known limitations">
        <ol className="small" style={{ paddingLeft: 18, margin: 0 }}>{data.limitations.map((l) => <li key={l} style={{ marginBottom: 6 }}>{l}</li>)}</ol>
      </Card>
    </div>
  );
}

function Health() {
  const { data, loading, error, reload } = useAsync(() => api("/api/system/schema"), []);
  if (error) return <Card><ErrorState error={error} onRetry={reload} /></Card>;
  if (loading) return <Card><Loading /></Card>;
  const s = data.status;
  return (
    <>
      <Card title="Source & freshness">
        <dl className="kv">
          <dt>Source</dt><dd>{s.database} {s.demo && <span className="badge b-warn">DEMO</span>}</dd>
          <dt>Status</dt><dd>{s.status}{s.error ? ` – ${s.error}` : ""}</dd>
          <dt>Bills refreshed</dt><dd>{dt(s.bills_refreshed_at, true)}</dd><dt>Collections refreshed</dt><dd>{dt(s.collections_refreshed_at, true)}</dd>
          <dt>Last successful app sync</dt><dd>{dt(s.last_successful_sync, true)}</dd><dt>Last sync</dt><dd>{s.last_sync_status || "–"} {s.last_sync_detail || ""}</dd>
        </dl>
        {s.grants_needed?.length > 0 && <div className="alert bad" style={{ marginTop: 10, display: "block" }}><b>Permissions missing.</b> Ask the CFO/DBA to run:{s.grants_needed.map((g) => <div key={g}><code>{g}</code></div>)}</div>}
      </Card>
      <Card title="Table access" flush>
        <DataTable rows={Object.entries(s.access || {}).map(([t, ok]) => ({ t, ok }))} pageSize={20} columns={[
          { key: "t", label: "Table / view" }, { key: "ok", label: "SELECT", render: (r) => r.ok ? <span className="badge b-good">✓ granted</span> : <span className="badge b-bad">✗ missing</span> },
        ]} />
      </Card>
      <Card title="Schema verification – required columns" flush>
        <DataTable rows={data.schema.required} pageSize={20} columns={[
          { key: "table", label: "Table" }, { key: "exists", label: "Exists", render: (r) => r.exists ? "✓" : <span className="neg">✗</span> },
          { key: "checked", label: "Columns checked", num: true },
          { key: "missing", label: "Missing", render: (r) => r.missing.length ? <span className="neg">{r.missing.join(", ")}</span> : "none" },
        ]} />
      </Card>
      <Card title="Columns needing confirmation" sub="named in the documents without an exact source name" flush>
        <DataTable rows={data.schema.optional} pageSize={20} columns={[
          { key: "table", label: "Table" }, { key: "field", label: "Used for" }, { key: "resolved_column", label: "Resolved column", render: (r) => r.resolved_column || "–" },
          { key: "status", label: "Status" }, { key: "candidates", label: "Candidates", render: (r) => r.candidates.join(", ") },
        ]} />
      </Card>
    </>
  );
}

function Users() {
  const { user } = useAuth();
  const { data, loading, error, reload } = useAsync(() => api("/api/users"), []);
  const [nu, setNu] = useState({ username: "", name: "", role: "finance", centres: "", password: "" });
  const [msg, setMsg] = useState(null);
  if (error) return <Card><ErrorState error={error} /></Card>;
  if (loading) return <Card><Loading /></Card>;
  const act = async (fn) => { setMsg(null); try { await fn(); reload(); setMsg({ ok: true, t: "Saved and audit-logged." }); } catch (e) { setMsg({ ok: false, t: e.message }); } };
  return (
    <>
      <Card title="Users" flush>
        <DataTable rows={data.users} columns={[
          { key: "username", label: "Username" }, { key: "name", label: "Name" },
          { key: "role", label: "Role", render: (r) => (
            <select className="input" value={r.role} disabled={r.id === user.id} onChange={(e) => act(() => api(`/api/users/${r.id}`, { method: "PATCH", body: { role: e.target.value } }))}>
              {Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>) },
          { key: "centres", label: "Centre access", render: (r) => r.centres.length ? r.centres.join(", ") : "All centres" },
          { key: "perms", label: "Permissions", render: (r) => <span className="xs">{r.perms.join(", ")}</span> },
          { key: "active", label: "Active", render: (r) => (
            <button className="btn sm" disabled={r.id === user.id} onClick={() => act(() => api(`/api/users/${r.id}`, { method: "PATCH", body: { active: !r.active } }))}>{r.active ? "Deactivate" : "Activate"}</button>) },
        ]} />
      </Card>
      <Card title="Add user">
        <div className="row">
          <input className="input" placeholder="username" value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} />
          <input className="input" placeholder="name" value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} />
          <select className="input" value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>
            {Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          <input className="input" placeholder="centres (comma-separated, blank = all)" value={nu.centres} onChange={(e) => setNu({ ...nu, centres: e.target.value })} />
          <input className="input" type="password" placeholder="initial password (≥10 chars)" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} />
          <button className="btn primary" onClick={() => act(() => api("/api/users", { method: "POST", body: { ...nu, centres: nu.centres.split(",").map((s) => s.trim()).filter(Boolean) } }))}>Create</button>
        </div>
      </Card>
      {msg && <div className={`alert ${msg.ok ? "good" : "bad"}`}>{msg.t}</div>}
    </>
  );
}

function Audit() {
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const { data, loading, error } = useAsync(() => api("/api/audit", { params: { action, page, size: 50 } }), [action, page]);
  const actions = ["", "login", "login_failed", "patient_search", "patient_access", "patient_access_denied", "report_view", "dashboard_view",
    "export_generate", "export_download", "config_change", "permission_change", "conversion_decision", "access_denied", "cache_refresh"];
  return (
    <Card title="Audit history" right={<select className="input" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }}>
      {actions.map((a) => <option key={a} value={a}>{a || "All actions"}</option>)}</select>} flush>
      {error && <ErrorState error={error} />}
      {loading && !data ? <Loading /> : data && (
        <DataTable rows={data.rows} server={{ total: data.total, page, size: 50, onPage: setPage, onSort: () => {} }} columns={[
          { key: "at", label: "When", sort: false, render: (r) => dt(r.at, true) }, { key: "user", label: "User", sort: false }, { key: "role", label: "Role", sort: false },
          { key: "action", label: "Action", sort: false }, { key: "target", label: "Target", sort: false },
          { key: "detail", label: "Detail", sort: false, wrap: true, render: (r) => <span className="src">{r.detail || ""}</span> }, { key: "ip", label: "IP", sort: false },
        ]} />
      )}
    </Card>
  );
}
