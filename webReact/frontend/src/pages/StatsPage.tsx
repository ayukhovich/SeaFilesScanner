import React, { useEffect, useMemo, useState } from 'react';
import { Card } from 'primereact/card';
import { TabView, TabPanel } from 'primereact/tabview';
import { DataTable } from 'primereact/datatable';
import { Column } from 'primereact/column';
import { InputText } from 'primereact/inputtext';
import { Button } from 'primereact/button';
import { Splitter, SplitterPanel } from 'primereact/splitter';

import FileLink from '../components/FileLink';
import FolderTree from '../components/FolderTree';
import { LoadingBlock, Notice } from '../components/PageState';
import VersionsDialog from '../components/VersionsDialog';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import { emailProcessed, emailSource, getStats, getSourceVersions } from '../generated/seafilesApi';
import styles from './StatsPage.module.css';

const TABS = [
  { key: 'processed', label: 'Обработанные' },
  { key: 'recent', label: 'Недавние' },
  { key: 'deleted', label: 'Удалённые' },
  { key: 'sources', label: 'Исходники' },
] as const;

type TabKey = typeof TABS[number]['key'];

export default function StatsPage() {
  const [active, setActive] = useState(0);
  const [folder, setFolder] = useState('');
  const [search, setSearch] = useState('');
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [sendingKey, setSendingKey] = useState<string | null>(null);
  const [versions, setVersions] = useState<{ open: boolean; loading: boolean; error: string; data: any }>(
    { open: false, loading: false, error: '', data: null },
  );
  const tab: TabKey = TABS[active].key;

  const load = async (t: TabKey = tab, f: string = folder) => {
    setLoading(true); setError(''); setInfo('');
    try {
      const res = await getStats({ tab: t, folder: f || undefined } as any);
      setData((res as any).data ?? res);
    } catch (e: any) {
      setError(e?.message || 'Ошибка загрузки');
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(tab, folder); }, [active, folder]);

  const counts = data?.counts || {};
  const items: any[] = data?.items || [];

  const visibleItems = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return items;
    return items.filter((row: any) => [
      row.original_name, row.file_name, row.path_in_seafile, row.status,
    ].some((value) => String(value ?? '').toLowerCase().includes(query)));
  }, [items, search]);

  const nameBody = (row: any) => {
    const name = row.original_name || row.file_name || '(без имени)';
    if (tab === 'sources') {
      const latest = row.latest || {};
      const id = latest.id;
      const url = latest.has_pdf ? `/api/sources/${id}/pdf` : (id ? `/api/sources/${id}/download` : null);
      return <FileLink name={name} url={url} />;
    }
    const id = row.id;
    const url = (tab !== 'deleted' && id) ? `/api/processed/${id}/download` : null;
    return <FileLink name={name} url={url} />;
  };

  const dateBody = (row: any) => (
    String(row.file_created_local || row.created_local || row.added_at
      || row.deleted_local || row.created_at || row.deleted_at || '').slice(0, 16)
  );

  const openVersions = async (row: any) => {
    if (tab === 'sources' && row.versions) {
      setVersions({
        open: true,
        loading: false,
        error: '',
        data: {
          original_name: row.original_name,
          path_in_seafile: row.path_in_seafile,
          items: row.versions,
        },
      });
      return;
    }
    const sid = row.source_id || row.latest?.id;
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

  const sendEmail = async (row: any) => {
    const isSource = tab === 'sources';
    const id = isSource ? row?.latest?.id : row?.id;
    const key = `${tab}:${id}`;
    if (!id || sendingKey != null) return;
    const label = row.original_name || row.file_name || String(id);
    const toastId = emailStart(`Отправляем: ${label}`);
    setSendingKey(key);
    setError('');
    setInfo('');
    try {
      const res = isSource ? await emailSource(id) : await emailProcessed(id);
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
      setSendingKey(null);
    }
  };

  const emailButton = (row: any) => {
    if (tab === 'deleted') return <span>—</span>;
    const isSource = tab === 'sources';
    const id = isSource ? row?.latest?.id : row?.id;
    const key = `${tab}:${id}`;
    return (
      <Button
        icon="pi pi-envelope"
        text
        rounded
        size="small"
        severity="secondary"
        aria-label="Отправить по почте"
        loading={sendingKey === key}
        disabled={!id || (sendingKey != null && sendingKey !== key)}
        onClick={() => sendEmail(row)}
      />
    );
  };

  const versionButton = (r: any) => (
    <Button
      label="Версии"
      text
      size="small"
      disabled={tab !== 'sources' && !r.source_id}
      onClick={() => openVersions(r)}
    />
  );

  const columns: React.ReactElement[] = tab === 'sources'
    ? [
      <Column key="name" header="Имя" body={nameBody} sortable sortField="original_name" />,
      <Column key="path" field="path_in_seafile" header="Путь" sortable />,
      <Column key="versions" field="versions_count" header="Версий" sortable />,
      <Column key="email" header="Почта" body={emailButton} className={styles.colEmail} headerClassName={styles.colEmail} />,
      <Column key="versionList" header="Просмотр" body={versionButton} className={styles.colVersions} headerClassName={styles.colVersions} />,
      <Column key="latest" header="Последняя" body={(r: any) => (r.latest?.version_num != null ? `v${r.latest.version_num}` : '')} sortField="latest.version_num" sortable />,
      <Column key="date" header="Дата" body={dateBody} sortField="latest.created_local" sortable />,
    ]
    : [
      <Column key="name" header="Имя" body={nameBody} sortable sortField="original_name" />,
      <Column key="path" field="path_in_seafile" header="Путь" sortable />,
      <Column key="date" header="Дата" body={dateBody} sortField={tab === 'deleted' ? 'deleted_at' : 'created_at'} sortable />,
      <Column key="status" field="status" header="Статус" sortable />,
      <Column key="email" header="Почта" body={emailButton} className={styles.colEmail} headerClassName={styles.colEmail} />,
      <Column key="versionList" header="Версии" body={versionButton} className={styles.colVersions} headerClassName={styles.colVersions} />,
    ];

  return (
    <Card className="page-card" title="Статистика">
      <div className="toolbar-gap mb-3">
        <span className="muted">Всего: processed {counts.processed ?? 0}, recent {counts.recent ?? 0}, deleted {counts.deleted ?? 0}, sources {counts.sources ?? 0}</span>
      </div>
      <TabView activeIndex={active} onTabChange={(e) => { setActive(e.index); setFolder(''); setSearch(''); }}>
        {TABS.map((t) => <TabPanel key={t.key} header={t.label} />)}
      </TabView>

      <Splitter className={`${styles.splitter} mt-3`} layout="horizontal" gutterSize={8}>
        <SplitterPanel size={24} minSize={15}>
          <FolderTree
            folders={data?.folders || []}
            folder={folder}
            onFolderChange={setFolder}
          />
        </SplitterPanel>
        <SplitterPanel size={76} minSize={40}>
          <div className={styles.filesPanel}>
          <div className="toolbar-gap mb-3">
            <span className="p-input-icon-left">
              <i className="pi pi-search" />
              <InputText
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Поиск по файлам"
                className={styles.search}
              />
            </span>
            <span className="muted">{visibleItems.length} из {items.length}</span>
            <Button label="Обновить" icon="pi pi-refresh" text onClick={() => load()} />
          </div>
          <Notice text={error} className="mb-3" />
          <Notice text={info} severity="success" className="mb-3" />
          {loading && !data ? (
            <LoadingBlock />
          ) : (
            <DataTable
              value={visibleItems}
              paginator
              rows={50}
              rowsPerPageOptions={[50, 100, 200]}
              stripedRows
              size="small"
              loading={loading}
              emptyMessage="Нет данных"
              className="w-full-table"
            >
              {columns}
            </DataTable>
          )}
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
