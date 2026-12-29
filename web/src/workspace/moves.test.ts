import { describe, expect, it } from 'vitest';
import type { OpenDoc } from './documents';
import { hasMoved, moveTarget, rekeyed, retarget, retargetDocs, retargetPanes, type Move } from './moves';

const tab = (path: string, overrides: Partial<OpenDoc> = {}): OpenDoc => ({
  uri: `P::${path}`, tab: `tab ${path}`, kind: 'named-query', project: 'P', path, scriptKey: 'sql',
  typeLabel: 'Named Query', label: path, origin: 'local', etag: 's', overridden: false,
  baseText: 'x', text: 'x',
  ...overrides,
});

const unsaved = (doc: OpenDoc) => doc.text !== doc.baseText;
const folder: Move = { kind: 'named-query', project: 'P', from: 'a/b', to: 'z', folder: true };

/** What the page does with a move. */
const rekey = (move: Move) => (doc: OpenDoc) => {
  const path = moveTarget(move, doc);
  return path === null ? null : { ...doc, path, uri: `P::${path}` };
};

describe('what a move takes with it', () => {
  it('a folder takes what is under it, not a folder whose name starts the same', () => {
    expect(moveTarget(folder, tab('a/b/q'))).toBe('z/q');
    expect(moveTarget(folder, tab('a/bc/q'))).toBeNull();
    expect(moveTarget(folder, tab('a/b'))).toBeNull();
  });

  it("leaves the parent's query, another project's, and a script of the same path", () => {
    expect(moveTarget(folder, tab('a/b/q', { origin: 'inherited' }))).toBeNull();
    expect(moveTarget(folder, tab('a/b/q', { project: 'Q' }))).toBeNull();
    expect(moveTarget(folder, tab('a/b/q', { kind: 'script' }))).toBeNull();
  });

  it('a rename takes exactly one path', () => {
    const one: Move = { kind: 'named-query', project: 'P', from: 'a', to: 'c' };
    expect(moveTarget(one, tab('a'))).toBe('c');
    expect(moveTarget(one, tab('a/b'))).toBeNull();
  });
});

describe('whether a listing shows the move done', () => {
  const at = (path: string, origin = 'local') => ({ path, origin });

  it('needs the old path empty and the new one filled', () => {
    expect(hasMoved(folder, [at('z/q'), at('a/bc/q')])).toBe(true);
    expect(hasMoved(folder, [at('a/b/q')])).toBe(false);
    expect(hasMoved(folder, [at('a/b/q'), at('z/q')])).toBe(false);
    expect(hasMoved(folder, [])).toBe(false);
  });

  it("does not count the parent's copy left showing at the old path", () => {
    expect(hasMoved(folder, [at('a/b/q', 'inherited'), at('z/q')])).toBe(true);
    expect(hasMoved(folder, [at('z/q', 'inherited')])).toBe(false);
  });
});

describe('a destination that is already open', () => {
  const move: Move = { kind: 'named-query', project: 'P', from: 'm', to: 'n' };
  const run = (docs: OpenDoc[]) => {
    const result = retarget(docs, rekey(move), unsaved);
    const after = retargetDocs(docs, result, rekey(move));
    // The invariant everything here exists for.
    expect(new Set(after.map((doc) => doc.uri)).size).toBe(after.length);
    return { result, after };
  };

  it('closes the tab there when it has nothing unsaved', () => {
    const { after } = run([tab('m', { text: 'mine' }), tab('n')]);
    expect(after.map((doc) => [doc.uri, doc.tab, doc.text])).toEqual([['P::n', 'tab m', 'mine']]);
  });

  it('closes the moving tab when only the one there has unsaved text, and shows that one', () => {
    const { after, result } = run([tab('m'), tab('n', { text: 'mine' })]);
    expect(after.map((doc) => [doc.uri, doc.tab, doc.text])).toEqual([['P::n', 'tab n', 'mine']]);
    expect(retargetPanes({ activeUri: 'P::m', otherActive: 'P::n', split: new Set(['P::n']) }, result))
      .toEqual({ activeUri: 'P::n', otherActive: null, split: new Set(['P::n']) });
  });

  it('leaves the moving tab where it was when both have unsaved text', () => {
    const { after, result } = run([tab('m', { text: '1' }), tab('n', { text: '2' })]);
    expect(after.map((doc) => doc.uri)).toEqual(['P::m', 'P::n']);
    expect(result.left.map((doc) => doc.path)).toEqual(['m']);
  });

  it("takes the state kept for the moving tab, not the closed one's", () => {
    const { result } = run([tab('m', { text: 'mine' }), tab('n')]);
    expect(rekeyed({ 'P::m': 1, 'P::n': 2, 'P::o': 3 }, result)).toEqual({ 'P::n': 1, 'P::o': 3 });
  });
});
