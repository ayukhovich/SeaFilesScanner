import React, { useMemo } from 'react';
import { Tree } from 'primereact/tree';
import type { TreeNode } from 'primereact/treenode';
import styles from './FolderTree.module.css';

export const ALL_KEY = '__all__';

function folderLabel(path: string): string {
  if (path === '/') return '/ (корень)';
  const parts = path.split('/').filter(Boolean);
  return parts[parts.length - 1] || path;
}

function sortNodes(nodes: TreeNode[]): TreeNode[] {
  return nodes
    .map((node) => ({ ...node, children: node.children ? sortNodes(node.children) : undefined }))
    .sort((a, b) => String(a.label).localeCompare(String(b.label), 'ru'));
}

export function buildFolderTree(folders: any[]): TreeNode[] {
  const all: TreeNode = {
    key: ALL_KEY,
    label: 'Все файлы',
    data: '',
    icon: 'pi pi-folder-open',
    leaf: true,
    children: [],
  };
  const byPath = new Map<string, TreeNode>([[ALL_KEY, all]]);

  const ensure = (path: string): TreeNode => {
    const existing = byPath.get(path);
    if (existing) return existing;
    const slash = path.lastIndexOf('/');
    const parentPath = path === '/' || slash <= 0 ? ALL_KEY : path.slice(0, slash);
    const parent = path === '/' ? all : ensure(parentPath);
    const node: TreeNode = {
      key: path,
      label: folderLabel(path),
      data: path,
      icon: 'pi pi-folder',
      leaf: true,
      children: [],
    };
    parent.children = [...(parent.children || []), node];
    parent.leaf = false;
    byPath.set(path, node);
    return node;
  };

  for (const entry of folders || []) {
    const path = String(entry?.folder || '').replace(/\/+$/, '') || '/';
    const node = ensure(path);
    node.label = `${folderLabel(path)} (${Number(entry?.count ?? 0)})`;
  }

  all.children = sortNodes(all.children || []);
  return [all];
}

type FolderTreeProps = {
  folders: any[];
  folder: string;
  onFolderChange: (folder: string) => void;
};

export default function FolderTree({ folders, folder, onFolderChange }: FolderTreeProps) {
  const treeNodes = useMemo(() => buildFolderTree(folders), [folders]);

  return (
    <div className={styles.panel}>
      <div className="muted mb-2">Каталоги</div>
      <Tree
        value={treeNodes}
        selectionMode="single"
        selectionKeys={folder || ALL_KEY}
        onSelect={(e) => onFolderChange(e.node.data || '')}
        className={styles.tree}
      />
    </div>
  );
}
