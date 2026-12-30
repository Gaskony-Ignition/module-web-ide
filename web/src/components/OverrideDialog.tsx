/**
 * Asked before a rename, a move or an import puts this project's own copy over a resource it inherits.
 *
 * Opening such a resource already asks, with the Override button in its settings row. Arriving at its name from
 * the other side did not: the parent's copy was replaced in this project without a word. The gateway refuses these
 * writes until they are confirmed, so this is the question behind that refusal, not the only thing in the way.
 */
import type { InheritedName } from '../api/scripts';
import Dialog from './Dialog';
import './NewScriptDialog.css';
import './OverrideDialog.css';

export interface OverrideDialogProps {
  project: string;
  /** What would be overridden, as the user knows it, and the project each comes from. Never empty. */
  items: InheritedName[];
  onOverride: () => void;
  onCancel: () => void;
}

export default function OverrideDialog({ project, items, onOverride, onCancel }: OverrideDialogProps) {
  const [first] = items;
  const owners = [...new Set(items.map((item) => item.owner))].join(', ');
  return (
    <Dialog backdropClass="newscript-backdrop" dialogClass="newscript-dialog" role="alertdialog"
            label="Override inherited resources" labelledBy="override-title" closeOnBackdrop={false}
            onClose={onCancel}>
        <h2 id="override-title">
          {items.length === 1 ? `Override ${first.name} in ${project}?`
            : `Override ${items.length} inherited resources in ${project}?`}
        </h2>
        {items.length > 1 && (
          <ul className="override-list">
            {items.map((item) => <li key={item.path}>{item.name}</li>)}
          </ul>
        )}
        <p className="muted">
          {items.length === 1 ? 'That name is' : 'These names are'} already in <strong>{project}</strong>, inherited
          from <strong>{owners}</strong>. If you go on, {project} uses its own copy instead. The copy
          in {owners} does not change.
        </p>
        <div className="newscript-actions">
          <button type="button" onClick={onCancel}>Cancel</button>
          <button type="button" className="primary" onClick={onOverride}>Override in {project}</button>
        </div>
    </Dialog>
  );
}
