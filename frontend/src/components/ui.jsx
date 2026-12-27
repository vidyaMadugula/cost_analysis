import { useEffect, useMemo, useRef, useState } from "react";
import { humanize, inr, isNum, pct, signClass } from "../format";
import { Icon } from "./icons";

export function Card({ title, sub, right, children, flush, className = "", id }) {
  return (
    <section className={`card ${className}`} id={id}>
      {(title || right) && (
        <div className="card-h">
          <h3>{title} {sub && <span className="muted small">· {sub}</span>}</h3>
          {right && <div className="right">{right}</div>}
        </div>
      )}
      <div className={`card-b ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, foot, tone = "", icon, onClick, valueClass = "", title }) {
  return (
    <div className={`kpi ${tone} ${onClick ? "clickable" : ""}`} onClick={onClick} title={title}
      role={onClick ? "button" : undefined} tabIndex={onClick ? 0 : undefined}
      onKeyDown={(e) => onClick && e.key === "Enter" && onClick()}>
      <div className="lbl">{icon && <span className="ic"><Icon name={icon} /></span>}{label}</div>
      <div className={`val ${valueClass}`}>{value}</div>
      {foot && <div className="foot">{foot}</div>}
    </div>
  );
}

export const Money = ({ v, d, plain }) => <span className={`tnum ${plain ? "" : signClass(v)}`}>{inr(v, { decimals: d })}</span>;
export const Pct = ({ v }) => <span className={`tnum ${signClass(v)}`}>{pct(v)}</span>;

const RAG_CLS = { GREEN: "b-good", AMBER: "b-warn", RED: "b-bad" };
const RAG_ICON = { GREEN: "●", AMBER: "▲", RED: "■" };
export const Rag = ({ v }) => v ? <span className={`badge ${RAG_CLS[v] || "b-neutral"}`}>{RAG_ICON[v] || ""} {v}</span> : null;

const SEV_CLS = { critical: "b-bad", high: "b-bad", medium: "b-warn", low: "b-info", info: "b-neutral" };
export const Sev = ({ v }) => <span className={`badge ${SEV_CLS[v] || "b-neutral"}`}>{(v || "").toUpperCase()}</span>;

export function Result({ v }) {
  if (!isNum(v)) return null;
  return v < 0 ? <span className="badge b-bad">▼ Loss</span> : v > 0 ? <span className="badge b-good">▲ Profit</span>
    : <span className="badge b-neutral">Break-even</span>;
}

export const Cls = ({ v }) => <span className={`badge ${v === "INTERIM" ? "b-warn" : "b-primary"}`}>{v}</span>;
export const Est = ({ children = "ESTIMATE" }) => <span className="badge b-est" title="Estimate – not a recorded cost">{children}</span>;

export function Loading({ label = "Loading…" }) {
  return <div className="state"><div className="spinner" /><div>{label}</div></div>;
}

export function Empty({ title = "Nothing to show", children }) {
  return <div className="state"><Icon name="file" size={26} /><b>{title}</b>{children && <div className="act">{children}</div>}</div>;
}

export function ErrorState({ error, onRetry }) {
  if (!error) return null;
  const grant = (error.action || "").match(/GRANT SELECT[^;]+;/);
  return (
    <div className="state err" role="alert">
      <Icon name="alert" size={26} />
      <b>{error.message}</b>
      {error.action && (
        <div className="act">
          {grant ? <>Action: ask the CFO/DBA to run <code>{grant[0]}</code></> : <>Action: {error.action}</>}
        </div>
      )}
      {error.code && <div className="xs faint">Code {error.code}</div>}
      {onRetry && <button className="btn sm" onClick={onRetry}><Icon name="refresh" />Retry</button>}
    </div>
  );
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={value === t.key ? "on" : ""}
          onClick={() => onChange(t.key)}>{t.label}{t.count != null && <span className="faint"> · {t.count}</span>}</button>
      ))}
    </div>
  );
}

/* Generic table. columns: {key, label, num, render(row), sort:boolean, w}. Client-side sort/paging unless `server`. */
export function DataTable({ columns, rows, onRowClick, pageSize = 25, server, empty = "No records for this selection.",
  initialSort, totalRow, maxHeight }) {
  const [sort, setSort] = useState(initialSort || null);
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [rows]);
  const sorted = useMemo(() => {
    if (server || !sort) return rows || [];
    const { key, desc } = sort;
    return [...(rows || [])].sort((a, b) => {
      const x = a[key], y = b[key];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
      return desc ? -c : c;
    });
  }, [rows, sort, server]);
  const total = server ? server.total : sorted.length;
  const size = server ? server.size : pageSize;
  const cur = server ? server.page : page;
  const view = server ? sorted : sorted.slice((cur - 1) * size, cur * size);
  const pages = Math.max(1, Math.ceil(total / size));
  const clickSort = (c) => {
    if (!c.sort && c.sort !== undefined) return;
    const next = sort?.key === c.key ? { key: c.key, desc: !sort.desc } : { key: c.key, desc: !!c.num };
    if (server) server.onSort(next); else setSort(next);
  };
  const activeSort = server ? server.sort : sort;
  if (!rows) return <Loading />;
  return (
    <>
      <div className="tbl-wrap" style={maxHeight ? { maxHeight } : undefined}>
        <table className="tbl">
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={`${c.num ? "num" : ""} ${c.sort === false ? "" : "sortable"}`} style={c.w ? { width: c.w } : undefined}
                  onClick={() => c.sort !== false && clickSort(c)}>
                  {c.label}{activeSort?.key === c.key ? (activeSort.desc ? " ↓" : " ↑") : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {totalRow && <tr className="total">{columns.map((c) => <td key={c.key} className={c.num ? "num" : ""}>{totalRow[c.key]}</td>)}</tr>}
            {view.length === 0 && <tr><td colSpan={columns.length}><Empty title={empty} /></td></tr>}
            {view.map((r, i) => (
              <tr key={`${r.id ?? r.visit_id ?? ""}-${i}`} className={onRowClick ? "click" : ""} onClick={() => onRowClick?.(r)}>
                {columns.map((c) => (
                  <td key={c.key} className={`${c.num ? "num" : ""} ${c.wrap ? "wrap" : ""}`}>{c.render ? c.render(r) : (r[c.key] ?? "–")}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > size && (
        <div className="pager">
          <span>{(cur - 1) * size + 1}–{Math.min(cur * size, total)} of {total}</span>
          <button className="btn sm" disabled={cur <= 1} onClick={() => (server ? server.onPage(cur - 1) : setPage(cur - 1))}>Prev</button>
          <span>Page {cur} / {pages}</span>
          <button className="btn sm" disabled={cur >= pages} onClick={() => (server ? server.onPage(cur + 1) : setPage(cur + 1))}>Next</button>
        </div>
      )}
    </>
  );
}

export function MultiSelect({ label, options = [], value = [], onChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef();
  useEffect(() => {
    const h = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  const toggle = (o) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="ms" ref={ref}>
      <button type="button" className={`ms-btn ${value.length ? "on" : ""}`} onClick={() => setOpen(!open)}>
        {label}{value.length ? `: ${value.length === 1 ? humanize(value[0]) : value.length}` : ""} ▾
      </button>
      {open && (
        <div className="ms-pop">
          {options.length === 0 && <div className="faint small" style={{ padding: 8 }}>No values</div>}
          {options.map((o) => (
            <label key={o}><input type="checkbox" checked={value.includes(o)} onChange={() => toggle(o)} />{o}</label>
          ))}
          {value.length > 0 && <button className="btn sm ghost" onClick={() => onChange([])}>Clear</button>}
        </div>
      )}
    </div>
  );
}

export function useAsync(fn, deps) {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn().then((data) => live && setState({ loading: false, data, error: null }))
      .catch((error) => live && setState({ loading: false, data: null, error }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return { ...state, reload: () => setN((x) => x + 1) };
}

export function InlineBar({ value, max, color = "var(--series-1)" }) {
  const w = max > 0 ? Math.max(0, Math.min(100, (Math.abs(value) / max) * 100)) : 0;
  return <div className="bar-inline"><span style={{ width: `${w}%`, background: color }} /></div>;
}
