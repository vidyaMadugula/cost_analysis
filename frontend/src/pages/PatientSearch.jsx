import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Icon } from "../components/icons";
import { Card, Empty, ErrorState, Loading } from "../components/ui";
import { dt } from "../format";

export default function PatientSearch() {
  const [q, setQ] = useState("");
  const [state, setState] = useState({});
  const nav = useNavigate();
  const run = async (e) => {
    e?.preventDefault();
    if (!q.trim()) return;
    setState({ loading: true });
    try {
      const data = await api("/api/patients/search", { params: { q: q.trim() } });
      if (data.length === 1 && data[0].mr_no.toUpperCase() === q.trim().toUpperCase()) return nav(`/patients/${data[0].mr_no}`);
      setState({ data });
    } catch (error) {
      setState({ error });
    }
  };
  return (
    <>
      <Card title="Find a patient" sub="MR number, IP visit number or bill number">
        <form className="row" onSubmit={run}>
          <input className="input" style={{ flex: 1, maxWidth: 460, padding: 10 }} placeholder="e.g. WHB0010239, WHB-IP275126 or a bill number"
            value={q} onChange={(e) => setQ(e.target.value)} autoFocus maxLength={40} />
          <button className="btn primary"><Icon name="search" />Search</button>
        </form>
        <p className="note" style={{ marginTop: 10 }}>
          Patient names and phone numbers are not searchable or displayed. Every search and record opened is recorded in the audit log.
        </p>
        <div className="row small muted">Reference cases:
          {["WHB0010239", "WHB0009463", "WHB0011252", "WHB0010722"].map((m) => (
            <button key={m} className="btn sm" onClick={() => nav(`/patients/${m}`)}>{m}</button>
          ))}
        </div>
      </Card>
      {state.loading && <Card><Loading label="Searching…" /></Card>}
      {state.error && <Card><ErrorState error={state.error} /></Card>}
      {state.data && (
        <Card title="Results" sub={`${state.data.length} patient(s)`} flush>
          {state.data.length === 0 ? <Empty title="No patient found">Check the number, or the visit may be at a centre outside your access.</Empty> : (
            <table className="tbl">
              <thead><tr><th>MR</th><th>Visits</th><th /></tr></thead>
              <tbody>
                {state.data.map((m) => (
                  <tr key={m.mr_no} className="click" onClick={() => nav(`/patients/${m.mr_no}`)}>
                    <td><b>{m.mr_no}</b></td>
                    <td>{m.visits.map((v) => (
                      <div key={v.visit_id} className="small">
                        <span className={`badge ${v.visit_type === "IP" ? "b-primary" : "b-neutral"}`}>{v.visit_type}</span> {v.visit_id} · {v.centre} ·
                        admitted {dt(v.adm_reg_date)}{v.date_of_discharge ? ` · discharged ${dt(v.date_of_discharge)}` : v.visit_type === "IP" ? " · still admitted" : ""}
                      </div>))}
                    </td>
                    <td className="r"><button className="btn sm">Open P&L →</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </>
  );
}
