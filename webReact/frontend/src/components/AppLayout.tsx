import { useEffect, useRef } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { Menubar } from 'primereact/menubar';
import { Button } from 'primereact/button';
import { Toast } from 'primereact/toast';
import type { MenuItem } from 'primereact/menuitem';
import { bindToast } from '../api/toast';
import { setToken } from '../api';
import { logout } from '../generated/seafilesApi';
import styles from './AppLayout.module.css';

export default function AppLayout() {
  const navigate = useNavigate();
  const loc = useLocation();
  const toast = useRef<Toast>(null);
  useEffect(() => bindToast(toast.current), []);
  const items: MenuItem[] = [
    { label: 'Статистика', icon: 'pi pi-chart-bar', command: () => navigate('/stats'), className: loc.pathname.startsWith('/stats') ? 'font-bold' : '' },
    { label: 'Исходники', icon: 'pi pi-folder-open', command: () => navigate('/sources'), className: loc.pathname.startsWith('/sources') ? 'font-bold' : '' },
    { label: 'Сканирования', icon: 'pi pi-history', command: () => navigate('/scans'), className: loc.pathname.startsWith('/scans') ? 'font-bold' : '' },
    { label: 'Отчёты', icon: 'pi pi-file', command: () => navigate('/reports'), className: loc.pathname.startsWith('/reports') ? 'font-bold' : '' },
    { label: 'Настройки', icon: 'pi pi-cog', command: () => navigate('/settings'), className: loc.pathname.startsWith('/settings') ? 'font-bold' : '' },
    { label: 'Шаблоны писем', icon: 'pi pi-envelope', command: () => navigate('/email-templates'), className: loc.pathname.startsWith('/email-templates') ? 'font-bold' : '' },
    { label: 'Журнал почты', icon: 'pi pi-list', command: () => navigate('/logs'), className: loc.pathname.startsWith('/logs') ? 'font-bold' : '' },
    { label: 'Telegram-бот', icon: 'pi pi-send', command: () => navigate('/tg-bot'), className: loc.pathname.startsWith('/tg-bot') ? 'font-bold' : '' },

  ];
  const end = (
    <Button
      label="Выход"
      icon="pi pi-sign-out"
      text
      onClick={async () => {
        try { await logout(); } catch {}
        setToken('');
        navigate('/login', { replace: true });
      }}
    />
  );
  return (
    <div className={styles.shell}>
      <Menubar model={items} end={end} />
      <Toast ref={toast} position="top-right" className={styles.toast} />
      <Outlet />
    </div>
  );
}
