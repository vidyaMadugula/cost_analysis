import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { AuthCtx, PeriodCtx, Shell, can, defaultPeriod } from "./components/Layout";
import { Loading } from "./components/ui";
import { Collections, Credit, Referrals } from "./pages/Finance";
import Dashboard from "./pages/Dashboard";
import { CaseList, OnBed } from "./pages/Cases";
import Flags from "./pages/Flags";
import Login from "./pages/Login";
import PatientPnl, { PatientPicker } from "./pages/PatientPnl";
import PatientSearch from "./pages/PatientSearch";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";
import "./styles.css";

function Guard({ perm, children }) {
  return (
    <AuthCtx.Consumer>
      {({ user }) => (perm && !can(user, perm)
        ? <div className="card"><div className="state err"><b>Your role does not have access to this page.</b>
            <div className="act">Ask an administrator if you need it.</div></div></div>
        : children)}
    </AuthCtx.Consumer>
  );
}

function App() {
  const [auth, setAuth] = useState({ loading: true });
  const [period, setP] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem("costing.period")) || defaultPeriod(); } catch { return defaultPeriod(); }
  });
  const setPeriod = useCallback((p) => {
    setP(p);
    sessionStorage.setItem("costing.period", JSON.stringify(p)); // period only – never patient data
  }, []);
  const loadMe = useCallback(() => api("/api/auth/me").then((d) => setAuth({ user: d.user, demo: d.demo }))
    .catch(() => setAuth({ user: null })), []);
  useEffect(() => { loadMe(); }, [loadMe]);
  useEffect(() => {
    const h = () => setAuth({ user: null, expired: true });
    window.addEventListener("costing:unauthenticated", h);
    return () => window.removeEventListener("costing:unauthenticated", h);
  }, []);
  const logout = async () => { try { await api("/api/auth/logout", { method: "POST" }); } finally { setAuth({ user: null }); } };

  if (auth.loading) return <Loading label="Starting…" />;
  if (!auth.user) return <Login expired={auth.expired} onLogin={loadMe} />;
  const home = can(auth.user, "dashboard") ? <Dashboard /> : <Navigate to="/settings" />;
  return (
    <AuthCtx.Provider value={{ ...auth, logout }}>
      <PeriodCtx.Provider value={{ ...period, setPeriod }}>
        <BrowserRouter>
          <Shell>
            <Routes>
              <Route path="/" element={home} />
              <Route path="/patients" element={<Guard perm="patient"><PatientSearch /></Guard>} />
              <Route path="/patient" element={<Guard perm="patient"><PatientPicker /></Guard>} />
              <Route path="/patients/:mr" element={<Guard perm="patient"><PatientPnl /></Guard>} />
              <Route path="/discharged" element={<Guard perm="batch"><CaseList kind="discharged" /></Guard>} />
              <Route path="/loss" element={<Guard perm="batch"><CaseList kind="loss" /></Guard>} />
              <Route path="/onbed" element={<Guard perm="batch"><OnBed /></Guard>} />
              <Route path="/collections" element={<Guard perm="batch"><Collections /></Guard>} />
              <Route path="/credit" element={<Guard perm="batch"><Credit /></Guard>} />
              <Route path="/referrals" element={<Guard perm="batch"><Referrals /></Guard>} />
              <Route path="/flags" element={<Guard perm="batch"><Flags /></Guard>} />
              <Route path="/reports" element={<Guard perm="batch"><Reports /></Guard>} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Navigate to="/" />} />
            </Routes>
          </Shell>
        </BrowserRouter>
      </PeriodCtx.Provider>
    </AuthCtx.Provider>
  );
}

createRoot(document.getElementById("root")).render(<StrictMode><App /></StrictMode>);
