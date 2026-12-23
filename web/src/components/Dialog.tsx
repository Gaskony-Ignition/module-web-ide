/**
 * The one dialog shell: backdrop, `role="dialog"`, focus trap, Escape, and
 * focus returned to whatever opened it.
 *
 * Every dialog here used to hand-write this, and they had drifted — some
 * trapped Tab, some did not, some closed on Escape and some left it to the page
 * behind. The class names are passed in rather than owned, because each
 * dialog's stylesheet and the live suites select on its own names (a class is a
 * shared claim); this component adds behaviour, not a look.
 */
import { useRef, type ReactNode, type RefObject } from 'react';
import { makeDialogKeyDown, useDialogOpener } from './dialogA11y';

export interface DialogProps {
  /** The accessible name. */
  label: string;
  onClose: () => void;
  backdropClass: string;
  dialogClass: string;
  /** `alertdialog` for a question that must be answered. Default `dialog`. */
  role?: 'dialog' | 'alertdialog';
  /** Focused on open; the dialog itself when omitted. */
  initialFocus?: RefObject<HTMLElement | null>;
  /** Id of a visible heading, when the name should come from it. */
  labelledBy?: string;
  /** Click on the backdrop closes it. On by default. */
  closeOnBackdrop?: boolean;
  /** Render the dialog box as a `<form>` (Enter submits) rather than a `<div>`. */
  asForm?: boolean;
  onSubmit?: (event: React.FormEvent) => void;
  children: ReactNode;
}

export default function Dialog({
  label, onClose, backdropClass, dialogClass, role = 'dialog', initialFocus,
  labelledBy, closeOnBackdrop = true, asForm = false, onSubmit, children,
}: DialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const Box = (asForm ? 'form' : 'div') as 'div';
  const noInitial = useRef<HTMLElement | null>(null);
  useDialogOpener(initialFocus ?? noInitial, dialogRef);
  return (
    <div
      className={backdropClass}
      role="presentation"
      onClick={closeOnBackdrop ? onClose : undefined}
    >
      <Box
        ref={dialogRef as RefObject<HTMLDivElement & HTMLFormElement>}
        onSubmit={asForm ? onSubmit : undefined}
        className={dialogClass}
        role={role}
        aria-modal="true"
        aria-label={labelledBy ? undefined : label}
        aria-labelledby={labelledBy}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        onKeyDown={makeDialogKeyDown(dialogRef, onClose)}
      >
        {children}
      </Box>
    </div>
  );
}
