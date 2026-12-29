/**
 * Open tabs following a resource to a new path — pure, so the rules can be read
 * and tested without a gateway.
 */
import { tabId, type DocKind, type OpenDoc } from './documents';
import type { PaneState } from './panes';

/** A rename or folder move of project resources. */
export interface Move {
  kind: Extract<DocKind, 'script' | 'named-query'>;
  project: string;
  from: string;
  to: string;
  /** `from` is a folder: everything the project owns under it moves. */
  folder?: boolean;
}

/** Where a move takes this document, or null when it does not touch it. */
export function moveTarget(move: Move, doc: OpenDoc): string | null {
  if (doc.kind !== move.kind || doc.project !== move.project) return null;
  if (!move.folder) return doc.path === move.from ? move.to : null;
  // The parent's copy does not move with this project's folder.
  if (doc.origin === 'inherited' || !doc.path.startsWith(`${move.from}/`)) return null;
  return move.to + doc.path.slice(move.from.length);
}

/** Whether a listing shows the move done: nothing of this project's at the old path, something at the new. */
export function hasMoved(move: Move, entries: Array<{ path: string; origin: string }>): boolean {
  const holds = (path: string) => entries.some((entry) => entry.origin !== 'inherited'
    && (move.folder ? entry.path.startsWith(`${path}/`) : entry.path === path));
  return !holds(move.from) && holds(move.to);
}

/** A rename or move of one tag or tag folder. */
export interface TagMove {
  from: string;
  to: string;
}

/** Where one of these moves takes this document: the tag itself, or something under it. */
export function tagMoveTarget(moves: TagMove[], doc: OpenDoc): string | null {
  if (doc.kind !== 'tag') return null;
  for (const { from, to } of moves) {
    if (doc.path === from) return to;
    if (doc.path.startsWith(`${from}/`)) return to + doc.path.slice(from.length);
  }
  return null;
}

/** A document as it is at its new path, or null when it does not move. */
export type Rekey = (doc: OpenDoc) => OpenDoc | null;

export interface Retargeted {
  /** Old uri to new, for every tab that now sits at the new path. */
  moved: Map<string, string>;
  /** Old uri to the uri now showing in its place: `moved`, plus a moving tab that was closed. */
  shown: Map<string, string>;
  /** Uris whose own tab was closed because another took, or already had, its place. */
  closed: Set<string>;
  /** Tabs left at the old path: they and the tab at the destination both hold unsaved work. */
  left: OpenDoc[];
}

/**
 * Decide what becomes of the tabs `rekey` moves, never leaving two tabs with one uri: typing in either
 * would replace both. Where a tab is already open at the destination, the one with nothing unsaved closes.
 * If both have something, neither can go, and the moving one stays where it was.
 */
export function retarget(docs: OpenDoc[], rekey: Rekey, unsaved: (doc: OpenDoc) => boolean): Retargeted {
  const out: Retargeted = { moved: new Map(), shown: new Map(), closed: new Set(), left: [] };
  const target = new Map<string, OpenDoc>();
  for (const doc of docs) {
    const next = rekey(doc);
    if (next && next.uri !== doc.uri) target.set(doc.uri, next);
  }
  for (const [uri, next] of [...target]) {
    const there = docs.find((doc) => doc.uri === next.uri && !target.has(doc.uri));
    if (!there) continue;
    if (!unsaved(there)) {
      out.closed.add(there.uri);
      continue;
    }
    const moving = docs.find((doc) => doc.uri === uri) as OpenDoc;
    target.delete(uri);
    if (unsaved(moving)) {
      out.left.push(moving);
    } else {
      out.closed.add(uri);
      out.shown.set(uri, there.uri);
    }
  }
  for (const [uri, next] of target) {
    out.moved.set(uri, next.uri);
    out.shown.set(uri, next.uri);
  }
  return out;
}

/** The documents after a retarget, each still the same tab. */
export function retargetDocs(docs: OpenDoc[], result: Retargeted, rekey: Rekey): OpenDoc[] {
  return docs.filter((doc) => !result.closed.has(doc.uri)).map((doc) => (
    result.moved.has(doc.uri) ? { ...(rekey(doc) ?? doc), tab: tabId(doc) } : doc
  ));
}

/** The panes after a retarget: each tab stays in the pane it was in. */
export function retargetPanes(panes: PaneState, result: Retargeted): PaneState {
  const shown = (uri: string | null) => (uri ? result.shown.get(uri) ?? uri : uri);
  const activeUri = shown(panes.activeUri);
  const otherActive = shown(panes.otherActive);
  return {
    activeUri,
    otherActive: otherActive === activeUri ? null : otherActive,
    split: new Set([...panes.split]
      .filter((uri) => !result.closed.has(uri))
      .map((uri) => result.moved.get(uri) ?? uri)),
  };
}

/** Per-tab state kept under the tab's uri, after a retarget. */
export function rekeyed<T>(all: Record<string, T>, result: Retargeted): Record<string, T> {
  return Object.fromEntries(Object.entries(all)
    .filter(([uri]) => !result.closed.has(uri))
    .map(([uri, value]) => [result.moved.get(uri) ?? uri, value]));
}
