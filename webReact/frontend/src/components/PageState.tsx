import React from 'react';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import styles from './PageState.module.css';

type NoticeProps = {
  text: string;
  severity?: 'success' | 'info' | 'warn' | 'error';
  className?: string;
};

export function Notice({ text, severity = 'error', className }: NoticeProps) {
  return text ? <Message severity={severity} text={text} className={[styles.notice, className].filter(Boolean).join(' ')} /> : null;
}

export function LoadingBlock() {
  return <div className={styles.loading}><ProgressSpinner /></div>;
}
