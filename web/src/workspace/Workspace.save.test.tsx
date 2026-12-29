import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ScriptEntry } from '../api/scripts';

/*
 * A save queued behind one still on the wire. The earlier one lands, the queued one stops at the
 * does-not-parse bar: what follows the queued save must be judged on ITS result. The editor, tree and
 * settings strip are stand-ins; the save path is the real one.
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

import Workspace from './Workspace';

const ENTRY = {
  path: 'ignition/script-python/m', typeId: 'script-python', name: 'm', signature: 's1',
  dataKeys: ['code.py'], scriptKey: 'code.py', typeLabel: 'Project Library', singleton: false,
  origin: 'local', owner: 'P',
};

function json(body: unknown) {
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
}

let bodyPosts: ((response: Response) => void)[];
let attributePosts: number;

beforeEach(() => {
  bodyPosts = [];
  attributePosts = 0;
  settled.mockReset();
  settled.mockResolvedValueOnce([]);
  settled.mockResolvedValue([{
    severity: 1, message: 'bad syntax',
    range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } },
  }]);
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const post = init?.method === 'POST';
    if (url.includes('/api/projects')) return Promise.resolve(json({ projects: [{ name: 'P', mutable: true }] }));
    if (url.includes('/api/scripts/content')) {
      if (post) return new Promise<Response>((resolve) => { bodyPosts.push(resolve); });
      return Promise.resolve(new Response('x = 1\n', { status: 200, headers: { ETag: '"s1"' } }));
    }
    if (url.includes('/api/scripts/attributes')) {
      if (post) attributePosts += 1;
      return Promise.resolve(json({ ok: true, editable: ['hintScope'], attributes: { hintScope: 'A' } }));
    }
    if (url.includes('/api/scripts')) return Promise.resolve(json({ project: 'P', mutable: true, scripts: [ENTRY] }));
    if (url.includes('/api/named-queries')) return Promise.resolve(json({ queries: [] }));
    return Promise.resolve(json({}));
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const SESSION = {
  authenticated: true, writable: true, canExecute: true, executionEnabled: true, csrfToken: 't',
};

const type = (text: string) => fireEvent.change(screen.getByLabelText('buffer'), { target: { value: text } });
const ctrlS = () => fireEvent.keyDown(screen.getByLabelText('buffer'), { key: 's', ctrlKey: true });

/** A first save on the wire, then a second edit that does not parse. */
async function firstSaveInFlight() {
  render(<Workspace session={SESSION} />);
  fireEvent.click(await screen.findByText('open m'));
  await screen.findByText('change setting');
  type('x = 2\n');
  ctrlS();
  await waitFor(() => expect(bodyPosts).toHaveLength(1));
  type('def (:\n');
}

/** Answer the first save, and wait until the queued one has stopped at its bar. */
async function landFirst(signature?: string) {
  await act(async () => { bodyPosts[0](json({ ok: true, signature })); });
  await screen.findByText(/does not parse/);
  await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
}

describe('a save queued behind one still on the wire, stopped by the parse bar', () => {
  it.each([
    ['with a signature', 's2'],
    ['without a signature', undefined],
  ])('writes no settings and claims no save when the earlier one lands %s', async (_name, signature) => {
    await firstSaveInFlight();
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await landFirst(signature);

    expect(attributePosts).toBe(0);
    expect(document.body.textContent).not.toContain('but not its settings');
    expect(bodyPosts).toHaveLength(1);
  });

  it('keeps the tab open on Save and close', async () => {
    await firstSaveInFlight();
    fireEvent.click(screen.getByRole('button', { name: /^Close m/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save and close' }));
    await landFirst('s2');

    expect(screen.getByLabelText('buffer')).toHaveValue('def (:\n');
  });
});
