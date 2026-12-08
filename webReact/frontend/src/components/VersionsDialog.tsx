import React, { useEffect, useState } from 'react';
import { Dialog } from 'primereact/dialog';
import { DataTable } from 'primereact/datatable';
import { Column } from 'primereact/column';
import { Button } from 'primereact/button';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { authUrl } from '../api';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import { emailSource, getGetSourcePdfDiffUrl } from '../generated/seafilesApi';
import styles from './VersionsDialog.module.css';

type VersionsDialogProps = {
  open: boolean;
  loading: boolean;
  error: string;
  data: any;
  onHide: () => void;
};

export default function VersionsDialog({ open, loading, error, data, onHide }: VersionsDialogProps) {
  const [selected, setSelected] = useState<number[]>([]);
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [info, setInfo] = useState('');
  const [sendError, setSendError] = useState('');
  const items: any[] = data?.items || [];

  useEffect(() => { setSelected([]); setInfo(''); setSendError(''); }, [open, data]);

  const diffUrl = () => {
    if (selected.length !== 2) return null;
    const [a, b] = [...selected].sort((x, y) => x - y);
    try {
      return authUrl(getGetSourcePdfDiffUrl({ left: a, right: b } as any));
    } catch {
      return authUrl(`/api/sources/diff/pdf?left=${a}&right=${b}`);
    }
  };

  const setVersionSelected = (id: number, checked: boolean) => {
    setSelected((prev) => {
      if (!checked) return prev.filter((x) => x !== id);
      if (prev.includes(id)) return prev;
      if (prev.length >= 2) return [prev[1], id];
      return [...prev, id];
    });
  };

  const sendVersion = async (sourceId: number) => {
    if (sendingId != null) return;
    const toastId = emailStart(`Отправляем версию #${sourceId}`);
    setSendingId(sourceId);
    setInfo('');
    setSendError('');
    try {
      const res = await emailSource(sourceId);
      const payload: any = (res as any).data ?? res;
      if (payload?.ok === false) {
        const message = payload.error || 'Не удалось отправить письмо';
        setSendError(message);
        emailError(toastId, message);
      } else {
        const message = `Письмо отправлено (версия #${sourceId})`;
        setInfo(message);
        emailSuccess(toastId, message);
      }
    } catch (e: any) {
      const message = e?.message || 'Не удалось отправить письмо';
      setSendError(message);
      emailError(toastId, message);
    } finally {
      setSendingId(null);
    }
  };

  return (
    <Dialog
      header={data?.original_name || 'Версии'}
      visible={open}
      className={styles.dialog}
      onHide={onHide}
      maximizable
    >
      {loading ? <div className="flex justify-content-center p-4"><ProgressSpinner /></div> : null}
      {error ? <Message severity="error" text={error} className="mb-2" /> : null}
      {sendError ? <Message severity="error" text={sendError} className="mb-2" /> : null}
      {info ? <Message severity="success" text={info} className="mb-2" /> : null}
      {data ? (
        <>
          <div className="muted mb-2 mono">{data.path_in_seafile}</div>
          <div className="toolbar-gap mb-2">
            <span className="muted">Выбрано для diff: {selected.length}/2</span>
            {diffUrl() ? (
              <a href={diffUrl()!} target="_blank" rel="noreferrer">
                <Button label="Открыть visual PDF diff" icon="pi pi-clone" size="small" />
              </a>
            ) : (
              <Button label="Открыть visual PDF diff" icon="pi pi-clone" size="small" disabled />
            )}
            <Button
              label="Отправить по почте"
              icon="pi pi-envelope"
              size="small"
              severity="secondary"
              loading={selected.length === 1 && sendingId === selected[0]}
              disabled={selected.length !== 1 || sendingId != null}
              onClick={() => sendVersion(selected[0])}
            />
          </div>
          <DataTable
            key={`versions-${selected.join('-')}-${items.length}`}
            value={items}
            size="small"
            stripedRows
          >
            <Column header="Diff" body={(v: any) => v.has_pdf ? (
              <input
                type="checkbox"
                aria-label={`Выбрать версию ${v.version_num ?? v.id} для сравнения`}
                checked={selected.includes(v.id)}
                onChange={(e) => setVersionSelected(v.id, e.target.checked)}
                className={styles.checkbox}
              />
            ) : null} className={styles.colDiff} headerClassName={styles.colDiff} />
            <Column field="id" header="ID" className={styles.colId} headerClassName={styles.colId} />
            <Column header="Версия" body={(v: any) => v.version_num != null ? `v${v.version_num}` : ''} className={styles.colVersion} headerClassName={styles.colVersion} />
            <Column field="file_size_h" header="Размер" className={styles.colSize} headerClassName={styles.colSize} />
            <Column header="Дата" body={(v: any) => String(v.file_created_local || v.created_local || v.created_at || '').slice(0, 16)} />
            <Column header="SHA" body={(v: any) => String(v.sha256_short || v.sha256 || '').slice(0, 16)} />
            <Column
              header="Ссылки"
              body={(v: any) => (
                <span className="toolbar-gap">
                  <a href={authUrl(`/api/sources/${v.id}/download`)} target="_blank" rel="noreferrer">Source</a>
                  {v.has_pdf ? <a href={authUrl(v.pdf_url || `/api/sources/${v.id}/pdf`)} target="_blank" rel="noreferrer">PDF</a> : null}
                  <Button
                    icon="pi pi-envelope"
                    text
                    rounded
                    size="small"
                    severity="secondary"
                    aria-label="Отправить версию по почте"
                    loading={sendingId === v.id}
                    disabled={sendingId != null && sendingId !== v.id}
                    onClick={() => sendVersion(v.id)}
                  />
                </span>
              )}
            />
          </DataTable>
        </>
      ) : null}
    </Dialog>
  );
}
