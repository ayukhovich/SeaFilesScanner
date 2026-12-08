import { customFetch } from './mutator';

export type BotLogStatus = 'ok' | 'error' | 'info';

export interface BotLogEntry {
  id: number;
  created_at: string | null;
  chat_id: number | null;
  action: string;
  status: BotLogStatus;
  details: string | null;
  error: string | null;
}

export interface BotLogResponse {
  total: number;
  limit: number;
  offset: number;
  status: string | null;
  action: string | null;
  chat_id: number | null;
  items: BotLogEntry[];
}

export interface TgUserEntry {
  chat_id: number;
  added_at: string | null;
}

export interface TgUserResponse {
  total: number;
  items: TgUserEntry[];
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

export async function getBotLogs(params: {
  limit?: number;
  offset?: number;
  status?: string;
  action?: string;
  chat_id?: string;
} = {}): Promise<BotLogResponse> {
  const res = await customFetch<Envelope<BotLogResponse>>(`/api/logs/bot${query(params)}`);
  return res.data;
}

export async function getTgUsers(): Promise<TgUserResponse> {
  const res = await customFetch<Envelope<TgUserResponse>>('/api/tg-users');
  return res.data;
}
