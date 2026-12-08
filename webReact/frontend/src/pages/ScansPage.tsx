import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { Dialog } from 'primereact/dialog';
import { ProgressBar } from 'primereact/progressbar';

import { forceScan, getScanStatus, ScanStatus } from '../api/scanStatus';
import DocumentsTable from '../components/DocumentsTable';
import FileLink from '../components/FileLink';
import { LoadingBlock, Notice } from '../components/PageState';
import PagedTable from '../components/PagedTable';
import { getScanDayRuns, getScanDays } from '../generated/seafilesApi';
import styles from './ScansPage.module.css';

export default function ScansPage() {
  const [rows, setRows] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [page, setPage] = useState({ first: 0, rows: 30 });
  const [scanStatus, setScanStatus] = useState<ScanStatus | null>(null);
  const [statusError, setStatusError] = useState('');
  const [forcing, setForcing] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyDay, setHistoryDay] = useState(() => new Date().toLocaleDateString('sv-SE'));
  const [historyData, setHistoryData] = useState<any>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const navigate = useNavigate();

  const loadStatus = async () => {
    try {
      setScanStatus(await getScanStatus());
      setStatusError('');
    } catch (e: any) {
      setStatusError(e?.message || 'Ошибка загрузки состояния сканирования');
    }
  };

  const onForce = async () => {
    setForcing(true); setStatusError('');
    try {
      await forceScan();
      await loadStatus();
    } catch (e: any) {
      setStatusError(e?.message || 'Ошибка запуска сканирования');
    } finally {
      setForcing(false);
    }
  };

  useEffect(() => {
    loadStatus();
    // Пока идёт сканирование, прогресс полезно обновлять чаще.
    const timer = window.setInterval(loadStatus, scanStatus?.running ? 5000 : 15000);
    return () => window.clearInterval(timer);
  }, [scanStatus?.running]);

  const loadHistory = async (day = historyDay) => {
    if (!day) return;
    setHistoryLoading(true); setHistoryError('');
    try {
      const res = await getScanDayRuns(day, { limit: 100, file_limit: 100 } as any);
      setHistoryData((res as any).data ?? res);
    } catch (e: any) {
      setHistoryError(e?.message || 'Ошибка загрузки сканирований за день');
      setHistoryData(null);
    } finally {
      setHistoryLoading(false);
    }
  };

  const openHistory = () => {
    const today = new Date().toLocaleDateString('sv-SE');
    setHistoryDay(today);
    setHistoryOpen(true);
    loadHistory(today);
  };

  const shortDate = (value?: string | null) => value ? String(value).slice(0, 16) : '—';
  const statusLabel = () => {
    if (!scanStatus) return '—';
    if (scanStatus.running) {
      const base = `Идёт сканирование (run #${scanStatus.active_run_id})`;
      const progress = scanStatus.progress;
      if (progress?.total) {
        return `${base}: ${progress.processed} из ${progress.total} файлов (${progress.percent ?? 0}%)`;
      }
      if (progress && progress.processed > 0) {
        return `${base}: обработано файлов — ${progress.processed}`;
      }
      return base;
    }
    if (scanStatus.force_requested) return 'Запрошено внеочередное сканирование';
    if (scanStatus.reason === 'weekend-disabled') return 'Сканирование по выходным отключено';
    if (scanStatus.reason === 'weekday-disabled') return 'Сканирование по будням отключено';
    if (scanStatus.reason === 'outside-window') return 'Вне окна расписания';
    if (scanStatus.allowed) return 'Ожидание по расписанию';
    return 'Вне окна расписания';
  };

  const load = async (first = page.first, limit = page.rows) => {
    setLoading(true); setError('');
    try {
      const res = await getScanDays({ limit, offset: first } as any);
      const data: any = (res as any).data ?? res;
      setRows(data.items || []);
      setTotal(data.total || 0);
    } catch (e: any) {
      setError(e?.message || 'Ошибка загрузки');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(page.first, page.rows); }, [page.first, page.rows]);

  return (
    <>
      <Card className="page-card" title="Состояние сканирования">
        <Notice text={statusError} className="mb-3" />
        <div className={`toolbar-gap mb-3 ${styles.toolbar}`}>
          <span>
            <b>Время последнего сканирования:</b>{' '}
            {scanStatus?.last_scan_at ? String(scanStatus.last_scan_at).slice(0, 19).replace('T', ' ') : '—'}
          </span>
          <span>
            <b>Следующее сканирование:</b> {shortDate(scanStatus?.next_run_at)}
            {scanStatus ? ` (через ~${Math.ceil(scanStatus.wait_seconds / 60)} мин)` : ''}
          </span>
          <span><b>Сейчас:</b> {statusLabel()}</span>
        </div>
        {scanStatus?.running ? (
          <div className={`mb-3 ${styles.progress}`}>
            <ProgressBar
              value={scanStatus.progress?.percent ?? 0}
              mode={scanStatus.progress?.total ? 'determinate' : 'indeterminate'}
              showValue={Boolean(scanStatus.progress?.total)}
            />
            <div className="muted mt-1">
              {scanStatus.progress?.total
                ? `Обработано ${scanStatus.progress.processed} из ${scanStatus.progress.total} файлов`
                : 'Идёт подготовка списка файлов…'}
              {scanStatus.active_run?.started_at
                ? ` · начало: ${String(scanStatus.active_run.started_at).slice(0, 19).replace('T', ' ')}`
                : ''}
            </div>
          </div>
        ) : null}
        <div className="toolbar-gap">
          <Button label="Обновить" icon="pi pi-refresh" text onClick={loadStatus} />
          <Button
            label="Сканирования за день"
            icon="pi pi-list"
            severity="secondary"
            onClick={openHistory}
          />
          <Button
            label="Принудительное сканирование"
            icon="pi pi-play"
            severity="secondary"
            loading={forcing}
            disabled={!scanStatus || scanStatus.running || scanStatus.force_requested}
            onClick={onForce}
          />
        </div>
      </Card>
      <Card className="page-card" title="Сканирования">
        <Notice text={error} className="mb-3" />
        <PagedTable
          value={rows}
          total={total}
          first={page.first}
          rows={page.rows}
          onPage={(e) => setPage({ first: e.first ?? 0, rows: e.rows ?? 30 })}
          rowsPerPageOptions={[30, 50, 100]}
          loading={loading}
          onRowClick={(e) => e.data?.day && navigate(`/scans/${e.data.day}`)}
        >
          <Column field="day" header="День" sortable />
          <Column field="runs" header="Запусков" />
          <Column field="total" header="Всего" />
          <Column field="added" header="Добавлено" />
          <Column field="changed" header="Изменено" />
          <Column field="failed" header="Ошибки" />
          <Column
            header=""
            body={(row: any) => (
              <Button
                label="Открыть"
                text
                size="small"
                onClick={() => navigate(`/scans/${row.day}`)}
              />
            )}
            className={styles.colOpen}
            headerClassName={styles.colOpen}
          />
        </PagedTable>
      </Card>
      <Dialog
        header={`Сканирования за ${historyDay || 'выбранный день'}`}
        visible={historyOpen}
        onHide={() => setHistoryOpen(false)}
        className={styles.dialog}
        modal
      >
        <div className="toolbar-gap mb-3">
          <label htmlFor="history-day"><b>День:</b></label>
          <input
            id="history-day"
            type="date"
            value={historyDay}
            onChange={(e) => setHistoryDay(e.target.value)}
          />
          <Button label="Показать" icon="pi pi-search" size="small" onClick={() => loadHistory()} />
        </div>
        <Notice text={historyError} className="mb-3" />
        {historyLoading ? (
          <LoadingBlock />
        ) : historyData?.items?.length ? (
          <div className={styles.historyList}>
            {historyData.items.map((run: any) => (
              <div key={run.id} className={`mb-3 p-2 ${styles.runCard}`}>
                <div className="mb-2">
                  <b>#{run.id}</b> · {String(run.started_at || '').slice(0, 19).replace('T', ' ')} · {run.status || '—'}
                  {' · '}Новые: {run.added_count ?? 0} · Новые версии: {run.changed_count ?? 0} · Переконвертировано: {run.converted_count ?? 0}
                </div>
                <details open>
                  <summary>Новые файлы ({run.added_files?.length || 0} из {run.added_count ?? 0})</summary>
                  <ul>
                    {(run.added_files || []).map((f: any) => (
                      <li key={f.id}>
                        <FileLink
                          name={f.original_name || `#${f.id}`}
                          url={f.has_pdf ? `/api/scans/files/${f.id}/pdf` : null}
                        />
                        {f.path_in_seafile ? <span className="muted ml-2">{f.path_in_seafile}</span> : null}
                      </li>
                    ))}
                    {!run.added_files?.length && <li className="muted">Нет</li>}
                  </ul>
                </details>
                <details>
                  <summary>Новые версии исходников ({run.changed_files?.length || 0} из {run.changed_count ?? 0})</summary>
                  <ul>
                    {(run.changed_files || []).map((f: any) => (
                      <li key={f.id}>
                        <FileLink
                          name={f.original_name || `#${f.id}`}
                          url={f.has_pdf ? `/api/scans/files/${f.id}/pdf` : null}
                        />
                        {f.path_in_seafile ? <span className="muted ml-2">{f.path_in_seafile}</span> : null}
                      </li>
                    ))}
                    {!run.changed_files?.length && <li className="muted">Нет</li>}
                  </ul>
                </details>
                <details>
                  <summary>Переконвертировано без изменений ({run.converted_files?.length || 0} из {run.converted_count ?? 0})</summary>
                  <ul>
                    {(run.converted_files || []).map((f: any) => (
                      <li key={f.id}>
                        <FileLink
                          name={f.original_name || `#${f.id}`}
                          url={f.has_pdf ? `/api/scans/files/${f.id}/pdf` : null}
                        />
                        {f.path_in_seafile ? <span className="muted ml-2">{f.path_in_seafile}</span> : null}
                      </li>
                    ))}
                    {!run.converted_files?.length && <li className="muted">Нет</li>}
                  </ul>
                </details>
              </div>
            ))}
          </div>
        ) : (
          <div className="muted">Нет сканирований за выбранный день.</div>
        )}
      </Dialog>
      <DocumentsTable />
    </>
  );
}
