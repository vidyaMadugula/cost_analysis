import { useState } from "react";
import { Link } from "react-router-dom";
import { api, download } from "../api";
import { Icon } from "../components/icons";
import { FilterBar, can, useAuth, usePeriod } from "../components/Layout";
import { Card, DataTable, ErrorState, Loading, Tabs, useAsync } from "../components/ui";
import { dt, humanize, inr, num } from "../format";

const REPORTS = [
  ["A", "Individual patient profitability", "One P&L per IP visit with patient total – Patient P&L → Export PDF", "/patients"],
  ["B", "Daily discharged cases", "Choose a single day as the period → Discharged Cases or the workbook below", "/discharged"],
  ["C", "Currently admitted patients", "Interim P&Ls for open IP visits", "/onbed"],
  ["D", "Loss-making cases", "Fully loaded margin below zero", "/loss"],
  ["E", "Centre-wise profitability", "Overview dashboard – centre table / workbook Summary", "/"],
  ["F", "Department-wise profitability", "Overview dashboard – department chart / workbook Summary", "/"],
  ["G", "Payer-wise", "Cash, Govt, Insurance, Corporate, Other", "/"],
  ["H", "Collections and outstanding", "Receipts, sponsor collections and AR ageing", "/collections"],
  ["I", "Referral cost", "Actual, approved, pending and group-level", "/referrals"],
  ["J", "Financial exceptions", "All flags with severity and amounts", "/flags"],
  ["K", "On-bed watchlist", "Loss, daily loss, deposit, pre-auth, cash and claim watch", "/onbed"],
  ["L", "Stale admissions", "Open visits admitted > 60 days ago", "/onbed"],
];

export default function Reports() {
  const { user } = useAuth();
  const [tab, setTab] = useState("exports");
  const tabs = [{ key: "exports", label: "Exports" }];
  if (can(user, "reconciliation")) tabs.push({ key: "recon", label: "Reconciliation" });
  if (can(user, "conversions")) tabs.push({ key: "conv", label: "Cash → credit conversions" });
  return (
    <>
      <Card flush><Tabs tabs={tabs} value={tab} onChange={setTab} /></Card>
      {tab === "exports" && <Exports />}
      {tab === "recon" && <Recon />}
      {tab === "conv" && <Conversions />}
    </>
  );
}

function Exports() {
  const { from, to } = usePeriod();
  const { user } = useAuth();
  const [state, setState] = useState({});
  const [mr, setMr] = useState("");
  const list = useAsync(() => (can(user, "export") ? api("/api/exports") : Promise.resolve([])), [state.done]);
  const run = async (key, path, body) => {
    setState({ busy: key });
    try { const r = await api(path, { method: "POST", body }); download(r.filename); setState({ done: r.filename }); }
    catch (e) { setState({ error: e }); }
  };
  return (
    <>
      <FilterBar />
      {can(user, "export") ? (
        <div className="grid g3">
          <Card title="Discharged cases workbook" sub="Excel">
            <p className="small muted">Summary · Case_PnL · Loss_Cases · Flags · Referrals · Notes · Tie_Out, for {dt(from)} – {dt(to)}. Arial 10, navy headers, blue inputs, black formulas, SUMIFS summaries.</p>
            <button className="btn primary" disabled={!!state.busy} onClick={() => run("d", "/api/exports/discharged", { from, to })}><Icon name="download" />{state.busy === "d" ? "Building…" : "Generate"}</button>
          </Card>
          <Card title="On-bed workbook" sub="Excel">
            <p className="small muted">Summary · OnBed_PnL · Watchlist · Check_Stale · Notes · Tie_Out, as at the latest refresh.</p>
            <button className="btn primary" disabled={!!state.busy} onClick={() => run("o", "/api/exports/onbed")}><Icon name="download" />{state.busy === "o" ? "Building…" : "Generate"}</button>
          </Card>
          <Card title="Patient P&L" sub="PDF">
            <div className="row">
              <input className="input" placeholder="MR number" value={mr} onChange={(e) => setMr(e.target.value)} maxLength={30} />
              <button className="btn primary" disabled={!!state.busy || !mr.trim()} onClick={() => run("p", `/api/exports/patient/${encodeURIComponent(mr.trim())}`)}>
                <Icon name="download" />{state.busy === "p" ? "Building…" : "Generate"}</button>
            </div>
          </Card>
        </div>
      ) : <div className="alert info">Your role can view reports but not export them.</div>}
      {state.error && <div className="alert bad">{state.error.message} {state.error.action}</div>}
      {state.done && <div className="alert good">Generated {state.done}. Every export is a new version – earlier versions are kept.</div>}
      <Card title="Report catalogue" flush>
        <table className="tbl"><tbody>
          {REPORTS.map(([k, t, d, href]) => <tr key={k}><td style={{ width: 30 }}><b>{k}</b></td><td><Link to={href}>{t}</Link></td><td className="muted">{d}</td></tr>)}
        </tbody></table>
      </Card>
      {can(user, "export") && (
        <Card title="Export history" sub="versioned – never overwritten" flush>
          {list.loading ? <Loading /> : (
            <DataTable rows={list.data || []} columns={[
              { key: "created_at", label: "Created", render: (r) => dt(r.created_at, true) }, { key: "filename", label: "File" },
              { key: "version", label: "Version", num: true }, { key: "created_by", label: "By" },
              { key: "size", label: "Size", num: true, render: (r) => `${num(r.size / 1024)} KB` },
              { key: "dl", label: "", sort: false, render: (r) => <button className="btn sm" onClick={() => download(r.filename)}><Icon name="download" />Download</button> },
            ]} />
          )}
        </Card>
      )}
    </>
  );
}

function Recon() {
  const { from, to } = usePeriod();
  const { data, loading, error, reload } = useAsync(() => api("/api/reconciliation", { params: { from, to } }), [from, to]);
  return (
    <>
      <FilterBar />
      {error && <Card><ErrorState error={error} onRetry={reload} /></Card>}
      {loading && !data && <Card><Loading /></Card>}
      {data && (
        <>
          <div className={`alert ${data.all_ok ? "good" : "bad"}`}>{data.all_ok ? "✓ All batch tie-outs within ₹1." : "✗ One or more tie-outs failed – results needing review are labelled, never hidden."} {data.note}</div>
          <Card title="Batch tie-out" sub={`${dt(data.period.from)} – ${dt(data.period.to)}`} flush>
            <table className="tbl">
              <thead><tr><th>Measure</th><th className="num">Engine (sum of visit P&Ls)</th><th className="num">Independent SQL total</th><th className="num">Difference</th><th>Status</th></tr></thead>
              <tbody>{data.checks.map((c) => (
                <tr key={c.measure}><td>{humanize(c.measure)}</td>
                  <td className="num">{c.measure === "visits" ? num(c.engine) : inr(c.engine, { decimals: true })}</td>
                  <td className="num">{c.measure === "visits" ? num(c.sql) : inr(c.sql, { decimals: true })}</td>
                  <td className="num">{inr(c.difference, { decimals: true })}</td>
                  <td>{c.ok ? <span className="badge b-good">✓ OK</span> : <span className="badge b-bad">✗ Check</span>}</td></tr>
              ))}</tbody>
            </table>
          </Card>
          <Card title="Visits requiring review" sub={`${data.visits_requiring_review.length}`} flush>
            <DataTable rows={data.visits_requiring_review} empty="Every visit passed its per-visit checks." columns={[
              { key: "mr_no", label: "MR" }, { key: "visit_id", label: "Visit" }, { key: "failed", label: "Failed checks", render: (r) => r.failed.join("; ") },
            ]} />
          </Card>
        </>
      )}
    </>
  );
}

function Conversions() {
  const { from, to } = usePeriod();
  const { data, loading, error, reload } = useAsync(() => api("/api/conversions", { params: { from, to } }), [from, to]);
  const [msg, setMsg] = useState(null);
  const decide = async (c, decision) => {
    const note = window.prompt(`${decision === "confirmed" ? "Confirm" : "Reject"} merge of ${c.cash_visit_id} into ${c.credit_visit_id}? Optional note:`, "");
    if (note === null) return;
    try { await api("/api/conversions/decision", { method: "POST", body: { cash_visit_id: c.cash_visit_id, credit_visit_id: c.credit_visit_id, decision, note } }); setMsg(`Saved: ${decision}`); reload(); }
    catch (e) { setMsg(e.message); }
  };
  return (
    <>
      <FilterBar />
      {error && <Card><ErrorState error={error} onRetry={reload} /></Card>}
      {loading && !data && <Card><Loading /></Card>}
      {data && (
        <Card title="Cash → credit conversion matches" sub="by credit admission date in the period">
          <div className="alert info" style={{ marginBottom: 10 }}>{data.rule} The mobile number is compared inside the database and is never shown.</div>
          {msg && <div className="alert good" style={{ marginBottom: 10 }}>{msg}</div>}
          <DataTable rows={data.candidates} empty="No conversion matches in this period." columns={[
            { key: "cash_mr", label: "Cash MR" }, { key: "cash_visit_id", label: "Cash visit" }, { key: "cash_centre", label: "Cash centre" },
            { key: "credit_mr", label: "Credit MR" }, { key: "credit_visit_id", label: "Credit visit" }, { key: "credit_centre", label: "Credit centre" },
            { key: "gender_match", label: "Gender", render: (r) => r.gender_match === null ? "unknown" : r.gender_match ? "✓" : "✗" },
            { key: "age_diff", label: "Age diff", num: true, render: (r) => r.age_diff ?? "unknown" },
            { key: "confidence", label: "Confidence", render: (r) => <span className={`badge ${r.confidence === "strong" ? "b-good" : "b-warn"}`}>{r.confidence}</span> },
            { key: "status", label: "Status", render: (r) => <>{r.status}{r.decided_by && <div className="xs faint">by {r.decided_by}</div>}</> },
            { key: "act", label: "", sort: false, render: (r) => (
              <div className="row">
                {r.status !== "confirmed" && r.status !== "auto-merged" && <button className="btn sm" onClick={() => decide(r, "confirmed")}>Confirm</button>}
                {r.status !== "rejected" && <button className="btn sm" onClick={() => decide(r, "rejected")}>Reject</button>}
              </div>) },
          ]} />
        </Card>
      )}
    </>
  );
}
