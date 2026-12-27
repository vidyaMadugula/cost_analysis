import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { C, CompositionBars, GroupedBars } from "../components/charts";
import { FilterBar, FreshStrip, can, useAuth, usePeriod } from "../components/Layout";
import { Card, DataTable, ErrorState, Est, Kpi, Loading, Money, Pct, useAsync } from "../components/ui";
import { compact, dt, humanize, inr, num, pct } from "../format";

function usePeriodReport(path, filters) {
  const { from, to } = usePeriod();
  return useAsync(() => api(path, { params: { from, to, ...filters } }), [path, from, to, JSON.stringify(filters)]);
}

function Wrap({ r, children, filters, setFilters, keys }) {
  return (
    <>
      <FilterBar options={undefined} filters={filters} setFilters={setFilters} keys={[]} />
      {r.error && <Card><ErrorState error={r.error} onRetry={r.reload} /></Card>}
      {!r.data && r.loading && <Card><Loading /></Card>}
      {r.data && <div className="stack" style={{ gap: 16, opacity: r.loading ? 0.6 : 1 }}>{r.data.freshness && <FreshStrip f={r.data.freshness} />}{children(r.data)}</div>}
    </>
  );
}

const openPatient = (nav, user) => (can(user, "patient") ? (r) => nav(`/patients/${r.mr_no}?visit=${r.visit_id}`) : undefined);

export function Collections() {
  const [filters, setFilters] = useState({});
  const r = usePeriodReport("/api/collections", filters);
  const nav = useNavigate();
  const { user } = useAuth();
  return (
    <Wrap r={r} filters={filters} setFilters={setFilters}>
      {(d) => (
        <>
          <div className="alert info">{d.note}</div>
          <div className="kpis">
            <Kpi tone="lav" label="Revenue (billed)" value={compact(d.totals.revenue)} />
            <Kpi tone="green" label="Collected" value={compact(d.totals.collected)} foot={`${pct(d.totals.collection_pct)} of revenue`} />
            <Kpi tone="peach" label="Patient collections" value={compact(d.totals.patient_received)} />
            <Kpi tone="peach" label="Sponsor collections" value={compact(d.totals.sponsor_received)} />
            <Kpi tone="pink" label="Outstanding (still due)" value={compact(d.totals.due)} />
            <Kpi tone="pink" label="Sponsor AR" value={compact(d.totals.outstanding_ar)} />
            <Kpi tone={d.totals.tie_out_failures ? "pink" : "green"} label="Receipt tie-out failures" value={num(d.totals.tie_out_failures)} foot="receipts ≠ Σ total_paid" />
          </div>
          <div className="grid g3">
            <Card title="Received by mode"><CompositionBars data={d.by_mode.map((m) => ({ name: m.mode, value: m.amount }))} color={C.s1} total={d.totals.collected} /></Card>
            <Card title="Sponsor AR ageing" sub="days since bill finalised">
              <GroupedBars data={d.ar_ageing} cat="bucket" series={[{ key: "amount", label: "Outstanding AR", color: C.s2 }]} height={220} />
            </Card>
            <Card title="Collected vs outstanding" sub="by centre">
              <GroupedBars truncAt={6} data={d.by_centre} series={[{ key: "collected", label: "Collected", color: C.s1 }, { key: "due", label: "Outstanding", color: C.s2 }]} height={220} />
            </Card>
          </div>
          <Card title="Visit collections" flush>
            <DataTable rows={d.rows} onRowClick={openPatient(nav, user)} initialSort={{ key: "due", desc: true }} columns={[
              { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" }, { key: "sponsor", label: "Sponsor" },
              { key: "revenue", label: "Revenue", num: true, render: (x) => inr(x.revenue) },
              { key: "collected", label: "Collected", num: true, render: (x) => inr(x.collected) },
              { key: "sponsor_received", label: "Sponsor rcvd", num: true, render: (x) => inr(x.sponsor_received) },
              { key: "due", label: "Due", num: true, render: (x) => <span className={x.due > 0 ? "neg" : ""}>{inr(x.due)}</span> },
              { key: "collection_pct", label: "Coll. %", num: true, render: (x) => pct(x.collection_pct) },
              { key: "ageing", label: "AR ageing", render: (x) => x.ageing || "–" },
              { key: "cash_less_total_cost", label: "Cash − cost", num: true, render: (x) => <Money v={x.cash_less_total_cost} /> },
              { key: "tie_out_ok", label: "Tie-out", render: (x) => x.tie_out_ok ? <span className="badge b-good">✓</span> : <span className="badge b-bad">✗ {inr(x.tie_out_diff)}</span> },
            ]} />
          </Card>
        </>
      )}
    </Wrap>
  );
}

export function Credit() {
  const [filters, setFilters] = useState({});
  const r = usePeriodReport("/api/credit", filters);
  const nav = useNavigate();
  const { user } = useAuth();
  return (
    <Wrap r={r} filters={filters} setFilters={setFilters}>
      {(d) => (
        <>
          <div className="kpis">
            <Kpi tone="lav" label="Credit visits" value={num(d.totals.visits)} />
            <Kpi tone="lav" label="Sponsor claims" value={compact(d.totals.claim_amount)} />
            <Kpi tone="green" label="Sponsor received" value={compact(d.totals.received)} />
            <Kpi tone="pink" label="Deductions" value={compact(d.totals.deduction)} />
            <Kpi tone="pink" label="Outstanding AR" value={compact(d.totals.outstanding_ar)} />
            <Kpi tone="pink" label="No Insider claim" value={num(d.totals.no_claim)} valueClass={d.totals.no_claim ? "neg" : ""} />
          </div>
          <Card title="Credit warnings" flush>
            <DataTable rows={d.warning_counts} columns={[{ key: "code", label: "Warning", render: (x) => humanize(x.code.replace("CREDIT_", "")) }, { key: "count", label: "Visits", num: true }]} />
          </Card>
          <Card title="Credit & insurance visits" flush>
            <DataTable rows={d.rows} onRowClick={openPatient(nav, user)} initialSort={{ key: "outstanding_ar", desc: true }} columns={[
              { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" }, { key: "sponsor", label: "Sponsor" },
              { key: "claim_id", label: "Claim" }, { key: "claim_state", label: "Status", render: (x) => x.claim_state === "NO CLAIM" ? <span className="badge b-bad">No claim</span> : x.claim_state },
              { key: "net_billed", label: "Bill", num: true, render: (x) => inr(x.net_billed) },
              { key: "preauth_approved", label: "Pre-auth", num: true, render: (x) => inr(x.preauth_approved) },
              { key: "claim_amount", label: "Claim", num: true, render: (x) => inr(x.claim_amount) },
              { key: "sponsor_received", label: "Received", num: true, render: (x) => inr(x.sponsor_received) },
              { key: "deduction", label: "Deduction", num: true, render: (x) => inr(x.deduction) },
              { key: "outstanding_ar", label: "AR", num: true, render: (x) => inr(x.outstanding_ar) },
              { key: "days", label: "Days", num: true }, { key: "ageing", label: "Bucket" },
              { key: "settlement_date", label: "Settled", render: (x) => dt(x.settlement_date) },
              { key: "fully_loaded_pct", label: "FL %", num: true, render: (x) => <Pct v={x.fully_loaded_pct} /> },
              { key: "warnings", label: "Warnings", sort: false, render: (x) => x.warnings.map((w) => humanize(w.replace("CREDIT_", ""))).join(", ") || "–" },
            ]} />
          </Card>
        </>
      )}
    </Wrap>
  );
}

export function Referrals() {
  const [filters, setFilters] = useState({});
  const r = usePeriodReport("/api/referrals", filters);
  const nav = useNavigate();
  const { user } = useAuth();
  return (
    <Wrap r={r} filters={filters} setFilters={setFilters}>
      {(d) => (
        <>
          <div className="alert info">{d.note}</div>
          <div className="kpis">
            <Kpi tone="lav" label="Actual paid (case level)" value={compact(d.totals.actual_paid)} foot="deducted in P&Ls" />
            <Kpi tone="peach" label="Approved but unpaid" value={compact(d.totals.approved_unpaid)} foot="memo" />
            <Kpi tone="peach" label={<>Pending estimates <Est /></>} value={compact(d.totals.pending_estimate)} foot="20% × (revenue − pharmacy billed)" />
            <Kpi tone="pink" label="Group-level target incentives" value={compact(d.totals.group_level)} foot="not charged to cases" />
            <Kpi label="Proposed (memo)" value={compact(d.totals.proposed)} />
          </div>
          <Card title="Visits with referral activity" flush>
            <DataTable rows={d.visits} onRowClick={openPatient(nav, user)} initialSort={{ key: "actual_paid", desc: true }} columns={[
              { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" }, { key: "department", label: "Department" },
              { key: "case_type", label: "Case type" }, { key: "status", label: "Status", render: (x) => humanize(x.status) },
              { key: "revenue", label: "Revenue", num: true, render: (x) => inr(x.revenue) },
              { key: "actual_paid", label: "Paid", num: true, render: (x) => inr(x.actual_paid) },
              { key: "referral_pct", label: "% rev", num: true, render: (x) => pct(x.referral_pct) },
              { key: "approved_unpaid", label: "Approved unpaid", num: true, render: (x) => inr(x.approved_unpaid) },
              { key: "pending_estimate", label: "Pending est.", num: true, render: (x) => x.pending_estimate ? <>{inr(x.pending_estimate)} <Est>EST</Est></> : "–" },
              { key: "fully_loaded", label: "Fully loaded", num: true, render: (x) => <Money v={x.fully_loaded} /> },
              { key: "anomalies", label: "Anomalies", wrap: true, sort: false, render: (x) => x.anomalies.map((a) => humanize(a.replace("REF_", ""))).join(", ") || "–" },
            ]} />
          </Card>
          <Card title="Group-level target incentives" sub="moved out of individual cases" flush>
            <DataTable rows={d.group_level_incentives} empty="No target-incentive lines in this period." columns={[
              { key: "lead", label: "Lead" }, { key: "visit_id", label: "Visit" }, { key: "centre", label: "Centre" },
              { key: "approved", label: "Approved", num: true, render: (x) => inr(x.approved) },
              { key: "remarks", label: "Remarks", wrap: true, render: (x) => [x.remarks, x.vp_remarks].filter(Boolean).join(" · ") },
            ]} />
          </Card>
          <Card title="Referral lines (case level)" flush>
            <DataTable rows={d.lines} columns={[
              { key: "lead", label: "Lead" }, { key: "visit_id", label: "Visit" }, { key: "referral_type", label: "Type" }, { key: "role", label: "Referrer" },
              { key: "percentage", label: "%", num: true }, { key: "proposed", label: "Proposed", num: true, render: (x) => inr(x.proposed) },
              { key: "approved", label: "Approved", num: true, render: (x) => inr(x.approved) }, { key: "tds", label: "TDS", num: true, render: (x) => inr(x.tds) },
              { key: "net_pay", label: "Net paid", num: true, render: (x) => inr(x.net_pay) }, { key: "workflow_state", label: "Workflow" },
              { key: "remarks", label: "Remarks", wrap: true, render: (x) => [x.remarks, x.vp_remarks, x.management_remarks].filter(Boolean).join(" · ") || "–" },
            ]} />
          </Card>
        </>
      )}
    </Wrap>
  );
}
