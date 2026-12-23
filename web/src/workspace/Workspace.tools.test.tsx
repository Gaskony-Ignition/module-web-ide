import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/*
 * The workspace wiring for tool tabs, rendered for real. Everything that would
 * reach a gateway is stubbed: the console and Query Browser are replaced with
 * a counter whose state lives in the component (what this is about), and the
 * language server, presence and git clients answer nothing.
 */
vi.mock('../components/ScriptConsole', () => ({
  default: function FakeConsole() {
    const [n, setN] = useState(0);
    return <button type="button" onClick={() => setN((v) => v + 1)}>console runs {n}</button>;
  },
}));
vi.mock('../components/QueryBrowser', () => ({
  default: function FakeQuery() {
    const [n, setN] = useState(0);
    return <button type="button" onClick={() => setN((v) => v + 1)}>query runs {n}</button>;
  },
}));
vi.mock('../components/ProblemsPanel', () => ({
  default: () => <p>problems</p>,
}));
vi.mock('../components/Terminal', () => ({
  default: () => <p>terminal</p>,
}));
vi.mock('../components/OutlinePanel', () => ({
  default: () => <aside aria-label="Outline">outline</aside>,
}));
vi.mock('../api/lspClient', () => ({
  lspUri: (p: string, path: string) => `ignition://${p}/${path}`,
  sharedLspClient: () => null,
}));
vi.mock('../api/lspTransport', () => ({
  sharedTransport: () => ({ getStatus: () => 'idle', onStatus: () => () => {} }),
}));
vi.mock('../api/presence', async (orig) => ({
  ...(await orig<typeof import('../api/presence')>()),
  presenceClient: () => ({ subscribe: () => () => {}, report: () => {} }),
}));
vi.mock('../api/git', async (orig) => ({
  ...(await orig<typeof import('../api/git')>()),
  gitClient: () => ({ subscribe: () => () => {}, watch: () => {} }),
}));

import Workspace from './Workspace';

function json(body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  }));
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/api/projects')) return json({ projects: [{ name: 'P', mutable: true }] });
    if (url.includes('/api/scripts')) return json({ project: 'P', mutable: true, scripts: [] });
    if (url.includes('/api/named-queries')) return json({ queries: [] });
    return json({});
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const SESSION = {
  authenticated: true, writable: true, canExecute: true, executionEnabled: true, csrfToken: 't',
};

async function renderWorkspace() {
  render(<Workspace session={SESSION} />);
  await act(async () => { await Promise.resolve(); });
}

/** An activity-bar button — a tab of the same name is also a button. */
function activity(name: string) {
  return within(screen.getByRole('navigation', { name: 'Views' })).getByRole('button', { name });
}

function openTabs() {
  return [...document.querySelectorAll('.tab-strip .tab-name')].map((el) => el.textContent);
}

describe('Script Console and Query as editor tabs', () => {
  it('open as a tab from the activity bar, not in the bottom panel', async () => {
    await renderWorkspace();
    fireEvent.click(activity('Script Console'));
    expect(openTabs()).toEqual(['Script Console']);
    expect(screen.getByText('console runs 0')).toBeInTheDocument();
    expect(document.querySelector('.panel')).toBeNull();
    expect(activity('Script Console')).toHaveAttribute('aria-pressed', 'true');
    // Pressing it again focuses the one tab rather than opening a second.
    fireEvent.click(activity('Script Console'));
    expect(openTabs()).toEqual(['Script Console']);
  });

  it('keep their state across a switch between the two tabs', async () => {
    await renderWorkspace();
    fireEvent.click(activity('Script Console'));
    fireEvent.click(screen.getByText('console runs 0'));
    fireEvent.click(activity('Query'));
    expect(screen.queryByText(/console runs/)).toBeNull();
    expect(activity('Query')).toHaveAttribute('aria-pressed', 'true');
    expect(activity('Script Console')).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(screen.getByText('query runs 0'));
    fireEvent.click(activity('Script Console'));
    expect(screen.getByText('console runs 1')).toBeInTheDocument();
    fireEvent.click(activity('Query'));
    expect(screen.getByText('query runs 1')).toBeInTheDocument();
  });

  it('keep their state when moved to the other pane', async () => {
    await renderWorkspace();
    fireEvent.click(activity('Query'));
    fireEvent.click(activity('Script Console'));
    fireEvent.click(screen.getByText('console runs 0'));
    fireEvent.click(screen.getByRole('button', { name: 'Open this document in a second editor beside this one' }));
    const panes = document.querySelectorAll('.workspace-pane');
    expect(panes).toHaveLength(2);
    expect(within(panes[1] as HTMLElement).getByText('console runs 1')).toBeInTheDocument();
  });

  it('offer the pop-out in the tab strip, which opens a new browser tab and closes this one', async () => {
    const open = vi.fn(() => ({ opener: {} }) as unknown as Window);
    vi.stubGlobal('open', open);
    await renderWorkspace();
    fireEvent.click(activity('Query'));
    fireEvent.click(screen.getByRole('button', { name: 'Open the Query Browser in a new browser tab' }));
    expect(open).toHaveBeenCalledWith(expect.stringContaining('?view=query&project=P'), '_blank');
    // Popped out means popped out: the tab goes.
    expect(openTabs()).toEqual([]);
  });

  it('hide the outline and the Save button while a tool tab is active', async () => {
    await renderWorkspace();
    expect(screen.getByLabelText('Outline')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Toggle secondary side bar' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(activity('Script Console'));
    expect(screen.queryByLabelText('Outline')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull();
    const toggle = screen.getByRole('button', { name: /^Toggle secondary side bar \(unavailable/ });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(toggle).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Close Script Console' }));
    expect(screen.getByLabelText('Outline')).toBeInTheDocument();
    // The stored preference was never touched.
    expect(screen.getByRole('button', { name: 'Toggle secondary side bar' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('closing the tab closes the tool', async () => {
    await renderWorkspace();
    fireEvent.click(activity('Script Console'));
    fireEvent.click(screen.getByText('console runs 0'));
    fireEvent.click(screen.getByRole('button', { name: 'Close Script Console' }));
    fireEvent.click(activity('Script Console'));
    expect(screen.getByText('console runs 0')).toBeInTheDocument();
  });
});

describe('the message strip', () => {
  it('keeps an error up until it is dismissed, and shows it whole', async () => {
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/scripts/import')) {
        return Promise.resolve(new Response(JSON.stringify({ error: 'not a Designer export zip' }),
          { status: 400, headers: { 'Content-Type': 'application/json' } }));
      }
      if (url.includes('/api/projects')) return json({ projects: [{ name: 'P', mutable: true }] });
      if (url.includes('/api/scripts')) return json({ project: 'P', mutable: true, scripts: [] });
      if (url.includes('/api/named-queries')) return json({ queries: [] });
      return json({});
    }));
    await renderWorkspace();
    const timers = vi.spyOn(window, 'setTimeout');
    const input = screen.getByLabelText('Choose a resource zip to import') as HTMLInputElement;
    const file = new File(['x'], 'broken.zip', { type: 'application/zip' });
    await act(async () => {
      fireEvent.change(input, { target: { files: [file] } });
      await Promise.resolve();
    });
    const strip = await screen.findByRole('alert');
    expect(strip.textContent).toContain('Could not read broken.zip');
    // Whole text is available on hover as well as wrapped on screen.
    expect(strip.getAttribute('title')).toBe(strip.textContent);

    // No clear-timer was started for it: an error is not on the 8 s success timer.
    expect(timers.mock.calls.some(([, ms]) => ms === 8000)).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss message' }));
    expect(screen.queryByRole('alert')).toBeNull();
    timers.mockRestore();
  });
});

describe('layout shortcuts', () => {
  const press = (init: KeyboardEventInit) => act(() => {
    window.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
  });
  const pressed = (name: string) => screen.getByRole('button', { name }).getAttribute('aria-pressed');

  it('Ctrl+B toggles the side bar, Ctrl+J the panel, and Ctrl+` opens the terminal tab', async () => {
    await renderWorkspace();
    expect(pressed('Toggle primary side bar')).toBe('true');
    press({ key: 'b', ctrlKey: true });
    expect(pressed('Toggle primary side bar')).toBe('false');
    press({ key: 'b', ctrlKey: true });
    expect(pressed('Toggle primary side bar')).toBe('true');

    const before = pressed('Toggle panel');
    press({ key: 'j', ctrlKey: true });
    expect(pressed('Toggle panel')).not.toBe(before);

    press({ key: '`', ctrlKey: true });
    expect(pressed('Toggle panel')).toBe('true');
    expect(screen.getByRole('tab', { name: 'Terminal' }).getAttribute('aria-selected')).toBe('true');
  });

  it('the activity bar no longer duplicates the panel tabs', async () => {
    await renderWorkspace();
    const bar = within(screen.getByRole('navigation', { name: 'Views' }));
    for (const name of ['Problems', 'Terminal', 'Tests']) {
      expect(bar.queryByRole('button', { name })).toBeNull();
    }
  });
});

describe('start page and unsaved-changes prompt', () => {
  it('shows the start page, with what Run does, when nothing is open', async () => {
    await renderWorkspace();
    const page = screen.getByRole('region', { name: 'Get started' });
    expect(page.textContent).toContain('What Run does');
    expect(page.textContent).toContain('Ctrl+B');
  });

  it('does not stop the tab closing when nothing is unsaved', async () => {
    await renderWorkspace();
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);
  });
});

describe('Import and Export on the side bar header', () => {
  it('Scripting has both, Import opens the file chooser, and other views do not', async () => {
    await renderWorkspace();
    const click = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => undefined);
    fireEvent.click(screen.getByRole('button', { name: 'Import…' }));
    expect(click).toHaveBeenCalledTimes(1);
    click.mockRestore();
    // Nothing in this project yet, so there is nothing to export.
    expect(screen.getByRole('button', { name: 'Export all…' })).toBeDisabled();
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Views' })).getByRole('button', { name: 'Web Dev' }));
    expect(screen.queryByRole('button', { name: 'Import…' })).toBeNull();
  });
});
