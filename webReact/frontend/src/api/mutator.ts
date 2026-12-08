export const TOKEN_KEY = 'webreact_token';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setToken(token?: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

export function authUrl(path: string): string {
  const token = getToken();
  if (!token) return path;
  const sep = path.includes('?') ? '&' : '?';
  return `${path}${sep}token=${encodeURIComponent(token)}`;
}

export class ApiError extends Error {
  status: number;
  data: unknown;
  constructor(message: string, status: number, data: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

export async function customFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers || {});
  if (token) headers.set('Authorization', `Bearer ${token}`);

  const body = options.body as any;
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  const isBlobBody = typeof Blob !== 'undefined' && body instanceof Blob;
  const isStringBody = typeof body === 'string';
  if (body && !isForm && !isBlobBody && !isStringBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(url, { ...options, headers });
  const ct = res.headers.get('content-type') || '';

  let data: any;
  if (res.status === 204) {
    data = undefined;
  } else if (ct.includes('application/json')) {
    data = await res.json().catch(() => ({}));
  } else if (ct.includes('pdf') || ct.includes('octet-stream') || ct.includes('zip') || ct.startsWith('image/')) {
    data = await res.blob();
  } else {
    data = await res.text();
  }

  if (!res.ok) {
    const message = (data && typeof data === 'object' && ((data as any).error || (data as any).message))
      || (typeof data === 'string' && data)
      || res.statusText
      || 'Request failed';
    throw new ApiError(message, res.status, data);
  }

  return { data, status: res.status, headers: res.headers } as T;
}
