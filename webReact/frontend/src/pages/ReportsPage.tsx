import { useState } from 'react';
import { Card } from 'primereact/card';
import { Button } from 'primereact/button';

import DocumentsTable from '../components/DocumentsTable';
import { LoadingBlock, Notice } from '../components/PageState';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import { sendDailyEmailTest } from '../api/settings';
import { getReportPeriodic, getReportMorning, getReportEvening } from '../generated/seafilesApi';
import styles from './ReportsPage.module.css';

export default function ReportsPage() {
  const [html, setHtml] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  const load = async (kind: 'periodic' | 'morning' | 'evening') => {
    setLoading(true); setError(''); setInfo('');
    try {
      const res = kind === 'periodic'
        ? await getReportPeriodic()
        : kind === 'morning'
          ? await getReportMorning()
          : await getReportEvening();
      const data: any = (res as any).data ?? res;
      setHtml(data?.html || '');
    } catch (e: any) {
      setError(e?.message || 'Ошибка загрузки');
    } finally {
      setLoading(false);
    }
  };

  const sendTest = async () => {
    const toastId = emailStart('Отправляем тестовый email-отчёт…');
    setLoading(true); setError(''); setInfo('');
    try {
      await sendDailyEmailTest();
      const message = 'Тестовый email-отчёт отправлен';
      setInfo(message);
      emailSuccess(toastId, message);
    } catch (e: any) {
      const message = e?.message || 'Ошибка отправки';
      setError(message);
      emailError(toastId, message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <Card className="page-card" title="Отчёты">
        <div className="toolbar-gap mb-3">
          <Button label="Periodic" onClick={() => load('periodic')} />
          <Button label="Morning" onClick={() => load('morning')} />
          <Button label="Evening" onClick={() => load('evening')} />
          <Button label="Отправить тестовый email" icon="pi pi-send" severity="secondary" onClick={sendTest} />
        </div>
        <Notice text={error} className="mb-2" />
        <Notice text={info} severity="success" className="mb-2" />
        {loading ? <LoadingBlock /> : null}
        {html ? (
          <div
            className={`surface-card border-1 surface-border border-round p-3 overflow-auto ${styles.reportView}`}
            dangerouslySetInnerHTML={{ __html: html }}
          />
        ) : (
          <div className="muted">Выберите отчёт для отображения.</div>
        )}
      </Card>
      <DocumentsTable />
    </>
  );
}
