import { customFetch } from './mutator';

export interface AppSettings {
  scan_interval_minutes: number;
  scan_weekday_enabled: boolean;
  scan_weekday_start_hour: number;
  scan_weekday_end_hour: number;
  scan_weekend_enabled: boolean;
  scan_weekend_start_hour: number;
  scan_weekend_end_hour: number;
  hourly_email_enabled: boolean;
  hourly_email_weekday_enabled: boolean;
  hourly_email_weekday_start_hour: number;
  hourly_email_weekday_end_hour: number;
  hourly_email_weekday_interval_hours: number;
  hourly_email_weekend_enabled: boolean;
  hourly_email_weekend_start_hour: number;
  hourly_email_weekend_end_hour: number;
  hourly_email_weekend_interval_hours: number;
  hourly_email_send_if_no_changes: boolean;
  hourly_email_attach_documents: boolean;
  bot_table_page_size: number;
  bot_report_interval_minutes: number;
  bot_morning_report_hour: number;
  bot_morning_report_minute: number;
  bot_evening_report_hour: number;
  bot_evening_report_minute: number;
  site_url: string;
}

interface Envelope<T> {
  data: T;
  status: number;
  headers: Headers;
}

export async function getAppSettings(): Promise<AppSettings> {
  const res = await customFetch<Envelope<AppSettings>>('/api/settings');
  return res.data;
}

export async function updateAppSettings(payload: AppSettings): Promise<AppSettings> {
  const res = await customFetch<Envelope<AppSettings>>('/api/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export interface HourlyEmailResult {
  ok: boolean;
  sent: boolean;
  error?: string;
}

export async function sendHourlyEmail(): Promise<HourlyEmailResult> {
  const res = await customFetch<Envelope<HourlyEmailResult>>('/api/reports/hourly-email', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ manual: true }),
  });
  return res.data;
}

export async function sendDailyEmailTest(): Promise<{ ok: boolean }> {
  const res = await customFetch<Envelope<{ ok: boolean }>>('/api/reports/email-test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ manual: true }),
  });
  return res.data;
}
