import { customFetch } from './mutator';

export interface EmailTemplates {
  email_hourly_subject: string;
  email_hourly_body: string;
  email_daily_subject: string;
  email_daily_body: string;
}

interface Envelope<T> {
  data: T;
  status: number;
  headers: Headers;
}

export async function getEmailTemplates(): Promise<EmailTemplates> {
  const res = await customFetch<Envelope<EmailTemplates>>('/api/email-templates');
  return res.data;
}

export async function updateEmailTemplates(
  payload: EmailTemplates,
): Promise<EmailTemplates> {
  const res = await customFetch<Envelope<EmailTemplates>>('/api/email-templates', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return res.data;
}
