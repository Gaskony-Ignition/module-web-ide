/**
 * The one rule for an open tab meeting a gateway copy that has moved on.
 *
 * A tab holds text and settings, each with a base: what was last read from, or
 * agreed with, the gateway. Text is merged as a whole and settings one by one,
 * and the rule is the same for both: where mine is still the base, take theirs;
 * where theirs is still the base, keep mine; only where both moved, and not to
 * the same value, is there something for the user to decide.
 *
 * Every path that meets a newer copy goes through here — a refused save, the
 * watch, a pull, a rename, and both answers of the conflict dialog — because
 * each of them once had its own version of the rule and each lost somebody's
 * work in its own way.
 */
import type { AttributeValue } from '../api/scripts';
import type { NamedQuerySettings } from '../api/namedQueries';
import { parseJson, stringifyJson } from '../lib/exactJson';
import type { OpenDoc } from './documents';

/** Attribute editing state for one open document. */
export interface AttrState {
  /** Names the server will accept. Empty means the strip renders nothing. */
  editable: string[];
  attributes: Record<string, AttributeValue>;
  /** What the gateway last agreed to, so "dirty" is derived here too. */
  base: Record<string, AttributeValue>;
}

/** A script's settings as one read of the gateway returned them. */
export interface ReadAttrs {
  editable: string[];
  attributes: Record<string, AttributeValue>;
}

/** The gateway's current copy of one document. */
export interface Current {
  text: string;
  etag: string;
  /** The settings half, for a named query (and the resolved config, for a tag). */
  query?: Partial<OpenDoc>;
  /** The settings of a script that has any. */
  attrs?: ReadAttrs;
}

/** Whose value wins where both sides moved. */
export type Side = 'mine' | 'theirs';

/** One setting that both sides changed, both values as shown. */
export interface SettingConflict {
  name: string;
  mine: string;
  theirs: string;
}

/** What meeting the gateway's copy means for one tab. */
export interface Comparison {
  /** Both sides changed the text. */
  textConflict: boolean;
  settings: SettingConflict[];
  /** Changed on the gateway only: taken. `text`, or a setting's name. */
  taken: string[];
  /** Changed here only: kept, and still to be saved. */
  kept: string[];
  /** True when the user has something to choose. */
  undecided: boolean;
}

/** JSON with object keys sorted: a query's rows are rebuilt by the form in another key order. */
export function canonical(value: unknown): string {
  return stringifyJson(value, undefined, (v) => (
    v && typeof v === 'object' && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)))
      : v
  )) ?? 'not set';
}

/**
 * Whether a script's settings differ from what the gateway holds. Key order is not a difference: a merge
 * takes some values from the form and some from the gateway.
 */
export function settingsDirty(state: AttrState | undefined): boolean {
  return state !== undefined && canonical(state.attributes) !== canonical(state.base);
}

type Values = Record<string, unknown>;
type Piece = 'same' | 'taken' | 'kept' | 'conflict';

function piece(base: string | undefined, mine: string, theirs: string): Piece {
  if (mine === theirs) return 'same';
  if (mine === base) return 'taken';
  return theirs === base ? 'kept' : 'conflict';
}

const namesIn = (...all: Values[]) => [...new Set(all.flatMap((one) => Object.keys(one)))];

const settingPiece = (name: string, base: Values, mine: Values, theirs: Values) =>
  piece(canonical(base[name]), canonical(mine[name]), canonical(theirs[name]));

function mergeSettings<T extends object>(base: T, mine: T, theirs: T, side: Side): T {
  const [b, m, t] = [base, mine, theirs] as unknown as [Values, Values, Values];
  const merged: Values = {};
  for (const name of namesIn(t, m)) {
    const what = settingPiece(name, b, m, t);
    const value = what === 'kept' || (what === 'conflict' && side === 'mine') ? m[name] : t[name];
    // A setting the gateway no longer has is left out, not sent as undefined.
    if (value !== undefined) merged[name] = value;
  }
  return merged as T;
}

/**
 * A document's text as it is compared. A tag's is JSON, and the gateway writes it out in its own key order
 * and spacing: neither is a change. JSON somebody has half typed is compared as it stands.
 */
export function comparable(doc: OpenDoc, text: string): string {
  if (doc.kind !== 'tag') return text;
  try {
    return canonical(parseJson(text));
  } catch {
    return text;
  }
}

/**
 * `ask`: the user asked for the gateway's copy over an unsaved buffer (Reload on a tag). Whether the
 * gateway moved is then beside the point, so any difference in the text is theirs to decide.
 */
function textPiece(doc: OpenDoc, theirs: string, ask: boolean): Piece {
  const [base, mine, other] = [doc.baseText, doc.text, theirs].map((text) => comparable(doc, text));
  return piece(ask && mine !== base ? undefined : base, mine, other);
}

/** Compare a tab with the gateway's copy. */
export function compare(
  doc: OpenDoc, state: AttrState | undefined, current: Current, ask = false
): Comparison {
  const out: Comparison = { textConflict: false, settings: [], taken: [], kept: [], undecided: false };
  const text = textPiece(doc, current.text, ask);
  if (text === 'conflict') out.textConflict = true;
  else if (text !== 'same') out[text].push('text');

  const add = (base: object, mine: object, theirs: object) => {
    const [b, m, t] = [base, mine, theirs] as [Values, Values, Values];
    for (const name of namesIn(m, t)) {
      const what = settingPiece(name, b, m, t);
      if (what === 'conflict') {
        out.settings.push({ name, mine: canonical(m[name]), theirs: canonical(t[name]) });
      } else if (what !== 'same') out[what].push(name);
    }
  };
  if (doc.settings && current.query?.settings) {
    add(doc.baseSettings ?? {}, doc.settings, current.query.settings);
  }
  if (state && current.attrs) add(state.base, state.attributes, current.attrs.attributes);
  out.undecided = out.textConflict || out.settings.length > 0;
  return out;
}

/** The document rebased on the gateway's copy. `side` settles only what both sides changed. */
export function mergeDoc(doc: OpenDoc, current: Current, side: Side, ask = false): OpenDoc {
  const what = textPiece(doc, current.text, ask);
  const theirs = current.query?.settings;
  return {
    ...doc,
    ...(current.query ?? {}),
    ...(doc.settings && theirs
      ? { settings: mergeSettings(doc.baseSettings ?? ({} as NamedQuerySettings), doc.settings, theirs, side) }
      : {}),
    text: what === 'kept' || (what === 'conflict' && side === 'mine') ? doc.text : current.text,
    baseText: current.text,
    etag: current.etag,
    // A draft that meets a copy has lost the race to create the resource: it is a tab on that one now.
    origin: doc.origin === 'new' ? 'local' : doc.origin,
  };
}

/** A script's settings rebased on the gateway's. */
export function mergeAttrs(state: AttrState, read: ReadAttrs, side: Side): AttrState {
  return {
    editable: read.editable,
    base: read.attributes,
    attributes: mergeSettings(state.base, state.attributes, read.attributes, side),
  };
}
