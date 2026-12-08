import React from 'react';
import { DataTable } from 'primereact/datatable';
import styles from './PagedTable.module.css';

type PagedTableProps = {
  value: any[];
  total: number;
  first: number;
  rows: number;
  onPage: (event: any) => void;
  rowsPerPageOptions?: number[];
  loading?: boolean;
  emptyMessage?: string;
  className?: string;
  onRowClick?: (event: any) => void;
  sortField?: string;
  sortOrder?: 1 | 0 | -1;
  onSort?: (event: any) => void;
  children: React.ReactNode;
};

export default function PagedTable({
  value,
  total,
  first,
  rows,
  onPage,
  rowsPerPageOptions = [50, 100],
  loading = false,
  emptyMessage = 'Нет данных',
  className,
  onRowClick,
  sortField,
  sortOrder,
  onSort,
  children,
}: PagedTableProps) {
  return (
    <DataTable
      value={value}
      lazy
      paginator
      first={first}
      rows={rows}
      totalRecords={total}
      onPage={onPage}
      rowsPerPageOptions={rowsPerPageOptions}
      loading={loading}
      stripedRows
      size="small"
      emptyMessage={emptyMessage}
      className={[styles.table, className].filter(Boolean).join(' ')}
      onRowClick={onRowClick}
      sortField={sortField}
      sortOrder={sortOrder}
      onSort={onSort}
    >
      {children}
    </DataTable>
  );
}
