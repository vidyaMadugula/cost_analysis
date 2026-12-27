import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, download } from "../api";
import { C, GroupedBars } from "../components/charts";
import { Icon } from "../components/icons";
import { FilterBar, FreshStrip, can, useAuth, usePeriod } from "../components/Layout";
import { Card, Cls, DataTable, ErrorState, Kpi, Loading, Money, Pct, Rag, useAsync } from "../components/ui";
import { compact, dt, inr, num, pct } from "../format";

const FKEYS = ["centre", "department", "doctor", "payer_category", "sponsor", "case_type", "classification", "result", "rag"];

function initialFilters(sp) {
  const f = {};
  FKEYS.forEach((k) => { const v = sp.getAll(k); if (v.length) f[k] = v; });
  return f;
}

export const caseColumns = (extra = []) => [
  { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" },
  { key: "department", label: "Department" }, { key: "payer_category", label: "Payer" },
  { key: "discharged", label: "Discharged", render: (r) => dt(r.discharged) }, { key: "bed_days", label: "Days", num: true },
  { key: "revenue", label: "Revenue", num: true, render: (r) => inr(r.revenue) },
  { key: "direct", label: "Direct", num: true, render: (r) => inr(r.direct) },
  { key: "after_direct", label: "After direct", num: true, render: (r) => <Money v={r.after_direct} /> },
  { key: "acquisition", label: "Acquisition", num: true, render: (r) => inr(r.acquisition) },
  { key: "after_acquisition", label: "After acq.", num: true, render: (r) => <Money v={r.after_acquisition} /> },
  { key: "bed_day", label: "Bed-day", num: true, render: (r) => inr(r.bed_day) },
  { key: "fully_loaded", label: "Fully loaded", num: true, render: (r) => <Money v={r.fully_loaded} /> },
  { key: "fully_loaded_pct", label: "FL %", num: true, render: (r) => <Pct v={r.fully_loaded_pct} /> },
  { key: "rag", label: "RAG", render: (r) => <Rag v={r.rag} /> },
  ...extra,
  { key: "flag_count", label: "Flags", num: true },
];

export function CaseList({ kind }) {
  const { from, to } = usePeriod();
  const { user } = useAuth();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const [filters, setFilters] = useState(() => initialFilters(sp));
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState(kind === "loss" ? { key: "fully_loaded", desc: false } : { key: "revenue", desc: true });
  useEffect(() => setFilters(initialFilters(sp)), [sp]);
  useEffect(() => setPage(1), [from, to, JSON.stringify(filters), kind]);
  const { data, loading, error, reload } = useAsync(() => api(`/api/cases/${kind}`, {
    params: { from, to, page, size: 50, sort: sort.key, desc: sort.desc, ...filters },
  }), [kind, from, to, page, sort.key, sort.desc, JSON.stringify(filters)]);
  const [exp, setExp] = useState({});
  const exportXlsx = async () => {
    setExp({ busy: true });
    try { const r = await api("/api/exports/discharged", { method: "POST", body: { from, to } }); download(r.filename); setExp({ done: r.filename }); }
    catch (e) { setExp({ error: e }); }
  };
  const t = data?.totals;
  return (
    <>
      <FilterBar options={data?.filter_options} filters={filters} setFilters={setFilters} keys={FKEYS}>
        {can(user, "export") && <button className="btn" onClick={exportXlsx} disabled={exp.busy}><Icon name="download" />{exp.busy ? "Building workbook…" : "Excel workbook"}</button>}
      </FilterBar>
      {exp.error && <div className="alert bad">{exp.error.message}</div>}
      {exp.done && <div className="alert good">Saved as {exp.done} (new version – previous versions are kept).</div>}
      {error && <Card><ErrorState error={error} onRetry={reload} /></Card>}
      {!data && loading && <Card><Loading /></Card>}
      {data && (
        <>
          <FreshStrip f={data.freshness} />
          <div className="kpis">
            <Kpi tone="lav" label={kind === "loss" ? "Loss-making visits" : "Discharged IP visits"} value={num(data.total)} foot={`${dt(data.period.from)} – ${dt(data.period.to)}`} />
            <Kpi tone="lav" label="Revenue" value={compact(t.revenue)} />
            <Kpi label="Direct cost %" value={pct(t.direct_pct)} />
            <Kpi label="Margin after direct %" value={pct(t.after_direct_pct)} />
            <Kpi label="Acquisition %" value={pct(t.acquisition_pct)} />
            <Kpi label="Bed-day %" value={pct(t.bed_day_pct)} />
            <Kpi tone={t.fully_loaded < 0 ? "pink" : "green"} label="Fully loaded" value={compact(t.fully_loaded)} foot={pct(t.fully_loaded_pct)} valueClass={t.fully_loaded < 0 ? "neg" : "pos"} />
            <Kpi tone="peach" label="Collected" value={compact(t.collected)} foot={`${pct(t.collection_pct)} · due ${compact(t.due)}`} />
          </div>
          <Card title={kind === "loss" ? "Loss-making cases" : "Discharged cases"} sub="click a visit to open its P&L" flush>
            <DataTable rows={data.rows} onRowClick={can(user, "patient") ? (r) => nav(`/patients/${r.mr_no}?visit=${r.visit_id}`) : undefined}
              server={{ total: data.total, page: data.page, size: data.size, sort, onSort: (s) => { setSort(s); setPage(1); }, onPage: setPage }}
              columns={caseColumns([{ key: "classification", label: "Type", render: (r) => <Cls v={r.classification} /> }])} />
          </Card>
          {data.errors?.length > 0 && <div className="alert bad">{data.errors.length} visit(s) could not be calculated: {data.errors.map((e) => e.visit_id).join(", ")}</div>}
        </>
      )}
    </>
  );
}

export function OnBed() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [filters, setFilters] = useState({});
  const [exp, setExp] = useState({});
  const { data, loading, error, reload } = useAsync(() => api("/api/onbed", { params: filters }), [JSON.stringify(filters)]);
  const open = can(user, "patient") ? (r) => nav(`/patients/${r.mr_no}?visit=${r.visit_id}`) : undefined;
  const exportXlsx = async () => {
    setExp({ busy: true });
    try { const r = await api("/api/exports/onbed", { method: "POST" }); download(r.filename); setExp({ done: r.filename }); }
    catch (e) { setExp({ error: e }); }
  };
  if (error) return <Card><ErrorState error={error} onRetry={reload} /></Card>;
  if (!data) return <Card><Loading label="Building interim P&Ls for patients on bed…" /></Card>;
  const k = data.kpis;
  return (
    <div className="stack" style={{ gap: 16, opacity: loading ? 0.6 : 1 }}>
      <FilterBar period={false} options={data.filter_options} filters={filters} setFilters={setFilters} keys={["centre", "department", "payer_category", "case_type", "result"]}>
        {can(user, "export") && <button className="btn" onClick={exportXlsx} disabled={exp.busy}><Icon name="download" />{exp.busy ? "Building…" : "On-bed workbook"}</button>}
      </FilterBar>
      {exp.done && <div className="alert good">Saved as {exp.done}.</div>}
      {exp.error && <div className="alert bad">{exp.error.message}</div>}
      <FreshStrip f={data.freshness} />
      <div className="alert warn">{data.note}</div>
      <div className="kpis">
        <Kpi tone="lav" label="Patients on bed" value={num(k.cases)} />
        <Kpi tone="lav" label="Running bill" value={compact(k.net_billed)} />
        <Kpi tone="peach" label="Collected" value={compact(k.collected)} foot={`Deposit coverage ${pct(k.net_billed ? (k.collected / k.net_billed) * 100 : null)}`} />
        <Kpi tone="peach" label="Uncollected" value={compact(k.due)} />
        <Kpi label="Margin after direct %" value={pct(k.after_direct_pct)} />
        <Kpi tone={k.fully_loaded < 0 ? "pink" : "green"} label="Fully loaded to date" value={compact(k.fully_loaded)} foot={pct(k.fully_loaded_pct)} />
        <Kpi tone="pink" label="Already losing money" value={num(k.loss_cases)} valueClass="neg" />
        <Kpi tone="pink" label="Each extra day loses money" value={num(data.losing_each_day)} valueClass="neg" />
      </div>
      <div className="grid g-1-2">
        <Card title="Days since admission"><GroupedBars data={data.days_buckets} cat="bucket" fmt={(v) => num(v)} height={200}
          series={[{ key: "count", label: "Patients", color: C.s1 }]} /></Card>
        <Card title="Running bill vs cost to date" sub="by centre"><GroupedBars data={data.by_centre} height={200}
          series={[{ key: "revenue", label: "Running revenue", color: C.s1 }, { key: "total_cost", label: "Cost to date", color: C.s2 }]} /></Card>
      </div>
      <Card title="Watchlist" sub={`${data.watchlist.length} visits need attention`} flush>
        <DataTable rows={data.watchlist} onRowClick={open} initialSort={{ key: "fully_loaded", desc: false }} columns={[
          { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" }, { key: "department", label: "Department" },
          { key: "admitted", label: "Admitted", render: (r) => dt(r.admitted) }, { key: "bed_days", label: "Days", num: true },
          { key: "net_billed", label: "Running bill", num: true, render: (r) => inr(r.net_billed) },
          { key: "fully_loaded", label: "Fully loaded", num: true, render: (r) => <Money v={r.fully_loaded} /> },
          { key: "reasons", label: "Reasons", sort: false, render: (r) => <div className="stack" style={{ gap: 2 }}>{r.reasons.map((x) => <span key={x} className="small">▲ {x}</span>)}</div> },
        ]} />
      </Card>
      <Card title="All on-bed interim P&Ls" flush>
        <DataTable rows={data.rows} onRowClick={open} columns={[
          { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" }, { key: "department", label: "Department" },
          { key: "payer_category", label: "Payer" }, { key: "admitted", label: "Admitted", render: (r) => dt(r.admitted) }, { key: "bed_days", label: "Days", num: true },
          { key: "net_billed", label: "Running bill", num: true, render: (r) => inr(r.net_billed) },
          { key: "fully_loaded", label: "Fully loaded", num: true, render: (r) => <Money v={r.fully_loaded} /> },
          { key: "fully_loaded_pct", label: "%", num: true, render: (r) => <Pct v={r.fully_loaded_pct} /> },
          { key: "daily_stay_billing", label: "Stay billing/day", num: true, render: (r) => inr(r.daily_stay_billing) },
          { key: "bed_day_rate", label: "Rate/day", num: true, render: (r) => inr(r.bed_day_rate) },
          { key: "daily_gap", label: "Daily gap", num: true, render: (r) => r.daily_gap > 0 ? <span className="neg">−{inr(r.daily_gap)}</span> : "–" },
          { key: "days_to_zero", label: "Days to 0", num: true, render: (r) => r.days_to_zero ?? "–" },
          { key: "deposit_coverage_pct", label: "Deposit %", num: true, render: (r) => pct(r.deposit_coverage_pct) },
          { key: "cash_headroom", label: "Cash headroom", num: true, render: (r) => inr(r.cash_headroom) },
          { key: "rag", label: "RAG", render: (r) => <Rag v={r.rag} /> },
        ]} />
      </Card>
      <Card title="Stale admissions (Check_Stale)" sub="Open visits admitted > 60 days ago – excluded from the on-bed P&L" flush>
        <DataTable rows={data.stale} empty="No stale admissions." columns={[
          { key: "mr_no", label: "MR" }, { key: "visit_id", label: "IP visit" }, { key: "centre", label: "Centre" },
          { key: "admitted", label: "Admitted", render: (r) => dt(r.admitted) }, { key: "days", label: "Days since admission", num: true },
        ]} />
      </Card>
    </div>
  );
}
