/**
 * Which gateway this tab is talking to, and the once-per-session "this is
 * production" confirmation.
 *
 * Module-level on purpose: the header, three Run buttons, the query browser and
 * the terminal all need the same answer, and the popped-out console and Query
 * tabs have no Workspace above them to pass it down from.
 */
import { useSyncExternalStore } from 'react';
import type { SessionInfo } from '../api/session';

export interface GatewayEnvironment {
  gatewayName: string;
  /** The site's own label ("Staging"); blank when none is set. */
  label: string;
  production: boolean;
}

const NONE: GatewayEnvironment = { gatewayName: '', label: '', production: false };
let current = NONE;
const listeners = new Set<() => void>();

export function setEnvironmentFromSession(session: SessionInfo): void {
  const next: GatewayEnvironment = session.authenticated
    ? {
        gatewayName: session.gatewayName ?? '',
        label: session.environment ?? '',
        production: session.production === true,
      }
    : NONE;
  if (next.gatewayName === current.gatewayName && next.label === current.label
      && next.production === current.production) {
    return;
  }
  current = next;
  listeners.forEach((listener) => listener());
}

export function useEnvironment(): GatewayEnvironment {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => current
  );
}

/** "Plant 2 · Production", "Plant 2", "Production" or "" — whatever is known. */
export function environmentText(env: GatewayEnvironment): string {
  return [env.gatewayName, env.label].filter(Boolean).join(' · ');
}

/** For a button title: "Runs on the Gateway Plant 2 (Production)". */
export function runsOnText(env: GatewayEnvironment): string {
  const name = env.gatewayName || 'this gateway';
  return env.label ? `${name} (${env.label})` : name;
}

const CONFIRM_KEY = 'scriptide.productionConfirmed';

function readConfirmed(name: string): boolean {
  try {
    return window.sessionStorage.getItem(CONFIRM_KEY) === name;
  } catch {
    return false;
  }
}

/**
 * Registered by the mounted ProductionGate. Null when nothing is mounted (a
 * unit test, say), in which case there is nobody to ask and the run proceeds.
 */
let asker: ((env: GatewayEnvironment) => Promise<boolean>) | null = null;
let confirmedFor: string | null = null;
let asking: Promise<boolean> | null = null;

export function registerProductionAsker(
  fn: ((env: GatewayEnvironment) => Promise<boolean>) | null
): void {
  asker = fn;
}

/**
 * Resolves true when the action may go ahead. A gateway not marked production
 * resolves true at once; a production one asks the first time in this browser
 * tab's session and remembers the answer for that gateway, so the second run is
 * not interrupted. A convenience for the person at the keyboard, not a gate —
 * the server enforces nothing extra.
 */
export function confirmProduction(): Promise<boolean> {
  const env = current;
  if (!env.production || !asker) {
    return Promise.resolve(true);
  }
  const key = env.gatewayName || 'gateway';
  if (confirmedFor === key || readConfirmed(key)) {
    return Promise.resolve(true);
  }
  // A second ask while the question is already on screen is the same question: share its answer,
  // so neither caller is left waiting on a promise nobody resolves.
  if (asking) {
    return asking;
  }
  const question = asker(env).then((ok) => {
    if (ok) {
      confirmedFor = key;
      try {
        window.sessionStorage.setItem(CONFIRM_KEY, key);
      } catch {
        /* private window: the in-memory flag still holds for this page */
      }
    }
    return ok;
  }).finally(() => {
    asking = null;
  });
  asking = question;
  return question;
}

/** True when the next run, query or shell would ask first. Synchronous, for guards. */
export function productionUnconfirmed(): boolean {
  if (!current.production || !asker) {
    return false;
  }
  const key = current.gatewayName || 'gateway';
  return !(confirmedFor === key || readConfirmed(key));
}

/** Test seam: forget the remembered confirmation. */
export function resetProductionConfirmation(): void {
  confirmedFor = null;
  asking = null;
  try {
    window.sessionStorage.removeItem(CONFIRM_KEY);
  } catch {
    /* nothing to clear */
  }
}
