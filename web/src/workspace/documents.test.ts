import { describe, expect, it } from 'vitest';
import { emptySettings, type NamedQueryEntry, type NamedQuerySettings } from '../api/namedQueries';
import type { ScriptEntry } from '../api/scripts';
import {
  docUri,
  isDirty,
  isLockedByInheritance,
  isPythonDoc,
  isReadOnlyDoc,
  isStale,
  readOnlyReason,
  sameSignature,
  newQueryDoc,
  newTagDoc,
  prettyTagJson,
  settingsEqual,
  tagDocUri,
  tagLabel,
  isProjectResourceDoc,
  isToolDoc,
  labelFor,
  libraryName,
  newToolDoc,
  tabName,
  outlineVisible,
  toolDocUri,
  toolOf,
  type OpenDoc,
} from './documents';

function scriptDoc(overrides: Partial<OpenDoc> = {}): OpenDoc {
  return {
    uri: 'P::ignition/script-python/util/helpers::code.py',
    kind: 'script',
    project: 'P',
    path: 'ignition/script-python/util/helpers',
    scriptKey: 'code.py',
    typeLabel: 'Project Library',
    label: 'helpers',
    origin: 'local',
    etag: 'sig-1',
    baseText: 'x = 1',
    text: 'x = 1',
    overridden: false,
    ...overrides,
  };
}

function queryEntry(overrides: Partial<NamedQueryEntry> = {}): NamedQueryEntry {
  return {
    path: 'Orders/Totals',
    name: 'Totals',
    folder: 'Orders',
    signature: 'sig-1',
    origin: 'local',
    owner: 'P',
    ...overrides,
  };
}

function queryDoc(settings: NamedQuerySettings = emptySettings()): OpenDoc {
  return newQueryDoc({
    entry: queryEntry(),
    project: 'P',
    sql: 'SELECT 1',
    etag: 'sig-2',
    settings,
    databases: ['Postgres_Test'],
    editableSettings: [],
  });
}

describe('isDirty — scripts', () => {
  it('is clean while the buffer matches what the gateway agreed to', () => {
    expect(isDirty(scriptDoc())).toBe(false);
  });

  it('is dirty as soon as the buffer differs', () => {
    expect(isDirty(scriptDoc({ text: 'x = 2' }))).toBe(true);
  });

  it('is ALWAYS dirty for a draft, even with an empty buffer', () => {
    // Nothing has been agreed with the gateway at all, so text-equality would
    // say "clean" for a document that, if closed now, discards a script nobody
    // has created.
    expect(isDirty(scriptDoc({ origin: 'new', text: '', baseText: '' }))).toBe(true);
  });
});

describe('isDirty — named queries', () => {
  it('is clean when neither the SQL nor the settings have been touched', () => {
    expect(isDirty(queryDoc())).toBe(false);
  });

  it('is dirty on a SQL edit, as a script is', () => {
    expect(isDirty({ ...queryDoc(), text: 'SELECT 2' })).toBe(true);
  });

  it('is dirty on a SETTINGS edit with the SQL untouched', () => {
    // The settings are half the resource and are saved by the same Ctrl+S
    // against the same signature. Without this the Save button is disabled over
    // a change the user can see on screen.
    const doc = queryDoc();
    expect(isDirty({ ...doc, settings: { ...doc.settings!, cacheUnit: 'MIN' } })).toBe(true);
  });

  it('is dirty on a parameter added, removed or reordered', () => {
    const doc = queryDoc();
    const withParam: NamedQuerySettings = {
      ...doc.settings!,
      parameters: [{ type: 'Parameter', identifier: 'id', sqlType: 'Int4' }],
    };
    expect(isDirty({ ...doc, settings: withParam })).toBe(true);
    const reordered: NamedQuerySettings = {
      ...withParam,
      parameters: [
        { type: 'Parameter', identifier: 'other', sqlType: 'Int4' },
        { type: 'Parameter', identifier: 'id', sqlType: 'Int4' },
      ],
    };
    expect(isDirty({ ...doc, baseSettings: withParam, settings: reordered })).toBe(true);
  });

  it('is dirty on a security row added, and on one edited', () => {
    // A fresh query already carries ONE empty requirement (measured), so the
    // change to detect is a second row — or a value typed into the first.
    const doc = queryDoc();
    const rows = [{ zone: '', role: '' }, { zone: 'Plant', role: '' }];
    expect(isDirty({ ...doc, settings: { ...doc.settings!, permissions: rows } })).toBe(true);
    expect(
      isDirty({ ...doc, settings: { ...doc.settings!, permissions: [{ zone: 'Z', role: '' }] } })
    ).toBe(true);
  });

  it('is ALWAYS dirty while it is legacy, because saving is the repair', () => {
    // The gateway holds a resource it cannot read; the form shows the
    // platform's defaults rather than this query's values. Text-equality would
    // call that clean and disable the one control that fixes it.
    const doc = newQueryDoc({
      entry: queryEntry(),
      project: 'P',
      sql: 'SELECT 1',
      etag: 's',
      settings: emptySettings(),
      legacy: true,
    });
    expect(isDirty(doc)).toBe(true);
    expect(isDirty({ ...doc, legacy: false })).toBe(false);
  });

  it('never calls a SCRIPT dirty for the settings it does not have', () => {
    expect(isDirty(scriptDoc({ settings: emptySettings() }))).toBe(false);
  });
});

describe('settingsEqual', () => {
  it('compares structurally, so a rebuilt row with the same values is not a change', () => {
    // A JSON.stringify compare is what the script attributes strip can afford,
    // because both of its objects come from one server response and only ever
    // have values replaced. The UI REBUILDS parameter and permission rows, in
    // its own key order, and stringify would then report every read-back
    // document as dirty.
    const parameters = [{ type: 'Parameter' as const, identifier: 'id', sqlType: 'Int4' as const }];
    const a: NamedQuerySettings = { ...emptySettings(), parameters };
    const b: NamedQuerySettings = {
      ...emptySettings(),
      parameters: [{ sqlType: 'Int4', identifier: 'id', type: 'Parameter' }],
    };
    expect(settingsEqual(a, b)).toBe(true);
  });

  it('sees a difference in any field of any row', () => {
    const a: NamedQuerySettings = {
      ...emptySettings(),
      parameters: [{ type: 'Parameter', identifier: 'id', sqlType: 'Int4' }],
    };
    const b: NamedQuerySettings = {
      ...a,
      parameters: [{ type: 'Parameter', identifier: 'id', sqlType: 'Int8' }],
    };
    expect(settingsEqual(a, b)).toBe(false);
  });

  it('is false when only one side has settings at all', () => {
    expect(settingsEqual(emptySettings(), undefined)).toBe(false);
    expect(settingsEqual(undefined, undefined)).toBe(true);
  });
});

describe('newQueryDoc', () => {
  it('keys the document on the project, the path and the resource\u2019s data key', () => {
    // `query.sql` is a real data key — the content route reads it rather than
    // NamedQuery.getQuery(), which is what lets a legacy resource still open.
    // Keeping it in the URI also makes a collision with a script impossible.
    const doc = queryDoc();
    expect(doc.uri).toBe(docUri('P', 'Orders/Totals', 'query.sql'));
    expect(doc.scriptKey).toBe('query.sql');
  });

  it('carries the legacy flag through to the editor', () => {
    const doc = newQueryDoc({
      entry: queryEntry(),
      project: 'P',
      sql: 'SELECT 1',
      etag: 's',
      settings: emptySettings(),
      legacy: true,
    });
    expect(doc.legacy).toBe(true);
    // Absent means current, not unknown: the editor's notice is driven off it.
    expect(queryDoc().legacy).toBe(false);
  });

  it('starts with the settings as both the edit and the agreed version', () => {
    const doc = queryDoc();
    expect(doc.settings).toEqual(doc.baseSettings);
    expect(isDirty(doc)).toBe(false);
  });

  it('prefers the read ETag over the listing signature, which may be minutes old', () => {
    expect(queryDoc().etag).toBe('sig-2');
    expect(
      newQueryDoc({
        entry: queryEntry(),
        project: 'P',
        sql: '',
        etag: '',
        settings: emptySettings(),
      }).etag
    ).toBe('sig-1');
  });

  it('is locked by inheritance exactly as a script is, until it is overridden', () => {
    const inherited = newQueryDoc({
      entry: queryEntry({ origin: 'inherited', owner: 'Parent' }),
      project: 'P',
      sql: '',
      etag: 'sig',
      settings: emptySettings(),
    });
    expect(isLockedByInheritance(inherited)).toBe(true);
    expect(isLockedByInheritance({ ...inherited, overridden: true })).toBe(false);
  });
});

describe('isStale', () => {
  it('is stale when the gateway signature has moved on', () => {
    // The case it exists for: someone edited the script in the Designer while
    // this tab sat open (03/09/2026).
    expect(isStale(scriptDoc({ etag: 'sig-1' }), 'sig-2')).toBe(true);
  });

  it('is not stale when the signatures agree', () => {
    expect(isStale(scriptDoc({ etag: 'sig-1' }), 'sig-1')).toBe(false);
  });

  it('ignores the quoting a caching proxy is entitled to add', () => {
    // The listing reports a bare signature and a content read returns it in an
    // ETag header, which a proxy may quote or mark weak. Comparing them raw
    // makes every open document permanently stale — a "pull" badge that never
    // clears is worse than no badge, because it stops being read.
    expect(isStale(scriptDoc({ etag: '"sig-1"' }), 'sig-1')).toBe(false);
    expect(isStale(scriptDoc({ etag: 'W/"sig-1"' }), 'sig-1')).toBe(false);
    expect(sameSignature('W/"a"', 'a')).toBe(true);
    expect(sameSignature('a', 'b')).toBe(false);
  });

  it('is not stale when the resource is absent from the listing', () => {
    // Absent means DELETED, which is a different state with a different
    // remedy — offering "pull" for a resource that is gone would re-read a 404
    // and report it as though the user had done something wrong.
    expect(isStale(scriptDoc(), undefined)).toBe(false);
  });

  it('is never stale for a draft that exists nowhere yet', () => {
    // A 'new' document has no gateway copy to have moved on from, and its etag
    // is not a signature of anything.
    expect(isStale(scriptDoc({ origin: 'new', etag: '' }), 'sig-9')).toBe(false);
  });

  it('is orthogonal to dirty — both at once is the interesting case', () => {
    // Dirty is "the gateway has not seen your edits", stale is "you have not
    // seen the gateway's". Both together is a conflict waiting at the next
    // save, and the point of showing it is to find that out before then.
    const doc = scriptDoc({ text: 'x = 2', etag: 'sig-1' });
    expect(isDirty(doc)).toBe(true);
    expect(isStale(doc, 'sig-2')).toBe(true);
  });
});

describe('isPythonDoc', () => {
  it('is true for a script with no language recorded', () => {
    // Language absent means Python: every document was that before 1.9.0, and
    // a construction site that forgets the field must not silently lose its
    // language server.
    expect(isPythonDoc(scriptDoc())).toBe(true);
    expect(isPythonDoc(scriptDoc({ language: 'python' }))).toBe(true);
  });

  it('is false for a Web Dev body that is not Python', () => {
    // The server is a JYTHON one. Pointed at HTML it parses the markup as
    // Python and publishes a syntax error on every line, which is a worse
    // answer than none.
    expect(isPythonDoc(scriptDoc({ language: 'html' }))).toBe(false);
  });

  it('is false for anything that is not a script', () => {
    expect(isPythonDoc(scriptDoc({ kind: 'named-query' }))).toBe(false);
  });
});

describe('isReadOnlyDoc', () => {
  it('still locks an inherited script that has not been overridden', () => {
    const doc = scriptDoc({ origin: 'inherited', overridden: false });
    expect(isReadOnlyDoc(doc)).toBe(true);
    expect(isLockedByInheritance(doc)).toBe(true);
    expect(readOnlyReason(doc)).toBe('Read-Only');
  });

  it('unlocks an inherited script once it is overridden', () => {
    const doc = scriptDoc({ origin: 'inherited', overridden: true });
    expect(isReadOnlyDoc(doc)).toBe(false);
    expect(readOnlyReason(doc)).toBeNull();
  });

  it('leaves an ordinary local script writable', () => {
    expect(isReadOnlyDoc(scriptDoc())).toBe(false);
  });
});

describe('tag documents', () => {
  const doc = newTagDoc({
    path: '[default]Line/Motor',
    local: '{"name":"Motor","valueSource":"memory"}',
    resolved: '{"name":"Motor","valueSource":"memory","enabled":true}',
    signature: 'sig1',
    tagType: 'AtomicTag',
  });

  it('is keyed apart from scripts and queries', () => {
    expect(doc.uri).toBe('tag::[default]Line/Motor');
    expect(doc.uri).not.toBe(docUri('', '[default]Line/Motor'));
    expect(tagDocUri('[default]Line/Motor')).toBe(doc.uri);
  });

  it('holds pretty JSON of the local config, with the signature as its etag', () => {
    expect(doc.text).toBe('{\n  "name": "Motor",\n  "valueSource": "memory"\n}');
    expect(doc.baseText).toBe(doc.text);
    expect(doc.etag).toBe('sig1');
    expect(doc.label).toBe('Motor');
    expect(doc.typeLabel).toBe('Tag');
    expect(doc.tag?.resolved).toContain('"enabled": true');
  });

  it('is dirty only when the buffer moves, and is never Python or read-only', () => {
    expect(isDirty(doc)).toBe(false);
    expect(isDirty({ ...doc, text: doc.text + ' ' })).toBe(true);
    expect(isPythonDoc(doc)).toBe(false);
    expect(isReadOnlyDoc(doc)).toBe(false);
  });

  it('keeps unparseable JSON as it came and names a provider root', () => {
    expect(prettyTagJson('{oops')).toBe('{oops');
    expect(tagLabel('[edge]')).toBe('edge');
    expect(tagLabel('[default]A')).toBe('A');
  });
});

describe('tool tabs (Script Console, Query)', () => {
  it('are singletons with fixed uris that cannot collide with a resource', () => {
    expect(newToolDoc('console').uri).toBe(toolDocUri('console'));
    expect(newToolDoc('query').uri).toBe('tool::query');
    // A script in a project named "tool" still carries its data key.
    expect(docUri('tool', 'console', 'code.py')).not.toBe(toolDocUri('console'));
  });

  it('are never dirty, never Python, never a project resource', () => {
    for (const tool of ['console', 'query'] as const) {
      const doc = newToolDoc(tool);
      expect(isToolDoc(doc)).toBe(true);
      expect(toolOf(doc)).toBe(tool);
      expect(isDirty(doc)).toBe(false);
      expect(isPythonDoc(doc)).toBe(false);
      expect(isReadOnlyDoc(doc)).toBe(false);
      expect(isProjectResourceDoc(doc)).toBe(false);
    }
  });

  it('keep their kinds apart from the resource kinds', () => {
    expect(newToolDoc('console').kind).toBe('console');
    expect(newToolDoc('query').kind).toBe('query-browser');
    expect(toolOf(scriptDoc())).toBeNull();
    expect(toolOf(null)).toBeNull();
    expect(isProjectResourceDoc(scriptDoc())).toBe(true);
    expect(isProjectResourceDoc(scriptDoc({ kind: 'named-query' }))).toBe(true);
    expect(isProjectResourceDoc(newTagDoc({
      path: '[default]A', local: '{}', resolved: '{}', signature: 's', tagType: 'AtomicTag',
    }))).toBe(false);
  });
});

describe('outlineVisible', () => {
  const tag = newTagDoc({ path: '[default]A', local: '{}', resolved: '{}', signature: 's', tagType: 'AtomicTag' });

  it('shows the outline for a script when the user has it open', () => {
    expect(outlineVisible(true, scriptDoc())).toBe(true);
  });

  it('hides it for a tag, a named query and both tools', () => {
    expect(outlineVisible(true, tag)).toBe(false);
    expect(outlineVisible(true, scriptDoc({ kind: 'named-query' }))).toBe(false);
    expect(outlineVisible(true, newToolDoc('console'))).toBe(false);
    expect(outlineVisible(true, newToolDoc('query'))).toBe(false);
  });

  it('never overrides the user closing it', () => {
    expect(outlineVisible(false, scriptDoc())).toBe(false);
    expect(outlineVisible(false, null)).toBe(false);
    expect(outlineVisible(true, null)).toBe(true);
  });
});

describe('library script labels (one label, whichever way the tab was opened)', () => {
  const listed: ScriptEntry = {
    path: 'ignition/script-python/edbuf/other', typeId: 'script-python', name: 'edbuf/other', signature: 's',
    dataKeys: ['code.py'], scriptKey: 'code.py', typeLabel: 'Project Library', singleton: false,
    origin: 'local', owner: 'P',
  };

  it('labels the listing entry (Restore, go-to-definition, Problems) as the tree row does', () => {
    // FileTree hands openScript the entry with `name` cut to the leaf.
    expect(labelFor({ ...listed, name: 'other' })).toBe('edbuf/other');
    expect(labelFor(listed)).toBe('edbuf/other');
  });

  it('shows the leaf on the tab and keeps the module path for messages', () => {
    expect(tabName({ path: listed.path, label: labelFor(listed) })).toBe('other');
    expect(tabName({ path: 'ignition/script-python/top', label: 'top' })).toBe('top');
    // Not a library script: the label as it is.
    expect(tabName({ path: 'ignition/webdev/cell3d', label: 'cell3d/doGet' })).toBe('cell3d/doGet');
    expect(tabName({ path: 'ignition/named-query/a/b', label: 'b' })).toBe('b');
  });

  it('names nothing but a library script', () => {
    expect(libraryName('ignition/script-python/a/b')).toBe('a/b');
    expect(libraryName('ignition/script-python/')).toBeNull();
    expect(libraryName('ignition/event-scripts')).toBeNull();
  });
});
