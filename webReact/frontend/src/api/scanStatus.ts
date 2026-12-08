import { customFetch } from './mutator';

export interface ScanProgress {
  processed: number;
  total: number | null;
  percent: number | null;
}

export interface ScanStatus {
  running: boolean;
  active_run: any | null;
  active_run_id: number | null;
  progress: ScanProgress | null;
  last_run: any | null;
  last_scan_at: string | null;
  force_requested: boolean;
  allowed: boolean;
  reason: string;
  now: string;
  next_run_at: string | null;
  wait_seconds: number;
}

export interface ForceScanResult {
  ok: boolean;
  queued: boolean;
  running: boolean;
}

interface Envelope<T> {
  data: T;
  status: number;
  headers: Headers;
}

export async function getScanStatus(): Promise<ScanStatus> {
  const res = await customFetch<Envelope<ScanStatus>>('/api/scans/status');
  return res.data;
}

export async function forceScan(): Promise<ForceScanResult> {
  const res = await customFetch<Envelope<ForceScanResult>>('/api/scans/force', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  return res.data;
}
