/**
 * (Rows stay plain buttons: a role of `tree` needs `treeitem` children, which would turn every
 * row's accessible role from button to treeitem and hide them from everything that finds them by it.)
 *
 * One keyboard and context-menu model for the script, named query and Web Dev
 * trees (the tag tree has its own, which this copies the shape of).
 *
 * The trees differ in what a row IS, so each hands this a `resolve` that turns a
 * row element (found by `data-tree-key`) into what can be done to it. What is
 * shared is everything a person feels: the same arrow keys, F2 to rename, Delete
 * to delete, the context-menu key, and a right-click menu that always lists
 * New, Rename and Delete in that order, greyed with a reason when a tree cannot
 * do one of them, with anything tree-specific (Export, Import) after them.
 */
import { useCallback, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react';
import ContextMenu, { type ContextMenuItem } from './ContextMenu';

export interface TreeRowActions {
  /** What the menu is about; shown as its heading. */
  heading: string;
  create?: () => void;
  rename?: () => void;
  remove?: () => void;
  /** "Delete" by default; "Discard override" and the like where the action differs. */
  removeLabel?: string;
  /** Why an action is missing, shown on the greyed menu item. */
  renameWhy?: string;
  removeWhy?: string;
  createWhy?: string;
  /** After New, Rename and Delete. */
  extra?: ContextMenuItem[];
}

const NOT_HERE = 'Not available here';

export function useTreeModel(resolve: (row: HTMLElement) => TreeRowActions | null): {
  treeProps: {
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
    onContextMenu: (event: MouseEvent<HTMLElement>) => void;
  };
  menu: ReactNode;
} {
  const [open, setOpen] = useState<{ x: number; y: number; actions: TreeRowActions } | null>(null);

  const openFor = useCallback((row: HTMLElement, x: number, y: number) => {
    const actions = resolve(row);
    if (actions) setOpen({ x, y, actions });
  }, [resolve]);

  const onContextMenu = useCallback((event: MouseEvent<HTMLElement>) => {
    const row = (event.target as HTMLElement).closest<HTMLElement>('[data-tree-key]');
    if (!row) return;
    event.preventDefault();
    openFor(row, event.clientX, event.clientY);
  }, [openFor]);

  const onKeyDown = useCallback((event: KeyboardEvent<HTMLElement>) => {
    const row = (event.target as HTMLElement).closest<HTMLElement>('[data-tree-key]');
    if (!row) return;
    const rows = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('[data-tree-key]'));
    const at = rows.indexOf(row);
    const go = (to: HTMLElement | undefined) => {
      if (to) to.focus();
    };
    const expanded = row.getAttribute('aria-expanded');
    let handled = true;
    switch (event.key) {
      case 'ArrowDown': go(rows[at + 1]); break;
      case 'ArrowUp': go(rows[at - 1]); break;
      case 'Home': go(rows[0]); break;
      case 'End': go(rows[rows.length - 1]); break;
      case 'ArrowRight':
        if (expanded === 'false') row.click(); else go(rows[at + 1]);
        break;
      case 'ArrowLeft':
        if (expanded === 'true') row.click();
        break;
      case 'F2': resolve(row)?.rename?.(); break;
      case 'Delete': resolve(row)?.remove?.(); break;
      case 'ContextMenu': {
        const box = row.getBoundingClientRect();
        openFor(row, box.left + 24, box.bottom);
        break;
      }
      case 'F10':
        if (event.shiftKey) {
          const box = row.getBoundingClientRect();
          openFor(row, box.left + 24, box.bottom);
        } else {
          handled = false;
        }
        break;
      default: handled = false;
    }
    if (handled) event.preventDefault();
  }, [openFor, resolve]);

  let menu: ReactNode = null;
  if (open) {
    const a = open.actions;
    const close = () => setOpen(null);
    const items: ContextMenuItem[] = [
      {
        label: 'New…', enabled: Boolean(a.create), title: a.create ? undefined : a.createWhy ?? NOT_HERE,
        onSelect: () => a.create?.(),
      },
      {
        label: 'Rename…', enabled: Boolean(a.rename), title: a.rename ? undefined : a.renameWhy ?? NOT_HERE,
        onSelect: () => a.rename?.(),
      },
      {
        label: `${a.removeLabel ?? 'Delete'}…`, enabled: Boolean(a.remove),
        title: a.remove ? undefined : a.removeWhy ?? NOT_HERE,
        onSelect: () => a.remove?.(),
      },
      ...(a.extra ?? []),
    ];
    menu = <ContextMenu x={open.x} y={open.y} heading={a.heading} items={items} onClose={close} />;
  }

  return { treeProps: { onKeyDown, onContextMenu }, menu };
}
