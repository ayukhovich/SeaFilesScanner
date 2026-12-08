import React from 'react';
import { authUrl } from '../api';
import styles from './FileLink.module.css';

type FileLinkProps = {
  name: string;
  url?: string | null;
  className?: string;
};

export default function FileLink({ name, url, className }: FileLinkProps) {
  if (!url) return <span className={[styles.link, className].filter(Boolean).join(' ')}>{name}</span>;
  return (
    <a href={authUrl(url)} target="_blank" rel="noreferrer" className={[styles.link, className].filter(Boolean).join(' ')}>
      {name}
    </a>
  );
}
