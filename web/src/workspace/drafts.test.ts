import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  allDrafts,
  draftState,
  dropDraft,
  forgetDraft,
  keepDrafts,
  MAX_DRAFT_CHARS,
  openWindow,
  putDraft,
  waitingDrafts,
  type Draft,
} from './drafts';

function draft(over: Partial<Draft> = {}): Draft {
  return {
    uri: 'P|ignition/script-python/util|code.py',
    project: 'P',
    path: 'ignition/script-python/util',
    scriptKey: 'code.py',
    label: 'util',
    text: 'x = 2',
    baseText: 'x = 1',
    etag: 'sig-1',
    at: 1000,
    ...over,
  };
}

/** Start again as another window; the one before it is gone. */
const reload = () => openWindow(() => {})();

beforeEach(() => {
  window.localStorage.clear();
  reload();
});

describe('drafts', () => {
  it('keeps an unsaved buffer and reads it back', () => {
    putDraft(draft());
    expect(allDrafts()).toHaveLength(1);
    expect(allDrafts()[0].text).toBe('x = 2');
  });

  it('never keeps a buffer that matches the gateway', () => {
    // It is already on the gateway byte for byte. A store full of unmodified
    // copies pushes the genuinely unsaved ones out against the quota.
    putDraft(draft({ text: 'x = 1', baseText: 'x = 1' }));
    expect(allDrafts()).toHaveLength(0);
  });

  it('drops a previous draft when the buffer becomes clean again', () => {
    // Undoing back to the saved text must remove the draft, or a stale one is
    // offered later as though it were current work.
    putDraft(draft());
    putDraft(draft({ text: 'x = 1' }));
    expect(allDrafts()).toHaveLength(0);
  });

  it('refuses a single buffer that is too large, and drops any older one', () => {
    putDraft(draft());
    putDraft(draft({ text: 'y'.repeat(MAX_DRAFT_CHARS + 1) }));
    expect(allDrafts()).toHaveLength(0);
  });

  it('goes on as the only window where the browser refuses a channel to the others', () => {
    vi.stubGlobal('BroadcastChannel', class { constructor() { throw new DOMException('denied', 'SecurityError'); } });
    try {
      openWindow(() => {})();
      expect(putDraft(draft()).kept).toBe(true);
      expect(waitingDrafts()).toEqual([]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('returns drafts newest first', () => {
    putDraft(draft({ uri: 'a', at: 1 }));
    putDraft(draft({ uri: 'b', at: 9 }));
    expect(allDrafts().map((d) => d.uri)).toEqual(['b', 'a']);
  });

  it('survives a storage that throws outright', () => {
    // localStorage THROWS in a private window and under a thumbnail capture.
    // Losing the page over a draft would be worse than losing the draft.
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(() => putDraft(draft())).not.toThrow();
    spy.mockRestore();
    const read = vi.spyOn(Storage.prototype, 'length', 'get').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(allDrafts()).toEqual([]);
    read.mockRestore();
  });

  it('ignores a stored value written by a build that no longer exists', () => {
    // A renamed field must read as "no draft", not reach the editor as
    // undefined and open the tab empty.
    window.localStorage.setItem('scriptide.draft.x', JSON.stringify({ uri: 'x' }));
    window.localStorage.setItem('scriptide.draft.y', 'not json at all');
    expect(allDrafts()).toEqual([]);
  });

  it('leaves other keys in the same storage alone', () => {
    window.localStorage.setItem('scriptide.choice.console.orientation', 'columns');
    putDraft(draft());
    expect(allDrafts()).toHaveLength(1);
    expect(window.localStorage.getItem('scriptide.choice.console.orientation'))
      .toBe('columns');
  });

  it('forgets a draft on request', () => {
    putDraft(draft());
    dropDraft(draft().uri);
    expect(allDrafts()).toHaveLength(0);
  });

  it('keeps a waiting one through whatever its script\'s own tab keeps and drops', () => {
    putDraft(draft());
    reload();
    const [waiting] = waitingDrafts();
    putDraft(draft({ text: 'x = 3', at: 2000 }));
    expect(allDrafts().map((d) => d.text)).toEqual(['x = 3', 'x = 2']);

    dropDraft(waiting.uri);
    expect(allDrafts()).toEqual([waiting]);
    forgetDraft(waiting);
    expect(allDrafts()).toEqual([]);
  });

  it('offers one written before windows had keys of their own', () => {
    window.localStorage.setItem(`scriptide.draft.${draft().uri}`, JSON.stringify(draft()));
    expect(waitingDrafts().map((d) => d.text)).toEqual(['x = 2']);
  });
});

describe('two windows', () => {
  let close: Array<() => void> = [];
  afterEach(() => {
    for (const each of close) each();
    close = [];
  });
  /** Open as a window. `heard` is the first other window it hears of, and `seen` is all of them. */
  function openAs(drafts: { openWindow: typeof openWindow }) {
    const seen: string[] = [];
    let shut = () => {};
    const heard = new Promise<string>((resolve) => {
      shut = drafts.openWindow((window) => {
        seen.push(window);
        resolve(window);
      });
    });
    close.push(shut);
    return { seen, heard, shut };
  }
  /** The module as another window loads it, over the same store. */
  async function anotherWindow() {
    vi.resetModules();
    const other = await import('./drafts');
    return { ...other, ...openAs(other) };
  }

  it('keep a draft each of one script, and clear only their own', async () => {
    const other = await anotherWindow();
    putDraft(draft({ text: 'typed here' }));
    other.putDraft(draft({ text: 'typed there', at: 2000 }));
    expect(allDrafts().map((d) => d.text)).toEqual(['typed there', 'typed here']);

    other.dropDraft(draft().uri);
    expect(allDrafts().map((d) => d.text)).toEqual(['typed here']);
  });

  it('are offered nothing of each other\'s while both are open', async () => {
    const other = await anotherWindow();
    other.putDraft(draft());
    const here = openAs({ openWindow });
    putDraft(draft({ text: 'typed here' }));
    await Promise.all([here.heard, other.heard]);

    expect(here.seen).toEqual([allDrafts().find((d) => d.text === 'x = 2')?.window]);
    expect(waitingDrafts()).toEqual([]);
    expect(other.waitingDrafts()).toEqual([]);
  });

  it('leave what the closed one kept to the next to open', async () => {
    const other = await anotherWindow();
    other.putDraft(draft());
    // Opened after it, so asked after it: once this one has answered, the closed one would have.
    const third = await anotherWindow();
    third.putDraft(draft({ uri: 'third' }));
    other.shut();
    const here = openAs({ openWindow });
    await here.heard;
    expect(here.seen).toEqual([allDrafts().find((d) => d.uri === 'third')?.window]);
    expect(waitingDrafts().map((d) => d.text)).toEqual(['x = 2']);
  });
});

describe('a store with no room', () => {
  let room: number;
  beforeEach(() => {
    const write = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function full(this: Storage, key, value) {
      const others = Object.keys(this).filter((k) => k !== key);
      if (others.reduce((sum, k) => sum + (this.getItem(k) ?? '').length, value.length) > room) throw new Error('quota');
      write.call(this, key, value);
    });
  });
  afterEach(() => vi.restoreAllMocks());

  const wide = (uri: string, at: number) => draft({ uri, label: uri, at, text: 't'.repeat(1000), baseText: 'b'.repeat(1000) });
  const uris = () => allDrafts().map((d) => d.uri).sort();

  it('drops this window\'s oldest first, a waiting one last, and says which waiting one went', () => {
    room = 7000;    // three of them
    putDraft(wide('waiting', 1));
    reload();
    putDraft(wide('old', 2));
    putDraft(wide('new', 3));
    expect(putDraft(wide('newest', 4))).toEqual({ kept: true, dropped: [] });
    expect(uris()).toEqual(['new', 'newest', 'waiting']);

    const [waiting] = waitingDrafts();
    room = 2500;
    expect(putDraft(wide('last', 5))).toEqual({ kept: true, dropped: [waiting] });
    expect(uris()).toEqual(['last']);
  });

  it('puts everything back when nothing makes enough', () => {
    room = 5000;
    putDraft(wide('waiting', 1));
    reload();
    putDraft(wide('own', 2));
    room = 4600;
    expect(putDraft(draft({ uri: 'huge', text: 'h'.repeat(5000) }))).toEqual({ kept: false, dropped: [] });
    expect(uris()).toEqual(['own', 'waiting']);
  });

  it('does not push two tabs out for each other on every pass, and tries again when there is room', () => {
    room = 2500;
    const pass = (...tabs: Draft[]) => {
      const { unkept, newlyUnkept } = keepDrafts(tabs, []);
      return { unkept: unkept.map((tab) => tab.uri), newlyUnkept };
    };
    pass(wide('a', 1));
    expect(pass(wide('a', 2), wide('b', 2))).toEqual({ unkept: ['a'], newlyUnkept: true });
    expect(pass(wide('a', 3), wide('b', 3))).toEqual({ unkept: ['a'], newlyUnkept: false });
    // Not even written again: which draft is oldest decides which goes first.
    expect(allDrafts().map((d) => [d.uri, d.at])).toEqual([['b', 2]]);

    // The tab opened later gives up its copy, and the other has the room in the same pass.
    expect(pass(wide('a', 4), { ...wide('b', 4), text: 'b'.repeat(1000) })).toEqual({ unkept: [], newlyUnkept: false });
    expect(uris()).toEqual(['a']);
    // Once it had a copy, losing it is news again.
    expect(pass(wide('a', 5), wide('b', 5))).toEqual({ unkept: ['a'], newlyUnkept: true });
  });

  it('keeps the tab being typed in, not the idle one after it', () => {
    room = 2500;
    const pass = (...tabs: Draft[]) => keepDrafts(tabs, []).unkept.map((tab) => tab.uri);
    const typed = (text: string, at: number) => ({ ...wide('typed', at), text: text.repeat(1000) });
    pass(wide('idle', 1));
    for (const [at, text] of [[2, 'x'], [3, 'y'], [4, 'z']] as const) {
      expect(pass(typed(text, at), wide('idle', at))).toEqual(['idle']);
      expect(allDrafts().map((d) => d.text)).toEqual([text.repeat(1000)]);
    }
  });

  it('holds a restored draft in place of the one it came from, or leaves that one', () => {
    room = 2500;
    putDraft(wide('a', 1));
    reload();
    const [waiting] = waitingDrafts();
    expect(putDraft({ ...wide('a', 2), text: 't'.repeat(3000) }, waiting).kept).toBe(false);
    expect(waitingDrafts()).toEqual([waiting]);
    expect(putDraft(wide('a', 2), waiting)).toEqual({ kept: true, dropped: [] });
    expect(allDrafts()).toHaveLength(1);
    expect(waitingDrafts()).toEqual([]);
  });
});

describe('draftState', () => {
  it('is current when the gateway still holds what the draft diverged from', () => {
    expect(draftState(draft(), 'sig-1', 'x = 1')).toBe('current');
  });

  it('is moved when somebody saved that resource in the meantime', () => {
    // The case that must be visible: restoring gives a buffer built on a
    // version that no longer exists, and presenting it as ordinary is how a
    // colleague's fix gets overwritten by an hour-old buffer.
    expect(draftState(draft(), 'sig-2', 'x = 99')).toBe('moved');
  });

  it('is identical when the gateway already has exactly this text', () => {
    // Somebody saved the same change from elsewhere. Offering to "recover" it
    // would be offering work that is not missing.
    expect(draftState(draft(), 'sig-2', 'x = 2')).toBe('identical');
  });
});
