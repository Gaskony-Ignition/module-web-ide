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
const references = vi.fn();
vi.mock('../api/lspClient', () => ({
  lspUri: (p: string, path: string) => `ignition://${p}/${path}`,
  sharedLspClient: () => ({
    onDiagnostics: () => () => {},
    settledDiagnostics: settled,
    references,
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
        // preventDefault, as CodeMirror's keymap does: without it the window's Ctrl+S saves a second time.
        onKeyDown={(e) => { if (e.key === 's' && e.ctrlKey) { e.preventDefault(); props.onSave(doc.uri); } }}
      />
    ) : null;
  },
}));
vi.mock('../components/FileTree', () => ({
  default: (props: {
    scripts: ScriptEntry[];
    onSelect: (e: ScriptEntry) => void;
    onDelete?: (e: ScriptEntry) => void;
    onRename?: (e: ScriptEntry) => void;
  }) => (
    <>
      <button type="button" onClick={() => props.onSelect(props.scripts[0])}>open m</button>
      <button type="button" onClick={() => props.onDelete?.(props.scripts[0])}>delete m</button>
      <button type="button" onClick={() => props.onRename?.(props.scripts[0])}>rename m</button>
    </>
  ),
}));
vi.mock('../components/ConfigStrip', () => ({
  default: (props: { attributes: Record<string, unknown>; onChange: (name: string, value: string) => void }) => (
    <>
      <button type="button" onClick={() => props.onChange('hintScope', 'G')}>change setting</button>
      <output aria-label="hint scope">{String(props.attributes.hintScope)}</output>
    </>
  ),
}));
vi.mock('../components/NamedQueryTree', () => ({
  default: (props: {
    queries: NamedQueryEntry[];
    onSelect: (e: NamedQueryEntry) => void;
    onDelete?: (e: NamedQueryEntry) => void;
    onRename?: (e: NamedQueryEntry) => void;
    onRenameFolder?: (folder: string) => void;
  }) => (
    <>
      {props.queries.map((q) => (
        <button type="button" key={q.path} onClick={() => props.onSelect(q)}>{`open ${q.path}`}</button>
      ))}
      <button type="button" onClick={() => props.onDelete?.(props.queries[0])}>delete q</button>
      <button type="button" onClick={() => props.onRename?.(props.queries[0])}>rename q</button>
      <button type="button" onClick={() => props.onRenameFolder?.('f')}>rename folder f</button>
    </>
  ),
}));
vi.mock('../components/TagTree', () => ({
  default: (props: { onOpen: (path: string) => void; refreshKey?: number }) => (
    <>
      <button type="button" onClick={() => props.onOpen('[default]a')}>open tag</button>
      <output aria-label="tag tree reads">{props.refreshKey}</output>
    </>
  ),
}));
vi.mock('../components/TagEditor', () => ({
  default: (props: { onChange: (text: string) => void; onSave: () => void }) => (
    <>
      <button type="button" onClick={() => props.onChange('{"name": "a", "value": 2}')}>edit tag</button>
      <button type="button" onClick={props.onSave}>save tag</button>
    </>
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
  kind: 'content' | 'attributes' | 'sql' | 'query-settings' | 'rename' | 'tag';
  url: string;
  body: Record<string, unknown>;
  ifMatch: string;
  answer: (response: Response) => void;
}

let writes: Write[];
/** What the gateway holds, for the tests that move it under an open tab. */
let gateway: {
  querySignature: string; queryDescription: string; body: string;
  scriptSignature: string; hintScope: string; queries: string[];
};
let listings: number;

const DIAGNOSTIC = {
  severity: 1, message: 'bad syntax',
  range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } },
};

beforeEach(() => {
  writes = [];
  settled.mockReset();
  settled.mockResolvedValue([]);
  references.mockReset();
  references.mockResolvedValue([]);
  gateway = {
    querySignature: 'q1', queryDescription: '', body: 'x = 1\n',
    scriptSignature: 's1', hintScope: 'A', queries: ['q'],
  };
  listings = 0;
  Element.prototype.scrollIntoView = () => {};    // jsdom has none; the conflict dialog uses it
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (init?.method === 'POST') {
      let kind: Write['kind'] = url.includes('/api/scripts/attributes') ? 'attributes' : 'content';
      if (url.includes('/api/named-queries/content')) kind = 'sql';
      if (url.includes('/api/named-queries/settings')) kind = 'query-settings';
      if (url.includes('/rename')) kind = 'rename';
      if (url.includes('/api/tags/save')) kind = 'tag';
      const ifMatch = (init.headers as Record<string, string>)['If-Match'];
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      return new Promise<Response>((answer) => {
        writes.push({ kind, url: decodeURIComponent(url), body, ifMatch, answer });
      });
    }
    if (init?.method === 'DELETE') return Promise.resolve(json({ ok: true }));
    if (url.includes('/api/projects')) return Promise.resolve(json({ projects: [{ name: 'P', mutable: true }] }));
    if (url.includes('/api/scripts/content')) {
      const headers = { ETag: `"${gateway.scriptSignature}"` };
      return Promise.resolve(new Response(gateway.body, { status: 200, headers }));
    }
    if (url.includes('/api/scripts/attributes')) {
      return Promise.resolve(json({ editable: ['hintScope'], attributes: { hintScope: gateway.hintScope } }));
    }
    if (url.includes('/api/scripts')) {
      const scripts = [{ ...ENTRY, signature: gateway.scriptSignature }];
      return Promise.resolve(json({ project: 'P', mutable: true, scripts }));
    }
    if (url.includes('/api/tags/edit')) {
      const local = '{"name": "a", "value": 1}';
      return Promise.resolve(json({ path: '[default]a', tagType: 'AtomicTag', local, resolved: local, signature: 't1' }));
    }
    if (url.includes('/api/named-queries/content')) {
      const headers = { ETag: `"${gateway.querySignature}"` };
      return Promise.resolve(new Response('SELECT 1', { status: 200, headers }));
    }
    if (url.includes('/api/named-queries/settings')) {
      const settings = { enabled: true, description: gateway.queryDescription, permissions: [], parameters: [] };
      return Promise.resolve(json({ signature: gateway.querySignature, settings, databases: [], editable: [] }));
    }
    if (url.includes('/api/named-queries')) {
      listings += 1;
      const queries = gateway.queries.map((path) => ({
        ...QUERY, path, name: path.split('/').pop(), signature: gateway.querySignature,
      }));
      return Promise.resolve(json({ queries }));
    }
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

async function openQueryTab() {
  render(<Workspace session={SESSION} />);
  fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
    .getByRole('button', { name: 'Named Queries' }));
  fireEvent.click(await screen.findByText('open q'));
  await screen.findByLabelText('buffer');
}

/** `hidden`: the conflict dialog, when up, takes the toolbar out of the accessibility tree. */
const saveQuery = () => screen.getByRole('button', { name: 'Save query', hidden: true });
/** What the 20 s watch does, asked for now. */
const lookAtGateway = async () => {
  fireEvent.focus(window);
  await settle();
  await settle();
};

describe('a named query with unsaved settings, changed on the gateway', () => {
  it('keeps the form after the settings write is refused as a conflict', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
    await answer(0, undefined, 409);
    await settle();

    expect(saveQuery()).toBeEnabled();
  });

  it('keeps the form, and says it changed, when the watch finds the gateway settings moved', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
    await lookAtGateway();

    expect(saveQuery()).toBeEnabled();
    expect(document.body.textContent).toContain('has changed on the gateway');
  });

  it('takes the new signature alone when the settings on the gateway did not move', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    gateway = { ...gateway, querySignature: 'q9' };
    await lookAtGateway();
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));

    expect(writes[0].ifMatch).toBe('q9');
  });
});

describe('a script whose settings alone are unsaved', () => {
  const leave = () => {
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  };

  it('carries the unsaved dot and holds the page', async () => {
    await openScript();
    expect(screen.queryByLabelText('unsaved changes')).toBeNull();
    expect(leave()).toBe(false);
    fireEvent.click(screen.getByText('change setting'));

    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
    expect(leave()).toBe(true);
  });

  it('closes without asking once the script is deleted', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    fireEvent.click(screen.getByText('delete m'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }));
    await settle();

    expect(screen.queryByRole('button', { name: 'Save and close' })).toBeNull();
    expect(screen.queryByLabelText('buffer')).toBeNull();
  });
});

describe('a named query deleted with unsaved settings', () => {
  it('closes without asking', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    fireEvent.click(screen.getByText('delete q'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }));
    await settle();

    expect(screen.queryByRole('button', { name: 'Save and close' })).toBeNull();
    expect(screen.queryByLabelText('buffer')).toBeNull();
  });
});

describe('the other save buttons write the settings too', () => {
  it('Save anyway on the does-not-parse bar', async () => {
    settled.mockResolvedValue([DIAGNOSTIC]);
    await openScript();
    type('def (:\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await screen.findByText(/does not parse/);
    fireEvent.click(screen.getByRole('button', { name: 'Save anyway' }));
    await answer(0, 's2');

    expect(sent()).toEqual(['content', 'attributes']);
    expect(writes[1].ifMatch).toBe('s2');
  });

  it('Save anyway on the call-site bar', async () => {
    gateway = { ...gateway, body: 'def f(a):\n\treturn a\n' };
    references.mockResolvedValue([{}, {}]);
    await openScript();
    type('def f(a, b):\n\treturn a\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await screen.findByText(/Other files call into/);
    fireEvent.click(screen.getByRole('button', { name: 'Save anyway' }));
    await answer(0, 's2');

    expect(sent()).toEqual(['content', 'attributes']);
  });

  it('Retry the save after the session ended', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await answer(0, undefined, 401);
    fireEvent.click(await screen.findByRole('button', { name: 'Retry the save' }));
    await answer(1, 's2');

    expect(sent()).toEqual(['content', 'content', 'attributes']);
  });
});

// ---- review 3 -------------------------------------------------------------------------------------

const dialog = () => screen.findByRole('dialog', { name: /changed on the gateway/ });
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const noDialog = () => expect(screen.queryByRole('dialog', { name: /changed on the gateway/ })).toBeNull();
const settingsList = async () => within(await dialog()).getByRole('list', { name: 'Settings that differ' });

/** A query whose settings save is refused because only the gateway's settings have moved. */
async function queryConflict() {
  await openQueryTab();
  fireEvent.click(screen.getByText('change query setting'));
  ctrlS();
  await waitFor(() => expect(writes).toHaveLength(1));
  gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
  await answer(0, undefined, 409);
  await dialog();
}

/** A script with text and a setting unsaved, refused because somebody else changed `theirs`. */
async function scriptConflict(theirs: Partial<typeof gateway>) {
  await openScript();
  type('x = 2\n');
  fireEvent.click(screen.getByText('change setting'));
  ctrlS();
  await waitFor(() => expect(writes).toHaveLength(1));
  gateway = { ...gateway, scriptSignature: 's9', ...theirs };
  await answer(0, undefined, 409);
  await dialog();
}

describe('a conflict over settings', () => {
  it('names the settings that differ, and Keep mine writes them', async () => {
    await queryConflict();
    expect((await settingsList()).textContent).toContain('description');
    expect(document.body.textContent).not.toContain('copy is identical');

    press('Keep mine (overwrite theirs)');
    await answer(1, 'q10');

    expect(writes[1].kind).toBe('query-settings');
    expect(writes[1].ifMatch).toBe('q9');
    expect(writes[1].body.settings).toMatchObject({ enabled: false, description: '' });
    noDialog();
  });

  it('Reload theirs shows the gateway settings and leaves nothing unsaved', async () => {
    await queryConflict();
    press('Reload theirs (discard mine)');
    await settle();

    expect(saveQuery()).toBeDisabled();
    expect(screen.queryByLabelText('unsaved changes')).toBeNull();
  });

  it('asks for no listing after the settings write is refused as a conflict', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    const before = listings;
    await answer(0, undefined, 409);
    await dialog();

    expect(listings).toBe(before);
  });

  it('Keep mine on a script writes the text and the settings', async () => {
    await scriptConflict({ hintScope: 'Z' });
    expect((await settingsList()).textContent).toContain('hintScope');

    press('Keep mine (overwrite theirs)');
    await answer(1, 's10');
    await answer(2, 's11');

    expect(sent()).toEqual(['content', 'content', 'attributes']);
    expect(writes[1].ifMatch).toBe('s9');
    expect(writes[2].body.attributes).toEqual({ hintScope: 'G' });
    noDialog();
    expect(screen.queryByLabelText('unsaved changes')).toBeNull();
  });

  it('Reload theirs on a script re-reads its settings', async () => {
    await scriptConflict({ hintScope: 'Z', body: 'x = 3\n' });
    press('Reload theirs (discard mine)');
    await settle();

    expect(screen.getByLabelText('hint scope')).toHaveTextContent('Z');
    expect(screen.queryByLabelText('unsaved changes')).toBeNull();
  });

  it('Save anyway after Keep mine does not reopen the conflict', async () => {
    await scriptConflict({ body: 'x = 3\n' });
    settled.mockResolvedValue([DIAGNOSTIC]);
    press('Keep mine (overwrite theirs)');
    await screen.findByText(/does not parse/);
    press('Save anyway');
    await waitFor(() => expect(writes).toHaveLength(2));

    expect(writes[1].ifMatch).toBe('s9');
  });
});

describe('settings changed on the gateway under a script tab', () => {
  it('keeps the unsaved setting and the old signature, so a save is refused rather than reverting theirs', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    gateway = { ...gateway, scriptSignature: 's9', hintScope: 'Z' };
    await lookAtGateway();

    expect(screen.getByLabelText('hint scope')).toHaveTextContent('G');
    expect(document.body.textContent).toContain('has changed on the gateway');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].ifMatch).toBe('s1');
  });

  it('takes theirs when nothing is unsaved here', async () => {
    await openScript();
    gateway = { ...gateway, scriptSignature: 's9', hintScope: 'Z' };
    await lookAtGateway();

    expect(screen.getByLabelText('hint scope')).toHaveTextContent('Z');
  });

  it('Pull the current copy re-reads the settings', async () => {
    await openScript();
    gateway = { ...gateway, scriptSignature: 's9', hintScope: 'Z', body: 'x = 3\n' };
    await lookAtGateway();
    press('Pull the current copy');
    await settle();

    expect(buffer()).toHaveValue('x = 3\n');
    expect(screen.getByLabelText('hint scope')).toHaveTextContent('Z');
  });
});

/** Answer the rename that is on the wire, with the gateway already holding the new paths. */
async function answerRename(queries?: string[]) {
  await waitFor(() => expect(writes.at(-1)?.kind).toBe('rename'));
  if (queries) gateway = { ...gateway, queries };
  await answer(writes.length - 1, 'moved');
}

describe('a rename with work unsaved', () => {
  it('carries a script\'s text and settings to the new path', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    press('rename m');
    fireEvent.change(screen.getByLabelText('New name'), { target: { value: 'n' } });
    press('Rename');
    await answerRename();

    expect(buffer()).toHaveValue('x = 2\n');
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
    ctrlS();
    await answer(1, 's2');
    await answer(2, 's3');
    expect(writes[1].url).toContain('ignition/script-python/n');
    expect(writes[2].url).toContain('ignition/script-python/n');
  });

  it('carries a named query\'s settings to the new path, without asking', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    press('rename q');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'r' } });
    press('Rename');
    await answerRename(['r']);

    expect(screen.queryByRole('button', { name: 'Save and close' })).toBeNull();
    ctrlS();
    await answer(1, 'q2');
    expect(writes[1].url).toContain('/api/named-queries/settings/r?');
  });

  it('moves every open tab under a renamed folder', async () => {
    gateway = { ...gateway, queries: ['f/a', 'f/b'] };
    render(<Workspace session={SESSION} />);
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
      .getByRole('button', { name: 'Named Queries' }));
    for (const path of ['f/a', 'f/b']) {
      fireEvent.click(await screen.findByText(`open ${path}`));
      await screen.findByLabelText('buffer');
      await settle();
      fireEvent.click(screen.getByText('change query setting'));
    }
    press('rename folder f');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'g' } });
    press('Move folder');
    await answerRename(['g/a', 'g/b']);

    expect(screen.queryByRole('button', { name: 'Save and close' })).toBeNull();
    expect(screen.getAllByLabelText('unsaved changes')).toHaveLength(2);
    ctrlS();
    await answer(1, 'q2');
    expect(writes[1].url).toContain('/api/named-queries/settings/g/b?');
  });
});

describe('Retry the save', () => {
  it('saves the tab whose save was refused, not the one in front', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await answer(0, undefined, 401);
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Views' }))
      .getByRole('button', { name: 'Named Queries' }));
    fireEvent.click(await screen.findByText('open q'));
    await settle();
    press('Retry the save');
    await waitFor(() => expect(writes).toHaveLength(2));

    expect(writes[1].kind).toBe('content');
  });
});

describe('a tag save the gateway could not report', () => {
  async function saveTag(response: Response) {
    render(<Workspace session={SESSION} />);
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
      .getByRole('button', { name: 'Tags' }));
    fireEvent.click(await screen.findByText('open tag'));
    fireEvent.click(await screen.findByText('edit tag'));
    press('save tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    await act(async () => { writes[0].answer(response); });
    await settle();
  }

  const UNKNOWN = 'The save of \'[default]a\' was sent, but its outcome is unknown: the gateway did not answer in time';

  it('shows the gateway\'s words as they are and re-reads the tree', async () => {
    await saveTag(json({ error: UNKNOWN }, 502));

    expect(document.body.textContent).toContain(UNKNOWN);
    expect(document.body.textContent).not.toContain('Could not save');
    expect(screen.getByLabelText('tag tree reads')).toHaveTextContent('1');
  });

  it('says it was saved when only the read back failed', async () => {
    await saveTag(json({ ok: true, results: ['Good'], warning: 'Reading it back afterwards timed out.' }));

    expect(document.body.textContent).toContain('Saved a. Reading it back afterwards timed out.');
  });
});
