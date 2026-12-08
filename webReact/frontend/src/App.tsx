import type { ReactNode } from 'react';
import { useEffect, useState } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { ProgressSpinner } from 'primereact/progressspinner';
import { getToken, setToken } from './api';
import { me } from './generated/seafilesApi';
import LoginPage from './pages/LoginPage';
import AppLayout from './components/AppLayout';
import StatsPage from './pages/StatsPage';
import SourcesPage from './pages/SourcesPage';
import ScansPage from './pages/ScansPage';
import ScanDayPage from './pages/ScanDayPage';
import ReportsPage from './pages/ReportsPage';
import SettingsPage from './pages/SettingsPage';
import EmailTemplatesPage from './pages/EmailTemplatesPage';
import LogsPage from './pages/LogsPage';
import TgBotPage from './pages/TgBotPage';
import styles from './App.module.css';


function RequireAuth({ children }: { children: ReactNode }) {
  const [state, setState] = useState({ loading: !!getToken(), ok: false });
  const loc = useLocation();

  useEffect(() => {
    let alive = true;
    const token = getToken();
    if (!token) {
      setState({ loading: false, ok: false });
      return;
    }
    me()
      .then(() => alive && setState({ loading: false, ok: true }))
      .catch(() => {
        setToken('');
        if (alive) setState({ loading: false, ok: false });
      });
    return () => {
      alive = false;
    };
  }, [loc.key]);

  if (state.loading) {
    return (
      <div className={`flex justify-content-center align-items-center ${styles.authLoading}`}>
        <ProgressSpinner />
      </div>
    );
  }
  if (!state.ok) return <Navigate to="/login" state={{ from: loc }} replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/" element={<RequireAuth><AppLayout /></RequireAuth>}>
        <Route index element={<Navigate to="/stats" replace />} />
        <Route path="stats" element={<StatsPage />} />
        <Route path="sources" element={<SourcesPage />} />
        <Route path="scans" element={<ScansPage />} />
        <Route path="scans/:day" element={<ScanDayPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="email-templates" element={<EmailTemplatesPage />} />
        <Route path="logs" element={<LogsPage />} />
        <Route path="tg-bot" element={<TgBotPage />} />

      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
