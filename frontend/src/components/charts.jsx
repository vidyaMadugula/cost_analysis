// Charts follow the dataviz method: one y-axis, fixed categorical order (slot 1 blue, slot 2 orange,
// slot 3 aqua), status green/red only for profit/loss and always paired with a text label, thin marks,
// 4px rounded data-ends, 2px gaps, recessive grid, hover tooltip on every mark, a table view alongside.
import {
  Bar, BarChart, CartesianGrid, Cell, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { compact, inr, isNum, pct } from "../format";

export const C = { s1: "#257de0", s2: "#f47230", s3: "#00b894", good: "#0aac23", bad: "#dc3c3d", warn: "#fbb315", grid: "#ecebf5", axis: "#8b88a6" };
const AX = { fontSize: 11, fill: C.axis };

function Tip({ active, payload, label, fmt = inr, labelFmt }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="tooltip">
      <b>{labelFmt ? labelFmt(label, payload[0]?.payload) : label}</b>
      {payload.map((p) => (
        <div className="tr" key={p.dataKey}>
          <span><i style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, background: p.color || p.payload?.fill, marginRight: 6 }} />{p.name}</span>
          <span className="tnum">{(p.payload?.__fmt?.[p.dataKey] || fmt)(p.value)}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ items }) {
  return <div className="legend">{items.map((i) => <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>)}</div>;
}

const trunc = (s, n = 14) => (s && s.length > n ? s.slice(0, n - 1) + "…" : s);

// Value label drawn as a single SVG text (Recharts' default label wraps narrow text).
const endLabel = (fmt) => function EndLabel({ x, y, width, height, value }) {
  if (value == null) return null;
  const neg = width < 0;
  return (
    <text x={neg ? x + width - 6 : x + width + 6} y={y + height / 2} dy="0.35em" fontSize={11} fill="#1d1b3a"
      textAnchor={neg ? "end" : "start"}>{fmt(value)}</text>
  );
};

/** Grouped vertical bars by category (e.g. revenue vs total cost by centre). */
export function GroupedBars({ truncAt, data, cat = "group", series, height = 260, onClick, fmt = compact }) {
  return (
    <>
      {series.length > 1 && <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} />}
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 12, right: 12, left: 4, bottom: 4 }} barGap={2} barCategoryGap="24%">
          <CartesianGrid vertical={false} stroke={C.grid} />
          <XAxis dataKey={cat} tick={AX} tickLine={false} axisLine={{ stroke: C.grid }} tickFormatter={(v) => trunc(v, truncAt || (data.length > 7 ? 9 : 14))} interval={0} />
          <YAxis tick={AX} tickLine={false} axisLine={false} tickFormatter={fmt} width={64} />
          <Tooltip content={<Tip />} cursor={{ fill: "rgba(91,75,219,0.06)" }} />
          {series.map((s) => (
            <Bar isAnimationActive={false} key={s.key} dataKey={s.key} name={s.label} fill={s.color} radius={[4, 4, 0, 0]} maxBarSize={28}
              onClick={(d) => onClick?.(d)} cursor={onClick ? "pointer" : undefined} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </>
  );
}

/** Horizontal bars of a signed % (margin). Sign → status colour, always with the value label. */
export function MarginBars({ data, cat = "group", valueKey = "fully_loaded_pct", height, onClick, name = "Fully loaded margin" }) {
  const h = height || Math.max(140, data.length * 30 + 30);
  return (
    <ResponsiveContainer width="100%" height={h}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 60, left: 64, bottom: 4 }} barCategoryGap="22%">
        <CartesianGrid horizontal={false} stroke={C.grid} />
        <XAxis type="number" tick={AX} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
        <YAxis type="category" dataKey={cat} tick={AX} tickLine={false} axisLine={false} width={120} tickFormatter={(v) => trunc(v, 18)} />
        <Tooltip content={<Tip fmt={(v) => pct(v)} />} cursor={{ fill: "rgba(91,75,219,0.06)" }} />
        <Bar isAnimationActive={false} dataKey={valueKey} name={name} radius={4} maxBarSize={18} onClick={(d) => onClick?.(d)} cursor={onClick ? "pointer" : undefined}>
          {data.map((d, i) => <Cell key={i} fill={(d[valueKey] ?? 0) < 0 ? C.bad : C.good} />)}
          <LabelList dataKey={valueKey} content={endLabel((v) => (isNum(v) ? `${v < 0 ? "▼ " : ""}${v.toFixed(1)}%` : "N/A"))} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Single-series horizontal composition (one series → no legend). */
export function CompositionBars({ data, color = C.s2, height, fmt = compact, total }) {
  const h = height || Math.max(120, data.length * 32 + 20);
  const rows = data.map((d) => ({ ...d, share: total ? (d.value / total) * 100 : null }));
  return (
    <ResponsiveContainer width="100%" height={h}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 96, left: 4, bottom: 4 }} barCategoryGap="24%">
        <XAxis type="number" hide />
        <YAxis type="category" dataKey="name" tick={AX} tickLine={false} axisLine={false} width={140} />
        <Tooltip content={<Tip fmt={fmt} />} cursor={{ fill: "rgba(91,75,219,0.06)" }} />
        <Bar isAnimationActive={false} dataKey="value" name="Amount" fill={color} radius={[0, 4, 4, 0]} maxBarSize={18}>
          <LabelList dataKey="value" content={endLabel((v) => `${compact(v)}`)} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Lines over time on ONE axis (₹). Percentages go to a separate chart – never a second y-scale. */
export function TrendLines({ data, series, cat = "period", height = 240, fmt = compact, yFmt }) {
  return (
    <>
      {series.length > 1 && <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} />}
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 12, right: 16, left: 4, bottom: 4 }}>
          <CartesianGrid vertical={false} stroke={C.grid} />
          <XAxis dataKey={cat} tick={AX} tickLine={false} axisLine={{ stroke: C.grid }} />
          <YAxis tick={AX} tickLine={false} axisLine={false} tickFormatter={yFmt || fmt} width={64} />
          <Tooltip content={<Tip fmt={fmt} />} cursor={{ stroke: "#b9b5dc", strokeWidth: 1 }} />
          {series.map((s) => (
            <Line isAnimationActive={false} key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2}
              dot={{ r: 3.5, strokeWidth: 2, fill: "#fff" }} activeDot={{ r: 5 }} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </>
  );
}

/** 100% bar for a two-part split (profit vs loss cases), labelled in text. */
export function SplitBar({ parts }) {
  const total = parts.reduce((a, p) => a + (p.value || 0), 0) || 1;
  return (
    <div>
      <div style={{ display: "flex", height: 14, borderRadius: 7, overflow: "hidden", gap: 2, background: "#fff" }}>
        {parts.map((p) => p.value > 0 && (
          <div key={p.label} title={`${p.label}: ${p.value}`} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} />
        ))}
      </div>
      <div className="row small" style={{ marginTop: 8, gap: 16 }}>
        {parts.map((p) => (
          <span key={p.label}><i style={{ display: "inline-block", width: 10, height: 10, borderRadius: 3, background: p.color, marginRight: 6 }} />
            {p.label} <b className="tnum">{p.value}</b> <span className="faint">({((p.value / total) * 100).toFixed(0)}%)</span></span>
        ))}
      </div>
    </div>
  );
}
