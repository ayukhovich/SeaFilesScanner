import { notify, replaceNotify } from './toast';

/** Показывает липкое уведомление о начале отправки и возвращает его id. */
export function emailStart(detail: string): string {
  const id = `email-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  notify({
    id,
    severity: 'info',
    summary: 'Отправка письма…',
    detail,
    sticky: true,
  });
  return id;
}

export function emailSuccess(id: string, detail: string): void {
  replaceNotify({
    id,
    severity: 'success',
    summary: 'Письмо отправлено',
    detail,
    life: 6000,
  });
}

export function emailError(id: string, detail: string): void {
  replaceNotify({
    id,
    severity: 'error',
    summary: 'Письмо не отправлено',
    detail,
    life: 10000,
  });
}
