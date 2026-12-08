import type { Toast } from 'primereact/toast';

export type ToastOptions = {
  id?: string;
  severity?: 'success' | 'info' | 'warn' | 'error';
  summary: string;
  detail?: string;
  life?: number;
  sticky?: boolean;
};

let instance: Toast | null = null;

/** Регистрирует global Toast из AppLayout. */
export function bindToast(toast: Toast | null): () => void {
  instance = toast;
  return () => {
    if (instance === toast) instance = null;
  };
}

/** Показывает уведомление, даже если пользователь ушёл с исходной страницы. */
export function notify(options: ToastOptions): void {
  instance?.show(options as any);
}

/** Заменяет уведомление с тем же key (например, результат вместо «отправляю»). */
export function replaceNotify(options: ToastOptions): void {
  instance?.replace(options as any);
}
