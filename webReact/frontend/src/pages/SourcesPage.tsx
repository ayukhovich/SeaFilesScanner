import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Card } from 'primereact/card';

import { Column } from 'primereact/column';
import { Button } from 'primereact/button';
import { Splitter, SplitterPanel } from 'primereact/splitter';

import FileLink from '../components/FileLink';
import FolderTree from '../components/FolderTree';
import { Notice } from '../components/PageState';
import PagedTable from '../components/PagedTable';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import VersionsDialog from '../components/VersionsDialog';
import { emailSource, getSources, getStats, getSourceVersions } from '../generated/seafilesApi';
import styles from './SourcesPage.module.css';

export default function SourcesPage() {
  const [rows, setRows] = useState<any[]>([]);
  const [folders, setFolders] = useState<any[]>([]);
  const [folder, setFolder] = useState('');
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [page, setPage] = useState({ first: 0, rows: 50 });
  const [versions, setVersions] = useState<{ open: boolean; loading: boolean; error: string; data: any }>(
    { open: false, loading: false, error: '', data: null },
  );
  const [searchParams, setSearchParams] = useSearchParams();



  const load = async (first = page.first, limit = page.rows, selectedFolder = folder) => {
    setLoading(true); setError(''); setInfo('');
    try {
      const res = await getSources({
        limit,
        offset: first,
        sort: 'date',
        folder: selectedFolder || undefined,
      } as any);
      const d: any = (res as any).data ?? res;
      setRows(d.items || []);
      setTotal(d.total || 0);
    } catch (e: any) {
      setError(e?.message || 'Ошибка загрузки');
    } finally {
      setLoading(false);
    }
  };

  const loadFolders = async () => {
    try {
      const res = await getStats({ tab: 'sources' } as any);
      const d: any = (res as any).data ?? res;
      setFolders(d.folders || []);
    } catch {
      setFolders([]);
    }
  };

  useEffect(() => { loadFolders(); }, []);
  useEffect(() => { load(page.first, page.rows); }, [page.first, page.rows, folder]);

  const handleFolderChange = (next: string) => {
    setFolder(next);
    setPage((p) => ({ ...p, first: 0 }));
  };

  const openVersions = async (sid?: number) => {
    if (!sid) return;
    setVersions({ open: true, loading: true, error: '', data: null });
    try {
      const res = await getSourceVersions(sid);
      setVersions({ open: true, loading: false, error: '', data: (res as any).data ?? res });
    } catch (e: any) {
      setVersions({ open: true, loading: false, error: e?.message || 'Ошибка', data: null });
    }
  };

  const sendLatest = async (row: any) => {
    const id = row?.latest?.id;
    if (!id || sendingId != null) return;
    const label = row.original_name || row.latest?.original_name || String(id);
    const toastId = emailStart(`Отправляем: ${label}`);
    setSendingId(id);
    setError('');
    setInfo('');
    try {
      const res = await emailSource(id);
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

  useEffect(() => {
    const raw = searchParams.get('source');
    if (!raw) return;
    const sid = Number(raw);
    const next = new URLSearchParams(searchParams);
    next.delete('source');
    setSearchParams(next, { replace: true });
    if (Number.isFinite(sid) && sid > 0) void openVersions(sid);
  }, [searchParams]);


  const nameBody = (row: any) => {
    const latest = row.latest || {};
    const name = row.original_name || latest.original_name || '(без имени)';
    const id = latest.id;
    const url = latest.has_pdf ? `/api/sources/${id}/pdf` : (id ? `/api/sources/${id}/download` : null);
    return (
      <span className="flex align-items-center gap-2">
        <FileLink name={name} url={url} />
        <Button
          icon="pi pi-envelope"
          text
          rounded
          size="small"
          severity="secondary"
          aria-label="Отправить по почте"
          loading={sendingId === id}
          disabled={!id || (sendingId != null && sendingId !== id)}
          onClick={() => sendLatest(row)}
        />
        <Button label="Версии" text size="small" onClick={() => openVersions(id)} />
      </span>
    );
  };


  return (
    <Card className="page-card" title="Исходники">
      <Notice text={error} className="mb-3" />
      <Notice text={info} severity="success" className="mb-3" />
      <Splitter className={`${styles.splitter} mt-3`} layout="horizontal" gutterSize={8}>
        <SplitterPanel size={24} minSize={15}>
          <FolderTree
            folders={folders}
            folder={folder}
            onFolderChange={handleFolderChange}
          />
        </SplitterPanel>
        <SplitterPanel size={76} minSize={40}>
          <div className={styles.filesPanel}>
          <PagedTable
            value={rows}
            total={total}
            first={page.first}
            rows={page.rows}
            onPage={(e) => setPage({ first: e.first ?? 0, rows: e.rows ?? 50 })}
            rowsPerPageOptions={[50, 100]}
            loading={loading}
            className="w-full-table"
          >
            <Column header="Файл" body={nameBody} />
            <Column field="path_in_seafile" header="Путь" />
            <Column field="versions_count" header="Версий" className={styles.colVersionsCount} headerClassName={styles.colVersionsCount} />
            <Column header="Дата" body={(r: any) => ((r.latest?.created_local || r.latest?.created_at || '') + '').slice(0, 16)} className={styles.colDate} headerClassName={styles.colDate} />
          </PagedTable>
          </div>
        </SplitterPanel>
      </Splitter>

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
