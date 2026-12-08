import { useEffect, useState } from 'react';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Dialog } from 'primereact/dialog';
import { Dropdown } from 'primereact/dropdown';
import { InputText } from 'primereact/inputtext';
import { TabPanel, TabView } from 'primereact/tabview';

import {
  getBotLogs,
  getTgUsers,
  type BotLogEntry,
  type TgUserEntry,
} from '../api/tgBot';
import { Notice } from '../components/PageState';
import PagedTable from '../components/PagedTable';
import styles from './TgBotPage.module.css';

const STATUS_LABELS: Record<string, string> = {
  ok: 'Успешно',
  error: 'Ошибка',
  info: 'Информация',
};

const STATUS_CLASSES: Record<string, string> = {
  ok: styles.statusOk,
  error: styles.statusError,
  info: styles.statusInfo,
};

const STATUS_OPTIONS = [
  { label: 'Все', value: '' },
  { label: 'Успешно', value: 'ok' },
  { label: 'Ошибка', value: 'error' },
  { label: 'Информация', value: 'info' },
];

const ACTION_LABELS: Record<string, string> = {
  message_in: 'Запрос пользователя',
  message_out: 'Ответ бота',
  start: 'Регистрация /start',
  cmd_stats: 'Команда /stats',
  cmd_scans: 'Команда /scans',
  cmd_sources: 'Команда /sources',
  cmd_reports: 'Команда /reports',
  cmd_settings: 'Настройки бота',
  cmd_setlimit: 'Команда /setlimit',
  cmd_setinterval: 'Команда /setinterval',
  cmd_setmorning: 'Команда /setmorning',
  cmd_setevening: 'Команда /setevening',
  cmd_setemail: 'Команда /setemail',
  cmd_setemailinterval: 'Команда /setemailinterval',
  cmd_setemailblank: 'Команда /setemailblank',
  cmd_setemailattach: 'Команда /setemailattach',
  search: 'Поиск',
  report_request: 'Запрос отчёта',
  report_periodic: 'Периодический отчёт',
  report_daily: 'Ежедневный отчёт',
};

const ACTION_OPTIONS = [
  { label: 'Все', value: '' },
  ...Object.entries(ACTION_LABELS).map(([value, label]) => ({ label, value })),
];

// SQLite CURRENT_TIMESTAMP хранит naive UTC ("YYYY-MM-DD HH:MM:SS").
// Добавляем Z только если смещения нет, чтобы браузер перевёл время в таймзону клиента.
const toLocalDate = (value?: string | null): Date | null => {
  if (!value) return null;
  const text = String(value).trim().replace(' ', 'T');
  const withZone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(text) ? text : `${text}Z`;
  const parsed = new Date(withZone);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
};

const shortDate = (value?: string | null): string => {
  const parsed = toLocalDate(value);
  return parsed
    ? parsed.toLocaleString('ru-RU', {
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit',
      })
    : '—';
};

const truncate = (value: unknown, max = 80): string => {
  const text = value === null || value === undefined ? '' : String(value);
  return text.length > max ? `${text.slice(0, max)}…` : text;
};

export default function TgBotPage() {
  const [activeTab, setActiveTab] = useState(0);

  const [logRows, setLogRows] = useState<BotLogEntry[]>([]);
  const [logTotal, setLogTotal] = useState(0);
  const [logPage, setLogPage] = useState({ first: 0, rows: 30 });
  const [status, setStatus] = useState('');
  const [action, setAction] = useState('');
  const [chatId, setChatId] = useState('');
  const [logError, setLogError] = useState('');
  const [logLoading, setLogLoading] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const [users, setUsers] = useState<TgUserEntry[]>([]);
  const [userError, setUserError] = useState('');
  const [userLoading, setUserLoading] = useState(false);
  const [detail, setDetail] = useState<BotLogEntry | null>(null);

  useEffect(() => {
    if (activeTab !== 0) return;
    let alive = true;
    setLogLoading(true);
    getBotLogs({
      limit: logPage.rows,
      offset: logPage.first,
      status: status || undefined,
      action: action || undefined,
      chat_id: chatId || undefined,
    })
      .then((data) => {
        if (!alive) return;
        setLogRows(data.items || []);
        setLogTotal(data.total || 0);
        setLogError('');
      })
      .catch((e: any) => {
        if (alive) setLogError(e?.message || 'Ошибка загрузки журнала бота');
      })
      .finally(() => {
        if (alive) setLogLoading(false);
      });
    return () => { alive = false; };
  }, [activeTab, logPage.first, logPage.rows, status, action, chatId, reloadKey]);

  useEffect(() => {
    if (activeTab !== 1) return;
    let alive = true;
    setUserLoading(true);
    getTgUsers()
      .then((data) => {
        if (!alive) return;
        setUsers(data.items || []);
        setUserError('');
      })
      .catch((e: any) => {
        if (alive) setUserError(e?.message || 'Ошибка загрузки пользователей');
      })
      .finally(() => {
        if (alive) setUserLoading(false);
      });
    return () => { alive = false; };
  }, [activeTab, reloadKey]);

  const statusBody = (row: BotLogEntry) => (
    <span className={STATUS_CLASSES[row.status] || ''}>
      {STATUS_LABELS[row.status] || row.status || '—'}
    </span>
  );

  const refresh = () => setReloadKey((value) => value + 1);

  return (
    <Card className="page-card" title="Telegram-бот">
      <div className={`toolbar-gap mb-3 ${styles.toolbar}`}>
        <span className="muted">
          Запросы пользователей, ответы бота и подписчики плановых отчётов.
        </span>
        <Button
          label="Обновить"
          icon="pi pi-refresh"
          text
          loading={logLoading || userLoading}
          onClick={refresh}
        />
      </div>

      <TabView activeIndex={activeTab} onTabChange={(e) => setActiveTab(e.index ?? 0)}>
        <TabPanel header="Журнал">
          <Notice text={logError} className="mb-3" />
          <div className={`toolbar-gap mb-3 ${styles.toolbar}`}>
            <label>
              Результат:{' '}
              <Dropdown
                value={status}
                options={STATUS_OPTIONS}
                onChange={(e) => {
                  setStatus(e.value || '');
                  setLogPage((prev) => ({ ...prev, first: 0 }));
                }}
                placeholder="Все"
              />
            </label>
            <label>
              Действие:{' '}
              <Dropdown
                value={action}
                options={ACTION_OPTIONS}
                onChange={(e) => {
                  setAction(e.value || '');
                  setLogPage((prev) => ({ ...prev, first: 0 }));
                }}
                placeholder="Все"
              />
            </label>
            <label>
              Чат:{' '}
              <InputText
                value={chatId}
                placeholder="chat_id"
                onChange={(e) => {
                  setChatId(e.target.value || '');
                  setLogPage((prev) => ({ ...prev, first: 0 }));
                }}
              />
            </label>
          </div>
          <PagedTable
            value={logRows}
            total={logTotal}
            first={logPage.first}
            rows={logPage.rows}
            onPage={(e) => setLogPage({ first: e.first ?? 0, rows: e.rows ?? 30 })}
            rowsPerPageOptions={[30, 50, 100]}
            loading={logLoading}
            emptyMessage="Действий бота пока не было"
          >
            <Column
              field="created_at"
              header="Дата (местное время)"
              body={(row: BotLogEntry) => shortDate(row.created_at)}
              className={styles.colDate}
              headerClassName={styles.colDate}
            />
            <Column
              field="status"
              header="Результат"
              body={statusBody}
              className={styles.colStatus}
              headerClassName={styles.colStatus}
            />
            <Column
              field="action"
              header="Действие"
              body={(row: BotLogEntry) => ACTION_LABELS[row.action] || row.action || '—'}
              className={styles.colAction}
              headerClassName={styles.colAction}
            />
            <Column
              field="chat_id"
              header="Чат"
              body={(row: BotLogEntry) => (row.chat_id === null ? '—' : row.chat_id)}
              className={styles.colChat}
              headerClassName={styles.colChat}
            />
            <Column
              header="Детали"
              body={(row: BotLogEntry) => (row.details ? (
                <Button
                  label={truncate(row.details)}
                  text
                  size="small"
                  className="p-button-link"
                  onClick={() => setDetail(row)}
                />
              ) : <span>—</span>)}
            />
            <Column
              header="Ошибка"
              body={(row: BotLogEntry) => (row.error ? (
                <Button
                  label={truncate(row.error)}
                  text
                  size="small"
                  className="p-button-link"
                  onClick={() => setDetail(row)}
                />
              ) : <span>—</span>)}
            />
          </PagedTable>
        </TabPanel>

        <TabPanel header="Пользователи">
          <Notice text={userError} className="mb-3" />
          {userLoading ? <span className="muted">Загрузка…</span> : null}
          <DataTable
            value={users}
            size="small"
            stripedRows
            loading={userLoading}
            emptyMessage="Подписчиков пока нет"
            className={styles.table}
          >
            <Column
              field="chat_id"
              header="Chat ID"
              className={styles.colChat}
              headerClassName={styles.colChat}
            />
            <Column
              field="added_at"
              header="Добавлен (местное время)"
              body={(row: TgUserEntry) => shortDate(row.added_at)}
              className={styles.colDate}
              headerClassName={styles.colDate}
            />
          </DataTable>
        </TabPanel>
      </TabView>

      <Dialog
        header="Детали события"
        visible={!!detail}
        modal
        className={styles.dialog}
        onHide={() => setDetail(null)}
      >
        {detail ? (
          <div className={styles.detail}>
            <p className={styles.dialogLabel}>
              {shortDate(detail.created_at)} · {ACTION_LABELS[detail.action] || detail.action}
              {' · '}{STATUS_LABELS[detail.status] || detail.status}
            </p>
            <p className={styles.dialogLabel}>Детали</p>
            <pre className={styles.preWrap}>{detail.details || '—'}</pre>
            <p className={styles.dialogLabel}>Ошибка</p>
            <pre className={`${styles.preWrap} ${styles.errorText}`}>{detail.error || '—'}</pre>
          </div>
        ) : null}
      </Dialog>
    </Card>
  );
}
