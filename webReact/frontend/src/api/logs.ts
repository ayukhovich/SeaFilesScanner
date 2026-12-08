import { customFetch } from './mutator';

export type EmailLogStatus = 'sent' | 'failed' | 'skipped';
export type MailType = 'planned' | 'unscheduled';

export interface EmailLogEntry {
  id: number;
  created_at: string | null;
  status: EmailLogStatus;
  reason: string;
  mail_type: MailType;
  recipients: string | null;
  subject: string | null;
  message_body: string | null;
  details: string | null;
  error: string | null;
  attachments: number | null;
}

export interface EmailLogResponse {
  total: number;
  limit: number;
  offset: number;
  status: string | null;
  reason: string | null;
  mail_type: string | null;
  items: EmailLogEntry[];
}

export interface SettingsChangeEntry {
  id: number;
  created_at: string | null;
  scope: string;
  source: string | null;
  changes: string;
}

export interface SettingsChangeLogResponse {
  total: number;
  limit: number;
  offset: number;
  scope: string | null;
  items: SettingsChangeEntry[];
}

interface Envelope<T> {
  data: T;
  status: number;
  headers: Headers;
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

export async function getEmailLogs(params: {
  limit?: number;
  offset?: number;
  status?: string;
  reason?: string;
  mail_type?: string;
} = {}): Promise<EmailLogResponse> {
  const res = await customFetch<Envelope<EmailLogResponse>>(`/api/logs/email${query(params)}`);
  return res.data;
}

export async function getSettingsLogs(params: {
  limit?: number;
  offset?: number;
  scope?: string;
} = {}): Promise<SettingsChangeLogResponse> {
  const res = await customFetch<Envelope<SettingsChangeLogResponse>>(`/api/logs/settings${query(params)}`);
  return res.data;
}
