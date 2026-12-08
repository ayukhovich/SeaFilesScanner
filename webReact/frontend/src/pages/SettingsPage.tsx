import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { InputSwitch } from 'primereact/inputswitch';
import { InputText } from 'primereact/inputtext';
import { TabPanel, TabView } from 'primereact/tabview';
import styles from './SettingsPage.module.css';

import { LoadingBlock, Notice } from '../components/PageState';
import { emailError, emailStart, emailSuccess } from '../api/emailToast';
import {
  getAppSettings,
  sendHourlyEmail,
  updateAppSettings,
  type AppSettings,
} from '../api/settings';

const EMPTY: AppSettings = {
  scan_interval_minutes: 30,
  scan_weekday_enabled: true,
  scan_weekday_start_hour: 8,
  scan_weekday_end_hour: 22,
  scan_weekend_enabled: false,
  scan_weekend_start_hour: 10,
  scan_weekend_end_hour: 21,
  hourly_email_enabled: false,
  hourly_email_weekday_enabled: true,
  hourly_email_weekday_start_hour: 8,
  hourly_email_weekday_end_hour: 22,
  hourly_email_weekday_interval_hours: 1,
  hourly_email_weekend_enabled: true,
  hourly_email_weekend_start_hour: 10,
  hourly_email_weekend_end_hour: 21,
  hourly_email_weekend_interval_hours: 1,
  hourly_email_send_if_no_changes: true,
  hourly_email_attach_documents: false,
  bot_table_page_size: 10,
  bot_report_interval_minutes: 10,
  bot_morning_report_hour: 9,
  bot_morning_report_minute: 5,
  bot_evening_report_hour: 18,
  bot_evening_report_minute: 5,
  site_url: 'http://localhost:8090',
};

export default function SettingsPage() {
  const [draft, setDraft] = useState<AppSettings>(EMPTY);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    setLoading(true);
    getAppSettings()
      .then((data) => setDraft(data))
      .catch((e: any) => setError(e?.message || 'Ошибка загрузки настроек'))
      .finally(() => setLoading(false));
  }, []);

  const setNumber = (key: keyof AppSettings, raw: string) => {
    setError(''); setInfo('');
    setDraft((prev) => ({ ...prev, [key]: Number(raw) }) as AppSettings);
  };

  const setBoolean = (key: keyof AppSettings, value: boolean) => {
    setError(''); setInfo('');
    setDraft((prev) => ({ ...prev, [key]: value }) as AppSettings);
  };

  const numberField = (
    key: keyof AppSettings,
    label: string,
    min: number,
    max: number,
  ) => (
    <div className="field mb-3">
      <label htmlFor={key} className="block mb-1">{label}</label>
      <InputText
        id={key}
        type="number"
        min={min}
        max={max}
        value={String(draft[key])}
        onChange={(e) => setNumber(key, e.target.value)}
        className="w-full"
      />
    </div>
  );

  const booleanField = (key: keyof AppSettings, label: string) => (
    <div className="flex align-items-center gap-2 mb-3">
      <InputSwitch
        inputId={key}
        checked={Boolean(draft[key])}
        onChange={(e) => setBoolean(key, !!e.value)}
      />
      <label htmlFor={key}>{label}</label>
    </div>
  );

  const save = async () => {
    setSaving(true); setError(''); setInfo('');
    try {
      const result = await updateAppSettings(draft);
      setDraft(result);
      setInfo('Настройки сохранены. Сканер и расписание бота подхватят их без перезапуска.');
    } catch (e: any) {
      setError(e?.message || 'Ошибка сохранения');
    } finally {
      setSaving(false);
    }
  };

  const sendTest = async () => {
    const toastId = emailStart('Отправляем email…');
    setSaving(true); setError(''); setInfo('');
    try {
      const result = await sendHourlyEmail();
      if (result.sent) {
        const message = 'Email отправлен (внеплановая рассылка)';
        setInfo(message);
        emailSuccess(toastId, message);
      } else {
        const message = result.error || 'Отправка не потребовалась';
        setInfo(message);
        emailError(toastId, message);
      }
    } catch (e: any) {
      const message = e?.message || 'Ошибка отправки email';
      setError(message);
      emailError(toastId, message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="page-card" title="Настройки">
      <Notice text={error} className="mb-2" />
      <Notice text={info} severity="success" className="mb-2" />
      {loading ? <LoadingBlock /> : null}

      <TabView className="mt-3">
        <TabPanel header="Сканирование">
          {numberField('scan_interval_minutes', 'Интервал, минут', 1, 1440)}
          {booleanField('scan_weekday_enabled', 'Сканировать в будни')}
          {numberField('scan_weekday_start_hour', 'Будни: начало, час', 0, 23)}
          {numberField('scan_weekday_end_hour', 'Будни: конец, час', 1, 24)}
          {booleanField('scan_weekend_enabled', 'Сканировать в выходные')}
          {numberField('scan_weekend_start_hour', 'Выходные: начало, час', 0, 23)}
          {numberField('scan_weekend_end_hour', 'Выходные: конец, час', 1, 24)}
          <p className="muted mt-3">
            Окно сканирования задаётся часами; конец не включается.
          </p>
        </TabPanel>

        <TabPanel header="Почта">
          {booleanField('hourly_email_enabled', 'Отправлять email по расписанию')}
          {booleanField('hourly_email_weekday_enabled', 'Отправлять в будни')}
          {numberField('hourly_email_weekday_interval_hours', 'Будни: интервал, часов', 1, 24)}
          {numberField('hourly_email_weekday_start_hour', 'Будни: начало, час', 0, 23)}
          {numberField('hourly_email_weekday_end_hour', 'Будни: конец, час', 1, 24)}
          {booleanField('hourly_email_weekend_enabled', 'Отправлять в выходные')}
          {numberField('hourly_email_weekend_interval_hours', 'Выходные: интервал, часов', 1, 24)}
          {numberField('hourly_email_weekend_start_hour', 'Выходные: начало, час', 0, 23)}
          {numberField('hourly_email_weekend_end_hour', 'Выходные: конец, час', 1, 24)}
          {booleanField('hourly_email_send_if_no_changes', 'Отправлять письма без изменений')}
          {booleanField('hourly_email_attach_documents', 'Прикреплять документы к письмам')}
          <p className="muted">
            Расписание и окна действуют на плановые письма; ручная отправка — вне расписания.
            Окно задаётся часами, конец не включается. Вложения ограничены лимитом из настроек SMTP.
          </p>
          <div className={`toolbar-gap mt-3 ${styles.footer}`}>
            <Button
              label="Отправить email сейчас"
              icon="pi pi-send"
              severity="secondary"
              loading={saving}
              onClick={sendTest}
            />
            <Button
              label="Журнал отправки"
              icon="pi pi-list"
              text
              onClick={() => navigate('/logs')}
            />
          </div>
          <p className="muted mt-3">
            Ручная отправка помечается в журнале как внеплановая. Результаты и текст писем — в «Журнале отправки».
          </p>
        </TabPanel>

        <TabPanel header="Telegram-бот">
          <div className={styles.sectionTitle}>Таблицы и рассылки</div>
          {numberField('bot_table_page_size', 'Строк в таблице документов', 1, 100)}
          {numberField('bot_report_interval_minutes', 'Интервал periodic-отчёта, минут', 1, 1440)}
          {numberField('bot_morning_report_hour', 'Утренний отчёт: час', 0, 23)}
          {numberField('bot_morning_report_minute', 'Утренний отчёт: минуты', 0, 59)}
          {numberField('bot_evening_report_hour', 'Вечерний отчёт: час', 0, 23)}
          {numberField('bot_evening_report_minute', 'Вечерний отчёт: минуты', 0, 59)}
          <p className="muted">
            Планировщик бота пересоздаёт задания в течение минуты после сохранения.
            Те же значения можно задать командами <code>/setlimit</code>,{' '}
            <code>/setinterval</code>, <code>/setmorning</code>,{' '}
            <code>/setevening</code> или кнопками в <code>/settings</code>.
          </p>

          <div className={styles.divider} />
          <div className={styles.sectionTitle}>Email в боте</div>
          {booleanField('hourly_email_enabled', 'Отправлять email по расписанию')}
          {numberField('hourly_email_weekday_interval_hours', 'Будни: интервал, часов', 1, 24)}
          {numberField('hourly_email_weekend_interval_hours', 'Выходные: интервал, часов', 1, 24)}
          {booleanField('hourly_email_send_if_no_changes', 'Отправлять письма без изменений')}
          {booleanField('hourly_email_attach_documents', 'Прикреплять документы к письмам')}
          <p className="muted">
            Полные окна рассылки и журнал писем — на вкладках «Почта» и «Журнал почты».
            Из бота эти флаги доступны через <code>/setemail</code> и{' '}
            <code>/settings</code>.
          </p>
        </TabPanel>

        <TabPanel header="Сайт">
          <div className="field mb-3">
            <label htmlFor="site_url" className="block mb-1">URL сайта для ссылок</label>
            <InputText
              id="site_url"
              value={draft.site_url}
              onChange={(e) => { setError(''); setInfo(''); setDraft((p) => ({ ...p, site_url: e.target.value })); }}
              className="w-full"
            />
          </div>
          <p className="muted">
            Ссылки в письмах ведут на /sources?source=ID.
          </p>
        </TabPanel>
      </TabView>

      <div className={`toolbar-gap mt-3 ${styles.footer}`}>
        <Button label="Сохранить" icon="pi pi-save" loading={saving} onClick={save} />
      </div>
    </Card>
  );
}
