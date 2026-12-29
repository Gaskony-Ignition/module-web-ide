/**
 * Shown when a tab and the gateway have both changed the same thing — the text,
 * or one setting — since the tab last read it.
 *
 * This is a P1 requirement rather than polish. The gateway's script resources are
 * not owned by this IDE: a Designer, or the web-designer module, can be editing
 * the same resource on the same gateway at the same time. Without this dialog the
 * only two options a user gets are "lose their work" and "lose yours", and
 * neither is offered as a choice.
 *
 * Only what BOTH sides changed is asked about. What one side changed is merged
 * whichever button is pressed (see `workspace/merge.ts`), and is named here so
 * that nobody has to work out which part of the screen is the question.
 *
 * "Keep mine" is a deliberate force: it re-reads to obtain the CURRENT signature
 * and saves against that, which is exactly the overwrite the 409 prevented. It is
 * safe only because the other version is on screen beside it.
 */
import { useEffect, useMemo, useRef } from 'react';
import { diffLines } from '../workspace/lineDiff';
import type { SettingConflict } from '../workspace/merge';
import Dialog from './Dialog';
import './ConflictDialog.css';

export interface ConflictDialogProps {
  label: string;
  /** Both sides changed the text, so it is part of the question and is shown side by side. */
  textConflict: boolean;
  /** The settings both sides changed. */
  settings?: SettingConflict[];
  /** Changed on the gateway only, and taken whichever button is pressed: `text`, or a setting's name. */
  taken?: string[];
  /** Changed in this tab only, and kept whichever button is pressed. */
  kept?: string[];
  /** The buffer in this tab. */
  mine: string;
  /** What the gateway holds now. */
  theirs: string;
  /** What the tab holds, in words: "script", "named query", "tag". */
  noun?: string;
  busy?: boolean;
  onReloadTheirs: () => void;
  onKeepMine: () => void;
  onCancel: () => void;
}

export default function ConflictDialog({
  label,
  textConflict,
  settings = [],
  taken = [],
  kept = [],
  mine,
  theirs,
  noun = 'script',
  busy = false,
  onReloadTheirs,
  onKeepMine,
  onCancel,
}: ConflictDialogProps) {
  const rows = useMemo(() => (textConflict ? diffLines(mine, theirs) : []), [mine, textConflict, theirs]);
  const changed = useMemo(
    () => rows.filter((row) => row.kind !== 'same').length,
    [rows]
  );

  /*
   * Put the FIRST difference on screen.
   *
   * A conflict on line 400 of a 600-line script opens at line 1, and the
   * reader's first act is to scroll looking for the colour. Scrolling to it is
   * the difference between a diff that answers the question and one that sets
   * a search task.
   */
  const firstChange = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    firstChange.current?.scrollIntoView({ block: 'center' });
  }, [rows]);

  let seenChange = false;

  // Escape cancels (Dialog), unless a write is in flight.
  const close = () => { if (!busy) onCancel(); };

  return (
    <Dialog backdropClass="conflict-backdrop" dialogClass="conflict-dialog"
            label={`${label} changed on the gateway`} labelledBy="conflict-title"
            onClose={close} closeOnBackdrop={false}>
        <h2 id="conflict-title">{`${label} changed on the gateway`}</h2>
        <p className="muted">
          This {noun} was written on the gateway after you opened it, and you both changed
          {textConflict ? ' the text' : ''}
          {textConflict && settings.length > 0 ? ' and' : ''}
          {settings.length > 0 ? (settings.length === 1 ? ' one setting' : ` ${settings.length} settings`) : ''}.
          {' '}Your changes have not been saved.
          {textConflict && (
            <>
              {' '}
              <strong>{changed}</strong> {changed === 1 ? 'line differs' : 'lines differ'} —
              marked below.
            </>
          )}
        </p>

        {settings.length > 0 && (
          <ul className="conflict-settings" aria-label="Settings that differ">
            {settings.map((setting) => (
              <li key={setting.name}>
                <code>{setting.name}</code>: yours <code>{setting.mine}</code>, on the gateway{' '}
                <code>{setting.theirs}</code>
              </li>
            ))}
          </ul>
        )}

        {(taken.length > 0 || kept.length > 0) && (
          <p className="muted" role="note">
            Not in question, whichever you choose:
            {taken.length > 0 && ` changed only on the gateway and will be taken: ${taken.join(', ')}.`}
            {kept.length > 0 && ` Changed only by you and will be kept: ${kept.join(', ')}.`}
          </p>
        )}

        {textConflict && (
          <div className="conflict-diff" aria-label="Differences">
            <div className="conflict-column-heads">
              <span>Yours (in this tab)</span>
              <span>On the gateway</span>
            </div>
            <ol className="conflict-rows">
              {rows.map((row, index) => {
                const isFirstChange = row.kind !== 'same' && !seenChange;
                if (isFirstChange) seenChange = true;
                return (
                <li
                  key={index}
                  ref={isFirstChange ? firstChange : undefined}
                  className={`conflict-row conflict-${row.kind}`}
                >
                  <code className="conflict-side">{row.left ?? ''}</code>
                  <code className="conflict-side">{row.right ?? ''}</code>
                </li>
                );
              })}
            </ol>
          </div>
        )}

        <div className="conflict-actions">
          <button type="button" className="button" onClick={onReloadTheirs} disabled={busy}>
            Reload theirs (discard mine)
          </button>
          <button type="button" className="button button-danger" onClick={onKeepMine} disabled={busy}>
            Keep mine (overwrite theirs)
          </button>
          <button type="button" className="button button-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
    </Dialog>
  );
}
