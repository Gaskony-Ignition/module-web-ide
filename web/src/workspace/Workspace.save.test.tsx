import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { NamedQueryEntry, NamedQuerySettings } from '../api/namedQueries';
import type { ScriptEntry } from '../api/scripts';

/*
 * The save path with writes still on the wire, or refused part-way. The editor, trees, settings strip
 * and query editor are stand-ins; the save path is the real one. Every write is held until a test
 * answers it.
 */
const settled = vi.fn();
vi.mock('../api/lspClient', () => ({
  lspUri: (p: string, path: string) => `ignition://${p}/${path}`,
  sharedLspClient: () => ({
    onDiagnostics: () => () => {},
    settledDiagnostics: settled,
    references: () => Promise.resolve([]),
    didSave: () => {},
  }),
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
vi.mock('../components/OutlinePanel', () => ({ default: () => null }));
vi.mock('../components/ProblemsPanel', () => ({ default: () => null }));
vi.mock('../components/CodeEditor', () => ({
  default: (props: {
    docs: { uri: string; text: string }[];
    activeUri: string | null;
    onChange: (uri: string, text: string) => void;
    onSave: (uri: string) => void;
  }) => {
    const doc = props.docs.find((d) => d.uri === props.activeUri);
    return doc ? (
      <textarea
        aria-label="buffer"
        value={doc.text}
        onChange={(e) => props.onChange(doc.uri, e.target.value)}
        onKeyDown={(e) => { if (e.key === 's' && e.ctrlKey) props.onSave(doc.uri); }}
      />
    ) : null;
  },
}));
vi.mock('../components/FileTree', () => ({
  default: (props: { scripts: ScriptEntry[]; onSelect: (e: ScriptEntry) => void }) => (
    <button type="button" onClick={() => props.onSelect(props.scripts[0])}>open m</button>
  ),
}));
vi.mock('../components/ConfigStrip', () => ({
  default: (props: { onChange: (name: string, value: string) => void }) => (
    <button type="button" onClick={() => props.onChange('hintScope', 'G')}>change setting</button>
  ),
}));
vi.mock('../components/NamedQueryTree', () => ({
  default: (props: { queries: NamedQueryEntry[]; onSelect: (e: NamedQueryEntry) => void }) => (
    <button type="button" onClick={() => props.onSelect(props.queries[0])}>open q</button>
  ),
}));
vi.mock('../components/NamedQueryEditor', async (orig) => ({
  ...(await orig<typeof import('../components/NamedQueryEditor')>()),
  default: (props: { settings: NamedQuerySettings; onChange: (next: NamedQuerySettings) => void }) => (
    <button type="button" onClick={() => props.onChange({ ...props.settings, enabled: false })}>
      change query setting
    </button>
  ),
}));

import Workspace from './Workspace';

const ENTRY = {
  path: 'ignition/script-python/m', typeId: 'script-python', name: 'm', signature: 's1',
  dataKeys: ['code.py'], scriptKey: 'code.py', typeLabel: 'Project Library', singleton: false,
  origin: 'local', owner: 'P',
};

const QUERY = { path: 'q', name: 'q', folder: '', signature: 'q1', origin: 'local', owner: 'P', version: 2 };

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

interface Write {
  kind: 'content' | 'attributes' | 'sql' | 'query-settings';
  ifMatch: string;
  answer: (response: Response) => void;
}

let writes: Write[];

const DIAGNOSTIC = {
  severity: 1, message: 'bad syntax',
  range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } },
};

beforeEach(() => {
  writes = [];
  settled.mockReset();
  settled.mockResolvedValue([]);
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (init?.method === 'POST') {
      let kind: Write['kind'] = url.includes('/api/scripts/attributes') ? 'attributes' : 'content';
      if (url.includes('/api/named-queries/content')) kind = 'sql';
      if (url.includes('/api/named-queries/settings')) kind = 'query-settings';
      const ifMatch = (init.headers as Record<string, string>)['If-Match'];
      return new Promise<Response>((answer) => { writes.push({ kind, ifMatch, answer }); });
    }
    if (url.includes('/api/projects')) return Promise.resolve(json({ projects: [{ name: 'P', mutable: true }] }));
    if (url.includes('/api/scripts/content')) {
      return Promise.resolve(new Response('x = 1\n', { status: 200, headers: { ETag: '"s1"' } }));
    }
    if (url.includes('/api/scripts/attributes')) {
      return Promise.resolve(json({ editable: ['hintScope'], attributes: { hintScope: 'A' } }));
    }
    if (url.includes('/api/scripts')) return Promise.resolve(json({ project: 'P', mutable: true, scripts: [ENTRY] }));
    if (url.includes('/api/named-queries/content')) {
      return Promise.resolve(new Response('SELECT 1', { status: 200, headers: { ETag: '"q1"' } }));
    }
    if (url.includes('/api/named-queries/settings')) {
      return Promise.resolve(json({ signature: 'q1', settings: { enabled: true }, databases: [], editable: [] }));
    }
    if (url.includes('/api/named-queries')) return Promise.resolve(json({ queries: [QUERY] }));
    return Promise.resolve(json({}));
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const SESSION = {
  authenticated: true, writable: true, canExecute: true, executionEnabled: true, csrfToken: 't',
};

const buffer = () => screen.getByLabelText('buffer');
const type = (text: string) => fireEvent.change(buffer(), { target: { value: text } });
const ctrlS = () => fireEvent.keyDown(buffer(), { key: 's', ctrlKey: true });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
const sent = () => writes.map((w) => w.kind);

/** Answer write number `n` and let everything it releases run. */
async function answer(n: number, signature?: string, status = 200) {
  await waitFor(() => expect(writes.length).toBeGreaterThan(n));
  await act(async () => { writes[n].answer(json({ ok: true, signature }, status)); });
  await settle();
}

async function openScript() {
  render(<Workspace session={SESSION} />);
  fireEvent.click(await screen.findByText('open m'));
  await screen.findByText('change setting');
}

const saveAndClose = () => {
  fireEvent.click(screen.getByRole('button', { name: /^Close m/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Save and close' }));
};

describe('a save queued behind one still on the wire, stopped by the parse bar', () => {
  /** A first save on the wire, then a second edit that does not parse. */
  async function firstSaveInFlight() {
    settled.mockReset();
    settled.mockResolvedValueOnce([]);
    settled.mockResolvedValue([DIAGNOSTIC]);
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    type('def (:\n');
  }

  it.each([
    ['with a signature', 's2'],
    ['without a signature', undefined],
  ])('writes no settings and claims no save when the earlier one lands %s', async (_name, signature) => {
    await firstSaveInFlight();
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await answer(0, signature);
    await screen.findByText(/does not parse/);

    expect(sent()).toEqual(['content']);
    expect(document.body.textContent).not.toContain('but not its settings');
  });

  it('keeps the tab open on Save and close', async () => {
    await firstSaveInFlight();
    saveAndClose();
    await answer(0, 's2');
    await screen.findByText(/does not parse/);

    expect(buffer()).toHaveValue('def (:\n');
  });
});

describe('body and settings writes of one document', () => {
  it('go one at a time, each with the signature the one before returned', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    type('x = 3\n');
    ctrlS();
    await answer(0, 's2');
    // The first save's settings are on the wire; the second save's body waits for them.
    expect(sent()).toEqual(['content', 'attributes']);
    expect(writes[1].ifMatch).toBe('s2');

    await answer(1, 's3');
    expect(sent()).toEqual(['content', 'attributes', 'content']);
    expect(writes[2].ifMatch).toBe('s3');
  });
});

describe('a named query whose SQL lands and settings write fails', () => {
  it('retries the settings alone, with the signature the SQL write returned', async () => {
    render(<Workspace session={SESSION} />);
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
      .getByRole('button', { name: 'Named Queries' }));
    fireEvent.click(await screen.findByText('open q'));
    await screen.findByLabelText('buffer');
    type('SELECT 2');
    fireEvent.click(screen.getByText('change query setting'));
    ctrlS();
    await answer(0, 'q2');
    await answer(1, undefined, 500);
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(3));

    expect(sent()).toEqual(['sql', 'query-settings', 'query-settings']);
    expect(writes[2].ifMatch).toBe('q2');
  });
});

describe('closing a tab with unsaved work', () => {
  it('Save and close writes the settings too, then closes', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    saveAndClose();
    await answer(0, 's2');
    await answer(1, 's3');

    expect(sent()).toEqual(['content', 'attributes']);
    expect(screen.queryByLabelText('buffer')).toBeNull();
  });

  it('Save and close keeps the tab when the settings are refused', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    saveAndClose();
    await answer(0, 's2');
    await answer(1, undefined, 500);

    expect(buffer()).toHaveValue('x = 2\n');
  });

  it('Save and close keeps the tab, and the text, typed into while the save was on the wire', async () => {
    await openScript();
    type('x = 2\n');
    saveAndClose();
    await waitFor(() => expect(writes).toHaveLength(1));
    type('x = 9\n');
    await answer(0, 's2');

    expect(buffer()).toHaveValue('x = 9\n');
  });

  it('asks before closing a tab whose settings alone are unsaved', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    fireEvent.click(screen.getByRole('button', { name: /^Close m/ }));

    expect(screen.getByRole('button', { name: 'Save and close' })).toBeInTheDocument();
    expect(buffer()).toBeInTheDocument();
  });
});
