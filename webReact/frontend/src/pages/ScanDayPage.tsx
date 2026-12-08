import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { Button } from 'primereact/button';
import { InputText } from 'primereact/inputtext';
import FileLink from '../components/FileLink';
import { Notice } from '../components/PageState';
import PagedTable from '../components/PagedTable';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import VersionsDialog from '../components/VersionsDialog';
import { emailProcessed, getScanDay, getScanDayRuns, getScanFileVersions, openScanFile } from '../generated/seafilesApi';
import styles from './ScanDayPage.module.css';

export default function ScanDayPage() {
  const { day } = useParams();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [page, setPage] = useState({ first: 0, rows: 50 });
  const [versions, setVersions] = useState<{ open: boolean; loading: boolean; error: string; data: any }>(
    { open: false, loading: false, error: '', data: null },
  );
  const [runs, setRuns] = useState<any[]>([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [runsError, setRunsError] = useState('');
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sort, setSort] = useState<{ field: string | null; order: 1 | 0 | -1 }>(
    { field: null, order: 0 },
  );

  const load = async (first = page.first, limit = page.rows) => {
    if (!day) return;
    setLoading(true); setError(''); setInfo('');
    const params: Record<string, string | number> = {
      file_limit: limit,
      file_offset: first,
      status: 'added,changed',
    };
    if (debouncedSearch) params.search = debouncedSearch;
    if (sort.field && sort.order) {
      params.sort_by = sort.field;
      params.sort_order = sort.order === 1 ? 'asc' : 'desc';
    }
    try {
      const res = await getScanDay(day, params as any);
      setData((res as any).data ?? res);
    } catch (e: any) {
      setError(e?.message || 'Ошибка загрузки');
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search.trim());
      setPage(p => (p.first === 0 ? p : { ...p, first: 0 }));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => { setPage(p => ({ ...p, first: 0 })); }, [day]);
  useEffect(() => {
    load(page.first, page.rows);
  }, [day, page.first, page.rows, debouncedSearch, sort.field, sort.order]);

  const onSort = (event: any) => {
    const order: 1 | 0 | -1 = event.sortOrder || 0;
    setSort({ field: order ? event.sortField : null, order });
    setPage(p => ({ ...p, first: 0 }));
  };

  useEffect(() => {
    let alive = true;
    if (!day) return;
    setRunsLoading(true); setRunsError('');
    getScanDayRuns(day, { limit: 100, file_limit: 200 } as any)
      .then((res: any) => { if (alive) setRuns((res?.data ?? res)?.items || []); })
      .catch((e: any) => { if (alive) setRunsError(e?.message || 'Ошибка загрузки запусков'); })
      .finally(() => { if (alive) setRunsLoading(false); });
    return () => { alive = false; };
  }, [day]);

  const openVersions = async (fileId: number) => {
    setVersions({ open: true, loading: true, error: '', data: null });
    try {
      const res = await getScanFileVersions(fileId);
      setVersions({ open: true, loading: false, error: '', data: (res as any).data ?? res });
    } catch (e: any) {
      setVersions({ open: true, loading: false, error: e?.message || 'Ошибка', data: null });
    }
  };

  const sendPdf = async (row: any) => {
    if (!row?.id || sendingId != null) return;
    const label = row.original_name || String(row.id);
    const toastId = emailStart(`Отправляем: ${label}`);
    setSendingId(row.id);
    setError('');
    setInfo('');
    try {
      const openRes = await openScanFile(row.id);
      const openPayload: any = (openRes as any).data ?? openRes;
      if (openPayload?.kind !== 'pdf' || !openPayload?.id) {
        throw new Error('PDF для этого файла не найден');
      }
      const res = await emailProcessed(openPayload.id);
      const payload: any = (res as any).data ?? res;
      if (payload?.ok === false) {
        const message = payload.error || 'Не удалось отправить письмо';
        setError(message);
        emailError(toastId, message);
      } else {
        const message = `Письмо отправлено: ${label}`;
        setInfo(message);
        emailSuccess(toastId, message);
      }
    } catch (e: any) {
      const message = e?.message || 'Не удалось отправить письмо';
      setError(message);
      emailError(toastId, message);
    } finally {
      setSendingId(null);
    }
  };

  const files = data?.files?.items || [];
  const filesTotal = data?.files?.total || 0;
  const summary = data?.summary || {};


  return (
    <Card className="page-card" title={<span>Сканирования за {day} <Link to="/scans" className="ml-2 text-sm">(назад)</Link></span>}>
      <Notice text={error} className="mb-3" />
      <Notice text={info} severity="success" className="mb-3" />
      <div className="muted mb-3">Запусков: {summary.runs ?? 0} | Всего: {summary.total ?? 0} | Новые файлы: {summary.added ?? 0} | Новые версии: {summary.changed ?? 0} | Переконвертировано: {summary.converted ?? 0} | Ошибки: {summary.failed ?? 0}</div>

      <Notice text={runsError} className="mb-3" />
      <div className="mb-4">
        <h3 className="mt-0 mb-2">Запуски за день</h3>
        {runsLoading ? (
          <div className="muted">Загрузка запусков…</div>
        ) : runs.length ? (
          <div className={styles.runsList}>
            {runs.map((run: any) => (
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
          <div className="muted">Нет запусков за этот день.</div>
        )}
      </div>

      <div className={styles.tableToolbar}>
        <span className="muted">Новые и изменённые файлы: {filesTotal}</span>
        <span className="p-input-icon-left">
          <i className="pi pi-search" />
          <InputText
            value={search}
            onChange={(e) => setSearch(e.target.value || '')}
            placeholder="Поиск файла"
            className={styles.search}
          />
        </span>
      </div>
      <PagedTable
        value={files}
        total={filesTotal}
        first={page.first}
        rows={page.rows}
        onPage={(e) => setPage({ first: e.first ?? 0, rows: e.rows ?? 50 })}
        rowsPerPageOptions={[50, 100, 200]}
        loading={loading}
        emptyMessage="Нет файлов за этот день"
        sortField={sort.field || undefined}
        sortOrder={sort.order}
        onSort={onSort}
      >
        <Column field="run_id" header="Run" sortable className={styles.colRun} headerClassName={styles.colRun} />
        <Column field="started_at" header="Время" body={(r: any) => (r.started_at || '').slice(11, 19)} sortable className={styles.colTime} headerClassName={styles.colTime} />
        <Column field="original_name" header="Файл" sortable body={(r: any) => (
          <FileLink
            name={r.original_name || '(без имени)'}
            url={r.has_pdf ? `/api/scans/files/${r.id}/pdf` : null}
          />
        )} />
        <Column field="action" header="Действие" sortable className={styles.colAction} headerClassName={styles.colAction} />
        <Column field="status" header="Статус" sortable className={styles.colStatus} headerClassName={styles.colStatus} />
        <Column
          header="Почта"
          body={(r: any) => (
            <Button
              icon="pi pi-envelope"
              text
              rounded
              size="small"
              severity="secondary"
              aria-label="Отправить PDF по почте"
              loading={sendingId === r.id}
              disabled={!r.has_pdf || (sendingId != null && sendingId !== r.id)}
              onClick={() => sendPdf(r)}
            />
          )}
          className={styles.colEmail}
          headerClassName={styles.colEmail}
        />
        <Column header="Версии" body={(r: any) => <Button label="Версии" text size="small" onClick={() => openVersions(r.id)} />} className={styles.colVersions} headerClassName={styles.colVersions} />
      </PagedTable>

      <VersionsDialog
        open={versions.open}
        loading={versions.loading}
        error={versions.error}
        data={versions.data}
        onHide={() => setVersions((v) => ({ ...v, open: false }))}
      />
    </Card>
  );
}
