/**
 * The "More" button at the end of a toolbar: the controls that are used now and then, in one menu, so
 * the ones used every run (Run, Stop, the project or datasource) keep the room on a 640px-high window.
 * The console had thirteen controls and the Query Browser nine, and neither wrapped.
 */
import { useState } from 'react';
import ContextMenu, { type ContextMenuItem } from './ContextMenu';

export interface ToolbarMoreProps {
  label: string;
  items: ContextMenuItem[];
}

export default function ToolbarMore({ label, items }: ToolbarMoreProps) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  return (
    <>
      <button
        type="button"
        className="toolbar-more"
        aria-label={label}
        aria-haspopup="menu"
        title={label}
        onClick={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          setAt({ x: Math.max(0, box.right - 180), y: box.bottom + 2 });
        }}
      >
        More ▾
      </button>
      {at && <ContextMenu x={at.x} y={at.y} items={items} onClose={() => setAt(null)} />}
    </>
  );
}
