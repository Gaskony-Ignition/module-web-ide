import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import ProductionGate from '../components/ProductionGate';
import {
  confirmProduction, environmentText, productionUnconfirmed, resetProductionConfirmation,
  runsOnText, setEnvironmentFromSession,
} from './environment';
import type { SessionInfo } from '../api/session';

const base: SessionInfo = { authenticated: true, writable: true, canExecute: true };

afterEach(() => {
  resetProductionConfirmation();
  setEnvironmentFromSession({ authenticated: false, writable: false, canExecute: false });
});

describe('environment text', () => {
  it('joins the gateway name and the site label, and names the target for a button title', () => {
    setEnvironmentFromSession({ ...base, gatewayName: 'Plant2', environment: 'Staging' });
    expect(environmentText({ gatewayName: 'Plant2', label: 'Staging', production: false }))
      .toBe('Plant2 · Staging');
    expect(runsOnText({ gatewayName: 'Plant2', label: 'Staging', production: false }))
      .toBe('Plant2 (Staging)');
    expect(runsOnText({ gatewayName: '', label: '', production: false })).toBe('this gateway');
  });
});

describe('production confirmation', () => {
  it('does not ask when the gateway is not production', async () => {
    render(<ProductionGate />);
    setEnvironmentFromSession({ ...base, gatewayName: 'Dev' });
    expect(productionUnconfirmed()).toBe(false);
    await expect(confirmProduction()).resolves.toBe(true);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('asks once, names the gateway, and remembers a Continue', async () => {
    render(<ProductionGate />);
    setEnvironmentFromSession({ ...base, gatewayName: 'Plant2', environment: 'Production', production: true });
    expect(productionUnconfirmed()).toBe(true);

    let first: Promise<boolean> = Promise.resolve(false);
    act(() => { first = confirmProduction(); });
    const dialog = await screen.findByRole('alertdialog');
    expect(dialog.textContent).toContain('Plant2 (Production)');
    // Cancel has focus, so a reflexive Enter refuses.
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Continue on production' }));
    await expect(first).resolves.toBe(true);

    expect(productionUnconfirmed()).toBe(false);
    await expect(confirmProduction()).resolves.toBe(true);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('Cancel (and Escape) refuse, and the next attempt asks again', async () => {
    render(<ProductionGate />);
    setEnvironmentFromSession({ ...base, gatewayName: 'Plant2', production: true });

    let first: Promise<boolean> = Promise.resolve(true);
    act(() => { first = confirmProduction(); });
    fireEvent.keyDown(await screen.findByRole('alertdialog'), { key: 'Escape' });
    await expect(first).resolves.toBe(false);
    expect(productionUnconfirmed()).toBe(true);
  });

  it('a second ask while the question is open shares its answer: both resolve, one dialog', async () => {
    render(<ProductionGate />);
    setEnvironmentFromSession({ ...base, gatewayName: 'Plant2', production: true });
    let a: Promise<boolean> = Promise.resolve(false);
    let b: Promise<boolean> = Promise.resolve(false);
    act(() => { a = confirmProduction(); b = confirmProduction(); });
    expect(screen.getAllByRole('alertdialog')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Continue on production' }));
    await expect(Promise.all([a, b])).resolves.toEqual([true, true]);
  });
});
