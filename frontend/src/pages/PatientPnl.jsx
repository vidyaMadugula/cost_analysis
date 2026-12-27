import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, download } from "../api";
import { C, CompositionBars } from "../components/charts";
import { Icon } from "../components/icons";
import { FreshStrip, can, useAuth } from "../components/Layout";
import { Card, Cls, DataTable, Empty, ErrorState, Est, Kpi, Loading, Money, Pct, Rag, Result, Sev, useAsync } from "../components/ui";
import { dt, humanize, inr, isNum, num, pct } from "../format";

export function PatientPicker() {
  const nav = useNavigate();
  const [mr, setMr] = useState("");
  return (
    <Card title="Open a patient P&L">
      <form className="row" onSubmit={(e) => { e.preventDefault(); mr.trim() && nav(`/patients/${encodeURIComponent(mr.trim().toUpperCase())}`); }}>
        <input className="input" placeholder="MR number" value={mr} onChange={(e) => setMr(e.target.value)} maxLength={30} />
        <button className="btn primary">Open</button>
        <span className="muted small">or use Patient Search for visit and bill numbers.</span>
      </form>
    </Card>
  );
}

export default function PatientPnl() {
  const { mr } = useParams();
  const [sp, setSp] = useSearchParams();
  const { user } = useAuth();
  const { data, loading, error, reload } = useAsync(() => api(`/api/patients/${encodeURIComponent(mr)}`), [mr]);
  const [exporting, setExporting] = useState(false);
  const [expErr, setExpErr] = useState(null);
  if (loading && !data) return <Card><Loading label={`Building P&L for ${mr}…`} /></Card>;
  if (error) return <Card><ErrorState error={error} onRetry={reload} /></Card>;
  const visits = data.visits;
  const sel = visits.find((v) => v.visit_id === sp.get("visit")) || visits[0];
  const exportPdf = async () => {
    setExporting(true); setExpErr(null);
    try { const r = await api(`/api/exports/patient/${encodeURIComponent(data.mr_no)}`, { method: "POST" }); download(r.filename); }
    catch (e) { setExpErr(e); } finally { setExporting(false); }
  };
  return (
    <>
      <div className="row">
        <h2 style={{ fontSize: 18 }}>MR {data.mr_no}</h2>
        <span className="muted small">{visits.length} IP visit(s) · {data.op_memo.length} OP visit(s)</span>
        <div className="spacer" />
        {can(user, "export") && <button className="btn" onClick={exportPdf} disabled={exporting}><Icon name="download" />{exporting ? "Generating…" : "Export PDF"}</button>}
      </div>
      {expErr && <div className="alert bad">{expErr.message}</div>}
      <FreshStrip f={data.freshness} source={data.source_table} />
      {data.notes.map((n) => <div key={n} className="alert warn"><Icon name="alert" />{n}</div>)}
      {data.merged_into.map((m) => (
        <div key={m.cash_visit_id} className="alert info"><Icon name="link" />
          Cash visit {m.cash_visit_id} is linked to credit episode {m.credit_visit_id} (MR {m.credit_mr}) as a cash→credit conversion
          ({m.confidence}, {m.review_status}). {m.review_status === "auto" || m.review_status === "confirmed"
            ? "Its costs and cash paid are counted inside that credit episode, not here, to avoid double counting." : "Pending review – not merged."}
        </div>
      ))}
      {visits.length === 0 ? <Card><Empty title="No IP visit with costing data for this MR.">{data.op_memo.length ? "Only OP visits found (see memo below)." : ""}</Empty></Card> : (
        <>
          {visits.length > 1 && (
            <Card title="IP visits" sub="each visit has its own P&L – visits are never combined">
              <div className="visit-tabs">
                {visits.map((v) => (
                  <button key={v.visit_id} className={`visit-tab ${v.visit_id === sel.visit_id ? "on" : ""}`} onClick={() => setSp({ visit: v.visit_id })}>
                    <b>{v.visit_id}</b>
                    <span className="small muted">{v.summary.department} · {dt(v.summary.admitted)} · <Cls v={v.classification} /></span>
                    <div className="small"><Money v={v.margins.fully_loaded} /> ({pct(v.margins.fully_loaded_pct)})</div>
                  </button>
                ))}
              </div>
            </Card>
          )}
          <Visit a={sel} key={sel.visit_id} />
        </>
      )}
      <PatientTotal data={data} />
    </>
  );
}

function Visit({ a }) {
  const s = a.summary;
  const m = a.margins;
  const est = a.estimates;
  return (
    <>
      {/* Section A */}
      <Card title="A · Case summary" right={<><Cls v={a.classification} /><span className={`badge ${a.validation_status === "VALIDATED" ? "b-good" : "b-warn"}`}>
        {a.validation_status === "VALIDATED" ? "✓ Validated" : "⚠ Requires review"}</span><Result v={m.fully_loaded} /></>}>
        <div className="grid g3">
          <dl className="kv">
            <dt>MR number</dt><dd>{s.mr_no}</dd><dt>IP visit</dt><dd>{a.visit_id}</dd>
            <dt>Centre</dt><dd>{s.centre}</dd><dt>Hospital firm</dt><dd>{s.firm || <span className="faint">not mapped</span>}</dd>
            <dt>Department</dt><dd>{s.department}</dd>
          </dl>
          <dl className="kv">
            <dt>Admitting doctor</dt><dd>{s.doctor || "–"}</dd><dt>Payer</dt><dd>{s.sponsor} {s.is_credit ? <span className="badge b-info">Credit</span> : <span className="badge b-neutral">Cash</span>}</dd>
            <dt>Case type</dt><dd>{s.case_type || "–"}</dd><dt>Visit status</dt><dd>{s.visit_status || "–"}</dd>
            <dt>Billing status</dt><dd>{s.bill_status} · {s.bills} bill(s)</dd>
          </dl>
          <dl className="kv">
            <dt>Admitted</dt><dd>{dt(s.admitted)}</dd><dt>Discharged</dt><dd>{s.discharged ? dt(s.discharged) : <span className="badge b-warn">Still admitted</span>}</dd>
            <dt>Length of stay</dt><dd>{num(a.bed_day.days)} bed day(s)</dd>
            <dt>P&L type</dt><dd>{a.classification}</dd>
          </dl>
        </div>
        <div className="note" style={{ marginTop: 8 }}>{a.classification_note}</div>
      </Card>

      {/* Section B */}
      <div className="kpis">
        <Kpi tone="lav" icon="rupee" label="Total revenue" value={inr(a.revenue.total)} foot={`Net billed ${inr(a.revenue.net_billed)}`} />
        <Kpi tone="peach" icon="down" label="Total direct cost" value={inr(a.direct.total)} foot={`${pct(m.direct_pct)} of revenue`} />
        <Kpi tone="peach" icon="users" label="Total acquisition cost" value={inr(a.acquisition.total)} foot={`${pct(m.acquisition_pct)} · referral + ambulance`} />
        <Kpi tone="peach" icon="bed" label="Bed-day overhead" value={inr(a.bed_day.total)} foot={`${num(a.bed_day.days)} × ${inr(a.bed_day.rate, { decimals: true })}`} />
        <Kpi tone={m.fully_loaded < 0 ? "pink" : "green"} icon="chart" label={`Fully loaded ${m.fully_loaded < 0 ? "loss" : "profit"}`}
          value={inr(m.fully_loaded)} valueClass={m.fully_loaded < 0 ? "neg" : "pos"} foot={<>Margin <b className={m.fully_loaded < 0 ? "neg" : "pos"}>{pct(m.fully_loaded_pct)}</b></>} />
        <Kpi tone={a.decision.rag === "RED" ? "pink" : a.decision.rag === "GREEN" ? "green" : "peach"} icon="flag" label="Against target"
          value={<Rag v={a.decision.rag} />} foot={`Incl. estimates ${pct(est.fully_loaded_incl_estimates_pct)}`} />
      </div>

      <div className="grid g-2-1">
        <PnlTable a={a} />
        <div className="stack" style={{ gap: 16 }}>
          <Decision a={a} />
          <Card title="Points to note" sub={`${a.flags.length} flag(s)`}>
            {a.flags.length === 0 ? <div className="muted small">No financial flags for this visit.</div> : (
              <div className="stack">{a.flags.map((f, i) => <FlagCard key={i} f={f} />)}</div>
            )}
          </Card>
        </div>
      </div>

      <Collections a={a} />
      {a.credit && <Credit a={a} />}
      {a.package && <Package p={a.package} />}
      {a.classification === "INTERIM" && <RunRate a={a} />}
      <div className="grid g2">
        <Revenue a={a} />
        <BedDay a={a} />
      </div>
      <Pharmacy a={a} />
      <Referral a={a} />
      <Reconciliation a={a} />
    </>
  );
}

/* ---------- Section C ---------- */
function PnlTable({ a }) {
  const [open, setOpen] = useState({});
  const est = a.estimates;
  const detailFor = (key) => {
    const d = a.detail;
    if (key === "revenue") return <MiniTable rows={d.bills} cols={[["bill_no", "Bill"], ["bill_type", "Type"], ["status", "Status"], ["gross", "Gross", 1], ["discount", "Discount", 1], ["net", "Net billed", 1], ["copay", "Copay", 1]]} />;
    if (key === "pharmacy" || key === "pharmacy_return") return <MiniTable rows={d.sales} cols={[["bill_no", "Bill"], ["store", "Store"], ["firm", "Firm"], ["category", "Category"], ["net", "Net billed", 1], ["cost", "Cost", 1]]} />;
    if (key === "referral") return <MiniTable rows={a.referral.lines} cols={[["lead", "Lead"], ["role", "Role"], ["status", "Status"], ["proposed", "Proposed", 1], ["approved", "Approved", 1], ["treatment", "Treatment"]]} />;
    if (key.startsWith("bed") || ["doctor_department", "other_doctor", "admin_salaries", "other_indirect", "rental"].includes(key))
      return <div className="small muted">{num(a.bed_day.days)} bed days × daily rate; component per day {inr((a.bed_day.components[key] || a.bed_day.total) / Math.max(1, a.bed_day.days), { decimals: true })}. {a.bed_day.rate_reference}.</div>;
    return null;
  };
  return (
    <Card title="C · Detailed P&L" sub="click a line to see its source records" flush>
      <table className="tbl">
        <thead><tr><th>Financial component</th><th className="num">Amount</th><th className="num">% of revenue</th></tr></thead>
        <tbody>
          {a.lines.map((l) => {
            const cls = l.kind === "result" ? "result" : ["total", "subtotal", "margin"].includes(l.kind) ? "sub" : "indent";
            const d = detailFor(l.key);
            return (
              <Fragment key={l.key}>
                <tr className={`${cls} ${d ? "click" : ""}`} onClick={() => d && setOpen({ ...open, [l.key]: !open[l.key] })} title={l.source}>
                  <td>{d && <span className="faint">{open[l.key] ? "▾ " : "▸ "}</span>}{l.label}</td>
                  <td className="num"><Money v={l.amount} d plain={!["margin", "result"].includes(l.kind)} /></td>
                  <td className="num"><Pct v={l.pct} /></td>
                </tr>
                {open[l.key] && <tr><td colSpan={3} style={{ background: "#fbfaff" }}><div className="src" style={{ marginBottom: 6 }}>Source: {l.source}</div>{d}</td></tr>}
              </Fragment>
            );
          })}
          {est.total !== 0 && (
            <>
              <tr><td colSpan={3} className="xs faint" style={{ paddingTop: 14 }}>ESTIMATES – shown separately, never included in the recorded P&L above</td></tr>
              {est.pending_referral.applies && (
                <tr className="indent"><td>Pending referral estimate <Est /></td><td className="num"><Money v={-est.pending_referral.amount} d /></td>
                  <td className="num"><Pct v={isNum(a.revenue.total) && a.revenue.total ? (-est.pending_referral.amount / a.revenue.total) * 100 : null} /></td></tr>
              )}
              {est.consumables.estimate_applies && (
                <tr className="indent"><td>Missing consumable cost estimate <Est /></td><td className="num"><Money v={-est.consumables.estimated_cost} d /></td>
                  <td className="num"><Pct v={a.revenue.total ? (-est.consumables.estimated_cost / a.revenue.total) * 100 : null} /></td></tr>
              )}
              <tr className="sub"><td>Fully loaded margin incl. estimates <Est>INCL. ESTIMATES</Est></td><td className="num"><Money v={est.fully_loaded_incl_estimates} d /></td>
                <td className="num"><Pct v={est.fully_loaded_incl_estimates_pct} /></td></tr>
            </>
          )}
        </tbody>
      </table>
      <div className="note" style={{ padding: "8px 12px" }}>
        Revenue = Σ bill_amt (already net of discount) + Σ copay_paid_amount{a.revenue.pre_conversion ? " + pre-conversion pay" : ""}. Gross {inr(a.revenue.gross)}, discount {inr(a.revenue.discount)}.
        Excluded by definition: cost_ip, stored cost_total, cost_bd_salary, cost_lab_cost, doctor payouts, approved-referral totals.
      </div>
    </Card>
  );
}

function MiniTable({ rows, cols }) {
  if (!rows?.length) return <div className="small faint">No source records.</div>;
  return (
    <table className="tbl" style={{ fontSize: 12 }}>
      <thead><tr>{cols.map(([k, l, n]) => <th key={k} className={n ? "num" : ""}>{l}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{cols.map(([k, , n]) => <td key={k} className={n ? "num" : ""}>{n ? inr(r[k], { decimals: true }) : (r[k] ?? "–")}</td>)}</tr>)}</tbody>
    </table>
  );
}

function FlagCard({ f, ctx }) {
  return (
    <div className={`flag ${f.severity}`}>
      <h4><Sev v={f.severity} />{f.title}<span className={`badge ${f.status === "confirmed" ? "b-neutral" : "b-warn"}`}>{f.status === "confirmed" ? "Confirmed" : "Requires review"}</span></h4>
      <p>{f.description}</p>
      <p><b>Action:</b> {f.action}</p>
      <div className="meta">
        {isNum(f.amount) && <span>Amount {inr(f.amount)}</span>}{f.component && <span>Affects {f.component}</span>}
        {f.reason && <span>Why: {f.reason}</span>}<span className="src">{f.source}</span>{ctx}
      </div>
    </div>
  );
}
export { FlagCard };

/* ---------- decision support ---------- */
function Decision({ a }) {
  const d = a.decision;
  return (
    <Card title="Discount & pricing decision support" right={<Rag v={d.rag} />}>
      <div className="small">{d.reasons.join(" ")}</div>
      <dl className="kv fit" style={{ marginTop: 10 }}>
        <dt>Max further discount at target</dt><dd>{inr(d.max_further_discount)} <span className="faint small">({d.binding_constraint || "–"})</span></dd>
        <dt>…by margin target</dt><dd>{inr(d.max_discount_by_margin)}</dd>
        <dt>…by ARPOB target</dt><dd>{inr(d.max_discount_by_arpob)}</dd>
        <dt>Cash floor (largest discount before loss after direct + acquisition)</dt><dd>{inr(d.cash_floor_discount)}</dd>
        <dt>ARPOB</dt><dd>{inr(d.metrics.arpob)} <span className="faint small">vs {inr(d.targets.arpob)}</span></dd>
        <dt>Target margin</dt><dd>{d.targets.margin_pct}% <span className="faint small">({d.targets.source})</span></dd>
      </dl>
      <div className="alert warn" style={{ marginTop: 10 }}>
        Decision support only – not an approved discount. Basis: {d.basis}{d.pending_referral_falls_with_discount ? "; the pending referral estimate falls with the discount" : ""}. Targets: {d.targets.status}.
      </div>
    </Card>
  );
}

/* ---------- collections ---------- */
function Collections({ a }) {
  const c = a.collections;
  const cl = c.cash_limit;
  const usage = Math.min(100, (cl.cash_received_episode / cl.limit) * 100);
  return (
    <Card title="Collections & payments" sub="cash actually received – separate from revenue">
      {c.interim_note && <div className="alert warn" style={{ marginBottom: 10 }}>{c.interim_note}</div>}
      <div className="kpis">
        <Kpi label="Total received" value={inr(c.total_received)} foot={`Patient ${inr(c.patient_received)} · sponsor ${inr(c.sponsor_received)}`} tone="peach" />
        <Kpi label="Still due" value={inr(c.still_due)} foot="Σ total_due_amt on visit bills" tone="peach" />
        <Kpi label="Collection %" value={pct(c.collection_pct)} foot={`Deposit coverage ${pct(c.deposit_coverage_pct)}`} />
        <Kpi label="Cash received less total cost so far" value={inr(c.cash_less_total_cost)} valueClass={c.cash_less_total_cost < 0 ? "neg" : "pos"}
          foot={c.cash_less_total_cost < 0 ? "Margin still sitting in the unpaid balance" : "Margin already in hand"} />
      </div>
      <div className="grid g2" style={{ marginTop: 14 }}>
        <div>
          <div className="small muted" style={{ marginBottom: 4 }}>Received by mode</div>
          <CompositionBars data={Object.entries(c.by_mode).filter(([, v]) => v).map(([name, value]) => ({ name, value }))} color={C.s1} total={c.total_received} />
          <div className={`alert ${cl.level === "ok" ? "info" : "bad"}`} style={{ marginTop: 8, display: "block" }}>
            <b>Cash limit (s.269ST)</b> – cash this episode (IP + related OP) <b>{inr(cl.cash_received_episode)}</b> of {inr(cl.limit)};
            headroom <b>{inr(cl.headroom)}</b> (must stay below ₹2 lakh).
            <div className="bar-inline" style={{ margin: "6px 0", height: 8 }}><span style={{ width: `${usage}%`, background: cl.level === "ok" ? C.s1 : C.bad }} /></div>
            {cl.level === "breach" ? "▲ At or above the limit. " : cl.level === "warning" ? "▲ Above ₹1.5 lakh. " : ""}Operational warning only – confirm with the tax team.
          </div>
        </div>
        <div>
          <div className="small muted" style={{ marginBottom: 4 }}>Receipt schedule</div>
          <DataTable rows={c.schedule} pageSize={8} columns={[
            { key: "date", label: "Date", render: (r) => dt(r.date) }, { key: "receipt_no", label: "Receipt" }, { key: "bill_no", label: "Bill" },
            { key: "amount", label: "Amount", num: true, render: (r) => <Money v={r.amount} /> },
            { key: "payment_type", label: "Type" }, { key: "category", label: "Mode", render: (r) => r.mode || r.category },
          ]} />
          <div className={`alert ${c.tie_out.ok ? "good" : "bad"}`} style={{ marginTop: 8 }}>
            {c.tie_out.ok ? "✓" : "⚠"} Tie-out: receipts {inr(c.tie_out.receipts)} vs Σ total_paid {inr(c.tie_out.bills_total_paid)}
            {!c.tie_out.ok && <> – difference {inr(c.tie_out.difference)}</>}. {c.tie_out.note}
          </div>
          {c.duplicates.length > 0 && <div className="alert warn" style={{ marginTop: 6 }}>{c.duplicates.length} duplicate receipt row(s) counted once.</div>}
          {c.parse_errors.length > 0 && <div className="alert bad" style={{ marginTop: 6 }}>{c.parse_errors.length} receipt(s) had unparseable date/amount text.</div>}
        </div>
      </div>
    </Card>
  );
}

/* ---------- credit ---------- */
function Credit({ a }) {
  const c = a.credit;
  const cl = c.claim || {};
  return (
    <Card title="Credit, insurance & sponsor claim" right={c.claims_found ? <span className="badge b-info">Insider claim {cl.claim_id}</span> : <span className="badge b-bad">No Insider claim</span>}>
      <div className="grid g3">
        <dl className="kv">
          <dt>Sponsor</dt><dd>{c.sponsor}</dd><dt>Sponsor claim</dt><dd>{inr(c.claim_amount)}</dd>
          <dt>Sponsor received</dt><dd>{inr(c.sponsor_received)}</dd><dt>Deductions (closed bills)</dt><dd>{inr(c.deduction)}</dd>
          <dt>Outstanding AR</dt><dd className={c.outstanding_ar > 0 ? "neg" : ""}>{inr(c.outstanding_ar)}</dd>
          <dt>Claim ageing</dt><dd>{c.days_since_finalized ?? "–"} days {c.ageing_bucket && <span className="badge b-warn">{c.ageing_bucket}</span>}</dd>
        </dl>
        <dl className="kv">
          <dt>Workflow status</dt><dd>{cl.workflow_state || "–"}</dd>
          <dt>Pre-auth requested</dt><dd>{inr(cl.preauth_requested)}</dd><dt>Pre-auth approved</dt><dd>{inr(cl.preauth_approved)}</dd>
          <dt>Final approval</dt><dd>{inr(cl.final_approval)}</dd><dt>Claim approved</dt><dd>{inr(cl.claim_approved)}</dd>
        </dl>
        <dl className="kv">
          <dt>Amount received</dt><dd>{inr(cl.received)}</dd><dt>TDS</dt><dd>{inr(cl.tds)}</dd>
          <dt>Disallowance</dt><dd>{inr(cl.disallowance)}</dd><dt>Settlement date</dt><dd>{dt(cl.settlement_date)}</dd>
          <dt>Rejection</dt><dd>{cl.rejection_category || "–"}</dd>
        </dl>
      </div>
      {c.warnings.length > 0 && <div className="stack" style={{ marginTop: 10 }}>{c.warnings.map((w) => <div key={w.code} className="alert warn">▲ {w.detail}</div>)}</div>}
    </Card>
  );
}

function Package({ p }) {
  return (
    <Card title="Package economics">
      <div className="kpis">
        <Kpi label="Rate-card value" value={inr(p.rate_card_value)} foot="Σ items before Package Margin line" />
        <Kpi label="Package amount" value={inr(p.package_amount)} foot={`Package Margin line ${inr(p.package_margin_line)}`} />
        <Kpi label="Consumable cost" value={inr(p.consumable_cost)} foot={`${pct(p.consumable_pct_of_package)} of package`} tone={p.consumable_pct_of_package > 50 ? "pink" : ""} />
        <Kpi label="Margin after direct" value={inr(p.margin_after_direct)} valueClass={p.margin_after_direct < 0 ? "neg" : ""} />
        <Kpi label="Margin after acquisition" value={inr(p.margin_after_acquisition)} valueClass={p.margin_after_acquisition < 0 ? "neg" : ""} />
        <Kpi label="Fully loaded" value={inr(p.fully_loaded)} valueClass={p.fully_loaded < 0 ? "neg" : "pos"} />
      </div>
    </Card>
  );
}

function RunRate({ a }) {
  const r = a.run_rate;
  return (
    <Card title="On-bed daily run-rate" sub="interim case">
      <div className="kpis">
        <Kpi label="Daily stay billing" value={inr(r.daily_stay_billing)} foot="bed, ICU, nursing, duty doctor, IP visit ÷ bed days" />
        <Kpi label="Bed-day overhead rate" value={inr(r.bed_day_rate, { decimals: true })} foot="per day" />
        <Kpi label="Daily gap" value={r.loses_each_day ? `−${inr(r.daily_gap)}` : "No daily loss"} valueClass={r.loses_each_day ? "neg" : "pos"}
          foot={r.loses_each_day ? "lost on every additional day" : "stay billing covers overhead"} tone={r.loses_each_day ? "pink" : "green"} />
        <Kpi label="Days until margin reaches zero" value={r.days_to_zero_margin ?? "–"} foot={r.loses_each_day ? "at the current run-rate" : ""} />
      </div>
    </Card>
  );
}

/* ---------- Section D ---------- */
function Revenue({ a }) {
  const heads = useMemo(() => {
    const m = {};
    a.detail.charges.forEach((c) => { m[c.charge_head] = (m[c.charge_head] || 0) + c.net; });
    return Object.entries(m).map(([charge_head, net]) => ({ charge_head, net })).sort((x, y) => y.net - x.net);
  }, [a]);
  const total = heads.reduce((s, h) => s + h.net, 0);
  return (
    <Card title="D · Revenue breakdown" sub="staging.bill_charge – a breakdown of the bills, not extra revenue" flush>
      <DataTable rows={heads} pageSize={12} columns={[
        { key: "charge_head", label: "Charge head" },
        { key: "net", label: "Net billed", num: true, render: (r) => <Money v={r.net} /> },
        { key: "share", label: "Share", num: true, sort: false, render: (r) => pct(total ? (r.net / total) * 100 : null) },
      ]} />
      <div className="note" style={{ padding: "6px 12px 10px" }}>Charge-head total {inr(total)} vs net billed {inr(a.revenue.net_billed)}. Bills: {a.detail.bills.map((b) => b.bill_no).join(", ")}
        {a.detail.cancelled_bills.length > 0 && <> · cancelled & excluded: {a.detail.cancelled_bills.join(", ")}</>}</div>
    </Card>
  );
}

/* ---------- Section G ---------- */
function BedDay({ a }) {
  const b = a.bed_day;
  const labels = { doctor_department: "Department doctor cost", other_doctor: "Other doctor cost", admin_salaries: "Administration salaries", other_indirect: "Other indirect expenses", rental: "Rental expenses" };
  return (
    <Card title="G · Bed-day overhead" sub={`${num(b.days)} days × ${inr(b.rate, { decimals: true })}/day`} flush>
      <table className="tbl">
        <thead><tr><th>Component</th><th className="num">Per day</th><th className="num">Amount</th><th className="num">% of revenue</th></tr></thead>
        <tbody>
          {Object.entries(labels).map(([k, l]) => (
            <tr key={k}><td>{l}</td><td className="num">{inr(b.components[k] / Math.max(1, b.days), { decimals: true })}</td>
              <td className="num">{inr(b.components[k], { decimals: true })}</td><td className="num">{pct(b.component_pct[k])}</td></tr>
          ))}
          <tr className="sub"><td>Total bed-day overhead</td><td className="num">{inr(b.rate, { decimals: true })}</td><td className="num">{inr(b.total, { decimals: true })}</td>
            <td className="num">{pct(a.margins.bed_day_pct)}</td></tr>
        </tbody>
      </table>
      <div className="note" style={{ padding: "8px 12px" }}>
        {b.rate_reference}{b.conversion_leg_days ? ` · includes ${b.conversion_leg_days} day(s) from a merged cash leg` : ""}.
        Cross-checks: components = cost_bed_day_total {b.components_match_stored ? "✓" : "✗"} · days × rate {b.days_x_rate_match ? "✓" : `✗ (${inr(b.days_x_rate_diff, { decimals: true })})`}.
        Short stays absorb a full day of overhead.
      </div>
    </Card>
  );
}

/* ---------- Section E ---------- */
function Pharmacy({ a }) {
  const cons = a.estimates.consumables;
  return (
    <Card title="E · Pharmacy & consumables" sub="staging.sales_item – issues, cost and issuing firm" flush>
      <DataTable rows={a.detail.sales} pageSize={10} columns={[
        { key: "bill_no", label: "Bill" }, { key: "store", label: "Store" },
        { key: "firm", label: "Issuing firm", render: (r) => <>{r.firm || "–"}{r.firm && a.summary.firm && r.firm !== a.summary.firm && r.firm !== "WHCP" && <span className="badge b-warn">Inter-co</span>}</> },
        { key: "category", label: "Item category" }, { key: "lines", label: "Lines", num: true },
        { key: "net", label: "Net billed", num: true, render: (r) => inr(r.net, { decimals: true }) },
        { key: "cost", label: "Cost value", num: true, render: (r) => <Money v={r.cost} d /> },
      ]} empty="No pharmacy issues recorded." />
      {cons.lines.length > 0 && (
        <div style={{ padding: 12 }}>
          <div className="alert warn" style={{ marginBottom: 8 }}>▲ {cons.lines.length} Inventory Item line(s) billed ({inr(cons.uncosted_billed)}) without a costed issue. {cons.estimate_applies ? "Estimated cost is labelled ESTIMATE and is not part of the recorded direct cost." : "Review only – this centre normally issues consumables through pharmacy."}</div>
          <MiniTable rows={cons.lines} cols={[["bill_no", "Bill"], ["item", "Item"], ["qty", "Qty"], ["billed", "Billed", 1], ["estimated_cost", "Estimated cost", 1], ["method", "Method"]]} />
        </div>
      )}
    </Card>
  );
}

/* ---------- Section F ---------- */
function Referral({ a }) {
  const r = a.referral;
  const p = r.pending_estimate;
  return (
    <Card title="F · Referral & ambulance" right={<span className="badge b-primary">{humanize(r.status)}</span>}>
      <div className="kpis">
        <Kpi label="Actual paid (case level)" value={inr(r.case_paid)} foot="deducted in the P&L" />
        <Kpi label="Approved but unpaid" value={inr(r.approved_unpaid)} foot="memo – not deducted" />
        <Kpi label="Pending estimate" value={p.applies ? inr(p.amount) : "–"} foot={p.applies ? `${(p.rate * 100).toFixed(0)}% × ${inr(p.basis)}` : "not applicable"} tone={p.applies ? "peach" : ""} />
        <Kpi label="Group-level incentives removed" value={inr(r.group_level_incentive_removed)} foot="shown once at group level" />
        <Kpi label="Proposed (memo)" value={inr(r.proposed_case)} />
        <Kpi label="Ambulance" value={inr(a.acquisition.ambulance)} foot="cost_amb_amount" />
      </div>
      <div className="note" style={{ margin: "8px 0" }}>{p.reason}</div>
      {r.leads.length > 0 && <div className="small muted">Leads: {r.leads.map((l) => `${l.lead} (${l.workflow_state}${l.created ? `, created ${dt(l.created)}` : ""})`).join("; ")}</div>}
      <div style={{ marginTop: 8 }}>
        <DataTable rows={r.lines} pageSize={10} empty="No referral lines." columns={[
          { key: "lead", label: "Lead" }, { key: "referral_type", label: "Type" }, { key: "role", label: "Referrer" },
          { key: "percentage", label: "%", num: true, render: (x) => x.percentage ?? "–" },
          { key: "proposed", label: "Proposed", num: true, render: (x) => inr(x.proposed) },
          { key: "approved", label: "Approved", num: true, render: (x) => inr(x.approved) },
          { key: "tds", label: "TDS", num: true, render: (x) => inr(x.tds) }, { key: "net_pay", label: "Net paid", num: true, render: (x) => inr(x.net_pay) },
          { key: "workflow_state", label: "Workflow" }, { key: "status", label: "Status", render: (x) => humanize(x.status) },
          { key: "treatment", label: "Treatment", render: (x) => x.treatment === "case" ? "Case" : <span className="badge b-warn">Group level</span> },
          { key: "remarks", label: "Remarks", wrap: true, render: (x) => [x.remarks, x.vp_remarks, x.management_remarks].filter(Boolean).join(" · ") || "–" },
        ]} />
      </div>
    </Card>
  );
}

function Reconciliation({ a }) {
  return (
    <Card title="Validation & reconciliation" right={<span className={`badge ${a.validation_status === "VALIDATED" ? "b-good" : "b-warn"}`}>{a.validation_status}</span>} flush>
      <table className="tbl">
        <thead><tr><th>Check</th><th className="num">Expected</th><th className="num">Actual</th><th className="num">Difference</th><th>Status</th></tr></thead>
        <tbody>
          {a.reconciliation.map((c) => (
            <tr key={c.check}>
              <td>{c.check}{c.note && <div className="xs faint">{c.note}</div>}
                {c.detail && (c.detail.missing_in_cost_table?.length || c.detail.differences?.length) ? <div className="xs neg">Missing in cost table: {c.detail.missing_in_cost_table.join(", ") || "none"} · differences: {c.detail.differences.length}</div> : null}</td>
              <td className="num">{typeof c.expected === "number" && c.check.includes("bills =") ? c.expected : inr(c.expected, { decimals: true })}</td>
              <td className="num">{typeof c.actual === "number" && c.check.includes("bills =") ? c.actual : inr(c.actual, { decimals: true })}</td>
              <td className="num">{inr(c.difference, { decimals: true })}</td>
              <td>{c.ok ? <span className="badge b-good">✓ OK</span> : <span className="badge b-bad">✗ Review</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {a.conversion_legs.length > 0 && (
        <div style={{ padding: 12 }}>
          {a.conversion_legs.map((l) => (
            <div key={l.cash_visit_id} className={`alert ${l.merged ? "info" : "warn"}`}>
              <Icon name="link" /> Cash→credit conversion: cash visit {l.cash_visit_id} (MR {l.cash_mr}) – {l.confidence} match,
              {l.merged ? " merged: its cash paid is added as pre-conversion pay and its costs and stay are included." : ` ${l.review_status}: NOT merged until confirmed (Reports → Conversions).`}
              {" "}Match: same mobile ✓, admission = cash discharge ✓, gender {l.match_detail.gender === null ? "unknown" : l.match_detail.gender ? "✓" : "✗"}, age diff {l.match_detail.age_diff ?? "unknown"}{l.match_detail.cross_centre ? ", cross-centre" : ""}.
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function PatientTotal({ data }) {
  const t = data.patient_total;
  return (
    <div className="grid g-2-1">
      <Card title="OP visits (memo)" sub="no bed-day overheads in the costing model" flush>
        <DataTable rows={data.op_memo} empty="No OP visits." columns={[
          { key: "visit_id", label: "OP visit" }, { key: "centre", label: "Centre" }, { key: "date", label: "Date", render: (r) => dt(r.date) },
          { key: "net_billed", label: "Revenue", num: true, render: (r) => inr(r.net_billed) }, { key: "direct", label: "Direct", num: true, render: (r) => inr(r.direct) },
          { key: "contribution", label: "Contribution", num: true, render: (r) => <Money v={r.contribution} /> },
          { key: "collected", label: "Collected", num: true, render: (r) => inr(r.collected) }, { key: "due", label: "Due", num: true, render: (r) => inr(r.due) },
        ]} />
      </Card>
      <Card title="Patient total" sub={`${t.ip_visits} IP + ${t.op_visits} OP`}>
        <dl className="kv">
          <dt>Revenue</dt><dd>{inr(t.revenue)}</dd><dt>Cost</dt><dd>{inr(t.cost)}</dd>
          <dt>Margin</dt><dd className={t.margin < 0 ? "neg" : "pos"}>{inr(t.margin)}</dd>
          <dt>…IP fully loaded</dt><dd>{inr(t.ip_fully_loaded)}</dd><dt>…OP contribution</dt><dd>{inr(t.op_contribution)}</dd>
          <dt>Collected</dt><dd>{inr(t.collected)}</dd><dt>Due</dt><dd>{inr(t.due)}</dd>
        </dl>
        <div className="note" style={{ marginTop: 8 }}>{t.note}</div>
      </Card>
    </div>
  );
}
