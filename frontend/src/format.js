// Indian number formatting: ₹ with lakh/crore grouping; negatives in brackets (accounting style).
const nf0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const isNum = (v) => typeof v === "number" && !Number.isNaN(v);

export function inr(v, { decimals = false, bracket = true } = {}) {
  if (!isNum(v)) return "–";
  const s = (decimals ? nf2 : nf0).format(Math.abs(v));
  if (v < 0) return bracket ? `(₹${s})` : `−₹${s}`;
  return `₹${s}`;
}

export function lakhs(v, d = 2) {
  if (!isNum(v)) return "–";
  const x = v / 1e5;
  const s = Math.abs(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  return v < 0 ? `(₹${s} L)` : `₹${s} L`;
}

export function compact(v) {
  if (!isNum(v)) return "–";
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)} L`;
  if (a >= 1e3) return `${sign}₹${(a / 1e3).toFixed(1)} K`;
  return `${sign}₹${a.toFixed(0)}`;
}

export function pct(v, d = 1) {
  if (!isNum(v)) return "N/A";
  return `${v.toFixed(d)}%`;
}

export function num(v, d = 0) {
  if (!isNum(v)) return "–";
  return v.toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function dt(v, withTime = false) {
  if (!v) return "–";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  const base = `${String(d.getDate()).padStart(2, "0")} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  if (!withTime || String(v).length <= 10) return base;
  return `${base}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export const iso = (d) => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};

export const signClass = (v) => (!isNum(v) ? "" : v < 0 ? "neg" : v > 0 ? "pos" : "");
export const humanize = (code) => (code || "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
