import React, { useEffect, useMemo, useState } from 'react';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { InputText } from 'primereact/inputtext';
import { InputTextarea } from 'primereact/inputtextarea';

import { LoadingBlock, Notice } from '../components/PageState';
import {
  getEmailTemplates,
  updateEmailTemplates,
  type EmailTemplates,
} from '../api/emailTemplates';
import styles from './EmailTemplatesPage.module.css';

type Kind = 'hourly' | 'daily';

const SAMPLE_ROWS = (
  "<table class='files'><tr><th>Файл</th><th>Действие</th><th>Дата</th></tr>"
  + "<tr><td>report.docx</td><td>edit</td><td>2026-11-22 14:05</td></tr>"
  + '</table>'
);

const PLACEHOLDERS: Record<Kind, string[]> = {
  hourly: ['prefix', 'period_start', 'period_end', 'date', 'rows', 'count'],
  daily: ['date', 'period_start', 'period_end', 'rows', 'count'],
};

const interpolate = (template: string, values: Record<string, string>) =>
  template.replace(/\{(\w+)\}/g, (match, key: string) => values[key] ?? match);

export default function EmailTemplatesPage() {
  const [draft, setDraft] = useState<EmailTemplates>({
    email_hourly_subject: '',
    email_hourly_body: '',
    email_daily_subject: '',
    email_daily_body: '',
  });
  const [kind, setKind] = useState<Kind>('hourly');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  useEffect(() => {
    setLoading(true);
    getEmailTemplates()
      .then(setDraft)
      .catch((e: any) => setError(e?.message || 'Ошибка загрузки шаблонов'))
      .finally(() => setLoading(false));
  }, []);

  const preview = useMemo(() => {
    const values: Record<string, string> = {
      prefix: '[Seafile Bot]',
      period_start: '2026-11-22 13:00',
      period_end: '2026-11-22 14:00',
      date: '2026-11-22',
      rows: SAMPLE_ROWS,
      count: '1',
    };
    return {
      subject: interpolate(
        kind === 'hourly' ? draft.email_hourly_subject : draft.email_daily_subject,
        values,
      ),
      body: interpolate(
        kind === 'hourly' ? draft.email_hourly_body : draft.email_daily_body,
        values,
      ),
    };
  }, [draft, kind]);

  const setField = (key: keyof EmailTemplates, value: string) => {
    setError(''); setInfo('');
    setDraft((prev) => ({ ...prev, [key]: value }));
  };

  const save = async () => {
    setSaving(true); setError(''); setInfo('');
    try {
      const result = await updateEmailTemplates(draft);
      setDraft(result);
      setInfo('Шаблоны сохранены');
    } catch (e: any) {
      setError(e?.message || 'Ошибка сохранения');
    } finally {
      setSaving(false);
    }
  };

  const editor = (target: Kind) => (
    <div className="field mb-4">
      <h3>{target === 'hourly' ? 'Почасовой отчёт' : 'Ежедневный отчёт'}</h3>
      <label className="block mb-1" htmlFor={`${target}_subject`}>Тема</label>
      <InputText
        id={`${target}_subject`}
        value={draft[`email_${target}_subject`]}
        onChange={(e) => setField(`email_${target}_subject`, e.target.value)}
        className="w-full mb-3"
      />
      <label className="block mb-1" htmlFor={`${target}_body`}>Тело (HTML)</label>
      <InputTextarea
        id={`${target}_body`}
        value={draft[`email_${target}_body`]}
        onChange={(e) => setField(`email_${target}_body`, e.target.value ?? '')}
        rows={12}
        autoResize
        className="w-full"
      />
      <p className="muted mt-2">
        Переменные: {PLACEHOLDERS[target].map((name) => `{${name}}`).join(', ')}
      </p>
    </div>
  );

  return (
    <Card className="page-card" title="Шаблоны писем">
      <Notice text={error} className="mb-2" />
      <Notice text={info} severity="success" className="mb-2" />
      {loading ? <LoadingBlock /> : null}

      {editor('hourly')}
      {editor('daily')}

      <div className="toolbar-gap mb-3">
        <Button
          label="Почасовой: предпросмотр"
          severity={kind === 'hourly' ? undefined : 'secondary'}
          onClick={() => setKind('hourly')}
        />
        <Button
          label="Ежедневный: предпросмотр"
          severity={kind === 'daily' ? undefined : 'secondary'}
          onClick={() => setKind('daily')}
        />
      </div>

      <div className="surface-card border-1 surface-border border-round p-3">
        <div><b>Тема:</b> {preview.subject}</div>
        <div
          className={`mt-2 overflow-auto ${styles.previewBody}`}
          dangerouslySetInnerHTML={{ __html: preview.body }}
        />
      </div>

      <div className="toolbar-gap mt-3">
        <Button label="Сохранить" icon="pi pi-save" loading={saving} onClick={save} />
      </div>
    </Card>
  );
}
