import { useState } from "react";
import { api } from "../api";
import { Icon } from "../components/icons";

export default function Login({ onLogin, expired }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState(expired ? "Your session ended. Please sign in again." : "");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await api("/api/auth/login", { method: "POST", body: { username: u, password: p } });
      setP("");
      onLogin();
    } catch (x) {
      setErr(x.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login-wrap">
      <form className="login stack" onSubmit={submit} style={{ gap: 14 }}>
        <div className="row">
          <div className="brand-mark" style={{ width: 40, height: 40, borderRadius: 10, background: "#5b4bdb", display: "grid", placeItems: "center", color: "#fff" }}>
            <Icon name="heart" size={20} />
          </div>
          <div><h2 style={{ fontSize: 18 }}>Wellness Hospitals</h2><div className="muted small">Patient Case Cost Analysis</div></div>
        </div>
        <label className="f">Username<input className="input" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} required autoFocus /></label>
        <label className="f">Password<input className="input" type="password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} required /></label>
        {err && <div className="alert bad" role="alert">{err}</div>}
        <button className="btn primary" disabled={busy} style={{ justifyContent: "center", padding: 10 }}>{busy ? "Signing in…" : "Sign in"}</button>
        <div className="note">Confidential hospital financial data. Access is logged.</div>
      </form>
    </div>
  );
}
