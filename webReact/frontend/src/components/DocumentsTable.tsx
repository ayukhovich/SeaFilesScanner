import { useEffect, useMemo, useState } from 'react';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { InputText } from 'primereact/inputtext';

import FileLink from './FileLink';
import { Notice } from './PageState';
import PagedTable from './PagedTable';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import VersionsDialog from './VersionsDialog';
import { emailProcessed, getProcessed, getSourceVersions } from '../generated/seafilesApi';
import styles from './DocumentsTable.module.css';

const DOC_ACTIONS = new Set(['add', 'edit', 'convert']);
const ACTION_LABELS: Record<string, string> = {
  add: 'Добавлен',
  edit: 'Изменён',
  convert: 'Конвертирован',
};

type DocSort = { field: string; order: 1 | 0 | -1 };

type DocumentsTableProps = {
  title?: string;
  className?: string;
  pageSize?: number;
  limit?: number;
};

export default function DocumentsTable({
  title = 'Последние добавленные/изменённые документы',
  className = 'page-card mt-3',
  pageSize = 10,
  limit = 5000,
}: DocumentsTableProps) {
  const [docs, setDocs] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState({ first: 0, rows: pageSize });
  const [sort, setSort] = useState<DocSort>({ field: 'added_at', order: -1 });
  const [versions, setVersions] = useState<{
    open: boolean;
    loading: boolean;
    error: string;
    data: any;
  }>({ open: false, loading: false, error: '', data: null });

  const load = async () => {
    setLoading(true); setError(''); setInfo('');
    try {
      const res = await getProcessed({ limit, offset: 0 } as any);
      const data: any = (res as any).data ?? res;
      setDocs(data.items || []);
    } catch (e: any) {
      setDocs([]);
      setError(e?.message || 'Ошибка загрузки документов');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [limit]);
  useEffect(() => { setPage((p) => ({ ...p, first: 0 })); }, [search]);

  const documents = useMemo(() => {
    const query = search.trim().toLowerCase();
    const list = docs.filter((row: any) => {
      const action = String(row.action || '').toLowerCase();
      if (!DOC_ACTIONS.has(action)) return false;
      if (!query) return true;
      return [
        row.original_name, row.file_name, row.path_in_seafile, row.action,
      ].some((value) => String(value ?? '').toLowerCase().includes(query));
    });

    if (!sort.order) return list;
    const field = sort.field;
    const order = sort.order;
    return [...list].sort((a: any, b: any) => {
      const left = a[field];
      const right = b[field];
      if (left == null && right == null) return 0;
      if (left == null) return 1;
      if (right == null) return -1;
      return String(left).localeCompare(String(right), undefined, {
        numeric: true,
        sensitivity: 'base',
      }) * order;
    });
  }, [docs, search, sort]);

  const pagedDocuments = useMemo(
    () => documents.slice(page.first, page.first + page.rows),
    [documents, page],
  );

  const onSort = (event: any) => {
    const order = event.sortOrder === 1 ? 1 : event.sortOrder === -1 ? -1 : 0;
    setSort({ field: String(event.sortField || 'added_at'), order });
    setPage((p) => ({ ...p, first: 0 }));
  };

  const openVersions = async (row: any) => {
    const sid = row.source_id || row.source_file_id;
    if (!sid) {
      setVersions({ open: true, loading: false, error: 'Нет данных о версиях', data: null });
      return;
    }
    setVersions({ open: true, loading: true, error: '', data: null });
    try {
      const res = await getSourceVersions(sid);
      setVersions({ open: true, loading: false, error: '', data: (res as any).data ?? res });
    } catch (e: any) {
      setVersions({ open: true, loading: false, error: e?.message || 'Ошибка', data: null });
    }
  };

  const sendPdf = async (row: any) => {
    const id = row.id;
    if (!id || sendingId != null) return;
    const label = row.original_name || row.file_name || String(id);
    const toastId = emailStart(`Отправляем: ${label}`);
    setSendingId(id);
    setError('');
    setInfo('');
    try {
      const res = await emailProcessed(id);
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

  const nameBody = (row: any) => (
    <FileLink
      name={row.original_name || row.file_name || '(без имени)'}
      url={row.pdf_url}
    />
  );

  const actionBody = (row: any) => {
    const action = String(row.action || '').toLowerCase();
    return ACTION_LABELS[action] || action;
  };

  const dateBody = (row: any) => String(row.added_at || row.created_at || '').slice(0, 16);

  return (
    <Card className={className} title={title}>
      <div className="toolbar-gap mb-3">
        <span className="p-input-icon-left">
          <i className="pi pi-search" />
          <InputText
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по документам"
          />
        </span>
        <span className="muted">{documents.length} из {docs.length}</span>
        <Button label="Обновить" icon="pi pi-refresh" text onClick={load} />
      </div>
      <Notice text={error} className="mb-3" />
      <Notice text={info} severity="success" className="mb-3" />
      <PagedTable
        value={pagedDocuments}
        total={documents.length}
        first={page.first}
        rows={page.rows}
        onPage={(e) => setPage({ first: e.first ?? 0, rows: e.rows ?? pageSize })}
        rowsPerPageOptions={[pageSize]}
        loading={loading}
        sortField={sort.field}
        sortOrder={sort.order}
        onSort={onSort}
        emptyMessage="Нет добавленных/изменённых документов"
      >
        <Column field="original_name" header="Файл" body={nameBody} sortable />
        <Column field="action" header="Действие" body={actionBody} sortable />
        <Column field="path_in_seafile" header="Путь" sortable />
        <Column field="added_at" header="Дата" body={dateBody} sortable />
        <Column
          header="Почта"
          body={(row: any) => (
            <Button
              icon="pi pi-envelope"
              text
              rounded
              size="small"
              severity="secondary"
              aria-label="Отправить PDF по почте"
              loading={sendingId === row.id}
              disabled={!row.id || (sendingId != null && sendingId !== row.id)}
              onClick={() => sendPdf(row)}
            />
          )}
          className={styles.colEmail}
          headerClassName={styles.colEmail}
        />
        <Column
          header="Версии"
          body={(row: any) => (
            <Button
              label="Версии"
              text
              size="small"
              disabled={!row.source_id && !row.source_file_id}
              onClick={() => openVersions(row)}
            />
          )}
          className={styles.colVersions}
          headerClassName={styles.colVersions}
        />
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
