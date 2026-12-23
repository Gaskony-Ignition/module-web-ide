/**
 * The once-per-session "you are about to act on production" question.
 *
 * Mounted once by App; `confirmProduction()` in lib/environment asks it. It is
 * a dialog rather than `window.confirm` so it names the gateway, takes focus
 * properly and can be driven by the live suites.
 */
import { useEffect, useRef, useState } from 'react';
import { registerProductionAsker, runsOnText, type GatewayEnvironment } from '../lib/environment';
import Dialog from './Dialog';
import './ProductionGate.css';

export default function ProductionGate() {
  const [pending, setPending] = useState<
    { env: GatewayEnvironment; resolve: (ok: boolean) => void } | null
  >(null);
  // Cancel takes focus, so a reflexive Enter refuses rather than confirms.
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    registerProductionAsker((env) => new Promise<boolean>((resolve) => {
      setPending({ env, resolve });
    }));
    return () => registerProductionAsker(null);
  }, []);

  if (!pending) {
    return null;
  }
  const answer = (ok: boolean) => {
    pending.resolve(ok);
    setPending(null);
  };
  return (
    <Dialog
      backdropClass="prodgate-backdrop"
      dialogClass="prodgate-dialog"
      role="alertdialog"
      label="This is a production gateway"
      labelledBy="prodgate-title"
      onClose={() => answer(false)}
      initialFocus={cancelRef}
    >
      <h2 id="prodgate-title">This is a production gateway</h2>
      <p>
        What you run, query or type next acts on <strong>{runsOnText(pending.env)}</strong>, not
        on a copy of it. You will be asked once in this browser session.
      </p>
      <div className="prodgate-actions">
        <button ref={cancelRef} type="button" className="button button-quiet" onClick={() => answer(false)}>
          Cancel
        </button>
        <button type="button" className="button button-danger"
                onClick={() => answer(true)}>
          Continue on production
        </button>
      </div>
    </Dialog>
  );
}
