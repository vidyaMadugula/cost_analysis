import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { FilterBar, can, useAuth, usePeriod } from "../components/Layout";
import { Card, ErrorState, Kpi, Loading, MultiSelect, Tabs, useAsync } from "../components/ui";
import { humanize, num } from "../format";
import { FlagCard } from "./PatientPnl";

export default function Flags() {
  const { from, to } = usePeriod();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [scope, setScope] = useState("discharged");
  const [code, setCode] = useState(sp.getAll("code"));
  const [severity, setSeverity] = useState([]);
  const [filters, setFilters] = useState({});
  useEffect(() => setCode(sp.getAll("code")), [sp]);
  const { data, loading, error, reload } = useAsync(() => api("/api/flags", { params: { scope, from, to, ...filters } }),
    [scope, from, to, JSON.stringify(filters)]);
  const shown = (data?.flags || []).filter((f) => (!code.length || code.includes(f.code)) && (!severity.length || severity.includes(f.severity)));
  const [limit, setLimit] = useState(60);
  return (
    <>
      <Card flush><Tabs value={scope} onChange={setScope} tabs={[{ key: "discharged", label: "Discharged in period" }, { key: "onbed", label: "Currently on bed" }]} /></Card>
      <FilterBar period={scope === "discharged"} filters={filters} setFilters={setFilters} keys={[]}>
        <MultiSelect label="Severity" options={["critical", "high", "medium", "low", "info"]} value={severity} onChange={setSeverity} />
        <MultiSelect label="Flag" options={(data?.by_code || []).map((c) => c.code)} value={code} onChange={setCode} />
      </FilterBar>
      {error && <Card><ErrorState error={error} onRetry={reload} /></Card>}
      {!data && loading && <Card><Loading /></Card>}
      {data && (
        <>
          <div className="kpis">
            {["critical", "high", "medium", "low", "info"].map((s) => (
              <Kpi key={s} tone={s === "critical" || s === "high" ? "pink" : s === "medium" ? "peach" : ""} label={humanize(s)}
                value={num(data.by_severity.find((x) => x.severity === s)?.count || 0)} onClick={() => setSeverity([s])} />
            ))}
          </div>
          <div className="grid g-1-2">
            <Card title="By flag type" flush>
              <table className="tbl"><tbody>
                {data.by_code.map((c) => (
                  <tr key={c.code} className="click" onClick={() => setCode([c.code])}><td>{humanize(c.code)}</td><td className="num">{c.count}</td></tr>
                ))}
              </tbody></table>
            </Card>
            <Card title="Exceptions" sub={`${shown.length} flag(s) · most severe first`}>
              <div className="stack">
                {shown.slice(0, limit).map((f, i) => (
                  <div key={i} onClick={() => can(user, "patient") && nav(`/patients/${f.mr_no}?visit=${f.visit_id}`)} style={{ cursor: can(user, "patient") ? "pointer" : "default" }}>
                    <FlagCard f={f} ctx={<b>{f.mr_no} · {f.visit_id} · {f.centre} · {f.department}</b>} />
                  </div>
                ))}
                {shown.length > limit && <button className="btn" onClick={() => setLimit(limit + 60)}>Show more ({shown.length - limit} remaining)</button>}
                {shown.length === 0 && <div className="muted">No flags for this selection.</div>}
              </div>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
