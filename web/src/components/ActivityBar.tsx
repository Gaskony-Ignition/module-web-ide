/**
 * The far-left activity bar, VS Code style.
 *
 * Its job is to make the side bar COLLAPSIBLE without hiding navigation:
 * clicking the active view collapses it to just this strip, and clicking any
 * view reopens it on that view. A toolbar above the tree could not do that — it
 * would disappear along with the thing it controls.
 *
 * It is also where a new top-level area is added, which is why Web Dev is a view
 * here rather than another section inside the script tree: named queries ARE the
 * third, since 1.7.0, and three unrelated resource trees stacked in one
 * scrolling column stops being navigable.
 *
 * The lower group is different in kind and is separated by the gap between them:
 * those open the bottom PANEL, or a tool tab, rather than the side bar. Script
 * Console used to be a row in the script tree, where it read as a script among
 * scripts; it was asked to move out of the tree once it had an icon of its own.
 * Since 16/10/2026 it and Query open as editor TABS — in the bottom panel both
 * were "just too small to use" — but their buttons stay where they were.
 *
 * Search arrived in 1.6.0 and the view behind it is real: it searches every
 * Project Library script on the gateway through `scriptide/searchText`, and it
 * is where a references lookup puts its results. Until then this file said there
 * was deliberately no Search icon, because an icon that reopened the script tree
 * under a different heading is a promise of a view that does not exist — which
 * is still the rule, now met rather than avoided. Find and replace within the
 * open buffer stay where they were, on Ctrl+F and Ctrl+H in the editor.
 */
import type { ReactNode } from 'react';
import {
  IconDatabase, IconFiles, IconGlobe, IconPlay, IconSearch, IconTable, IconTag,
} from './Icons';
import type { ToolId } from '../workspace/documents';
import './ActivityBar.css';

/** Side-bar views. */
export type ViewId = 'scripts' | 'search' | 'webdev' | 'named-queries' | 'tags';

export interface ActivityBarProps {
  /** The side-bar view, whether or not the side bar is showing. */
  active: ViewId;
  /** False when the side bar is collapsed to the strip. */
  expanded: boolean;
  onSelect: (view: ViewId) => void;
  /** The tool whose tab is the active one, or null. */
  activeTool: ToolId | null;
  /** Open the tool's tab, or focus it if it is already open. */
  onSelectTool: (tool: ToolId) => void;
}

const VIEWS: Array<{ id: ViewId; label: string; icon: ReactNode }> = [
  { id: 'scripts', label: 'Scripting', icon: <IconFiles size={22} /> },
  { id: 'search', label: 'Search', icon: <IconSearch size={20} /> },
  { id: 'webdev', label: 'Web Dev', icon: <IconGlobe size={22} /> },
  { id: 'named-queries', label: 'Named Queries', icon: <IconDatabase size={20} /> },
  // A side-bar view, not a panel: a tag opens in an editor tab like a script
  // does (15/10/2026 — the 1.30.7 bottom-panel browser was "useless").
  { id: 'tags', label: 'Tags', icon: <IconTag size={20} /> },
];

/**
 * The lower group: the two tools that open as editor tabs.
 *
 * Problems, Terminal and Tests used to be here too, duplicating the panel's own
 * tabs. They are reached from the panel (Ctrl+J, or the panel toggle in the
 * layout controls), where their tabs already are, and Ctrl+` opens the terminal.
 */
const LOWER: Array<{ id: ToolId; label: string; icon: ReactNode }> = [
  { id: 'console', label: 'Script Console', icon: <IconPlay size={18} /> },
  // A grid, not the cylinder Named Queries wears.
  { id: 'query', label: 'Query', icon: <IconTable size={19} /> },
];

export default function ActivityBar({
  active, expanded, onSelect, activeTool, onSelectTool,
}: ActivityBarProps) {
  return (
    <nav className="activity-bar" aria-label="Views">
      {VIEWS.map((view) => {
        const isActive = view.id === active && expanded;
        return (
          <button
            key={view.id}
            type="button"
            className={`activity-item${isActive ? ' is-active' : ''}`}
            // aria-pressed rather than aria-current: this is a toggle, and the
            // active view can be pressed again to collapse the side bar.
            aria-pressed={isActive}
            // The label is the only name this control has — there is no visible
            // text — so it carries both the accessible name and the tooltip.
            aria-label={view.label}
            title={view.label}
            onClick={() => onSelect(view.id)}
          >
            {view.icon}
          </button>
        );
      })}

      <span className="activity-spacer" />

      {LOWER.map((item) => {
        const isActive = item.id === activeTool;
        return (
          <button
            key={item.id}
            type="button"
            className={`activity-item${isActive ? ' is-active' : ''}`}
            aria-pressed={isActive}
            aria-label={item.label}
            title={item.label}
            onClick={() => onSelectTool(item.id)}
          >
            {item.icon}
          </button>
        );
      })}
    </nav>
  );
}
