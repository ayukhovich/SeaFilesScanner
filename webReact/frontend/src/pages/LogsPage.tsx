import { useEffect, useState } from 'react';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { Dialog } from 'primereact/dialog';
import { Dropdown } from 'primereact/dropdown';
import { InputText } from 'primereact/inputtext';

import {
  getEmailLogs,
  getSettingsLogs,
  type EmailLogEntry,
  type SettingsChangeEntry,
} from '../api/logs';
import { getAppSettings, type AppSettings } from '../api/settings';
import { Notice } from '../components/PageState';
import PagedTable from '../components/PagedTable';
import styles from './LogsPage.module.css';

const REASON_LABELS: Record<string, string> = {
  hourly_report: 'Почасовой отчёт',
  daily_report: 'Ежедневный отчёт',
  source_version: 'Версия исходника',
  processed_file: 'Обработанный файл',
  other: 'Прочее',
};

const STATUS_CLASSES: Record<string, string> = {
  sent: styles.statusSent,
  failed: styles.statusFailed,
  skipped: styles.statusSkipped,
};

const STATUS_LABELS: Record<string, string> = {
  sent: 'Отправлено',
  failed: 'Ошибка',
  skipped: 'Пропущено',
};

const MAIL_TYPE_LABELS: Record<string, string> = {
  planned: 'Плановая',
  unscheduled: 'Внеплановая',
};

const STATUS_OPTIONS = [
  { label: 'Все', value: '' },
  { label: 'Отправлено', value: 'sent' },
  { label: 'Ошибка', value: 'failed' },
  { label: 'Пропущено', value: 'skipped' },
];

const TYPE_OPTIONS = [
  { label: 'Все', value: '' },
  { label: 'Плановая', value: 'planned' },
  { label: 'Внеплановая', value: 'unscheduled' },
];

const SCOPE_OPTIONS = [
  { label: 'Все', value: '' },
  { label: 'Настройки', value: 'settings' },
  { label: 'Шаблоны писем', value: 'email-templates' },
];

// SQLite CURRENT_TIMESTAMP хранит naive UTC ("YYYY-MM-DD HH:MM:SS").
// Добавляем Z только если смещения нет, чтобы браузер корректно перевёл время
// в таймзону клиента.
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

const plainText = (html: string | null): string => {
  if (!html) return '';
  return html
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|h[1-6]|tr)>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/\n[ \t]+/g, '\n')
    .replace(/[ \t]{2,}/g, ' ')
    .trim();
};

const truncate = (value: unknown, max = 100): string => {
  const text = value === null || value === undefined ? '' : String(value);
  return text.length > max ? `${text.slice(0, max)}…` : text;
};

function formatChanges(raw: string): string {
  try {
    const parsed = JSON.parse(raw) as Record<string, { old?: unknown; new?: unknown }>;
    return Object.entries(parsed)
      .map(([key, value]) => `${key}: ${truncate(value?.old, 60)} → ${truncate(value?.new, 60)}`)
      .join('\n');
  } catch {
    return raw;
  }
}

const shortLocalTime = (value: Date): string => value.toLocaleString('ru-RU', {
  day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
});

// Старые записи журнала содержат короткую причину без времени.
// Подставляем понятное объяснение на основе текущих настроек и последней отправки.
function explainLastSkip(
  entry: EmailLogEntry,
  settings: AppSettings | null,
  lastSent: EmailLogEntry | null,
): string {
  const text = entry.error || entry.details || 'причина не указана';
  if (text !== 'Интервал ещё не истёк') return text;

  const last = toLocalDate(lastSent?.created_at);
  if (!settings || !last) {
    return 'после последней отправки не прошёл заданный интервал';
  }
  const day = last.getDay();
  const hours = day === 0 || day === 6
    ? settings.hourly_email_weekend_interval_hours
    : settings.hourly_email_weekday_interval_hours;
  const next = new Date(last);
  next.setHours(next.getHours() + hours);
  return (
    `после последней отправки (${shortLocalTime(last)}) не прошёл интервал ${hours} ч; `
    + `следующая попытка не раньше ${shortLocalTime(next)}`
  );
}

export default function LogsPage() {
  const [emailRows, setEmailRows] = useState<EmailLogEntry[]>([]);
  const [emailTotal, setEmailTotal] = useState(0);
  const [emailPage, setEmailPage] = useState({ first: 0, rows: 30 });
  const [status, setStatus] = useState('');
  const [reason, setReason] = useState('');
  const [mailType, setMailType] = useState('');
  const [messageDialog, setMessageDialog] = useState<EmailLogEntry | null>(null);
  const [detailsDialog, setDetailsDialog] = useState<EmailLogEntry | null>(null);
  const [emailError, setEmailError] = useState('');
  const [emailLoading, setEmailLoading] = useState(false);

  const [settingsRows, setSettingsRows] = useState<SettingsChangeEntry[]>([]);
  const [settingsTotal, setSettingsTotal] = useState(0);
  const [settingsPage, setSettingsPage] = useState({ first: 0, rows: 30 });
  const [scope, setScope] = useState('');
  const [settingsError, setSettingsError] = useState('');
  const [settingsLoading, setSettingsLoading] = useState(false);

  const [reloadKey, setReloadKey] = useState(0);
  const [diag, setDiag] = useState<{
    settings: AppSettings | null;
    last: EmailLogEntry | null;
    lastSent: EmailLogEntry | null;
    error: string;
  }>({ settings: null, last: null, lastSent: null, error: '' });

  useEffect(() => {
    let alive = true;
    Promise.all([
      getAppSettings(),
      getEmailLogs({ limit: 1 }),
      getEmailLogs({ limit: 1, status: 'sent', reason: 'hourly_report' }),
    ])
      .then(([appSettings, last, lastSent]) => {
        if (!alive) return;
        setDiag({
          settings: appSettings,
          last: last.items?.[0] || null,
          lastSent: lastSent.items?.[0] || null,
          error: '',
        });
      })
      .catch((e: any) => {
        if (alive) setDiag((prev) => ({ ...prev, error: e?.message || 'Ошибка диагностики' }));
      });
    return () => { alive = false; };
  }, [reloadKey]);

  useEffect(() => {
    let alive = true;
    setEmailLoading(true);
    getEmailLogs({
      limit: emailPage.rows,
      offset: emailPage.first,
      status: status || undefined,
      reason: reason || undefined,
      mail_type: mailType || undefined,
    })
      .then((data) => {
        if (!alive) return;
        setEmailRows(data.items || []);
        setEmailTotal(data.total || 0);
        setEmailError('');
      })
      .catch((e: any) => {
        if (alive) setEmailError(e?.message || 'Ошибка загрузки журнала писем');
      })
      .finally(() => { if (alive) setEmailLoading(false); });
    return () => { alive = false; };
  }, [emailPage.first, emailPage.rows, status, reason, mailType, reloadKey]);

  useEffect(() => {
    let alive = true;
    setSettingsLoading(true);
    getSettingsLogs({
      limit: settingsPage.rows,
      offset: settingsPage.first,
      scope: scope || undefined,
    })
      .then((data) => {
        if (!alive) return;
        setSettingsRows(data.items || []);
        setSettingsTotal(data.total || 0);
        setSettingsError('');
      })
      .catch((e: any) => {
        if (alive) setSettingsError(e?.message || 'Ошибка загрузки журнала настроек');
      })
      .finally(() => { if (alive) setSettingsLoading(false); });
    return () => { alive = false; };
  }, [settingsPage.first, settingsPage.rows, scope, reloadKey]);

  const lastSkip = diag.last
    && diag.last.status === 'skipped'
    && diag.last.reason === 'hourly_report'
    && diag.last.mail_type === 'planned'
    ? diag.last
    : null;

  const statusBody = (row: EmailLogEntry) => (
    <span className={STATUS_CLASSES[row.status]}>
      {STATUS_LABELS[row.status] || row.status}
    </span>
  );

  const detailsBody = (row: EmailLogEntry) => {
    const text = row.error || row.details;
    return text ? (
      <Button
        label={truncate(text, 120)}
        text
        size="small"
        className="p-button-link"
        onClick={() => setDetailsDialog(row)}
      />
    ) : <span>—</span>;
  };

  return (
    <>
      <Card className="page-card" title="Диагностика почтовых отчётов">
        <Notice text={diag.error} className="mb-3" />
        <div className={`toolbar-gap ${styles.toolbar}`}>
          <span>
            <b>Почасовая отправка:</b>{' '}
            {diag.settings ? (diag.settings.hourly_email_enabled ? 'включена' : 'ОТКЛЮЧЕНА') : '—'}
          </span>
          <span>
            <b>Интервал (будни / выходные):</b>{' '}
            {diag.settings
              ? `${diag.settings.hourly_email_weekday_interval_hours} / ${diag.settings.hourly_email_weekend_interval_hours} ч`
              : '—'}
          </span>
          <span>
            <b>Последняя попытка:</b> {shortDate(diag.last?.created_at)}
            {diag.last && ` · ${STATUS_LABELS[diag.last.status] || diag.last.status}`}
          </span>
          <span><b>Последняя отправка:</b> {shortDate(diag.lastSent?.created_at)}</span>
        </div>
        {diag.settings && !diag.settings.hourly_email_enabled && (
          <Notice
            severity="warn"
            className="mt-3"
            text="Почасовой отчёт не отправляется: отправка отключена в настройках (Настройки → hourly_email_enabled)."
          />
        )}
        {diag.settings
          && diag.settings.hourly_email_enabled
          && !diag.settings.hourly_email_weekday_enabled
          && !diag.settings.hourly_email_weekend_enabled && (
          <Notice
            severity="warn"
            className="mt-3"
            text="Почасовой отчёт не отправляется: рассылка отключена и в будни, и в выходные."
          />
        )}
        {lastSkip && (
          <div className="mt-3">
            <Notice
              severity="warn"
              text={`Последняя плановая отправка пропущена: ${explainLastSkip(lastSkip, diag.settings, diag.lastSent)}`}
            />
            <Button
              className="mt-2"
              label="Подробности пропуска"
              icon="pi pi-info-circle"
              text
              size="small"
              onClick={() => setDetailsDialog(lastSkip)}
            />
          </div>
        )}
      </Card>

      <Card className="page-card" title="Журнал отправки почты">
        <Notice text={emailError} className="mb-3" />
        <div className={`toolbar-gap mb-3 ${styles.toolbar}`}>
          <label>
            Результат:{' '}
            <Dropdown
              value={status}
              options={STATUS_OPTIONS}
              onChange={(e) => {
                setStatus(e.value || '');
                setEmailPage((prev) => ({ ...prev, first: 0 }));
              }}
              placeholder="Все"
            />
          </label>
          <label>
            Тип рассылки:{' '}
            <Dropdown
              value={mailType}
              options={TYPE_OPTIONS}
              onChange={(e) => {
                setMailType(e.value || '');
                setEmailPage((prev) => ({ ...prev, first: 0 }));
              }}
              placeholder="Все"
            />
          </label>
          <label>
            Причина:{' '}
            <InputText
              value={reason}
              placeholder="hourly_report"
              onChange={(e) => {
                setReason(e.target.value || '');
                setEmailPage((prev) => ({ ...prev, first: 0 }));
              }}
            />
          </label>
          <Button
            label="Обновить"
            icon="pi pi-refresh"
            text
            loading={emailLoading}
            onClick={() => setReloadKey((value) => value + 1)}
          />
        </div>
        <PagedTable
          value={emailRows}
          total={emailTotal}
          first={emailPage.first}
          rows={emailPage.rows}
          onPage={(e) => setEmailPage({ first: e.first ?? 0, rows: e.rows ?? 30 })}
          rowsPerPageOptions={[30, 50, 100]}
          loading={emailLoading}
          emptyMessage="Писем пока не было"
        >
          <Column field="created_at" header="Дата (местное время)" body={(row: EmailLogEntry) => shortDate(row.created_at)} className={styles.colDate} headerClassName={styles.colDate} />
          <Column field="status" header="Результат" body={statusBody} className={styles.colStatus} headerClassName={styles.colStatus} />
          <Column
            field="mail_type"
            header="Тип"
            body={(row: EmailLogEntry) => MAIL_TYPE_LABELS[row.mail_type] || row.mail_type || '—'}
            className={styles.colType}
            headerClassName={styles.colType}
          />
          <Column
            field="reason"
            header="Причина"
            body={(row: EmailLogEntry) => REASON_LABELS[row.reason] || row.reason}
            className={styles.colReason}
            headerClassName={styles.colReason}
          />
          <Column field="recipients" header="Кому" body={(row: EmailLogEntry) => <span title={row.recipients || ''}>{truncate(row.recipients || '—', 60)}</span>} />
          <Column field="subject" header="Тема" body={(row: EmailLogEntry) => <span title={row.subject || ''}>{truncate(row.subject || '—', 60)}</span>} />
          <Column
            header="Текст сообщения"
            body={(row: EmailLogEntry) => {
              const text = plainText(row.message_body);
              return text ? (
                <Button
                  label={truncate(text, 70)}
                  text
                  size="small"
                  className="p-button-link"
                  onClick={() => setMessageDialog(row)}
                />
              ) : <span>—</span>;
            }}
          />
          <Column header="Детали / ошибка" body={detailsBody} />
        </PagedTable>
      </Card>

      <Card className="page-card" title="Журнал изменений настроек">
        <Notice text={settingsError} className="mb-3" />
        <div className={`toolbar-gap mb-3 ${styles.toolbar}`}>
          <label>
            Раздел:{' '}
            <Dropdown
              value={scope}
              options={SCOPE_OPTIONS}
              onChange={(e) => {
                setScope(e.value || '');
                setSettingsPage((prev) => ({ ...prev, first: 0 }));
              }}
              placeholder="Все"
            />
          </label>
          <Button
            label="Обновить"
            icon="pi pi-refresh"
            text
            loading={settingsLoading}
            onClick={() => setReloadKey((value) => value + 1)}
          />
        </div>
        <PagedTable
          value={settingsRows}
          total={settingsTotal}
          first={settingsPage.first}
          rows={settingsPage.rows}
          onPage={(e) => setSettingsPage({ first: e.first ?? 0, rows: e.rows ?? 30 })}
          rowsPerPageOptions={[30, 50, 100]}
          loading={settingsLoading}
          emptyMessage="Изменений пока не было"
        >
          <Column field="created_at" header="Дата (местное время)" body={(row: SettingsChangeEntry) => shortDate(row.created_at)} className={styles.colSettingsDate} headerClassName={styles.colSettingsDate} />
          <Column
            field="scope"
            header="Раздел"
            body={(row: SettingsChangeEntry) => row.scope === 'email-templates' ? 'Шаблоны писем' : 'Настройки'}
            className={styles.colScope}
            headerClassName={styles.colScope}
          />
          <Column field="source" header="Источник" body={(row: SettingsChangeEntry) => row.source || '—'} className={styles.colSource} headerClassName={styles.colSource} />
          <Column
            field="changes"
            header="Изменения"
            body={(row: SettingsChangeEntry) => (
              <pre className={`m-0 ${styles.preWrap}`}>
                {formatChanges(row.changes)}
              </pre>
            )}
          />
        </PagedTable>
      </Card>

      <Dialog
        header={messageDialog ? `${messageDialog.subject || 'Письмо'} · ${shortDate(messageDialog.created_at)}` : 'Письмо'}
        visible={!!messageDialog}
        modal
        className={styles.dialog}
        onHide={() => setMessageDialog(null)}
      >
        <pre className={`m-0 ${styles.preWrap}`}>
          {plainText(messageDialog?.message_body || null) || 'Текст сообщения не сохранён'}
        </pre>
      </Dialog>

      <Dialog
        header={detailsDialog ? `Детали / ошибка · ${shortDate(detailsDialog.created_at)}` : 'Детали / ошибка'}
        visible={!!detailsDialog}
        modal
        className={styles.dialog}
        onHide={() => setDetailsDialog(null)}
      >
        <div className="mb-3">
          <div className={`text-500 mb-1 ${styles.dialogLabel}`}>Детали</div>
          <pre className={`m-0 ${styles.preWrap}`}>
            {detailsDialog?.details || '—'}
          </pre>
        </div>
        <div>
          <div className={`text-500 mb-1 ${styles.dialogLabel}`}>Ошибка</div>
          <pre className={`m-0 ${styles.preWrap} ${styles.errorText}`}>
            {detailsDialog?.error || '—'}
          </pre>
        </div>
      </Dialog>
    </>
  );
}
