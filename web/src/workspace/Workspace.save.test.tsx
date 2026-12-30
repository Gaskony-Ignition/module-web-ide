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
      {props.scripts.slice(1).map((s) => (
        <button type="button" key={s.path} onClick={() => props.onSelect(s)}>{`open ${s.name}`}</button>
      ))}
    </>
  ),
}));
vi.mock('../components/ConfigStrip', () => ({
  default: (props: { attributes: Record<string, unknown>; onChange: (name: string, value: string) => void }) => (
    <>
      <button type="button" onClick={() => props.onChange('hintScope', 'G')}>change setting</button>
      <output aria-label="hint scope">{String(props.attributes.hintScope)}</output>
      <output aria-label="settings">{JSON.stringify(props.attributes)}</output>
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
/** What the Tags view was told of the last move, or the error it was given. */
let moveResult: unknown;
vi.mock('../components/TagTree', () => ({
  default: (props: {
    onOpen: (path: string) => void;
    onMove: (moves: { from: string; to: string }[], send: () => Promise<unknown>) => Promise<unknown>;
    refreshKey?: number;
  }) => (
    <>
      <button type="button" onClick={() => props.onOpen('[default]a')}>open tag</button>
      <button
        type="button"
        onClick={() => void props.onMove([{ from: '[default]a', to: '[default]b' }], () => (
          fetch('/api/tags/rename', { method: 'POST', headers: {}, body: '{}' }).then((r) => r.json())
        )).catch((e: unknown) => { moveResult = e; })}
      >
        rename tag
      </button>
      <button
        type="button"
        onClick={() => props.onMove(
          [{ from: '[default]c', to: '[default]f/c' }, { from: '[default]a', to: '[default]f/a' }],
          () => fetch('/api/tags/move?rename', { method: 'POST', headers: {}, body: '{}' }).then((r) => r.json())
        ).then((r) => { moveResult = r; })}
      >
        move tags
      </button>
      <output aria-label="tag tree reads">{props.refreshKey}</output>
    </>
  ),
}));
vi.mock('../components/TagEditor', () => ({
  default: (props: { onChange: (text: string) => void; onSave: () => void }) => (
    <>
      <button type="button" onClick={() => props.onChange('{"name": "a", "value": 2}')}>edit tag</button>
      <button type="button" onClick={() => props.onChange('{"name": "a", "value": 3}')}>retype tag</button>
      <button type="button" onClick={() => props.onChange('{"name": "a", "value": 9007199254740993}')}>big tag</button>
      <button type="button" onClick={props.onSave}>save tag</button>
    </>
  ),
}));
vi.mock('../components/NamedQueryEditor', async (orig) => ({
  ...(await orig<typeof import('../components/NamedQueryEditor')>()),
  default: (props: { settings: NamedQuerySettings; onChange: (next: NamedQuerySettings) => void }) => (
    <>
      <button type="button" onClick={() => props.onChange({ ...props.settings, enabled: false })}>
        change query setting
      </button>
      <button type="button" onClick={() => props.onChange({ ...props.settings, description: 'mine' })}>
        describe query
      </button>
      <output aria-label="query settings">{JSON.stringify(props.settings)}</output>
    </>
  ),
}));

import { MAX_DRAFT_CHARS } from './drafts';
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
  /** Settings a script has beside its hint scope. */
  moreSettings: Record<string, unknown>;
  /** The names of the library scripts there are. Reading any other is a 404. */
  scripts: string[];
  /** Queries this project only inherits. */
  inherited: string[];
  sql: string;
  tag: Record<string, unknown>;
  /** The folder that tag is in. Reading any other path is a 404. */
  tagFolder: string;
};
/** A signature names the path it was given for, so no script's is ever good for another. */
const signatureOf = (name: string) => (name === 'm' ? gateway.scriptSignature : `${gateway.scriptSignature}@${name}`);
/** Called with each GET's url before it is answered. */
let onRead: (url: string) => void;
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
    moreSettings: {}, scripts: ['m'], inherited: [], sql: 'SELECT 1', tag: { name: 'a', value: 1 },
    tagFolder: '[default]',
  };
  moveResult = undefined;
  onRead = () => {};
  window.localStorage.clear();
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
    onRead(url);
    if (url.includes('/api/projects')) return Promise.resolve(json({ projects: [{ name: 'P', mutable: true }] }));
    const script = /script-python%2F(\w+)/.exec(url)?.[1];
    if (script && !gateway.scripts.includes(script)) return Promise.resolve(json({ error: `No such script: ${script}` }, 404));
    if (url.includes('/api/scripts/content')) {
      const headers = { ETag: `"${signatureOf(script ?? '')}"` };
      return Promise.resolve(new Response(gateway.body, { status: 200, headers }));
    }
    if (url.includes('/api/scripts/attributes')) {
      return Promise.resolve(json({
        editable: ['hintScope'], attributes: { hintScope: gateway.hintScope, ...gateway.moreSettings },
      }));
    }
    if (url.includes('/api/scripts')) {
      const scripts = gateway.scripts.map((name) => ({
        ...ENTRY, name, path: `ignition/script-python/${name}`, signature: signatureOf(name),
      }));
      return Promise.resolve(json({ project: 'P', mutable: true, scripts }));
    }
    if (url.includes('/api/tags/edit')) {
      const path = new URL(url, 'http://gateway').searchParams.get('path');
      if (path !== `${gateway.tagFolder}${String(gateway.tag.name)}`) {
        return Promise.resolve(json({ error: `No tag at '${path}'` }, 404));
      }
      const local = JSON.stringify(gateway.tag);
      // As the gateway makes it: a hash of the configuration, so a rename changes it.
      return Promise.resolve(json({ tagType: 'AtomicTag', local, resolved: local, signature: `t:${local}` }));
    }
    if (url.includes('/api/named-queries/content')) {
      const headers = { ETag: `"${gateway.querySignature}"` };
      return Promise.resolve(new Response(gateway.sql, { status: 200, headers }));
    }
    if (url.includes('/api/named-queries/settings')) {
      const settings = { enabled: true, description: gateway.queryDescription, permissions: [], parameters: [] };
      return Promise.resolve(json({ signature: gateway.querySignature, settings, databases: [], editable: [] }));
    }
    if (url.includes('/api/named-queries')) {
      listings += 1;
      const queries = gateway.queries.map((path) => ({
        ...QUERY, path, name: path.split('/').pop(), signature: gateway.querySignature,
        origin: gateway.inherited.includes(path) ? 'inherited' : 'local',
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

const saveQuery = () => screen.getByRole('button', { name: 'Save query' });
/** The query form, as it stands. */
const queryForm = () => JSON.parse(screen.getByLabelText('query settings').textContent ?? '') as NamedQuerySettings;
/** What the 20 s watch does, asked for now. */
const lookAtGateway = async () => {
  fireEvent.focus(window);
  await settle();
  await settle();
};

describe('a named query with unsaved settings, changed on the gateway', () => {
  it('saves again with theirs merged in, unasked, when they changed another setting', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
    await answer(0, undefined, 409);
    await answer(1, 'q10');

    noDialog();
    expect(writes[1].ifMatch).toBe('q9');
    expect(writes[1].body.settings).toMatchObject({ enabled: false, description: 'theirs' });
    expect(document.body.textContent).toContain('Also taken from the gateway: setting description');
  });

  it('keeps the form, and says it changed, when the watch finds the same setting moved', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('describe query'));
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
    await lookAtGateway();

    expect(queryForm().description).toBe('mine');
    expect(saveQuery()).toBeEnabled();
    expect(document.body.textContent).toContain('has changed on the gateway');
  });

  it('takes another setting into the form when the watch finds it moved', async () => {
    await openQueryTab();
    fireEvent.click(screen.getByText('change query setting'));
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
    await lookAtGateway();

    expect(queryForm()).toMatchObject({ enabled: false, description: 'theirs' });
    expect(saveQuery()).toBeEnabled();
    expect(document.body.textContent).not.toContain('has changed on the gateway');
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

/** A query whose settings save is refused because somebody else changed the same setting. */
async function queryConflict() {
  await openQueryTab();
  fireEvent.click(screen.getByText('describe query'));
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
    expect((await settingsList()).textContent).toBe('description: yours "mine", on the gateway "theirs"');
    // The text is not in question, so no comparison of it is on screen to suggest that it is.
    expect(screen.queryByLabelText('Differences')).toBeNull();

    press('Keep mine (overwrite theirs)');
    await answer(1, 'q10');

    expect(writes[1].kind).toBe('query-settings');
    expect(writes[1].ifMatch).toBe('q9');
    expect(writes[1].body.settings).toMatchObject({ description: 'mine' });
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
    fireEvent.click(screen.getByText('describe query'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    const before = listings;
    gateway = { ...gateway, querySignature: 'q9', queryDescription: 'theirs' };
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

// ---- review 4 -------------------------------------------------------------------------------------

/** The settings strip, as it stands. */
const strip = () => JSON.parse(screen.getByLabelText('settings').textContent ?? '') as Record<string, unknown>;
const noUnsaved = () => expect(screen.queryByLabelText('unsaved changes')).toBeNull();
const pageText = () => document.body.textContent;

describe('a script changed on both sides, in different places', () => {
  it('takes their text and writes only my setting', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    await answer(0, undefined, 409);
    await answer(1, 's10');

    noDialog();
    expect(sent()).toEqual(['attributes', 'attributes']);
    expect(writes[1].ifMatch).toBe('s9');
    expect(writes[1].body.attributes).toEqual({ hintScope: 'G' });
    expect(buffer()).toHaveValue('theirs\n');
    expect(pageText()).toContain('Also taken from the gateway: the text');
    noUnsaved();
  });

  it('takes their setting and writes only my text', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9', hintScope: 'Z' };
    await answer(0, undefined, 409);
    await answer(1, 's10');

    noDialog();
    expect(sent()).toEqual(['content', 'content']);
    expect(writes[1].ifMatch).toBe('s9');
    expect(strip()).toEqual({ hintScope: 'Z' });
    noUnsaved();
  });

  it('keeps the setting typed here when the text lands and the settings are then refused', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await answer(0, 's2');
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, scriptSignature: 's9', body: 'x = 2\n', moreSettings: { enabled: false } };
    await answer(1, undefined, 409);
    await answer(2, 's10');

    expect(sent()).toEqual(['content', 'attributes', 'attributes']);
    expect(writes[2].body.attributes).toEqual({ hintScope: 'G', enabled: false });
    noUnsaved();
  });

  it('keeps the setting typed here, and asks, when they changed the same one', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9', hintScope: 'Z' };
    await answer(0, undefined, 409);

    expect((await settingsList()).textContent).toContain('hintScope');
    expect(strip()).toEqual({ hintScope: 'G' });
    expect(pageText()).not.toContain('not kept');
  });

  it('stops after a second refusal and says so', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9' };
    await answer(0, undefined, 409);
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, scriptSignature: 's10' };
    await answer(1, undefined, 409);

    expect(writes).toHaveLength(2);
    expect(pageText()).toContain('it changed on the gateway again while it was being saved');
    expect(buffer()).toHaveValue('x = 2\n');
  });

  it('says what the gateway said when a 409 is not about a changed copy', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    await act(async () => { writes[0].answer(json({ error: 'Project is not mutable: P' }, 409)); });
    await settle();

    noDialog();
    expect(writes).toHaveLength(1);
    expect(pageText()).toContain('Could not save m: Project is not mutable: P');
  });

  it('is pulled without asking, and keeps the setting typed here', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    await lookAtGateway();
    press('Pull it and keep my changes');
    await settle();

    noDialog();
    expect(buffer()).toHaveValue('theirs\n');
    expect(strip()).toEqual({ hintScope: 'G' });
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
  });
});

describe('the conflict dialog, with more changed than is in question', () => {
  /** Text changed on both sides; `enabled` appeared on the gateway only. */
  const conflicted = async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9', body: 'x = 3\n', moreSettings: { enabled: false } };
    await answer(0, undefined, 409);
    await dialog();
  };

  it('says which setting will simply be taken, and Keep mine does not write it', async () => {
    await conflicted();
    expect(screen.queryByRole('list', { name: 'Settings that differ' })).toBeNull();
    expect(screen.getByRole('note')).toHaveTextContent('will be taken: enabled');

    press('Keep mine (overwrite theirs)');
    await answer(1, 's10');

    // Nothing of mine is in the settings: writing them could only have put the old ones back.
    expect(sent()).toEqual(['content', 'content']);
    expect(strip()).toEqual({ hintScope: 'A', enabled: false });
    noUnsaved();
  });

  it('takes settings that appeared on a script that had none, and writes no empty set of them', async () => {
    gateway = { ...gateway, hintScope: undefined as unknown as string };
    await conflicted();
    press('Keep mine (overwrite theirs)');
    await answer(1, 's10');

    expect(sent()).toEqual(['content', 'content']);
    expect(strip()).toEqual({ enabled: false });
    noUnsaved();
  });

  it('Reload theirs keeps a setting only this tab changed, still unsaved', async () => {
    await scriptConflict({ body: 'x = 3\n' });
    expect(screen.getByRole('note')).toHaveTextContent('will be kept: hintScope');
    press('Reload theirs (discard mine)');
    await settle();

    expect(buffer()).toHaveValue('x = 3\n');
    expect(strip()).toEqual({ hintScope: 'G' });
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
  });

  it('asks again when the gateway changed a third time while it was open', async () => {
    await conflicted();
    gateway = { ...gateway, scriptSignature: 's10', body: 'x = 4\n' };
    press('Keep mine (overwrite theirs)');
    await settle();

    expect(writes).toHaveLength(1);
    expect(within(await dialog()).getByLabelText('Differences')).toHaveTextContent('x = 4');

    press('Keep mine (overwrite theirs)');
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1].ifMatch).toBe('s10');
  });

  it('does not ask again when the third change touches nothing in question', async () => {
    await conflicted();
    gateway = { ...gateway, scriptSignature: 's10', hintScope: 'Z' };
    press('Keep mine (overwrite theirs)');
    await waitFor(() => expect(writes).toHaveLength(2));

    expect(writes[1].ifMatch).toBe('s10');
    expect(strip()).toMatchObject({ hintScope: 'Z' });
  });
});

describe('a named query read while somebody saves it', () => {
  it('is read again when its two halves came from different revisions', async () => {
    // The list and the SQL are from after the write; the first read of the settings is from before it. The
    // list then agrees with the tab's signature, so nothing later would notice.
    const after = { ...gateway, querySignature: 'q2', queryDescription: 'theirs' };
    gateway = after;
    let raced = false;
    onRead = (url) => {
      const early = url.includes('/named-queries/settings') && !raced;
      gateway = early ? { ...after, querySignature: 'q1', queryDescription: '' } : after;
      raced ||= early;
    };
    await openQueryTab();

    expect(queryForm().description).toBe('theirs');
  });
});

async function renameScriptTo(name: string) {
  press('rename m');
  fireEvent.change(screen.getByLabelText('New name'), { target: { value: name } });
  press('Rename');
}

describe('a rename and a save at the same time', () => {
  it('waits for a save already under way, and moves the tab after it', async () => {
    let parsed: (diagnostics: unknown[]) => void = () => {};
    settled.mockReturnValueOnce(new Promise((done) => { parsed = done; }));
    await openScript();
    type('x = 2\n');
    ctrlS();
    await renameScriptTo('n');
    await settle();
    // The save has read its path and is waiting for the parse check: nothing may move it now.
    expect(writes).toHaveLength(0);

    await act(async () => { parsed([]); });
    await answer(0, 's2');
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(sent()).toEqual(['content', 'rename']);
    expect(writes[0].url).toContain('script-python/m');
    // Our own save moved the signature the list was read with.
    expect(writes[1].body.baseSignature ?? writes[1].ifMatch).toBe('s2');
    gateway = { ...gateway, scripts: ['n'] };
    await answer(1, 'moved');
    noUnsaved();
  });

  it('sends a save asked for during the rename to the new path', async () => {
    await openScript();
    type('x = 2\n');
    await renameScriptTo('n');
    await waitFor(() => expect(writes).toHaveLength(1));
    ctrlS();
    await settle();
    expect(sent()).toEqual(['rename']);

    gateway = { ...gateway, scripts: ['n'] };
    await answer(0, 'moved');
    await answer(1, 's3');
    expect(sent()).toEqual(['rename', 'content']);
    expect(writes[1].url).toContain('script-python/n');
    noUnsaved();
  });
});

describe('a save to a script that is no longer there', () => {
  const refused = async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scripts: ['other'] };
    await answer(0, undefined, 404);
  };

  it('says so, keeps the text, and writes nothing until asked', async () => {
    await refused();

    expect(pageText()).toContain('m is no longer on the gateway.');
    expect(writes).toHaveLength(1);
    expect(buffer()).toHaveValue('x = 2\n');
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
  });

  it('creates it again, settings and all, only when asked', async () => {
    await refused();
    press('Create it again');
    await answer(1, 's5');
    await answer(2, 's6');

    expect(sent()).toEqual(['content', 'content', 'attributes']);
    // No signature: that is what makes it a create.
    expect(writes[1].ifMatch).toBe('');
    expect(writes[2].body.attributes).toEqual({ hintScope: 'A' });
    expect(pageText()).not.toContain('is no longer on the gateway');
    noUnsaved();
  });
});

describe('a rename the gateway gave no answer to', () => {
  it('is followed at once when the list shows that it landed', async () => {
    await openScript();
    type('x = 2\n');
    await renameScriptTo('n');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scripts: ['n'] };
    await answer(0, undefined, 502);

    expect(pageText()).toContain('Renamed to n.');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1].url).toContain('script-python/n');
  });

  it('is followed by the next save when it lands later', async () => {
    await openScript();
    type('x = 2\n');
    await renameScriptTo('n');
    await answer(0, undefined, 502);
    expect(pageText()).toContain('Could not rename');
    press('Cancel');

    gateway = { ...gateway, scripts: ['n'] };
    ctrlS();
    await answer(1, undefined, 404);
    await answer(2, 's3');
    expect(writes[1].url).toContain('script-python/m');
    expect(writes[2].url).toContain('script-python/n');
    // The signature it held is for the old path; the gateway takes only the one for the new.
    expect(writes[2].ifMatch).toBe('s1@n');
    expect(buffer()).toHaveValue('x = 2\n');
    noUnsaved();
  });

  it('is followed to a script somebody has since saved, and asks before writing over it', async () => {
    await openScript();
    type('x = 2\n');
    await renameScriptTo('n');
    await answer(0, undefined, 502);
    press('Cancel');

    gateway = { ...gateway, scripts: ['n'], scriptSignature: 's9', body: 'theirs\n' };
    ctrlS();
    await answer(1, undefined, 404);

    expect(await dialog()).toHaveTextContent('n changed on the gateway');
    expect(writes).toHaveLength(2);
    expect(buffer()).toHaveValue('x = 2\n');
  });
});

it('a rename whose list could not be re-read still says that it was renamed', async () => {
  await openScript();
  await renameScriptTo('n');
  await waitFor(() => expect(writes).toHaveLength(1));
  onRead = (url) => { if (url.includes('/api/scripts?')) throw new Error('the network is down'); };
  await answer(0, 'moved');

  expect(pageText()).toContain('Renamed to n, but the list could not be refreshed: the network is down');
  expect(pageText()).not.toContain('Could not rename');
});

describe('a rename onto a name another tab is open on', () => {
  const tabOn = (name: string) => screen.getByTitle(`P · ignition/script-python/${name}`);
  /** Tabs on m and n, then n deleted by somebody else, so that m can take its name. */
  const bothOpen = async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    await openScript();
    fireEvent.click(screen.getByText('open n'));
    await screen.findByRole('button', { name: 'Close n' });
    await settle();
  };
  const rename = async () => {
    await renameScriptTo('n');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scripts: ['n'] };
    await answer(0, 'moved');
  };

  it('closes that tab when nothing in it is unsaved, and typing changes one buffer', async () => {
    await bothOpen();
    fireEvent.click(tabOn('m'));
    type('mine\n');
    await rename();

    expect(screen.getAllByRole('button', { name: 'Close n' })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: 'Close m' })).toBeNull();
    expect(buffer()).toHaveValue('mine\n');
  });

  it('leaves both, and says so, when both hold unsaved text', async () => {
    await bothOpen();
    type('typed in n\n');
    fireEvent.click(tabOn('m'));
    type('typed in m\n');
    await rename();

    expect(pageText()).toContain('m is still open at the old path as well');
    expect(buffer()).toHaveValue('typed in m\n');
    fireEvent.click(tabOn('n'));
    expect(buffer()).toHaveValue('typed in n\n');
  });
});

it('a folder move leaves the tab on an inherited query, and on a folder whose name only starts the same', async () => {
  gateway = { ...gateway, queries: ['f/a', 'f/b', 'fg/c'], inherited: ['f/b'] };
  render(<Workspace session={SESSION} />);
  fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
    .getByRole('button', { name: 'Named Queries' }));
  for (const path of ['f/a', 'f/b', 'fg/c']) {
    fireEvent.click(await screen.findByText(`open ${path}`));
    await settle();
  }
  press('rename folder f');
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'z' } });
  press('Move folder');
  await answerRename(['z/a', 'f/b', 'fg/c']);

  expect(screen.getAllByTitle(/^P · /).map((tab) => tab.title)).toEqual(['P · z/a', 'P · f/b', 'P · fg/c']);
});

describe('several saves the session refused', () => {
  /** Unsaved text in m and n, both refused. */
  const refuseBoth = async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    await openScript();
    type('m2\n');
    ctrlS();
    await answer(0, undefined, 401);
    fireEvent.click(screen.getByText('open n'));
    await screen.findByRole('button', { name: 'Close n' });
    await settle();
    type('n2\n');
    ctrlS();
    await answer(1, undefined, 401);
    expect(pageText()).toContain('m, n were not saved');
  };

  it('Retry stops at the one that asks a question, and leaves it in front', async () => {
    await refuseBoth();
    settled.mockResolvedValue([DIAGNOSTIC]);
    press('Retry the save');
    await screen.findByText(/m does not parse/);

    expect(writes).toHaveLength(2);
    expect(buffer()).toHaveValue('m2\n');
    settled.mockResolvedValue([]);
    press('Save anyway');
    await answer(2, 's2');
    expect(pageText()).toContain('n was not saved');
    expect(pageText()).not.toContain('Your gateway session has ended');

    press('Retry the save');
    await answer(3, 's3');
    expect(writes[3].url).toContain('script-python/n');
    expect(screen.queryByRole('button', { name: 'Retry the save' })).toBeNull();
  });

  it('Retry leaves out a tab whose text was given up in the conflict it raised', async () => {
    await refuseBoth();
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    press('Retry the save');
    await answer(2, undefined, 409);
    expect(await dialog()).toHaveTextContent('m changed on the gateway');
    expect(writes).toHaveLength(3);

    press('Reload theirs (discard mine)');
    await settle();
    expect(pageText()).toContain('n was not saved');
    expect(pageText()).not.toContain('m was not saved');
    press('Retry the save');
    await waitFor(() => expect(writes).toHaveLength(4));
    expect(writes[3].url).toContain('script-python/n');
  });

  it('the banner goes when the watch finds that text on the gateway', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await answer(0, undefined, 401);
    gateway = { ...gateway, scriptSignature: 's9', body: 'x = 2\n' };
    await lookAtGateway();

    noUnsaved();
    expect(screen.queryByRole('button', { name: 'Retry the save' })).toBeNull();
  });

  it('the banner goes when the tab it names is reloaded from the gateway', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await answer(0, undefined, 401);
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    await lookAtGateway();
    press('Compare…');
    await dialog();
    press('Reload theirs (discard mine)');
    await settle();

    expect(buffer()).toHaveValue('theirs\n');
    expect(screen.queryByRole('button', { name: 'Retry the save' })).toBeNull();
  });

  it('the banner goes when the retry finds the gateway already has that text', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await answer(0, undefined, 401);
    gateway = { ...gateway, scriptSignature: 's9', body: 'x = 2\n' };
    press('Retry the save');
    await answer(1, undefined, 409);

    expect(pageText()).toContain('nothing of yours was left to save');
    expect(screen.queryByRole('button', { name: 'Retry the save' })).toBeNull();
  });

  it('Retry sends nothing for a tab whose edit was undone', async () => {
    await openScript();
    type('x = 2\n');
    ctrlS();
    await answer(0, undefined, 401);
    type('x = 1\n');
    expect(pageText()).not.toContain('m was not saved');
    press('Retry the save');
    await settle();

    expect(writes).toHaveLength(1);
  });

  it('the banner drops a tab saved with Ctrl+S', async () => {
    await refuseBoth();
    ctrlS();
    await answer(2, 's2');

    expect(pageText()).toContain('m was not saved');
    expect(pageText()).not.toContain('n was not saved');
  });
});

it('a second conflict waits behind the first', async () => {
  gateway = { ...gateway, scripts: ['m', 'n'] };
  await openScript();
  fireEvent.click(screen.getByText('open n'));
  await screen.findByRole('button', { name: 'Close n' });
  await settle();
  type('n2\n');
  ctrlS();
  await waitFor(() => expect(writes).toHaveLength(1));
  fireEvent.click(screen.getByText('open m'));
  type('m2\n');
  ctrlS();
  await waitFor(() => expect(writes).toHaveLength(2));
  gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
  await answer(0, undefined, 409);
  await answer(1, undefined, 409);

  expect(screen.getAllByRole('dialog')).toHaveLength(1);
  expect(await dialog()).toHaveTextContent('n changed on the gateway');
  press('Keep mine (overwrite theirs)');
  await answer(2, 's10@n');
  expect(writes[2].url).toContain('script-python/n');
  // Its own question, not lost with the first one's answer.
  expect(await dialog()).toHaveTextContent('m changed on the gateway');
  press('Reload theirs (discard mine)');
  await settle();
  noDialog();
  expect(writes).toHaveLength(3);
});

describe('a draft from an earlier session', () => {
  const draftKey = (path: string) => `scriptide.draft.P::${path}::code.py`;
  function givenDraft(over: Record<string, unknown> = {}, suffix = '') {
    const draft = {
      project: 'P', path: ENTRY.path, scriptKey: 'code.py', label: 'm',
      text: 'my draft\n', baseText: 'x = 1\n', etag: 's1', at: 1000, ...over,
    };
    const uri = `P::${draft.path}::${draft.scriptKey}`;
    window.localStorage.setItem(`scriptide.draft.${uri}${suffix}`, JSON.stringify({ ...draft, uri }));
  }
  const keptTexts = () => Object.keys(window.localStorage).filter((key) => key.startsWith('scriptide.draft.'))
    .map((key) => (JSON.parse(window.localStorage.getItem(key) ?? '{}') as { text: string }).text);
  /** Longer than the page waits before it writes or clears what a tab keeps. */
  const draftsSettle = () => act(async () => { await new Promise((r) => setTimeout(r, 1000)); });
  const restore = async () => {
    press('Restore');
    await settle();
    await settle();
  };
  const start = async () => {
    render(<Workspace session={SESSION} />);
    await screen.findByText('open m');
    await screen.findByRole('button', { name: 'Restore' });
  };

  it('of a script saved by somebody else since is compared with it, not written over it', async () => {
    givenDraft({ baseText: 'x = 0\n', etag: 's0' });
    await start();
    await restore();
    expect(buffer()).toHaveValue('my draft\n');
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));

    expect(writes[0].ifMatch).toBe('s0');
  });

  it('is still offered, and kept, after its script is opened without it', async () => {
    givenDraft();
    await start();
    fireEvent.click(screen.getByText('open m'));
    await screen.findByLabelText('buffer');
    await draftsSettle();
    expect(buffer()).toHaveValue('x = 1\n');
    expect(keptTexts()).toEqual(['my draft\n']);

    await restore();
    expect(buffer()).toHaveValue('my draft\n');
    expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull();
    await draftsSettle();
    // Now this window's own, under its own key, for as long as it is unsaved.
    expect(Object.keys(window.localStorage)).not.toContain(draftKey(ENTRY.path));
    expect(keptTexts()).toEqual(['my draft\n']);
  });

  it('is the tab\'s own from the moment it is restored, however soon the user types', async () => {
    givenDraft();
    await start();
    await restore();
    type('typed at once\n');
    await draftsSettle();
    expect(keptTexts()).toEqual(['typed at once\n']);
    expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull();
  });

  it('is not one another open window is keeping, which stays through all this one does', async () => {
    const other = new BroadcastChannel('scriptide.windows');
    try {
      other.onmessage = () => other.postMessage({ from: 'w2', asking: false });
      givenDraft({ window: 'w2' }, '#w2');
      render(<Workspace session={SESSION} />);
      fireEvent.click(await screen.findByText('open m'));
      await screen.findByText('change setting');
      await draftsSettle();
      expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull();
      type('typed here\n');
      await draftsSettle();
      expect(keptTexts().sort()).toEqual(['my draft\n', 'typed here\n']);
      type('x = 1\n');
      await draftsSettle();
      expect(keptTexts()).toEqual(['my draft\n']);
    } finally {
      other.close();
    }
  });

  it('is taken out of the bar when the window keeping it answers late', async () => {
    const other = new BroadcastChannel('scriptide.windows');
    try {
      givenDraft({ window: 'w3' }, '#w3');
      await start();
      other.postMessage({ from: 'w3', asking: false });
      await waitFor(() => expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull());
      expect(keptTexts()).toEqual(['my draft\n']);
    } finally {
      other.close();
    }
  });

  it('is written again on focus, should another window have taken this one for closed', async () => {
    await openScript();
    type('typed here\n');
    await draftsSettle();
    window.localStorage.clear();
    fireEvent.focus(window);
    expect(keptTexts()).toEqual(['typed here\n']);

    // Shown again without the focus, as beside another window.
    window.localStorage.clear();
    fireEvent(document, new Event('visibilitychange'));
    expect(keptTexts()).toEqual(['typed here\n']);
  });

  it('does not hold up the page where the browser refuses a channel to other windows', async () => {
    vi.stubGlobal('BroadcastChannel', class { constructor() { throw new DOMException('denied', 'SecurityError'); } });
    givenDraft();
    await start();
    await restore();
    expect(buffer()).toHaveValue('my draft\n');
  });

  /** A store with room for one draft. */
  function roomForOne() {
    const write = Storage.prototype.setItem;
    return vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function full(this: Storage, key, value) {
      const others = Object.keys(this).filter((k) => k.startsWith('scriptide.draft.') && k !== key);
      if (key.startsWith('scriptide.draft.') && others.length > 0) throw new Error('quota');
      write.call(this, key, value);
    });
  }

  it('of one tab dropped to keep another\'s is said at once', async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    const spy = roomForOne();
    try {
      await openScript();
      type('in m\n');
      await draftsSettle();
      expect(pageText()).not.toContain('could not keep a copy');
      fireEvent.click(screen.getByText('open n'));
      await waitFor(() => expect(buffer()).toHaveValue('x = 1\n'));
      type('in n\n');
      await draftsSettle();
      expect(keptTexts()).toEqual(['in n\n']);
      expect(pageText()).toContain('could not keep a copy of the unsaved text in m:');
    } finally {
      spy.mockRestore();
    }
  });

  it('dropped to make room for one restored with it, and then restored too, is not said to be gone', async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    givenDraft({ text: 'draft of m\n', at: 2000 });
    givenDraft({ path: 'ignition/script-python/n', label: 'n', text: 'draft of n\n' });
    await start();
    const spy = roomForOne();
    try {
      await restore();
      expect(buffer()).toHaveValue('draft of n\n');
      expect(keptTexts()).toEqual(['draft of n\n']);
      expect(pageText()).toContain('could not keep a copy of the unsaved text in m:');
      expect(pageText()).not.toContain('no longer keeps');
    } finally {
      spy.mockRestore();
    }
  });

  it('gets its copy back as soon as a tab opened later gives up its own', async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    const spy = roomForOne();
    try {
      await openScript();
      type('in m\n');
      await draftsSettle();
      fireEvent.click(screen.getByText('open n'));
      await waitFor(() => expect(buffer()).toHaveValue('x = 1\n'));
      type('in n\n');
      await draftsSettle();
      expect(keptTexts()).toEqual(['in n\n']);
      type('x = 1\n');
      await draftsSettle();
      expect(keptTexts()).toEqual(['in m\n']);
    } finally {
      spy.mockRestore();
    }
  });

  it('too long to keep is said once, however often another tab is edited and undone', async () => {
    gateway = { ...gateway, scripts: ['m', 'n'] };
    await openScript();
    type('y'.repeat(MAX_DRAFT_CHARS + 1));
    await draftsSettle();
    expect(pageText()).toContain('could not keep a copy of the unsaved text in m:');
    press('Dismiss message');
    fireEvent.click(screen.getByText('open n'));
    await waitFor(() => expect(buffer()).toHaveValue('x = 1\n'));
    for (let round = 1; round <= 2; round += 1) {
      type(`in n ${round}\n`);
      await draftsSettle();
      expect(keptTexts()).toEqual([`in n ${round}\n`]);
      expect(pageText()).not.toContain('could not keep a copy');
      type('x = 1\n');
      await draftsSettle();
      expect(keptTexts()).toEqual([]);
      expect(pageText()).not.toContain('could not keep a copy');
    }
  });

  it('of a new script with nothing in it is not said to have no copy', async () => {
    givenDraft({ path: 'ignition/startup', label: 'Startup', text: '', baseText: '', etag: '' });
    await start();
    await restore();
    await draftsSettle();
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
    expect(pageText()).not.toContain('could not keep a copy');
  });

  it('that no longer has a copy, and gets none when restored, is said', async () => {
    givenDraft();
    await start();
    // Dropped by another window, and nothing more fits.
    window.localStorage.clear();
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota'); });
    try {
      await restore();
      await draftsSettle();
      expect(buffer()).toHaveValue('my draft\n');
      expect(pageText()).toContain('could not keep a copy of the unsaved text in m:');
    } finally {
      spy.mockRestore();
    }
  });

  it('whose waiting copy is still there is not said to have none', async () => {
    givenDraft();
    await start();
    const write = Storage.prototype.setItem;
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function full(this: Storage, key, value) {
      if (key.includes('#')) throw new Error('quota');
      write.call(this, key, value);
    });
    try {
      await restore();
      await draftsSettle();
      expect(keptTexts()).toEqual(['my draft\n']);
      expect(pageText()).not.toContain('could not keep a copy');
      // Still the only copy of that text once the tab holds another.
      type('typed since\n');
      expect(screen.getByRole('button', { name: 'Restore' })).toBeInTheDocument();
    } finally {
      spy.mockRestore();
    }
  });

  it('of another project that is dropped to make room is named with its project', async () => {
    window.localStorage.setItem('scriptide.draft.Q::n::code.py', JSON.stringify({
      project: 'Q', uri: 'Q::n::code.py', path: 'n', scriptKey: 'code.py', label: 'n', text: 'q\n', baseText: '', etag: '', at: 1,
    }));
    const spy = roomForOne();
    try {
      await openScript();
      type('typed here\n');
      await draftsSettle();
      expect(pageText()).toContain('no longer keeps the older unsaved work in n (project Q).');
    } finally {
      spy.mockRestore();
    }
  });

  it('that this browser has no room for is said, once', async () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota'); });
    try {
      await openScript();
      type('typed here\n');
      await draftsSettle();
      expect(pageText()).toContain('could not keep a copy of the unsaved text in m');
      press('Dismiss message');
      type('typed here too\n');
      await draftsSettle();
      expect(pageText()).not.toContain('could not keep a copy');
    } finally {
      spy.mockRestore();
    }
  });

  it('that is dropped to make room is named, and can still be restored', async () => {
    givenDraft({ path: 'ignition/script-python/n', label: 'n' });
    const write = Storage.prototype.setItem;
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function full(this: Storage, key, value) {
      if (this.getItem('scriptide.draft.P::ignition/script-python/n::code.py')) throw new Error('quota');
      write.call(this, key, value);
    });
    try {
      await start();
      fireEvent.click(screen.getByText('open m'));
      await screen.findByText('change setting');
      type('typed here\n');
      await draftsSettle();
      expect(pageText()).toContain('no longer keeps the older unsaved work in n');
      expect(keptTexts()).toEqual(['typed here\n']);
      await restore();
      expect(buffer()).toHaveValue('my draft\n');
    } finally {
      spy.mockRestore();
    }
  });

  it('is not put over other text typed in that tab, and both are kept', async () => {
    givenDraft();
    await start();
    fireEvent.click(screen.getByText('open m'));
    await screen.findByText('change setting');
    type('typed since\n');
    await draftsSettle();
    await restore();

    expect(buffer()).toHaveValue('typed since\n');
    expect(pageText()).toContain('Not restored: m');
    expect(screen.getByRole('button', { name: 'Restore' })).toBeInTheDocument();
    expect(keptTexts().sort()).toEqual(['my draft\n', 'typed since\n']);
  });

  it('goes when the tab comes to hold the same text', async () => {
    givenDraft();
    gateway = { ...gateway, body: 'my draft\n' };
    await start();
    fireEvent.click(screen.getByText('open m'));
    await screen.findByLabelText('buffer');
    await draftsSettle();

    expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull();
    expect(keptTexts()).toEqual([]);
  });

  it.each([
    ['an event script never saved', 'ignition/startup', 'Startup', ''],
    ['a script renamed or deleted since', 'ignition/script-python/gone', 'gone', 'x = 0\n'],
  ])('of %s opens as a new script, unsaved, and saving creates it', async (_name, path, label, baseText) => {
    givenDraft({ path, label, baseText, etag: baseText && 's0' });
    await start();
    await restore();

    expect(buffer()).toHaveValue('my draft\n');
    expect(screen.getByLabelText('unsaved changes')).toBeInTheDocument();
    expect(pageText()).toContain(`Not on the gateway: ${label}`);
    expect(writes).toHaveLength(0);
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].url).toContain(path);
    expect(writes[0].ifMatch).toBe('');
    expect(writes[0].body.source).toBe('my draft\n');
  });

  it('stays in the bar when the gateway cannot be read', async () => {
    givenDraft();
    await start();
    onRead = (url) => { if (url.includes('/api/scripts?')) throw new Error('the network is down'); };
    await restore();

    expect(pageText()).toContain('Could not restore anything yet: the network is down');
    expect(screen.getByRole('button', { name: 'Restore' })).toBeInTheDocument();
    expect(keptTexts()).toEqual(['my draft\n']);
  });
});

// ---- review 5 -------------------------------------------------------------------------------------

it('a query whose SQL save brings back no signature merges what landed on top of it', async () => {
  await openQueryTab();
  type('SELECT 2');
  fireEvent.click(screen.getByText('change query setting'));
  ctrlS();
  await waitFor(() => expect(writes).toHaveLength(1));
  // Somebody else saved between our SQL landing and the gateway reading it back.
  gateway = { ...gateway, querySignature: 'q9', sql: 'SELECT 2', queryDescription: 'theirs' };
  await answer(0);
  await waitFor(() => expect(writes).toHaveLength(2));
  expect(writes[1].ifMatch).toBe('q1');
  await answer(1, undefined, 409);
  await answer(2, 'q10');

  expect(sent()).toEqual(['sql', 'query-settings', 'query-settings']);
  expect(writes[2].ifMatch).toBe('q9');
  expect(writes[2].body.settings).toMatchObject({ enabled: false, description: 'theirs' });
});

describe('the bar over a script changed on the gateway', () => {
  it('offers what a pull would do with what is in the tab now', async () => {
    await openScript();
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    await lookAtGateway();
    expect(screen.getByRole('button', { name: 'Pull the current copy' })).toBeInTheDocument();

    // A setting does not overlap their text; text does.
    fireEvent.click(screen.getByText('change setting'));
    expect(screen.getByRole('button', { name: 'Pull it and keep my changes' })).toBeInTheDocument();
    type('mine\n');
    expect(screen.queryByRole('button', { name: 'Pull it and keep my changes' })).toBeNull();
    press('Compare…');
    await dialog();
  });

  it('is judged again when the gateway changes again', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
    await lookAtGateway();
    expect(screen.getByRole('button', { name: 'Pull it and keep my changes' })).toBeInTheDocument();

    gateway = { ...gateway, scriptSignature: 's10', hintScope: 'Z' };
    await lookAtGateway();
    expect(screen.getByRole('button', { name: 'Compare…' })).toBeInTheDocument();
  });
});

describe('what a save says', () => {
  it('that the text was saved, when only the settings were refused twice', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await answer(0, 's2');
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, scriptSignature: 's9', body: 'x = 2\n' };
    await answer(1, undefined, 409);
    await waitFor(() => expect(writes).toHaveLength(3));
    gateway = { ...gateway, scriptSignature: 's10' };
    await answer(2, undefined, 409);

    expect(sent()).toEqual(['content', 'attributes', 'attributes']);
    expect(pageText()).toContain('The text of m was saved, but its settings were not');
    expect(pageText()).not.toContain('m was not saved');
  });

  it('that the text was saved, when somebody\'s text replaced it each time the settings were refused', async () => {
    await openScript();
    type('x = 2\n');
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await answer(0, 's2');
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, scriptSignature: 's9', body: 'theirs 1\n' };
    await answer(1, undefined, 409);
    await waitFor(() => expect(writes).toHaveLength(3));
    gateway = { ...gateway, scriptSignature: 's10', body: 'theirs 2\n' };
    await answer(2, undefined, 409);

    expect(pageText()).toContain('The text of m was saved, but its settings were not');
    expect(pageText()).toContain('Also taken from the gateway: the text');
  });

  it('that a query\'s SQL was saved, when only its settings were refused twice', async () => {
    await openQueryTab();
    type('SELECT 2');
    fireEvent.click(screen.getByText('change query setting'));
    ctrlS();
    await answer(0, 'q2');
    gateway = { ...gateway, querySignature: 'q9', sql: 'theirs 1' };
    await answer(1, undefined, 409);
    gateway = { ...gateway, querySignature: 'q10', sql: 'theirs 2' };
    await answer(2, undefined, 409);

    expect(sent()).toEqual(['sql', 'query-settings', 'query-settings']);
    expect(pageText()).toContain('The text of q was saved, but its settings were not');
  });

  it('that the settings were not saved, when they were all there was', async () => {
    await openScript();
    fireEvent.click(screen.getByText('change setting'));
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, scriptSignature: 's9' };
    await answer(0, undefined, 409);
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, scriptSignature: 's10' };
    await answer(1, undefined, 409);

    expect(pageText()).toContain('The settings of m were not saved');
  });

  it('stays up when text was taken from the gateway, and a plain save does not', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const later = () => act(async () => { await vi.advanceTimersByTimeAsync(9000); });
      await openScript();
      type('x = 2\n');
      ctrlS();
      await answer(0, 's2');
      expect(pageText()).toContain('Saved m.');
      await later();
      expect(pageText()).not.toContain('Saved m.');

      gateway = { ...gateway, scriptSignature: 's9', body: 'theirs\n' };
      fireEvent.click(screen.getByText('change setting'));
      ctrlS();
      await answer(1, undefined, 409);
      await answer(2, 's10');
      await later();
      // Named: it stays up, and may be read with another tab in front.
      expect(pageText()).toContain('Saved the settings of m. Also taken from the gateway: the text');
      press('Dismiss message');
      expect(pageText()).not.toContain('Also taken from the gateway');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('a tag renamed from the Tags view', () => {
  const openTagTab = async () => {
    render(<Workspace session={SESSION} />);
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
      .getByRole('button', { name: 'Tags' }));
    fireEvent.click(await screen.findByText('open tag'));
    fireEvent.click(await screen.findByText('edit tag'));
  };
  const signature = () => `t:${JSON.stringify(gateway.tag)}`;

  it('waits for a save already under way, and leaves the tab saved under the new name', async () => {
    await openTagTab();
    press('save tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    press('rename tag');
    await settle();
    expect(sent()).toEqual(['tag']);

    gateway = { ...gateway, tag: { name: 'a', value: 2 } };
    await answer(0, signature());
    await waitFor(() => expect(sent()).toEqual(['tag', 'rename']));
    gateway = { ...gateway, tag: { name: 'b', value: 2 } };
    await answer(1);

    expect(screen.getByRole('button', { name: 'Close b' })).toBeInTheDocument();
    noUnsaved();
    noDialog();
  });

  it('keeps unsaved text, and the next save goes to the new path without asking', async () => {
    await openTagTab();
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    press('save tag');
    await settle();
    expect(sent()).toEqual(['rename']);

    gateway = { ...gateway, tag: { name: 'b', value: 1 } };
    await answer(0);
    await waitFor(() => expect(writes).toHaveLength(2));
    noDialog();
    expect(writes[1].body).toMatchObject({ path: '[default]b', signature: signature() });
    expect(JSON.parse(String(writes[1].body.json))).toEqual({ name: 'b', value: 2 });
  });

  it('keeps every digit of an unsaved Int8 value', async () => {
    await openTagTab();
    press('big tag');
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, tag: { name: 'b', value: 1 } };
    await answer(0);
    press('save tag');
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1].body.json).toBe('{\n  "name": "b",\n  "value": 9007199254740993\n}');
  });

  it('that is refused leaves the tab where it was', async () => {
    await openTagTab();
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    await act(async () => { writes[0].answer(json({ ok: false, results: ['Bad'] })); });
    await settle();

    expect(screen.getByRole('button', { name: 'Close a' })).toBeInTheDocument();
  });

  it('is no conflict when the gateway writes the tag out in another key order', async () => {
    await openTagTab();
    press('save tag');
    // Its own order and spacing, from here on.
    gateway = { ...gateway, tag: { value: 2, name: 'a' } };
    await answer(0, signature());
    press('retype tag');
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(2));
    gateway = { ...gateway, tag: { value: 2, name: 'b' } };
    await answer(1);
    press('save tag');
    await waitFor(() => expect(writes).toHaveLength(3));
    noDialog();
    expect(writes[2].body).toMatchObject({ path: '[default]b', signature: signature() });
    expect(JSON.parse(String(writes[2].body.json))).toEqual({ name: 'b', value: 3 });
  });

  it('asks when somebody else had changed the tag as well', async () => {
    await openTagTab();
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, tag: { name: 'b', value: 9 } };
    await answer(0);
    press('save tag');
    await answer(1, undefined, 409);

    expect(await screen.findByRole('dialog', { name: /b changed on the gateway/ })).toBeInTheDocument();
    expect(writes[1].body).toMatchObject({ path: '[default]b', signature: 't:{"name":"a","value":1}' });
    expect(writes).toHaveLength(2);
  });

  it('is followed at once when it got no answer but landed', async () => {
    await openTagTab();
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, tag: { name: 'b', value: 1 } };
    await act(async () => { writes[0].answer(new Response('<html>', { status: 502 })); });
    await settle();

    expect(screen.getByRole('button', { name: /^Close b/ })).toBeInTheDocument();
    expect(moveResult).toBeUndefined();
  });

  it('is followed by the next save when it lands only after the page gave up on it', async () => {
    await openTagTab();
    press('rename tag');
    await waitFor(() => expect(writes).toHaveLength(1));
    await act(async () => { writes[0].answer(new Response('<html>', { status: 502 })); });
    await settle();
    expect(moveResult).toBeInstanceOf(Error);
    expect(screen.getByRole('button', { name: /^Close a/ })).toBeInTheDocument();

    gateway = { ...gateway, tag: { name: 'b', value: 1 } };
    press('save tag');
    await answer(1, undefined, 404);
    await waitFor(() => expect(writes).toHaveLength(3));
    noDialog();
    expect(writes[2].body).toMatchObject({ path: '[default]b', signature: signature() });
    expect(JSON.parse(String(writes[2].body.json))).toEqual({ name: 'b', value: 2 });
  });

  it('takes along the tab of a tag that moved when another in the same move did not', async () => {
    await openTagTab();
    press('move tags');
    await waitFor(() => expect(writes).toHaveLength(1));
    gateway = { ...gateway, tagFolder: '[default]f/' };
    const reads: string[] = [];
    onRead = (url) => { if (url.includes('/api/tags/edit')) reads.push(decodeURIComponent(url).split('path=')[1]); };
    await act(async () => { writes[0].answer(json({ ok: false, results: ['Bad', 'Good'] })); });
    await settle();
    expect(moveResult).toEqual({ ok: false, results: ['Bad', 'Good'] });
    // Both ends of the one with a tab, and its copy where it is now. Nothing of the other.
    expect(reads).toEqual(['[default]a', '[default]f/a', '[default]f/a']);

    press('save tag');
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1].body).toMatchObject({ path: '[default]f/a' });
  });
});

it('a tag save answered without a signature is followed by one that does not ask over our own text', async () => {
  render(<Workspace session={SESSION} />);
  fireEvent.click(within(await screen.findByRole('navigation', { name: 'Views' }))
    .getByRole('button', { name: 'Tags' }));
  fireEvent.click(await screen.findByText('open tag'));
  fireEvent.click(await screen.findByText('edit tag'));
  press('save tag');
  gateway = { ...gateway, tag: { value: 2, name: 'a' } };
  await answer(0);
  press('retype tag');
  press('save tag');
  await answer(1, undefined, 409);
  await waitFor(() => expect(writes).toHaveLength(3));

  noDialog();
  expect(writes[2].body).toMatchObject({ signature: 't:{"value":2,"name":"a"}' });
  expect(JSON.parse(String(writes[2].body.json))).toEqual({ name: 'a', value: 3 });
});

it('a query whose SQL was saved and settings were not says so', async () => {
  await openQueryTab();
  type('SELECT 2');
  fireEvent.click(screen.getByText('change query setting'));
  ctrlS();
  await answer(0, 'q2');
  await act(async () => { writes[1].answer(json({ error: 'the disk is full' }, 500)); });
  await settle();

  expect(pageText()).toContain('The SQL of q was saved. Could not save the settings of q: the disk is full');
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

  it('shows the gateway\'s words as they are and re-reads the tree', async () => {
    // Worded unlike the server, to show that the field is what counts.
    await saveTag(json({ error: 'It may or may not have landed', outcomeUnknown: true }, 502));

    expect(document.body.textContent).toContain('It may or may not have landed');
    expect(document.body.textContent).not.toContain('Could not save');
    expect(screen.getByLabelText('tag tree reads')).toHaveTextContent('1');
  });

  it('says it was saved when only the read back failed', async () => {
    await saveTag(json({ ok: true, results: ['Good'], warning: 'Reading it back afterwards timed out.' }));

    expect(document.body.textContent).toContain('Saved a. Reading it back afterwards timed out.');
  });

  it('says what was not kept, keeps the typed text and does not call it saved', async () => {
    await saveTag(json({ ok: false, notKept: true, results: ['Good', "2 was not kept: the gateway stored no value for 'a'"] }));

    expect(document.body.textContent)
      .toContain("a: 2 was not kept: the gateway stored no value for 'a'. What you typed is still in this tab.");
    expect(document.body.textContent).not.toContain('Saved a');
    expect(document.querySelector('.tab-dirty')).not.toBeNull();
  });
});

describe('a save the parent project does not allow', () => {
  it('is said as it is, with no conflict dialog and the text kept', async () => {
    await openScript();
    type('x = 2\n');
    // The parent's copy is what the gateway answers with now, under its own signature.
    gateway.scriptSignature = 'parent';
    gateway.body = 'x = 0\n';
    ctrlS();
    await waitFor(() => expect(writes).toHaveLength(1));
    await act(async () => { writes[0].answer(json({ error: 'The parent project does not allow it', locked: true }, 409)); });
    await settle();

    expect(document.body.textContent).toContain('Could not save m: The parent project does not allow it');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(writes).toHaveLength(1);
    expect(buffer()).toHaveValue('x = 2\n');
  });
});
