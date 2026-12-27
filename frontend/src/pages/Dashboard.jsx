import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { C, CompositionBars, GroupedBars, MarginBars, SplitBar, TrendLines } from "../components/charts";
import { FilterBar, FreshStrip, can, useAuth, usePeriod } from "../components/Layout";
import { Card, DataTable, Empty, ErrorState, Kpi, Loading, Money, Pct, useAsync } from "../components/ui";
import { compact, dt, humanize, inr, lakhs, num, pct } from "../format";

export default function Dashboard() {
  const { from, to } = usePeriod();
  const { user } = useAuth();
  const nav = useNavigate();
  const [filters, setFilters] = useState({});
  const { data: d, loading, error, reload } = useAsync(() => api("/api/dashboard", { params: { from, to, ...filters } }), [from, to, JSON.stringify(filters)]);
  const go = (path, params = {}) => nav(`${path}?${new URLSearchParams(params)}`);
  const patientOk = can(user, "patient");
  const batchOk = can(user, "batch");

  return (
    <>
      <FilterBar options={d?.filter_options} filters={filters} setFilters={setFilters}
        keys={["centre", "department", "doctor", "payer_category", "sponsor", "case_type", "result", "rag"]}>
        <button className="btn sm" onClick={async () => { await api("/api/refresh", { method: "POST" }).catch(() => {}); reload(); }}>Refresh</button>
      </FilterBar>
      {error && <Card><ErrorState error={error} onRetry={reload} /></Card>}
      {loading && !d && <Card><Loading label="Calculating visit-level P&Ls for the period…" /></Card>}
      {d && <Body d={d} go={go} nav={nav} patientOk={patientOk} batchOk={batchOk} loading={loading} />}
    </>
  );
}

function Body({ d, go, nav, patientOk, batchOk, loading }) {
  const k = d.kpis;
  if (!k.cases) return <Card><Empty title="No discharged IP visits match this period and filters." /></Card>;
  const centres = d.by_centre.map((g) => ({ ...g, total_cost: g.total_cost }));
  const toCases = batchOk ? (p) => go("/discharged", p) : undefined;
  return (
    <div className="stack" style={{ gap: 16, opacity: loading ? 0.6 : 1 }}>
      <FreshStrip f={d.freshness} />
      <div className="muted small">
        Period: <b>{dt(d.period.from)} – {dt(d.period.to)}</b> · {d.period.basis}. Every figure is the sum of the same visit-level P&Ls
        shown on the Patient P&L screen. Targets are placeholders until the CFO confirms.
      </div>
      <div className="kpis">
        <Kpi tone="lav" icon="file" label="Total IP cases" value={num(k.cases)} foot={`${num(k.profit_cases)} profit · ${num(k.loss_cases)} loss`} onClick={toCases && (() => toCases({}))} />
        <Kpi tone="lav" icon="rupee" label="Total revenue" value={compact(k.revenue)} foot={`Net billed ${compact(k.net_billed)} + copay ${compact(k.copay)}`} />
        <Kpi icon="down" label="Total direct cost" value={compact(k.direct)} foot={`${pct(k.direct_pct)} of revenue`} />
        <Kpi icon="users" label="Total acquisition cost" value={compact(k.acquisition)} foot={`${pct(k.acquisition_pct)} · referral + ambulance`} />
        <Kpi icon="bed" label="Total bed-day overhead" value={compact(k.bed_day)} foot={`${pct(k.bed_day_pct)} of revenue`} />
        <Kpi tone="green" icon="chart" label="Margin after direct cost" value={compact(k.after_direct)} foot={pct(k.after_direct_pct)} valueClass={k.after_direct < 0 ? "neg" : ""} />
        <Kpi tone={k.fully_loaded < 0 ? "pink" : "green"} icon="chart" label="Fully loaded margin" value={compact(k.fully_loaded)}
          foot={`After group-level incentives ${compact(k.fully_loaded - (d.group_level_incentives || 0))}`} valueClass={k.fully_loaded < 0 ? "neg" : "pos"} />
        <Kpi tone={k.fully_loaded_pct < 0 ? "pink" : "green"} icon="chart" label="Fully loaded margin %" value={pct(k.fully_loaded_pct)}
          foot={`Incl. estimates ${pct(d.estimates.fully_loaded_incl_estimates_pct)}`} valueClass={k.fully_loaded_pct < 0 ? "neg" : "pos"} />
        <Kpi tone="green" icon="check" label="Profit-making cases" value={num(k.profit_cases)} foot={`${pct((k.profit_cases / k.cases) * 100, 0)} of cases`} />
        <Kpi tone="pink" icon="alert" label="Loss-making cases" value={num(k.loss_cases)} foot="Click to open the loss-case list"
          valueClass="neg" onClick={batchOk ? () => go("/loss") : undefined} />
        <Kpi tone="peach" icon="wallet" label="Total collections" value={compact(k.collected)} foot="Cash actually received" onClick={batchOk ? () => go("/collections") : undefined} />
        <Kpi tone="peach" icon="wallet" label="Total outstanding" value={compact(k.due)} foot="Σ total_due_amt (staging.bills)" />
        <Kpi tone="peach" icon="wallet" label="Collection %" value={pct(k.collection_pct)} foot="Collected ÷ revenue" />
        <Kpi icon="bed" label="ARPOB (avg revenue / bed-day)" value={inr(k.arpob)} foot={`${num(k.bed_days_arpob)} bed-days (≥1 per visit)`} />
        <Kpi icon="bed" label="Avg bed-day overhead" value={inr(k.avg_bed_day_overhead)} foot="per occupied bed-day" />
      </div>

      <div className="grid g-2-1">
        <Card title="Revenue vs total cost" sub="by centre · click a centre">
          <GroupedBars data={centres} series={[{ key: "revenue", label: "Revenue", color: C.s1 }, { key: "total_cost", label: "Total cost (direct + acquisition + bed-day)", color: C.s2 }]}
            onClick={toCases && ((x) => toCases({ centre: x.group }))} />
        </Card>
        <Card title="Profit vs loss cases" sub={`${num(k.cases)} visits`}>
          <div className="big-number">{pct((k.loss_cases / k.cases) * 100, 0)}<span className="muted small" style={{ fontWeight: 500 }}> loss-making</span></div>
          <div style={{ margin: "12px 0 16px" }}>
            <SplitBar parts={[{ label: "Profit", value: k.profit_cases, color: C.good }, { label: "Loss", value: k.loss_cases, color: C.bad },
              { label: "Break-even", value: k.cases - k.profit_cases - k.loss_cases, color: "#c9c6dd" }]} />
          </div>
          <div className="small muted">Cash vs credit fully loaded</div>
          <MarginBars data={d.cash_vs_credit} height={100} />
        </Card>
      </div>

      <div className="grid g3">
        <Card title="Centre-wise profitability" sub="fully loaded %">
          <MarginBars data={d.by_centre} onClick={toCases && ((x) => toCases({ centre: x.group }))} />
        </Card>
        <Card title="Department-wise profitability" sub="click a department">
          <MarginBars data={d.by_department} onClick={toCases && ((x) => toCases({ department: x.group }))} />
        </Card>
        <Card title="Payer-wise profitability">
          <MarginBars data={d.by_payer} onClick={toCases && ((x) => toCases({ payer_category: x.group }))} />
        </Card>
      </div>

      <div className="grid g3">
        <Card title="Direct cost breakdown" sub={compact(k.direct)}><CompositionBars data={d.direct_breakdown} color={C.s2} total={k.direct} /></Card>
        <Card title="Acquisition cost breakdown" sub={compact(k.acquisition)}><CompositionBars data={d.acquisition_breakdown} color={C.s2} total={k.acquisition} />
          {d.group_level_incentives > 0 && <div className="note" style={{ padding: "0 4px" }}>Group-level target incentives {inr(d.group_level_incentives)} shown separately (not in case cost).</div>}
        </Card>
        <Card title="Bed-day overhead breakdown" sub={compact(k.bed_day)}><CompositionBars data={d.bed_day_breakdown} color={C.s2} total={k.bed_day} /></Card>
      </div>

      <div className="grid g2">
        <Card title="Revenue and total cost over time" sub={`${d.trend[0]?.granularity || ""} · first and last buckets may be partial`}>
          <TrendLines data={d.trend} series={[{ key: "revenue", label: "Revenue", color: C.s1 }, { key: "total_cost", label: "Total cost", color: C.s2 }]} />
        </Card>
        <Card title="Fully loaded margin % over time" sub={d.trend[0]?.granularity}>
          <TrendLines data={d.trend} series={[{ key: "fully_loaded_pct", label: "Fully loaded %", color: C.s1 }]} fmt={(v) => pct(v)} yFmt={(v) => `${v}%`} />
        </Card>
      </div>

      <div className="grid g2">
        <Card title="Collections vs outstanding" sub="by centre">
          <GroupedBars data={d.by_centre} series={[{ key: "collected", label: "Collected", color: C.s1 }, { key: "due", label: "Outstanding", color: C.s2 }]}
            onClick={batchOk ? () => go("/collections") : undefined} />
        </Card>
        <Card title="Loss-making cases by department" sub="count of visits">
          {d.loss_by_department.length ? (
            <GroupedBars data={d.loss_by_department} series={[{ key: "loss_cases", label: "Loss cases", color: C.bad }]} fmt={(v) => num(v)}
              onClick={batchOk ? (x) => go("/loss", { department: x.group }) : undefined} />
          ) : <Empty title="No loss-making cases" />}
        </Card>
      </div>

      <div className="grid g-2-1">
        <Card title="Centre summary" sub="table view · ₹ lakhs" flush>
          <DataTable rows={d.by_centre} onRowClick={toCases && ((r) => toCases({ centre: r.group }))} columns={[
            { key: "group", label: "Centre" }, { key: "cases", label: "Cases", num: true },
            { key: "revenue", label: "Revenue", num: true, render: (r) => lakhs(r.revenue) },
            { key: "direct_pct", label: "Direct %", num: true, render: (r) => pct(r.direct_pct) },
            { key: "acquisition_pct", label: "Acq. %", num: true, render: (r) => pct(r.acquisition_pct) },
            { key: "bed_day_pct", label: "Bed-day %", num: true, render: (r) => pct(r.bed_day_pct) },
            { key: "fully_loaded", label: "Fully loaded", num: true, render: (r) => <span className={r.fully_loaded < 0 ? "neg" : ""}>{lakhs(r.fully_loaded)}</span> },
            { key: "fully_loaded_pct", label: "FL %", num: true, render: (r) => <Pct v={r.fully_loaded_pct} /> },
            { key: "arpob", label: "ARPOB", num: true, render: (r) => inr(r.arpob) },
            { key: "loss_cases", label: "Loss", num: true },
          ]} />
        </Card>
        <Card title="Financial warnings" sub="visits flagged" flush>
          <DataTable rows={d.flag_counts} pageSize={12} onRowClick={batchOk ? (r) => go("/flags", { code: r.code }) : undefined}
            columns={[{ key: "code", label: "Flag", render: (r) => humanize(r.code) }, { key: "count", label: "Visits", num: true }]} />
        </Card>
      </div>

      {patientOk && d.top_losses && (
        <Card title="Largest loss-making cases" sub="click to open the patient P&L" flush>
          <DataTable rows={d.top_losses} onRowClick={(r) => nav(`/patients/${r.mr_no}?visit=${r.visit_id}`)} columns={[
            { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" },
            { key: "department", label: "Department" }, { key: "payer_category", label: "Payer" },
            { key: "revenue", label: "Revenue", num: true, render: (r) => inr(r.revenue) },
            { key: "after_acquisition", label: "After acquisition", num: true, render: (r) => <Money v={r.after_acquisition} /> },
            { key: "fully_loaded", label: "Fully loaded", num: true, render: (r) => <Money v={r.fully_loaded} /> },
            { key: "fully_loaded_pct", label: "%", num: true, render: (r) => <Pct v={r.fully_loaded_pct} /> },
          ]} />
        </Card>
      )}
      {d.errors?.length > 0 && <div className="alert bad">{d.errors.length} visit(s) could not be calculated and are excluded: {d.errors.map((e) => e.visit_id).join(", ")}</div>}
    </div>
  );
}
