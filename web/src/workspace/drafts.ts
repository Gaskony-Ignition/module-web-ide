/**
 * Unsaved buffers, kept so a closed tab is not lost work.
 *
 * This module writes into a running gateway and holds everything else in a
 * browser tab. A crash, an accidental Ctrl+W, a laptop that slept and came back
 * to a reloaded page — all of them threw away whatever had not been saved, with
 * no trace anywhere. `SaveHistory` cannot help: it only ever sees text that was
 * successfully written, which is precisely the text that was not at risk.
 *
 * ## Why `localStorage`, and what that costs
 *
 * A draft is per-viewer, per-browser and never shared — the same properties the
 * layout store already relies on. It survives the browser being closed, which
 * `sessionStorage` does not, and that is the whole point: the case this exists
 * for is the session that ended without asking.
 *
 * It also means a draft is invisible to the gateway and to every other machine.
 * That is the honest boundary, and the recovery notice says so rather than
 * implying the work was ever anywhere but here.
 *
 * Every read and write is wrapped. `localStorage` THROWS outright in a private
 * window, under a thumbnail capture, and in a browser set to block site data;
 * losing the page because a draft could not be written would be a worse failure
 * than the one this prevents.
 *
 * ## What is kept, and what is deliberately not
 *
 * A draft carries the buffer AND the `baseText` it diverged from, so recovery
 * can tell two very different situations apart: the gateway's copy is still what
 * you started from, or somebody has changed it underneath you. Without
 * `baseText` the second case is indistinguishable from the first, and restoring
 * blindly is how you overwrite a colleague's fix with an hour-old buffer.
 *
 * A CLEAN buffer is never kept. It is already on the gateway, byte for byte, and
 * a store full of unmodified copies would push the genuinely unsaved ones out
 * against the quota.
 *
 * ## One key per window
 *
 * The store is shared by every window on this gateway, and two can have one
 * script open. Each keeps its drafts under its own keys and clears only those.
 * A draft of a window that is gone is waiting work, offered for recovery; one
 * of a window still open is that window's business. Windows find out which are
 * open by asking on a BroadcastChannel: a closed or crashed one does not
 * answer, and unlike a timestamp in the store nothing has to expire first.
 */

const PREFIX = 'scriptide.draft.';
const CHANNEL = 'scriptide.windows';

/**
 * A single buffer above this is not kept: `localStorage` is around 5 million
 * characters for the origin, and a draft holds its base text as well.
 */
export const MAX_DRAFT_CHARS = 512_000;

/** How long to wait for the other windows to say they are open. One that answers later still counts. */
export const ANSWER_MS = 300;

export interface Draft {
  /** The document's uri — project, path and data key, as `docUri` builds it. */
  uri: string;
  project: string;
  path: string;
  scriptKey: string;
  /** The tab's label, so the recovery notice can name it without a round trip. */
  label: string;
  /** The unsaved text. */
  text: string;
  /** What the gateway had agreed to when this diverged. */
  baseText: string;
  /** That agreement's signature, to detect the gateway moving on. */
  etag: string;
  /** When this draft was written, epoch millis. */
  at: number;
}

/** A draft as it was read back. */
export interface KeptDraft extends Draft {
  /** Where it is kept. */
  key: string;
  /** The window that wrote it. Absent on one written before 2.1.1. */
  window?: string;
}

/** What became of a buffer that was to be kept. */
export interface Kept {
  /** False when it is unsaved text the store did not take. */
  kept: boolean;
  /** Drafts of windows that are gone, dropped to make room. */
  dropped: KeptDraft[];
}

/** What became of every open tab's text. */
export interface KeptTabs {
  /** Waiting drafts whose text a tab now holds, and which are gone from the store. */
  settled: KeptDraft[];
  /** Drafts of windows that are gone, dropped to make room. */
  dropped: KeptDraft[];
  /** Tabs with unsaved text the store holds no copy of. */
  unkept: Draft[];
  /** Whether one of those had a copy, or nothing unsaved, the last time. */
  newlyUnkept: boolean;
}

// Not `crypto.randomUUID`: it does not exist on a page served over plain HTTP, as most gateways are.
const newWindowId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;

let me = newWindowId();
/** Other windows known to be open. */
const open = new Set<string>();
/**
 * The text of each tab the store held no copy of after the last pass. That text
 * is written again only if there is room as it is: with a full store, two tabs
 * would otherwise push each other out on every pass.
 */
let refused = new Map<string, string>();

/**
 * Start as a new window, and answer the others that ask who is open. `onOpen`
 * is given each other window as it is heard of. Returns what ends it.
 */
export function openWindow(onOpen: (window: string) => void): () => void {
  me = newWindowId();
  refused = new Map();
  if (typeof BroadcastChannel === 'undefined') return () => {};
  let channel: BroadcastChannel;
  try {
    channel = new BroadcastChannel(CHANNEL);
  } catch {
    // Site data blocked. There is no store to share with another window either.
    return () => {};
  }
  channel.onmessage = (event: MessageEvent<{ from: string; asking: boolean }>) => {
    const { from, asking } = event.data;
    open.add(from);
    onOpen(from);
    if (asking) channel.postMessage({ from: me, asking: false });
  };
  channel.postMessage({ from: me, asking: true });
  return () => channel.close();
}

const keyFor = (uri: string) => `${PREFIX}${uri}#${me}`;

const isWaiting = (draft: KeptDraft) => draft.window === undefined
  || (draft.window !== me && !open.has(draft.window));

/** Drafts left by windows that are gone, newest first. */
export function waitingDrafts(): KeptDraft[] {
  return allDrafts().filter(isWaiting);
}

/** Every draft currently held, newest first. */
export function allDrafts(): KeptDraft[] {
  const out: KeptDraft[] = [];
  try {
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i);
      if (!key || !key.startsWith(PREFIX)) continue;
      const draft = readDraft(key);
      if (draft) out.push(draft);
    }
  } catch {
    return [];
  }
  return out.sort((a, b) => (b.at ?? 0) - (a.at ?? 0));
}

function readDraft(key: string): KeptDraft | null {
  try {
    const draft = JSON.parse(read(key) ?? 'null') as KeptDraft | null;
    // Written by a build that may no longer exist: check the shape rather
    // than trusting it, or a renamed field reaches the editor as undefined
    // and the tab opens empty.
    return typeof draft?.uri === 'string' && typeof draft.text === 'string' ? { ...draft, key } : null;
  } catch {
    // Not ours, or half-written — skip it rather than fail the whole read.
    return null;
  }
}

function remove(key: string): void {
  try {
    window.localStorage.removeItem(key);
  } catch {
    /* nothing kept; nothing to remove */
  }
}

/** Forget what an open tab was keeping at `uri` — it was saved, or is no longer at risk. */
export function dropDraft(uri: string): void {
  remove(keyFor(uri));
}

/** Forget one waiting draft — it was explicitly discarded. */
export function forgetDraft(draft: KeptDraft): void {
  remove(draft.key);
}

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string): boolean {
  try {
    window.localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

/** Whether this window's copy of it is as it is now. */
function hasCopy({ uri, text, baseText, etag }: Draft): boolean {
  const mine = readDraft(keyFor(uri));
  return mine?.text === text && mine.baseText === baseText && mine.etag === etag;
}

const needsRoom = ({ text, baseText }: Draft) => text !== baseText && text.length <= MAX_DRAFT_CHARS;

/**
 * Keep the unsaved text of every open tab, given the drafts still waiting for
 * recovery. One whose text a tab holds becomes that tab's own.
 *
 * What has a copy is read from the store at the end, not noted on the way:
 * keeping one tab can drop another's, and so can another window.
 */
export function keepDrafts(tabs: Draft[], waiting: KeptDraft[]): KeptTabs {
  const settled: KeptDraft[] = [];
  const dropped: KeptDraft[] = [];
  // The tabs that give up their copy go first, so the others can have the room. Those whose copy is current go
  // next: after a changed one had taken their room, they would take it back from the text being typed.
  const roomy = tabs.filter(needsRoom);
  const order = [...tabs.filter((t) => !needsRoom(t)), ...roomy.filter(hasCopy), ...roomy.filter((t) => !hasCopy(t))];
  for (const tab of order) {
    const same = waiting.find((draft) => draft.uri === tab.uri && draft.text === tab.text);
    const result = putDraft(tab, same);
    dropped.push(...result.dropped);
    if (same && result.kept) settled.push(same);
  }
  const held = allDrafts().filter((draft) => draft.window === me || isWaiting(draft));
  const unkept = tabs.filter((tab) => tab.text !== tab.baseText
    && !held.some((draft) => draft.uri === tab.uri && draft.text === tab.text));
  const newlyUnkept = unkept.some((tab) => !refused.has(tab.uri));
  refused = new Map(unkept.map((tab) => [tab.uri, tab.text]));
  return { settled, dropped, unkept, newlyUnkept };
}

/**
 * Record one unsaved buffer, in place of the waiting draft it was restored
 * from, if any.
 *
 * A buffer that matches the gateway gives up its copy: see the note above about
 * not spending the quota on text that is not at risk. So does one too long to
 * keep, or its older, shorter copy would be offered later as though current.
 */
export function putDraft(draft: Draft, replaces?: KeptDraft): Kept {
  const { uri, text, baseText } = draft;
  const key = keyFor(uri);
  if (!needsRoom(draft)) {
    const kept = text === baseText;
    dropDraft(uri);
    if (kept && replaces) remove(replaces.key);
    return { kept, dropped: [] };
  }
  if (!replaces && hasCopy(draft)) return { kept: true, dropped: [] };
  // Removed first: a full store has room for one copy, not two.
  const replaced = replaces ? read(replaces.key) : null;
  if (replaces) remove(replaces.key);
  const value = JSON.stringify({ ...draft, window: me });
  const result = refused.get(uri) === text ? { kept: write(key, value), dropped: [] } : writeMakingRoom(key, value);
  if (!result.kept && replaces && replaced !== null) write(replaces.key, replaced);
  return result;
}

/**
 * Write one draft, dropping others until it fits. The browser's own refusal is
 * the measure of full: this app keeps other things in the same store, so no
 * count of drafts can say. This window's other drafts go first, oldest first:
 * their text is still on screen. Waiting ones may be the only copy there is, so
 * they go last, and are returned. A window still open keeps its own. If nothing
 * makes enough room, everything goes back.
 */
function writeMakingRoom(key: string, value: string): Kept {
  if (write(key, value)) return { kept: true, dropped: [] };
  const oldestFirst = allDrafts().filter((draft) => draft.key !== key).reverse();
  const removed: Array<{ draft: KeptDraft; value: string }> = [];
  for (const draft of [...oldestFirst.filter((d) => d.window === me), ...oldestFirst.filter(isWaiting)]) {
    removed.push({ draft, value: read(draft.key) ?? '' });
    remove(draft.key);
    if (write(key, value)) return { kept: true, dropped: removed.map((r) => r.draft).filter((d) => d.window !== me) };
  }
  for (const { draft, value: before } of removed) write(draft.key, before);
  return { kept: false, dropped: [] };
}

/**
 * How a recovered draft relates to what the gateway holds now.
 *
 * `moved` is the case that has to be visible: somebody saved that resource
 * while this draft was sitting in a closed browser, so restoring gives you a
 * buffer built on a version that no longer exists. It is still worth offering —
 * it is the user's own work — but it must not be presented as though nothing
 * had changed.
 */
export type DraftState = 'current' | 'moved' | 'identical';

export function draftState(draft: Draft, serverEtag: string, serverText: string): DraftState {
  if (draft.text === serverText) return 'identical';
  return draft.etag === serverEtag ? 'current' : 'moved';
}
