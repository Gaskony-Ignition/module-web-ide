/**
 * The P1 editor workspace: project picker, script tree, tabs, editor, attribute
 * strip, and the conflict path.
 *
 * All mutable state for an open script lives in one place — the `docs` array —
 * because the alternative (state inside CodeMirror, a dirty flag beside it, an
 * ETag somewhere else) has three copies of the truth and no way to tell which is
 * right after a failed save. `dirty` is derived, and a save updates `baseText`
 * and `etag` together or not at all.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ApiError,
  createScript,
  deleteScript,
  fetchProjects,
  fetchScriptTree,
  overrideRefused,
  renameScript,
  readScriptAttributes,
  readScriptContent,
  saveScriptAttributes,
  saveScriptContent,
  type AttributeValue,
  type InheritedName,
  type ProjectSummary,
  type ScriptEntry,
  type ScriptTree,
  type ScriptTypeId,
} from '../api/scripts';
import {
  createNamedQuery,
  deleteNamedQuery,
  fetchNamedQueries,
  isNamedQueryResourcePath,
  stripResourcePrefix,
  readNamedQuery,
  renameNamedQuery,
  saveNamedQuerySettings,
  saveNamedQuerySql,
  type NamedQueryEntry,
  type NamedQueryList,
  type NamedQuerySettings,
} from '../api/namedQueries';
import { organiseImports, type ImportSuggestion } from '../api/imports';
import { lspUri, sharedLspClient, type LspDiagnostic } from '../api/lspClient';
import { sharedTransport } from '../api/lspTransport';
import type { SessionInfo } from '../api/session';
import CodeEditor from '../components/CodeEditor';
import ConfigStrip from '../components/ConfigStrip';
import Dialog from '../components/Dialog';
import ConflictDialog from '../components/ConflictDialog';
import TestsPanel from '../components/TestsPanel';
import ActivityBar, { type ViewId } from '../components/ActivityBar';
import FileTree from '../components/FileTree';
import { IconAlert, IconPlus } from '../components/Icons';
import LayoutControls, { type LayoutState } from '../components/LayoutControls';
import Panel from '../components/Panel';
import Resizer from '../components/Resizer';
import ContextMenu, { type ContextMenuItem } from '../components/ContextMenu';
import ImportDialog, { displayName } from '../components/ImportDialog';
import {
  applyImport,
  exportScripts,
  inspectImport,
  saveBlob,
  type ImportInspection,
  type ImportOutcome,
} from '../api/transfer';
import { insertImportAtTopOfBlock } from './insertImport';
import { rememberWidth, storedHeight, storedWidth } from './layoutStore';
import TerminalView from '../components/Terminal';
import WebDevConfigDialog from '../components/WebDevConfigDialog';
import WebDevTree from '../components/WebDevTree';
import NamedQueryDialog from '../components/NamedQueryDialog';
import NamedQueryEditor, { showsBuffer, type QueryTab } from '../components/NamedQueryEditor';
import NamedQueryTree from '../components/NamedQueryTree';
import NewScriptDialog from '../components/NewScriptDialog';
import OutlinePanel from '../components/OutlinePanel';
import ProblemsPanel from '../components/ProblemsPanel';
import QuickOpen from '../components/QuickOpen';
import HistoryDialog from '../components/HistoryDialog';
import ParentDiffDialog from '../components/ParentDiffDialog';
import OverrideDialog from '../components/OverrideDialog';
import RenameDialog from '../components/RenameDialog';
import SearchPanel from '../components/SearchPanel';
import ScriptConsole from '../components/ScriptConsole';
import type { ActiveSource } from '../components/ScriptConsole';
import QueryBrowser from '../components/QueryBrowser';
import TagTree, { type TagClipboard } from '../components/TagTree';
import TagEditor from '../components/TagEditor';
import { fetchTagEdit, saveTagConfig, type TagMutationResult } from '../api/tags';
import StartPage from '../components/StartPage';
import StatusFooter from '../components/StatusFooter';
import { environmentText, useEnvironment } from '../lib/environment';
import { parseJson, stringifyJson } from '../lib/exactJson';
import TabStrip from '../components/TabStrip';
import { PresenceBar } from '../components/Presence';
import {
  ANSWER_MS,
  MAX_DRAFT_CHARS,
  dropDraft,
  forgetDraft,
  keepDrafts,
  type KeptTabs,
  openWindow,
  waitingDrafts,
  type KeptDraft,
} from './drafts';
import {
  EMPTY_PRESENCE,
  peersOn,
  presenceClient,
  type Peer,
  type PresenceState,
} from '../api/presence';
import { NO_GIT, decorate, gitClient, summarise, type GitState } from '../api/git';
import {
  FIND_REFERENCES_EVENT,
  OPEN_LOCATION_EVENT,
  type FindReferencesDetail,
  type OpenLocationDetail,
} from '../components/lspExtension';
import {
  QUERY_DATA_KEY,
  docUri,
  isDirty,
  isLockedByInheritance,
  isProjectResourceDoc,
  isPythonDoc,
  isReadOnlyDoc,
  isStale,
  libraryName,
  namedQueryLabel,
  newDoc,
  newQueryDoc,
  newTagDoc,
  newToolDoc,
  outlineVisible,
  tagDocInfo,
  newUnsavedDoc,
  prettyTagJson,
  sameSignature,
  settingsEqual,
  tabId,
  tagDocUri,
  tagLabel,
  toolDocUri,
  toolOf,
  type OpenDoc,
  type ToolId,
} from './documents';
import {
  canonical, comparable, compare, mergeAttrs, mergeDoc, settingsDirty,
  type AttrState, type Comparison, type Current, type Side,
} from './merge';
import {
  hasMoved, moveTarget, rekeyed, retarget, retargetDocs, retargetPanes, tagMoveTarget,
  type Move, type Rekey, type TagMove,
} from './moves';
import { ToolPopOutButton, ToolSlot, useToolElement } from './toolTabs';
import {
  entryForLocation,
  labelForLocation,
  moduleNameFor,
  parseLocationUri,
} from './locations';
import {
  describeImpact,
  hasImpact,
  signatureImpact,
} from './signatureImpact';
import {
  runReplaceAll,
  summarise as summariseReplace,
  type ReplaceReport,
  type ReplaceTarget,
} from './replaceAll';
import {
  focusIsRight, forgetInPanes, moveAcross, paneActives, selectInPanes, type PaneState,
} from './panes';
import './Workspace.css';

/**
 * How often to ask the gateway whether anything an open tab is based on has
 * changed underneath it.
 *
 * 20 s is chosen against the cost, not against a guess at how fast people work:
 * it is ONE listing request per interval however many tabs are open, and the
 * focus and visibility listeners beside it already cover the case that actually
 * matters — coming back from the Designer. The timer is only there for a window
 * left on screen beside one.
 */
const WATCH_INTERVAL_MS = 20_000;

export interface WorkspaceProps {
  session: SessionInfo;
}

interface Conflict {
  uri: string;
  /**
   * The whole of the gateway's copy the question was asked about.
   *
   * Carried on the conflict rather than re-read when "take theirs" is chosen,
   * so what lands in the tab is the same revision the diff was shown against.
   */
  theirs: Current;
  /** The user asked for the gateway's copy, whether or not it moved — see `compare`. */
  ask: boolean;
}

/** The bottom panel's tabs. */
type PanelId = 'problems' | 'terminal' | 'tests';

type Notice = {
  kind: 'error' | 'info';
  text: string;
  /** Not on the timer: it is the only word of something that changed under the user. */
  stays?: boolean;
} | null;

/** What one write did. */
type SaveOutcome = {
  landed: boolean;
  /**
   * Refused, and the tab has since been put right: rebased on a copy whose changes do not touch this
   * tab's, or moved to where the resource now is. The same save can be sent again.
   */
  again?: boolean;
  /** What a rebase took from the gateway, to tell the user. */
  taken?: string[];
  /** A query's SQL landed, and its settings were refused. */
  textSaved?: boolean;
};
const NOT_SAVED: SaveOutcome = { landed: false };

/** A failure that does not say whether the change was made: no answer, or the gateway's own time-out. */
const isUncertain = (e: unknown) => !(e instanceof ApiError) || e.status >= 500;

/**
 * Whether closing a document would lose something: its buffer, or a script's settings. The one test for
 * the tab's dot, Save, close and leaving the page.
 */
function hasUnsaved(doc: OpenDoc, state: AttrState | undefined): boolean {
  return isDirty(doc) || settingsDirty(state);
}

/**
 * Whether the gateway shows a tag move done. Tags have no listing to look in, so both ends are read. A read
 * that fails for any reason but "no such tag" is not taken as an answer.
 */
async function tagHasMoved({ from, to }: TagMove): Promise<boolean> {
  const left = await fetchTagEdit(from).then(() => false, (e: unknown) => e instanceof ApiError && e.isGone);
  return left && fetchTagEdit(to).then(() => true, () => false);
}

/** A tag's configuration under its new name. Text that is not JSON is left exactly as typed. */
function renamedTagJson(text: string, from: string, to: string): string {
  try {
    const parsed = parseJson(text) as Record<string, unknown> | null;
    return parsed && from !== to && parsed.name === from
      ? stringifyJson({ ...parsed, name: to }, 2) : text;
  } catch {
    return text;
  }
}

/** What this browser keeps of a script tab. */
const draftOf = ({ uri, project, path, scriptKey, label, text, baseText, etag }: OpenDoc) => (
  { uri, project, path, scriptKey, label, text, baseText, etag, at: Date.now() });

/** How long a success or note stays up. Errors are not on a timer. */
const NOTICE_TIMEOUT_MS = 8000;

/**
 * A remembered panel width.
 *
 * localStorage throws outright in a private window or with site data blocked,
 * so every access is wrapped — a layout preference must never be the thing that
 * stops the IDE loading.
 */
/**
 * How tall the bottom panel opens when nobody has resized it.
 *
 * A fixed 260px was measured CRAMPED on a 1000px viewport in the 02/09/2026
 * review, and it is worse than the number suggests: the panel is what is left
 * after the toolbar (34px), the tab strip, the settings row (69px on an
 * inherited script) and the panel's own 30px head, so a console showed about
 * eight lines and a terminal eleven rows. A share of the viewport keeps roughly
 * the same amount of code and the same amount of output visible whatever the
 * window is, which is what the constant was trying to approximate for one
 * screen size.
 *
 * Clamped at both ends: a laptop must still show usable code above the panel,
 * and a tall monitor should not hand a third of itself to a console nobody has
 * asked to grow. 34% of 1000px is 340px, up from 260.
 */
export function defaultPanelHeight(viewportHeight: number): number {
  return Math.round(Math.min(460, Math.max(240, viewportHeight * 0.34)));
}

export default function Workspace({ session }: WorkspaceProps) {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [project, setProject] = useState<string>('');
  useEffect(() => {
    document.title = project ? `${project} — Web IDE` : 'Web IDE';
  }, [project]);
  const [tree, setTree] = useState<ScriptTree | null>(null);
  const [treeError, setTreeError] = useState<string>('');
  /**
   * The project's named queries.
   *
   * A SECOND listing rather than a filter over the first: they are a different
   * resource type behind their own routes, and the script listing does not
   * carry them. Fetched with the tree so the Named Queries view and quick open
   * both have them before anyone asks.
   */
  const [queries, setQueries] = useState<NamedQueryList | null>(null);
  const [queriesError, setQueriesError] = useState<string>('');
  /**
   * Which of the three query tabs is showing.
   *
   * One value for the workspace rather than one per document: switching tabs is
   * a mode you are in, and a per-document memory means the same click lands in a
   * different place depending on which query you opened last.
   */
  const [queryTab, setQueryTab] = useState<QueryTab>('authoring');
  const [creatingQuery, setCreatingQuery] = useState(false);
  const [renamingQuery, setRenamingQuery] = useState<NamedQueryEntry | null>(null);
  /**
   * A folder being moved: its path, and the folder RESOURCE if the gateway has
   * one. Most folders are implied by the paths under them and are not resources
   * at all, which is why the rename carries no precondition for those.
   */
  const [renamingFolder, setRenamingFolder] =
    useState<{ folder: string; entry?: NamedQueryEntry } | null>(null);
  const [queryDialogBusy, setQueryDialogBusy] = useState(false);
  const [queryDialogError, setQueryDialogError] = useState<string | null>(null);
  const [pendingQueryDelete, setPendingQueryDelete] = useState<NamedQueryEntry | null>(null);
  const [docs, setDocs] = useState<OpenDoc[]>([]);
  const [activeUri, setActiveUri] = useState<string | null>(null);
  /**
   * Documents shown in the SECOND editor pane.
   *
   * 03/09/2026: *"I'm not seeing a way to split the screen between 2 or
   * more scripts so that I can do comparisons or copy and paste between."*
   *
   * A document lives in exactly ONE pane, and splitting MOVES it rather than
   * duplicating it. That is a smaller feature than VS Code's and it is the
   * honest one here: `CodeEditor` keeps one `EditorView` per document —
   * deliberately, so scroll and undo survive a tab switch — and two views over
   * one document would need the buffer synchronised between them on every
   * keystroke, which is a whole editing model rather than a layout.
   *
   * An empty set means one pane. There is no separate "is split" flag, because
   * a flag and the set behind it drift apart.
   */
  const [splitUris, setSplitUris] = useState<ReadonlySet<string>>(() => new Set());
  /**
   * The active document in whichever pane is NOT focused.
   *
   * `activeUri` stays what it always was — the document you are working in, and
   * the one the outline, Problems, the config strip and "Run file" all describe.
   * Which pane that is falls out of `splitUris`, so the two can never disagree.
   */
  const [otherActive, setOtherActive] = useState<string | null>(null);

  /**
   * Select a tab, in either pane.
   *
   * Crossing between panes moves the focus AND parks the document you left, so
   * the pane you came from keeps showing what it was showing. Selecting within
   * a pane leaves the other one entirely alone — which is the point of having
   * two.
   */
  // Through refs, and STABLE: every open path calls this, so a callback whose
  // identity changed with `activeUri` would change `openScript`'s identity on
  // every tab switch and re-run everything that depends on it. Assigned during
  // render, exactly as `docsRef` is above.
  const paneStateRef = useRef<PaneState>({ activeUri: null, otherActive: null, split: new Set() });
  paneStateRef.current = { activeUri, otherActive, split: splitUris };

  /** Apply one of the pure pane rules and publish the three pieces it returns. */
  const applyPanes = useCallback((next: PaneState) => {
    // Written through before the state lands, so two calls in one tick — an
    // open followed by a reveal — see each other rather than both acting on the
    // render's value.
    paneStateRef.current = next;
    setActiveUri(next.activeUri);
    setOtherActive(next.otherActive);
    setSplitUris(next.split);
  }, []);

  const selectDoc = useCallback((uri: string) => {
    applyPanes(selectInPanes(paneStateRef.current, uri));
  }, [applyPanes]);

  const [attrs, setAttrs] = useState<Record<string, AttrState>>({});
  // The latest settings state, readable between renders.
  const attrsRef = useRef(attrs);
  attrsRef.current = attrs;
  /** Change the settings state, in the ref too: a save queued behind this reads it before a render does. */
  const updateAttrs = useCallback((
    change: (all: Record<string, AttrState>) => Record<string, AttrState>
  ) => {
    attrsRef.current = change(attrsRef.current);
    setAttrs(change);
  }, []);
  const [saving, setSaving] = useState(false);
  /**
   * Documents with a write in flight, keyed by uri.
   *
   * The boolean above drives the Save button's own label; this drives
   * STALENESS, and the two are not the same question. A save writes the
   * resource on the gateway before the client has the new signature back, so
   * for the length of that round trip the background listing legitimately
   * reports a signature the open document does not carry — and every check that
   * asks "has this moved on?" answered yes about the user's own keystroke.
   * 07/09/2026: *"when I click save while it is saving to the gateway a
   * pull request pops up on the script which could be confusing for people. They
   * might think that there is a conflict."*
   */
  const [savingUris, setSavingUris] = useState<ReadonlySet<string>>(() => new Set());

  /**
   * An import in progress, from the file chosen to the report.
   *
   * The FILE is kept, not just what was read out of it: the server holds nothing
   * between inspect and apply, so the second call needs the same bytes. Holding
   * the browser's own File object costs nothing and means the two calls cannot
   * disagree about what was inspected.
   */
  const [importing, setImporting] = useState<
    { file: File; inspection: ImportInspection } | null
  >(null);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | undefined>(undefined);
  const [importOutcome, setImportOutcome] = useState<ImportOutcome | undefined>(undefined);
  const importInputRef = useRef<HTMLInputElement | null>(null);

  const beginSaving = useCallback((uri: string) => {
    setSavingUris((current) => new Set(current).add(uri));
  }, []);

  const endSaving = useCallback((uri: string) => {
    setSavingUris((current) => {
      if (!current.has(uri)) return current;
      const next = new Set(current);
      next.delete(uri);
      return next;
    });
  }, []);
  const [savingAttrs, setSavingAttrs] = useState(false);
  /**
   * What the Tags view's Copy or Cut put aside. Held here, not in the tree:
   * switching side-bar views unmounts the tree, and a paste after looking
   * something up in Scripting must still have something to paste.
   */
  const [tagClipboard, setTagClipboard] = useState<TagClipboard | null>(null);
  /** Bumped to make the Tags view re-browse — after a save, which can rename a tag. */
  const [tagTreeNonce, setTagTreeNonce] = useState(0);
  const [notice, setNotice] = useState<Notice>(null);
  const [docMenu, setDocMenu] = useState<{ x: number; y: number } | null>(null);
  const environment = useEnvironment();
  // Closing or reloading the browser tab with unsaved edits asks first. The
  // browser shows its own wording; all the page can do is ask it to.
  const hasUnsavedRef = useRef(false);
  hasUnsavedRef.current = docs.some((doc) => hasUnsaved(doc, attrs[doc.uri]));
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (hasUnsavedRef.current) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, []);
  const recordCaret = useCallback((uri: string, line: number, column: number) => {
    setCarets((current) => (
      current[uri]?.line === line && current[uri]?.column === column
        ? current
        : { ...current, [uri]: { line, column } }
    ));
  }, []);
  // Per open document: where the caret is, and how many problems the server
  // reported. Both feed the status bar only.
  const [carets, setCarets] = useState<Record<string, { line: number; column: number }>>({});
  const [diagCounts, setDiagCounts] = useState<Record<string, { errors: number; warnings: number }>>({});
  const problemTotals = useMemo(() => {
    let errors = 0;
    let warnings = 0;
    // Only documents still open: a closed tab's last answer is not a problem
    // anyone can see or fix.
    for (const doc of docs) {
      const counts = diagCounts[doc.uri];
      if (counts) {
        errors += counts.errors;
        warnings += counts.warnings;
      }
    }
    return { errors, warnings };
  }, [diagCounts, docs]);
  // A success or a note times out; an error stays until it is dismissed or the
  // next action replaces it. The timer restarts for each new message.
  useEffect(() => {
    if (!notice || notice.kind === 'error' || notice.stays) {
      return undefined;
    }
    const timer = window.setTimeout(() => setNotice(null), NOTICE_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, [notice]);
  /**
   * Suggestions from the last "Organise imports" run, for the document that
   * produced them. Keyed to a URI rather than just "the current suggestions"
   * so switching tabs does not carry one document's offers onto another's
   * buffer, and so closing or organising the same document again drops the
   * stale set rather than leaving an insert button that no longer applies.
   */
  const [importSuggestions, setImportSuggestions] =
    useState<{ uri: string; items: ImportSuggestion[] } | null>(null);
  /** Questions the user has yet to answer, one per tab. The first is on screen; the rest wait behind it. */
  const [conflicts, setConflicts] = useState<Conflict[]>([]);
  const dropConflict = useCallback((uri: string) => {
    setConflicts((all) => (all.some((c) => c.uri === uri) ? all.filter((c) => c.uri !== uri) : all));
  }, []);
  /**
   * The session has ended — a gateway restart, or a timeout.
   *
   * 04/09/2026: *"I was working on some code and tried to save but it
   * came up with an authentication error. This is tricky because i was logged
   * in but something happened in the backend... now I could potentially lose
   * work. how are we managing this?"* Until 1.13.0 the answer was: badly. The
   * 401 fell through to the generic save-failed notice, which printed the
   * servlet container's JSON body verbatim in a one-line strip, and nothing
   * said the work was safe or how to get back.
   *
   * Nothing is ever discarded on a 401 — the buffer is in memory and stays
   * there — so what this state exists to do is SAY so, and give the two things
   * that actually help: a way to sign in again, and the save button back.
   */
  const [signedOut, setSignedOut] = useState<{
    /** The tabs whose saves were refused, in the order they were: what "Retry the save" saves. */
    uris: string[];
    /** A retry has begun, so the session is no longer known to be gone — only that these are not saved. */
    retrying?: boolean;
  } | null>(null);
  /** A save the session refused. */
  const saveRefused = useCallback((doc: OpenDoc) => {
    setSignedOut((current) => ({ uris: [...new Set([...(current?.uris ?? []), doc.uri])] }));
  }, []);
  /**
   * A tab with nothing left to save: its save landed, or it took the gateway's copy. The banner stops
   * naming it, and goes once it has none left to name.
   */
  const saveLanded = useCallback((uri: string) => {
    setSignedOut((current) => {
      const uris = (current?.uris ?? []).filter((one) => one !== uri);
      return uris.length > 0 ? { uris, retrying: true } : null;
    });
  }, []);
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [view, setView] = useState<ViewId>('scripts');
  /**
   * The bottom panel.
   *
   * Terminal, Tests and Problems live here. The Script Console and Query did
   * too until 16/10/2026, when they were found "just too small to use" and
   * became editor tabs. `panelTab` survives the panel being closed so
   * reopening returns to what you were using.
   */
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelTab, setPanelTab] = useState<PanelId>('problems');
  const [panelMaximised, setPanelMaximised] = useState(false);
  const [panelHeight, setPanelHeight] = useState(
    () => storedHeight('panel', defaultPanelHeight(window.innerHeight))
  );
  /**
   * Terminals are mounted lazily and then never unmounted.
   *
   * A shell is a process on the gateway and its scrollback is the session, so
   * unmounting the tab to switch away from it would kill both. The flag only
   * ever goes false→true, and the panel hides the tab rather than removing it.
   */
  const [terminalStarted, setTerminalStarted] = useState(false);
  /** Bumped to restart the shell — see the Terminal tab's ✚ action. */
  const [terminalKey, setTerminalKey] = useState(0);
  /** Where the Script Console and Query Browser render — see toolTabs.tsx. */
  const consoleElement = useToolElement();
  const queryElement = useToolElement();
  // The side bar collapses to the activity strip, VS Code style. Its width and
  // the outline's are remembered per viewer; a pane you have to re-drag every
  // visit is worse than one that is not resizable.
  const [railOpen, setRailOpen] = useState(true);
  const [railWidth, setRailWidth] = useState(() => storedWidth('rail', 260));
  /**
   * Width of the LEFT editor pane when split, in pixels.
   *
   * Pixels rather than a fraction because that is what `Resizer` speaks and
   * what the other two dividers here store, and because a fraction re-derived
   * on every window resize moves a divider the user placed deliberately.
   */
  const [splitWidth, setSplitWidth] = useState(() => storedWidth('split', 640));
  const [outlineWidth, setOutlineWidth] = useState(() => storedWidth('outline', 240));
  const [creating, setCreating] = useState<ScriptTypeId | null>(null);
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ScriptEntry | null>(null);
  // A tab whose close would discard unsaved work, awaiting an answer.
  const [pendingClose, setPendingClose] = useState<OpenDoc | null>(null);
  const [configEntry, setConfigEntry] = useState<ScriptEntry | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  // Bumped on every edit so the outline re-requests. A counter rather than the
  // text itself: the effect only needs to know THAT it changed.
  const [docRevision, setDocRevision] = useState(0);

  // Saves are fired from a CodeMirror keybinding as well as from the button, and
  // both read the CURRENT docs array. Keeping it in a ref avoids handing the
  // editor a callback that closes over a stale render.
  const docsRef = useRef(docs);
  docsRef.current = docs;
  /** Change the documents, in the ref too: a save queued behind this reads it before a render does. */
  const updateDocs = useCallback((change: (all: OpenDoc[]) => OpenDoc[]) => {
    docsRef.current = change(docsRef.current);
    setDocs(change);
  }, []);
  /**
   * Old uri to new, for tabs a rename moved. The editor learns the new uri at the next paint, and a
   * keystroke or a Ctrl+S before then still names the old one.
   */
  const movedUris = useRef(new Map<string, string>());
  /** The open document at `uri`, or the one that was there until a rename moved it. */
  const docAt = useCallback((uri: string) => docsRef.current.find((d) => d.uri === uri)
    ?? docsRef.current.find((d) => d.uri === movedUris.current.get(uri)), []);
  const docInTab = useCallback((tab: string) => docsRef.current.find((d) => tabId(d) === tab), []);

  /**
   * One queue per tab for every write, body and settings alike, and for every read that replaces what a
   * write is judged on. They share one resource signature, so a write sent while another is on the wire
   * carries a stale one, and the gateway refuses it as a conflict the user had not caused. A rename takes
   * its turn in every tab it moves at once. Keyed by tab: a save queued behind a rename has to find it.
   * Not re-entrant — what runs in a turn must not ask for another on the same tab.
   */
  const writing = useRef<Record<string, Promise<unknown>>>({});
  const inTurn = useCallback(<T,>(tabs: string[], write: () => Promise<T>): Promise<T> => {
    const before = tabs.map((tab) => writing.current[tab]?.catch(() => undefined));
    const run = Promise.all(before).then(write);
    for (const tab of tabs) writing.current[tab] = run;
    void run.finally(() => {
      for (const tab of tabs) if (writing.current[tab] === run) delete writing.current[tab];
    }).catch(() => undefined);
    return run;
  }, []);

  // One client for the whole workspace, and through it one socket for the whole
  // tab. Built lazily on first use, so nothing connects until a script is
  // actually opened.
  const lsp = useMemo(() => sharedLspClient(), []);

  // The same instance the client above is built on — `sharedTransport()` is a
  // singleton, so the footer reports the state of the very socket the editor is
  // using, not a second one opened to watch it.
  const transport = useMemo(() => sharedTransport(), []);

  const activeDoc = useMemo(
    () => docs.find((d) => d.uri === activeUri) ?? null,
    [docs, activeUri]
  );

  /**
   * Who else has these files open — other browsers, and Ignition Designers.
   *
   * The gateway pushes this whenever it changes, so nothing here polls. See
   * `api/presence.ts` for why it is a warning rather than a lock.
   */
  const [presence, setPresence] = useState<PresenceState>(EMPTY_PRESENCE);

  useEffect(() => presenceClient().subscribe(setPresence), []);

  /**
   * What git says has changed in this project since the last commit.
   *
   * Read-only. `module-git` does the staging and committing; this is the half a
   * person wants while editing — which of these files have I touched — and it
   * stops there (01/09/2026).
   */
  const [git, setGit] = useState<GitState>(NO_GIT);

  useEffect(() => gitClient().subscribe(setGit), []);

  useEffect(() => {
    if (project) gitClient().watch(project);
  }, [project]);

  /**
   * Tell the gateway what this browser has open.
   *
   * Keyed on the resource PATH, not the tab uri: a Web Dev endpoint is one
   * resource holding up to eight scripts, so two tabs on `doGet` and `doPost`
   * are one file as far as anybody else is concerned — and as far as the
   * Designer, which has no concept of our data keys, can possibly report.
   */
  useEffect(() => {
    // Tags and tool tabs are not project resources: neither the Designer nor
    // another browser reports presence on one, so announcing them would only be
    // noise.
    const open = [...new Set(docs.filter(isProjectResourceDoc).map((doc) => doc.path))];
    presenceClient().report(project, open);
  }, [docs, project]);

  /** Peers per open tab, so the strip can badge each one. */
  const presenceByUri = useMemo(() => {
    const map = new Map<string, Peer[]>();
    for (const doc of docs) {
      if (!isProjectResourceDoc(doc)) continue;
      const others = peersOn(presence, doc.project, doc.path);
      if (others.length > 0) {
        map.set(doc.uri, others);
      }
    }
    return map;
  }, [docs, presence]);

  /**
   * Git marks placed on paths this tree can actually render.
   *
   * The node set includes every ANCESTOR of every script, so a collapsed package
   * carries the worst mark of what is inside it, and a mark for a resource that
   * no longer exists — a deletion — lands on the nearest folder that does. See
   * `decorate` for why the roll-up cannot happen in the tree component.
   */
  const gitMarks = useMemo(() => {
    if (!git.repo || git.error || git.head === null) {
      // No repo, unreadable, or nothing committed yet. In the last case every
      // file genuinely IS new, and marking all of them says less than the one
      // line `summarise` puts above the tree.
      return undefined;
    }
    const nodes = new Set<string>();
    for (const entry of tree?.scripts ?? []) {
      nodes.add(entry.path);
      let parent = entry.path;
      while (parent.includes('/')) {
        parent = parent.slice(0, parent.lastIndexOf('/'));
        nodes.add(parent);
      }
    }
    return decorate(git.marks, nodes);
  }, [git, tree]);

  /** The one line above the tree, or null when there is nothing honest to say. */
  const gitSummary = useMemo(() => summarise(git), [git]);

  /** Peers on the document actually on screen, for the bar above it. */
  const activePresence = useMemo(
    () => (activeDoc && isProjectResourceDoc(activeDoc) ? peersOn(presence, activeDoc.project, activeDoc.path) : []),
    [activeDoc, presence]
  );

  /**
   * Unsaved buffers left behind by a previous session.
   *
   * Read ONCE, on mount, and deliberately not refreshed: this is a list of what
   * was already lost when the page loaded. The other open windows are asked
   * first, because what they are keeping is not lost.
   */
  const [recoverable, setRecoverable] = useState<KeptDraft[]>([]);

  useEffect(() => {
    const close = openWindow((other) => setRecoverable((all) => (
      all.some((draft) => draft.window === other) ? all.filter((draft) => draft.window !== other) : all)));
    const timer = window.setTimeout(() => setRecoverable(waitingDrafts()), ANSWER_MS);
    return () => {
      window.clearTimeout(timer);
      close();
    };
  }, []);

  /**
   * Keep every dirty script buffer, so a closed tab is not lost work.
   *
   * Debounced rather than written per keystroke: this is `localStorage`, which
   * is synchronous and on the main thread, and a write per character in a
   * 60 KB file is felt.
   *
   * Scripts only. A named query's dirtiness includes its SETTINGS, which a
   * draft does not carry, so a recovered query would come back with its SQL and
   * somebody else's connection — a half-restore that looks whole.
   */
  const storeTabs = useCallback(() => {
    const scripts = docsRef.current.filter((doc) => doc.kind === 'script');
    // A waiting draft stays in the bar until it is restored or discarded, unless a tab already shows its text.
    const kept = keepDrafts(scripts.map(draftOf), recoverable);
    if (kept.settled.length > 0) setRecoverable((all) => all.filter((draft) => !kept.settled.includes(draft)));
    return kept;
  }, [recoverable]);

  /** What there is to tell the user of these passes of `storeTabs`, as things stand now, or ''. */
  const storedMessage = useCallback((passes: KeptTabs[]) => {
    const unkept = passes.at(-1)?.unkept ?? [];
    const newlyUnkept = passes.some((pass) => pass.newlyUnkept);
    // The bar lists the drafts of one project at a time.
    const gone = passes.flatMap((pass) => pass.dropped)
      .filter((draft) => !docsRef.current.some((doc) => doc.uri === draft.uri && doc.text === draft.text))
      .map((draft) => (draft.project === project ? draft.label : `${draft.label} (project ${draft.project})`));
    if (gone.length === 0 && !newlyUnkept) return '';
    return [
      unkept.length > 0 && `This browser could not keep a copy of the unsaved text in ${
        unkept.map((tab) => tab.label).join(', ')}: its `
        + `storage is full or blocked, or the text is over ${MAX_DRAFT_CHARS.toLocaleString('en-AU')} characters. `
        + 'If this window closes, that text is lost. Save it.',
      // They are still in the bar's list, which is all that is left of them.
      gone.length > 0 && 'To make room, this browser no longer keeps the older unsaved work in '
        + `${gone.join(', ')}. Restore it before this window closes, or it is lost.`,
    ].filter(Boolean).join(' ');
  }, [project]);

  const keepTabs = useCallback(() => {
    const text = storedMessage([storeTabs()]);
    if (text) setNotice({ kind: 'error', text });
  }, [storeTabs, storedMessage]);

  useEffect(() => {
    const timer = window.setTimeout(keepTabs, 800);
    return () => window.clearTimeout(timer);
  }, [docs, keepTabs]);

  // A window the browser had frozen did not answer when another asked who was open, so its drafts may have
  // been taken for a closed window's and discarded there. It can be shown again without being given the focus.
  useEffect(() => {
    const shown = () => { if (document.visibilityState === 'visible') keepTabs(); };
    window.addEventListener('focus', keepTabs);
    document.addEventListener('visibilitychange', shown);
    return () => {
      window.removeEventListener('focus', keepTabs);
      document.removeEventListener('visibilitychange', shown);
    };
  }, [keepTabs]);

  /**
   * Drafts for the project on screen — the only ones that can be opened here. One whose script is open
   * stays listed until the tab holds its text.
   */
  const myDrafts = useMemo(
    () => recoverable.filter((draft) => draft.project === project
      && !docs.some((doc) => doc.uri === draft.uri && doc.text === draft.text)),
    [recoverable, project, docs]
  );
  /** Two windows can each have left a draft of one script; its uri tells those from two scripts of one name. */
  const draftLabels = [...new Map(myDrafts.map((draft) => [draft.uri, draft.label])).values()];

  const forgetDrafts = useCallback(() => {
    for (const draft of myDrafts) forgetDraft(draft);
    setRecoverable((current) => current.filter((d) => !myDrafts.includes(d)));
  }, [myDrafts]);

  /**
   * Open documents whose gateway copy has moved on since they were opened.
   *
   * Derived from the listing rather than stored, for the reason `isDirty` is:
   * a flag and the thing it describes drift apart, and the listing is already
   * being refreshed in the background. A document missing from the listing is
   * NOT stale — it has been deleted, which is a different state and not one
   * this set claims to report. Each with the signature the listing gives it.
   */
  const staleAt = useMemo(() => {
    // Keyed by RESOURCE, not by document. A signature covers the whole resource,
    // and one resource can be open in several tabs: a Web Dev endpoint has up to
    // eight handlers plus its static files, all sharing one signature. Keying by
    // the document uri only ever matched the tab opened at the listing's own
    // default key, so every other tab on that endpoint could never go stale.
    const signatures = new Map<string, string>();
    for (const entry of tree?.scripts ?? []) {
      signatures.set(docUri(project, entry.path), entry.signature);
    }
    for (const entry of queries?.queries ?? []) {
      signatures.set(docUri(project, entry.path), entry.signature);
    }
    const out = new Map<string, string>();
    for (const doc of docs) {
      // A save of our OWN is not someone else's change. The write lands on the
      // gateway before its signature comes back, so mid-save the listing and the
      // document disagree for a reason that resolves itself — and offering to
      // pull then is worse than saying nothing, because it names the user's own
      // work as a conflict. Suppressed for the round trip only: a save that
      // fails or 409s takes its uri out of the set and the bar returns, which is
      // the one case where it is telling the truth.
      if (savingUris.has(doc.uri)) continue;
      // No listing carries a tag's signature; a tag edited elsewhere is caught
      // by the save's signature check and the conflict dialog instead. A tool
      // tab has no gateway copy at all.
      if (!isProjectResourceDoc(doc)) continue;
      const listed = signatures.get(docUri(doc.project, doc.path));
      if (listed !== undefined && isStale(doc, listed)) out.set(doc.uri, listed);
    }
    return out;
  }, [docs, project, queries, savingUris, tree]);
  const staleUris = useMemo(() => new Set(staleAt.keys()), [staleAt]);


  /**
   * Mark this tab as overridden, so its buffer and its settings unlock.
   *
   * Nothing is written here. The Designer's `Override Resource` is a STAGED
   * change too — measured 01/09/2026: after choosing it, the gateway's own
   * `data/projects/<p>/ignition/script-python/` still held no copy of the
   * script, and the tree row went italic (this Designer's mark for "unsaved").
   * The local resource appears on save, which for us is the existing write
   * path: the resource route already does an own-project lookup, so a save
   * against an inherited script creates the override rather than modifying the
   * parent.
   */
  const overrideDoc = useCallback((uri: string) => {
    setDocs((current) =>
      current.map((d) => (d.uri === uri ? { ...d, overridden: true } : d))
    );
    setDocRevision((n) => n + 1);
  }, []);

  /**
   * Writes are refused for two independent reasons and the UI must say which:
   * the user lacks the role, or the project itself is immutable (inherited or
   * locked). Reporting a single "read-only" sends people to the wrong fix.
   */
  const readOnlyReason = !session.writable
    ? 'You are signed in without script-edit permission, so the editor is read-only.'
    : tree && !tree.mutable
      ? `Project "${tree.project}" is not mutable on this gateway, so the editor is read-only.`
      : '';
  const readOnly = readOnlyReason.length > 0;
  /**
   * Tags have their own gate. They are not project resources, so an immutable
   * PROJECT has no bearing on them; the tag routes need the Administrator role
   * and gateway-wide execution, the same pair the Query Browser checks.
   */
  const tagsWritable = session.writable && session.executionEnabled !== false;

  /**
   * The active tab is read-only on its OWN account: inherited, not overridden.
   *
   * Kept separate from `readOnly` because the remedy is completely different —
   * that one needs an administrator, this one needs one click — and a single
   * "read-only" message would send people to the wrong one.
   */
  const activeLocked = activeDoc ? isLockedByInheritance(activeDoc) : false;

  /**
   * What "Run file" runs: the ACTIVE tab, read at click time through docsRef
   * so an unsaved edit runs as typed. Only documents in the console's own
   * project qualify — a script from another project would execute against the
   * wrong library.
   */
  /**
   * The script last worked in, for "Run file" while the console's own tab is
   * the active one — which, now the console is a tab, is whenever its button is
   * pressed. Without this the button would only work with the console in the
   * other pane.
   */
  const [lastScriptUri, setLastScriptUri] = useState<string | null>(null);
  useEffect(() => {
    if (activeDoc?.kind === 'script') setLastScriptUri(activeDoc.uri);
  }, [activeDoc?.kind, activeDoc?.uri]);

  const activeSource = useMemo<ActiveSource | undefined>(() => {
    const sourceDoc = activeDoc && toolOf(activeDoc)
      ? docs.find((d) => d.uri === lastScriptUri) ?? null
      : activeDoc;
    // Python only. "Run file" hands the buffer to the Jython interpreter, so a
    // named query would arrive as SQL and a Web Dev text resource as HTML.
    // Testing a query is its own tab, against the database; a static file is
    // tested by requesting the endpoint.
    if (!sourceDoc || !isPythonDoc(sourceDoc) || sourceDoc.project !== project) {
      return undefined;
    }
    const uri = sourceDoc.uri;
    return {
      path: sourceDoc.path,
      label: sourceDoc.label,
      getSource: () => docsRef.current.find((d) => d.uri === uri)?.text ?? '',
    };
  }, [activeDoc, docs, lastScriptUri, project]);
  /** Writes are refused for either reason — or, for a tag, by the tag gate alone. */
  const activeWritable = activeDoc?.kind === 'tag' ? tagsWritable : !readOnly && !activeLocked;

  useEffect(() => {
    let cancelled = false;
    fetchProjects()
      .then((list) => {
        if (cancelled) return;
        setProjects(list);
        // Prefer a project that can actually be written to; falling back to the
        // first one still shows something useful in read-only mode.
        const preferred = list.find((p) => p.mutable) ?? list[0];
        if (preferred) setProject(preferred.name);
      })
      .catch((e: unknown) => {
        if (!cancelled) setTreeError(describe(e));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /** Bumped to make the watch below look NOW rather than on its next tick. */
  const [watchNonce, setWatchNonce] = useState(0);

  /** A save held back because the buffer does not parse. Null when there is none. */
  const [saveWarning, setSaveWarning] =
    useState<{ uri: string; detail: string; label: string } | null>(null);

  /**
   * A save held back because it changes something other files call.
   *
   * Separate from `saveWarning`: one is about whether the code RUNS, the other
   * about what it breaks elsewhere, and a single bar carrying both would have to
   * generalise its wording until it said nothing.
   */
  const [impactWarning, setImpactWarning] = useState<
    { uri: string; label: string; detail: string; names: string[] } | null>(null);

  /** A save refused because its script or query is no longer on the gateway at all. */
  const [gone, setGone] = useState<{ uri: string; label: string } | null>(null);

  /**
   * The first ERROR-severity diagnostic per open document, if any.
   *
   * Kept so a save can refuse to go through silently on code that does not
   * parse. Before 1.16.0 nothing stopped writing a broken script straight into a
   * running gateway — and on a timer script that starts failing on the next
   * tick, in a log nobody has open.
   *
   * A ref as well as state: `saveDoc` reads it from a callback that must not be
   * rebuilt on every diagnostic push, and a stale closure there would let
   * exactly the save this exists to catch go through.
   */
  const [syntaxErrors, setSyntaxErrors] = useState<Record<string, string>>({});
  const syntaxErrorsRef = useRef<Record<string, string>>({});
  useEffect(() => {
    syntaxErrorsRef.current = syntaxErrors;
  }, [syntaxErrors]);

  /**
   * Subscribe every open Python document to its diagnostics.
   *
   * Only to learn whether it PARSES — the Problems panel renders the full list
   * and does its own subscribing. Keyed on the set of open documents rather than
   * on `docs`, which is a new array on every keystroke.
   */
  const openPythonKey = docs
    .filter((doc) => isPythonDoc(doc))
    .map((doc) => `${doc.uri}\u0000${doc.project}\u0000${doc.path}\u0000${doc.scriptKey}`)
    .join('\n');

  useEffect(() => {
    if (!lsp || openPythonKey.length === 0) return;
    const entries = openPythonKey.split('\n').map((row) => {
      const [uri, proj, path, key] = row.split('\u0000');
      return { uri, serverUri: lspUri(proj, path, key) };
    });
    const offs = entries.map(({ uri, serverUri }) =>
      lsp.onDiagnostics(serverUri, (diagnostics) => {
        // Severity 1 is Error, and the only source that reports one for Python is
        // the gateway's real Jython parser. A WARNING — an undefined name, a
        // deprecated call — must never block a save: those are advisory by
        // design, and a guard that fired on them would be trained away.
        const fatal = fatalOf(diagnostics);
        const errors = diagnostics.filter((d) => (d.severity ?? 1) === 1).length;
        setDiagCounts((current) => (
          current[uri]?.errors === errors && current[uri]?.warnings === diagnostics.length - errors
            ? current
            : { ...current, [uri]: { errors, warnings: diagnostics.length - errors } }
        ));
        setSyntaxErrors((current) => {
          const next = { ...current };
          if (fatal) {
            next[uri] = fatal;
          } else {
            delete next[uri];
          }
          return next;
        });
      })
    );
    return () => {
      for (const off of offs) off();
    };
  }, [lsp, openPythonKey]);

  /**
   * Notice that the gateway has moved on, without being asked.
   *
   * Until 1.8.5 nothing here ever re-read anything: the listing was refetched
   * only after this app's OWN mutations, so a script edited in the Designer
   * stayed invisible until a save 409'd (03/09/2026 — "The change did
   * not show up"). Reopening the same script from the tree did not help either;
   * `openScript` just refocuses the existing tab.
   *
   * Refetching the LISTING rather than each open document: one request whatever
   * is open, and the listing already carries the signature that answers the
   * question. The document bodies are only re-read when a pull actually happens.
   *
   * On focus as well as on a timer, because the realistic sequence is edit in
   * the Designer, alt-tab back — and that should be immediate, not up to
   * `WATCH_INTERVAL_MS` later.
   *
   * `watchNonce` is the third trigger: something in THIS app has written to a
   * file it may also have open — a project-wide replace, since 1.15.0. Waiting
   * up to 20 s to notice our own write would show the pull bar long after the
   * report that explains it.
   */
  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    const look = () => {
      if (cancelled || document.hidden) return;
      fetchScriptTree(project)
        .then((next) => {
          // Never clobber a load error or an in-flight first load with a
          // background result; this is a refresh, not the source of truth for
          // whether the listing works at all.
          if (!cancelled) setTree((current) => (current ? next : current));
        })
        .catch((e: unknown) => {
          /* A background poll that fails is not worth a notice: the next one
             may well succeed, and the save path still has If-Match behind it.
             A 401 is the exception — it is not a blip, it is the session gone,
             and finding out at save time is what caused a scare on
             04/09/2026. The poll runs every 20 s, so this surfaces within one
             interval instead of at the next Ctrl+S. */
          // Keeps what a refused save recorded: the poll knows nothing about which tab that was.
          if (e instanceof ApiError && e.isUnauthenticated) setSignedOut((c) => (
            c && !c.retrying ? c : { uris: c?.uris ?? [] }
          ));
        });
      // BOTH listings, because `staleUris` reads both. This watch shipped in
      // 1.8.5 refetching only the scripts, so a named query changed on the
      // gateway — in the Designer, or in another tab of this IDE — was never
      // reported stale and the open tab kept an old copy until a save 409'd.
      // That is precisely the defect the watch was added to fix, left in place
      // for the other half of the tree; `validate_v17_nq` found it on the
      // first live run, with 261 unit tests green either side of it.
      fetchNamedQueries(project)
        .then((next) => {
          if (!cancelled) setQueries((current) => (current ? next : current));
        })
        .catch(() => { /* as above */ });
    };
    const timer = window.setInterval(look, WATCH_INTERVAL_MS);
    window.addEventListener('focus', look);
    document.addEventListener('visibilitychange', look);
    // Only on a bump, never on the first run: the initial listing load is its
    // own effect below, and looking here as well would fetch both listings
    // twice on every project switch.
    if (watchNonce > 0) look();
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener('focus', look);
      document.removeEventListener('visibilitychange', look);
    };
  }, [project, watchNonce]);

  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    setTree(null);
    setTreeError('');
    fetchScriptTree(project)
      .then((next) => {
        if (!cancelled) setTree(next);
      })
      .catch((e: unknown) => {
        if (!cancelled) setTreeError(describe(e));
      });
    return () => {
      cancelled = true;
    };
  }, [project]);

  // Its own effect, and its own error: a gateway whose named-query routes are
  // missing (an older build of this module's server half) must still give a
  // working script IDE rather than an empty one.
  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    setQueries(null);
    setQueriesError('');
    fetchNamedQueries(project)
      .then((next) => {
        if (!cancelled) setQueries(next);
      })
      .catch((e: unknown) => {
        if (!cancelled) setQueriesError(describe(e));
      });
    return () => {
      cancelled = true;
    };
  }, [project]);

  /** Re-read the query listing after a create, rename or delete. */
  const refreshQueries = useCallback(async () => {
    try {
      setQueries(await fetchNamedQueries(project));
    } catch (e: unknown) {
      setQueriesError(describe(e));
    }
  }, [project]);

  const openScript = useCallback(
    async (entry: ScriptEntry) => {
      const uri = docUri(project, entry.path, entry.scriptKey);
      if (docsRef.current.some((d) => d.uri === uri)) {
        selectDoc(uri);
        return;
      }
      try {
        const content = await readScriptContent(project, entry.path, entry.scriptKey);
        const opened = newDoc(entry, project, content.text, content.etag);
        updateDocs((current) => (current.some((d) => d.uri === uri) ? current : [...current, opened]));
        selectDoc(uri);
        setNotice(null);
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not open ${entry.path}: ${describe(e)}` });
        return;
      }
      // Attributes are a second request and a second concern: a script whose
      // body opened fine is still usable if its settings could not be read.
      try {
        const read = await readScriptAttributes(project, entry.path);
        setAttrs((current) => ({
          ...current,
          [uri]: { editable: read.editable, attributes: read.attributes, base: read.attributes },
        }));
      } catch {
        setAttrs((current) => ({ ...current, [uri]: { editable: [], attributes: {}, base: {} } }));
      }
    },
    [project, selectDoc, updateDocs]
  );

  /**
   * Open a named query in a tab.
   *
   * TWO reads, and both are needed before the document exists: the SQL is the
   * buffer and the settings are the other half of the same resource, saved
   * against the same signature. Unlike a script — whose attributes can fail
   * without costing the user the body — a query with no settings has no type,
   * no parameters and nothing for the Testing tab to ask for, so a failed
   * settings read leaves the tab unopened and says why.
   */
  const openQuery = useCallback(
    async (entry: NamedQueryEntry) => {
      const uri = docUri(project, entry.path, QUERY_DATA_KEY);
      if (docsRef.current.some((d) => d.uri === uri)) {
        selectDoc(uri);
        return;
      }
      try {
        const { sql, settings } = await readNamedQuery(project, entry.path);
        setDocs((current) =>
          current.some((d) => d.uri === uri)
            ? current
            : [
                ...current,
                newQueryDoc({
                  entry,
                  project,
                  sql: sql.sql,
                  // The CONTENT read's ETag: both halves carry the same resource
                  // signature, and the SQL read is the one the buffer came from.
                  // The settings route calls the same value `signature`.
                  etag: sql.etag || settings.signature,
                  settings: settings.settings,
                  databases: settings.databases,
                  editableSettings: settings.editable,
                  legacy: settings.legacy,
                }),
              ]
        );
        selectDoc(uri);
        setNotice(null);
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not open ${entry.path}: ${describe(e)}` });
      }
    },
    [project, selectDoc]
  );

  /** Open a tag in a tab, from the Tags view. */
  const openTag = useCallback(
    async (path: string) => {
      const uri = tagDocUri(path);
      if (docsRef.current.some((d) => d.uri === uri)) {
        selectDoc(uri);
        return;
      }
      try {
        const info = await fetchTagEdit(path);
        setDocs((current) =>
          current.some((d) => d.uri === uri) ? current : [...current, newTagDoc({ path, ...info })]
        );
        selectDoc(uri);
        setNotice(null);
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not open ${path}: ${describe(e)}` });
      }
    },
    [selectDoc]
  );


  // ---- export / import ---------------------------------------------------

  /** Download the selection as a Designer-compatible resource zip. */
  const doExport = useCallback(
    async (paths: string[], label: string) => {
      if (paths.length === 0) {
        setNotice({ kind: 'info', text: `${label} holds no scripts to export.` });
        return;
      }
      try {
        const { blob, filename } = await exportScripts(project, paths);
        saveBlob(blob, filename);
        setNotice({
          kind: 'info',
          text: `Exported ${paths.length} script${paths.length === 1 ? '' : 's'} `
            + `as ${filename}.`,
        });
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not export ${label}: ${describe(e)}` });
      }
    },
    [project]
  );

  /**
   * Read a chosen file and open the import dialog on what it holds.
   *
   * Nothing is written here. The user has not yet seen what is in the file, and
   * an import that acted on the file chooser's OK button would be a write with
   * no confirmation step at all.
   */
  const beginImport = useCallback(
    async (file: File) => {
      setImportOutcome(undefined);
      setImportError(undefined);
      try {
        const inspection = await inspectImport(project, file, session.csrfToken);
        setImporting({ file, inspection });
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not read ${file.name}: ${describe(e)}` });
      }
    },
    [project, session.csrfToken]
  );

  /** Export… and Import… at the end of every script-tree menu, after New, Rename and Delete. */
  const treeExtraItems = useCallback((paths: string[], label: string): ContextMenuItem[] => [
    {
      label: paths.length === 1 ? 'Export…' : `Export ${paths.length} scripts…`,
      // A package with nothing in it has nothing to export. Disabled and saying
      // so beats a download of an empty zip.
      enabled: paths.length > 0,
      title: paths.length > 0
        ? 'Download as a Designer-compatible resource zip'
        : 'This package holds no scripts',
      onSelect: () => void doExport(paths, label),
    },
    {
      label: 'Import…',
      enabled: !readOnly,
      title: readOnly
        ? 'Importing writes resources, which needs the Administrator role'
        : 'Read a resource zip and choose what to write',
      onSelect: () => importInputRef.current?.click(),
    },
  ], [doExport, readOnly]);

  const doImport = useCallback(
    async (paths: string[], overrides: string[] = []) => {
      if (!importing) return;
      setImportBusy(true);
      setImportError(undefined);
      try {
        const outcome = await applyImport(project, paths, importing.file, session.csrfToken, overrides);
        setImportOutcome(outcome);
        // The tree has new rows in it now, and an import that left the tree
        // showing the state from before would read as having done nothing.
        try {
          setTree(await fetchScriptTree(project));
        } catch {
          /* the import succeeded; a stale tree is cosmetic */
        }
      } catch (e: unknown) {
        setImportError(describe(e));
      } finally {
        setImportBusy(false);
      }
    },
    [importing, project, session.csrfToken]
  );

  const handleChange = useCallback((at: string, text: string) => {
    const uri = docAt(at)?.uri ?? at;
    updateDocs((current) => current.map((d) => (d.uri === uri ? { ...d, text } : d)));
    setDocRevision((n) => n + 1);
    // Typing is the answer to "are you sure": the question was about the buffer
    // as it stood, and it no longer stands.
    setSaveWarning((current) => (current && current.uri === uri ? null : current));
    setImpactWarning((current) => (current && current.uri === uri ? null : current));
  }, [docAt, updateDocs]);

  /**
   * Close a tab, discarding its buffer.
   *
   * Private on purpose — every caller goes through `closeDoc`, which refuses to
   * discard unsaved work without asking. See there.
   */
  const forceCloseDoc = useCallback((uri: string) => {
    // Computed from the ref rather than inside a setState updater: an updater
    // must be pure, and React runs it twice under StrictMode.
    const current = docsRef.current;
    const index = current.findIndex((d) => d.uri === uri);
    if (index < 0) return;
    const next = current.filter((d) => d.uri !== uri);
    setDocs(next);
    // Closing the active tab moves to its right-hand neighbour, or its left one
    // if it was last — the same rule every editor uses.
    const nextActive = uri === paneStateRef.current.activeUri
      ? (next[index] ?? next[index - 1])?.uri ?? null
      : paneStateRef.current.activeUri;
    setActiveUri(nextActive);
    setAttrs((attributes) => {
      const remaining = { ...attributes };
      delete remaining[uri];
      return remaining;
    });
    // A closed document's offers apply to a buffer that no longer exists.
    setImportSuggestions((current) => (current?.uri === uri ? null : current));
    // Release the pane assignment with the document — see forgetInPanes.
    const panes = forgetInPanes(paneStateRef.current, uri);
    paneStateRef.current = { ...panes, activeUri: nextActive };
    setSplitUris(panes.split);
    setOtherActive(panes.otherActive);
  }, []);

  const focusedPaneIsRight = focusIsRight({ activeUri, otherActive, split: splitUris });

  /**
   * The documents in each pane, and which of them each pane is showing.
   *
   * Both derived, never stored: a pane's contents are "the documents assigned
   * to it", and its active tab is either the focused document or the one the
   * other pane remembered. `otherActive` is validated against the pane it would
   * be shown in rather than trusted — a document can leave a pane by being
   * closed, or by being moved across, and a stale uri would render a pane with
   * a tab strip and no buffer.
   */
  const leftDocs = useMemo(
    () => docs.filter((d) => !splitUris.has(d.uri)),
    [docs, splitUris]
  );
  const rightDocs = useMemo(
    () => docs.filter((d) => splitUris.has(d.uri)),
    [docs, splitUris]
  );
  const leftEditorDocs = useMemo(() => leftDocs.filter(isProjectResourceDoc), [leftDocs]);
  const rightEditorDocs = useMemo(() => rightDocs.filter(isProjectResourceDoc), [rightDocs]);

  const { left: leftActive, right: rightActive } = paneActives(
    { activeUri, otherActive, split: splitUris },
    leftDocs.map((d) => d.uri),
    rightDocs.map((d) => d.uri)
  );

  /**
   * Move a document to the other pane — the split gesture, both ways.
   *
   * The rule is in `panes.ts`; this supplies the tab ORDER, so the pane the
   * document left lands on a neighbour rather than on whatever a Set happened
   * to iterate first.
   */
  const moveToOtherPane = useCallback((uri: string) => {
    applyPanes(moveAcross(paneStateRef.current, uri, docsRef.current.map((d) => d.uri)));
  }, [applyPanes]);

  /**
   * Close a tab — asking first when that would throw work away.
   *
   * Until 1.8.8 this discarded an unsaved buffer silently (04/09/2026:
   * "I can close a tab that has unsaved changes without any notice or
   * anything"). Nothing else in this app destroys user input without a prompt,
   * and a close button is the easiest thing on screen to hit by accident —
   * it sits a few pixels from the tab you meant to select.
   *
   * A 'new' document counts as unsaved even when its buffer is empty: closing
   * it discards a script the gateway has never seen. That falls out of
   * `isDirty` and is not special-cased here.
   */
  // Escape cancels the close question, as it does every other modal here.
  useEffect(() => {
    if (!pendingClose) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPendingClose(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [pendingClose]);

  /**
   * Put recovered buffers back into tabs.
   *
   * Through `openScript`, not by constructing a document from the draft: the
   * draft holds text, and a document also needs its type, its data key, its
   * inheritance state and the CURRENT signature. Building one from the draft
   * would hand the next save an etag from a previous session, which is exactly
   * the stale-write this module's If-Match exists to refuse.
   *
   * So the gateway's copy is opened first and the draft text applied over it.
   * If the text the draft was typed over is still what the gateway holds, the
   * tab is dirty against that, and that is all. If somebody saved the script in
   * the meantime, the draft keeps the base and signature it was typed over: put
   * over the new copy's, the next save would write it on top of their change
   * and nobody would have been asked.
   *
   * A script the gateway does not have opens as a new, unsaved one, so its text
   * can be read, copied or saved. A tab that already holds other unsaved text is
   * left alone, and its draft stays in the bar.
   */
  const restoreDrafts = useCallback(async () => {
    let scripts: ScriptEntry[];
    try {
      // Read now: against a listing not loaded yet, or an old one, every script would look gone.
      const listing = await fetchScriptTree(project);
      setTree(listing);
      scripts = listing.scripts;
    } catch (e: unknown) {
      setNotice({ kind: 'error', text: `Could not restore anything yet: ${describe(e)}` });
      return;
    }
    const absent: string[] = [];
    const busy: string[] = [];
    const passes: KeptTabs[] = [];
    for (const draft of myDrafts) {
      // A Web Dev endpoint is listed once and holds several scripts.
      const entry = scripts.find((candidate) => candidate.path === draft.path
        && (candidate.scriptKey === draft.scriptKey || candidate.dataKeys.includes(draft.scriptKey)));
      if (entry) {
        await openScript({ ...entry, scriptKey: draft.scriptKey });
      } else if (!docsRef.current.some((d) => d.uri === draft.uri)) {
        const typeId = draft.path.split('/')[1];
        const fresh = newUnsavedDoc({ ...draft, typeLabel: TYPE_LABELS[typeId] ?? typeId });
        updateDocs((all) => [...all, fresh]);
        selectDoc(draft.uri);
        absent.push(draft.label);
      }
      const open = docsRef.current.find((d) => d.uri === draft.uri);
      if (!open) continue;   // `openScript` could not read it, and has said why.
      if (open.text !== open.baseText) {
        busy.push(draft.label);
        continue;
      }
      const restored = open.origin === 'new' || open.baseText === draft.baseText
        ? { ...open, text: draft.text }
        : { ...open, text: draft.text, baseText: draft.baseText, etag: draft.etag };
      updateDocs((all) => all.map((doc) => (doc.uri === draft.uri ? restored : doc)));
      // Now, not at the next pause in typing: text typed first would no longer match the waiting copy.
      passes.push(storeTabs());
    }
    const said = [
      // After the loop: a draft dropped to make room for one tab can be the next to be restored.
      storedMessage(passes),
      absent.length > 0 && `Not on the gateway: ${absent.join(', ')} — never saved there, or renamed or deleted `
        + 'since. The text is open here as a new script, not saved. Saving it creates it.',
      busy.length > 0 && `Not restored: ${busy.join(', ')} — the open tab holds other unsaved text. Save or `
        + 'close it, then press Restore again.',
    ].filter(Boolean);
    if (said.length > 0) setNotice({ kind: 'error', text: said.join(' ') });
  }, [myDrafts, openScript, project, selectDoc, storeTabs, storedMessage, updateDocs]);

  const closeDoc = useCallback((uri: string) => {
    const doc = docsRef.current.find((d) => d.uri === uri);
    if (doc && hasUnsaved(doc, attrsRef.current[uri])) {
      setPendingClose(doc);
      return;
    }
    forceCloseDoc(uri);
  }, [forceCloseDoc]);

  /**
   * Close every tab whose resource has just been deleted, without asking: the delete confirmation was the
   * question, and a "save before closing?" here would offer to write the deleted resource straight back.
   */
  const closeDeletedDocs = useCallback((doomed: (doc: OpenDoc) => boolean) => {
    for (const doc of docsRef.current.filter(doomed)) {
      forceCloseDoc(doc.uri);
      // forceCloseDoc reads the ref, and the render that refreshes it has not
      // happened yet — without this the next close would bring this one back.
      docsRef.current = docsRef.current.filter((d) => d.uri !== doc.uri);
      dropDraft(doc.uri);
    }
  }, [forceCloseDoc]);

  /**
   * Move open tabs to new uris, with everything this workspace keeps under a tab's uri. Nothing unsaved
   * is dropped: where a tab is already open at the destination, `retarget` says which of the two goes.
   * Returns the uris now in use, and the note to show when a tab had to stay behind.
   */
  const moveTabs = useCallback((rekey: Rekey): { moved: string[]; left: string } => {
    const result = retarget(docsRef.current, rekey, (doc) => hasUnsaved(doc, attrsRef.current[doc.uri]));
    const left = result.left.map((doc) => doc.label).join(', ');
    const note = left && ` ${left} is still open at the old path as well: both tabs hold unsaved changes, `
      + 'so neither was closed.';
    if (result.moved.size === 0 && result.closed.size === 0) return { moved: [], left: note };
    const now = (uri: string) => result.shown.get(uri) ?? uri;
    movedUris.current = new Map([...movedUris.current, ...result.shown]);
    updateDocs((all) => retargetDocs(all, result, rekey));
    updateAttrs((all) => rekeyed(all, result));
    setCarets((all) => rekeyed(all, result));
    for (const uri of [...result.moved.keys(), ...result.closed]) dropDraft(uri);   // the draft effect writes the new path's
    setSignedOut((current) => (current ? { ...current, uris: [...new Set(current.uris.map(now))] } : current));
    setConflicts((all) => all.map((c) => ({ ...c, uri: now(c.uri) })));
    setPendingClose((doc) => (doc ? docInTab(tabId(doc)) ?? null : doc));
    // A question raised about the old path cannot be answered any more; the next save asks again.
    const stillAsked = <T extends { uri: string } | null>(current: T) => (
      current && result.shown.has(current.uri) ? null : current);
    setSaveWarning(stillAsked);
    setImpactWarning(stillAsked);
    setImportSuggestions(stillAsked);
    setGone(stillAsked);
    applyPanes(retargetPanes(paneStateRef.current, result));
    return { moved: [...result.moved.values()], left: note };
  }, [applyPanes, docInTab, updateAttrs, updateDocs]);

  /** Close every tab on tags the Tags view deleted, and on anything under them. */
  const closeTagDocs = useCallback((paths: string[]) => {
    closeDeletedDocs((d) => d.kind === 'tag'
      && paths.some((path) => d.path === path || d.path.startsWith(`${path}/`)));
  }, [closeDeletedDocs]);

  /**
   * Apply a successful write: base text, base settings and signature move
   * together.
   *
   * `savedSettings` is what was actually POSTed, not what the editor holds now:
   * the user can keep editing during the round trip, and `baseSettings` must
   * become the version the gateway agreed to or the document reads as clean
   * over an unsaved change.
   */
  const commitSaved = useCallback((
    uri: string,
    saved: string,
    signature: string | undefined,
    savedSettings?: NamedQuerySettings
  ) => {
    const committed = (current: OpenDoc[]) =>
      current.map((d) =>
        d.uri === uri
          ? {
              ...d,
              baseText: saved,
              // A save that returns no signature leaves the old one in place;
              // the next write then 409s rather than overwriting blindly.
              etag: signature ?? d.etag,
              baseSettings: savedSettings ?? d.baseSettings,
              // A settings write goes through `toResource`, which stamps the
              // resource version 2 — so a query that WAS legacy is not any
              // more, and the editor's notice must go with it.
              legacy: savedSettings ? false : d.legacy,
              // A first save against an inherited script created a local
              // override, and a first save of a 'new' draft created the
              // resource itself — the tree is stale for this entry either way.
              origin: d.origin === 'inherited' ? 'override' : d.origin === 'new' ? 'local' : d.origin,
            }
          : d
      );
    updateDocs(committed);
  }, [updateDocs]);

  /**
   * The gateway's current copy of a document, whichever kind it is.
   *
   * One helper because three call sites need it — the conflict dialog, the
   * keep-mine re-read and the post-conflict refresh — and each of them getting
   * the branch right independently is three chances to read a query through the
   * script route and report a 404 as "somebody deleted your file".
   */
  const readCurrent = useCallback(async (doc: OpenDoc): Promise<Current> => {
    if (doc.kind === 'tag') {
      // `query` is the generic "rest of the document" every pull spreads in;
      // for a tag it is the resolved config the property form reads.
      const current = await fetchTagEdit(doc.path);
      return {
        text: prettyTagJson(current.local),
        etag: current.signature,
        query: { tag: tagDocInfo(current) },
      };
    }
    if (doc.kind === 'named-query') {
      // BOTH halves, as `openQuery` does. Until 1.12.0 this read only the SQL,
      // so pulling a query that had changed on the gateway replaced its buffer
      // and left its settings at the version the tab was opened with — a tab
      // holding half of one revision and half of another, whose next save
      // wrote the stale half back over whatever had changed. A display bug
      // would have been the good outcome; this was a lost update.
      const { sql, settings } = await readNamedQuery(doc.project, doc.path);
      return {
        text: sql.sql,
        etag: sql.etag || settings.signature,
        query: {
          settings: settings.settings,
          baseSettings: settings.settings,
          databases: settings.databases,
          editableSettings: settings.editable,
          legacy: settings.legacy,
        },
      };
    }
    const current = await readScriptContent(doc.project, doc.path, doc.scriptKey);
    if (!attrsRef.current[doc.uri]?.editable.length) return { text: current.text, etag: current.etag };
    // After the content, so the settings are never older than the signature: a write landing between the
    // two reads leaves a signature the gateway refuses, not one that overwrites it.
    const read = await readScriptAttributes(doc.project, doc.path);
    return {
      text: current.text,
      etag: current.etag,
      attrs: { editable: read.editable, attributes: read.attributes },
    };
  }, []);

  const compareTab = useCallback((doc: OpenDoc, current: Current, ask = false): Comparison =>
    compare(doc, attrsRef.current[doc.uri], current, ask), []);

  /**
   * Rebase a tab on the gateway's copy, text and settings — see merge.ts. `side` settles what both
   * changed, so with nothing undecided it does not matter.
   */
  const takeCopy = useCallback((uri: string, current: Current, side: Side = 'mine', ask = false) => {
    updateDocs((all) => all.map((d) => (d.uri === uri ? mergeDoc(d, current, side, ask) : d)));
    const read = current.attrs;
    if (read) {
      updateAttrs((all) => (all[uri] ? { ...all, [uri]: mergeAttrs(all[uri], read, side) } : all));
    }
    const now = docsRef.current.find((d) => d.uri === uri);
    if (now && !hasUnsaved(now, attrsRef.current[uri])) saveLanded(uri);
  }, [saveLanded, updateAttrs, updateDocs]);

  /** Put a conflict to the user. A tab has one question at a time; another tab's waits its turn. */
  const askAbout = useCallback((uri: string, theirs: Current, ask = false) => {
    setConflicts((all) => (all.some((c) => c.uri === uri)
      ? all.map((c) => (c.uri === uri ? { uri, theirs, ask } : c))
      : [...all, { uri, theirs, ask }]));
  }, []);

  /**
   * The gateway's copy of each tab the bar is about, as last read. Kept whole: whether a pull would ask a
   * question is judged against what is in the tab when the bar is drawn, not when the copy was read.
   */
  const [unpulled, setUnpulled] = useState<ReadonlyMap<string, Current>>(() => new Map());

  /**
   * Re-read one document from the gateway, because the user asked to.
   *
   * What is unsaved here stays, and what changed there is taken. Only where the
   * two overlap is the conflict dialog raised, as a refused save would. A tag's
   * Reload is the exception: it asks for the gateway's copy INSTEAD of an
   * unsaved buffer, so that is always a question.
   */
  const pullDoc = useCallback((uri: string) => {
    const asked = docsRef.current.find((d) => d.uri === uri);
    if (!asked || asked.origin === 'new') return Promise.resolve();
    return inTurn([tabId(asked)], async () => {
      const doc = docInTab(tabId(asked));
      if (!doc) return;
      try {
        const current = await readCurrent(doc);
        const now = docInTab(tabId(asked));
        if (!now) return;
        const ask = now.kind === 'tag';
        const found = compareTab(now, current, ask);
        if (found.undecided) {
          askAbout(now.uri, current, ask);
          return;
        }
        takeCopy(now.uri, current);
        setNotice({
          kind: 'info',
          text: `Pulled the gateway copy of ${now.label}.`
            + (found.kept.length > 0 ? ' Your unsaved changes do not overlap it and are still here.' : ''),
        });
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `Could not pull ${doc.label}: ${describe(e)}` });
      }
    });
  }, [askAbout, compareTab, docInTab, inTurn, readCurrent, takeCopy]);

  /**
   * Rebase a tab nobody is asking about — the watch, a rename — where that changes nothing on screen
   * without a word. A text that moved is left for the bar to announce, and so is a conflict; the old
   * signature stays with them, so a save is refused rather than written over what is not shown.
   */
  const adoptCopy = useCallback((uri: string, current: Current) => {
    const doc = docsRef.current.find((d) => d.uri === uri);
    if (!doc) return;
    const found = compareTab(doc, current);
    const silent = !found.undecided && !found.taken.includes('text');
    if (silent) takeCopy(uri, current);
    setUnpulled((all) => {
      const next = new Map(all);
      if (silent) next.delete(uri);
      else next.set(uri, current);
      return next;
    });
  }, [compareTab, takeCopy]);

  /** The project listing a kind of resource is in, read now and put on screen. */
  const readListing = useCallback(async (
    kind: Move['kind'], of: string
  ): Promise<Array<{ path: string; origin: string }>> => {
    if (kind === 'named-query') {
      const next = await fetchNamedQueries(of);
      if (of === project) setQueries(next);
      return next.queries;
    }
    const next = await fetchScriptTree(of);
    if (of === project) setTree(next);
    return next.scripts;
  }, [project]);

  /** Re-key the tabs a move takes with it — or the one tab named by `only`. */
  const followTo = useCallback((move: Move, only?: string) => moveTabs((doc) => {
    const to = only === undefined || tabId(doc) === only ? moveTarget(move, doc) : null;
    if (to === null) return null;
    return {
      ...doc,
      uri: docUri(doc.project, to, doc.scriptKey),
      path: to,
      label: libraryName(to) ?? (doc.label === namedQueryLabel(doc.path) ? namedQueryLabel(to) : doc.label),
    };
  }), [moveTabs]);

  /**
   * The same for tags: on a moved tag, and on anything under a moved folder. A tag's text holds its own
   * name, so that is brought along in the text and in what it is based on: a save must not write the old
   * name back, and the rename is not somebody else's change.
   */
  const followTags = useCallback((moves: TagMove[], only?: string) => moveTabs((doc) => {
    const to = only === undefined || tabId(doc) === only ? tagMoveTarget(moves, doc) : null;
    if (to === null) return null;
    const label = tagLabel(to);
    const renamed = (text: string) => renamedTagJson(text, tagLabel(doc.path), label);
    return {
      ...doc, uri: tagDocUri(to), path: to, label, text: renamed(doc.text), baseText: renamed(doc.baseText),
    };
  }), [moveTabs]);

  /**
   * Renames that got no definite answer and had not shown up in the listing when it was read afterwards.
   * One that lands later leaves its tabs on a path with nothing there; their next save looks here.
   */
  const uncertainMoves = useRef<Move[]>([]);
  const uncertainTagMoves = useRef<TagMove[]>([]);
  const followLateMove = useCallback(async (doc: OpenDoc): Promise<OpenDoc | null> => {
    if (doc.kind === 'tag') {
      for (const move of uncertainTagMoves.current) {
        if (tagMoveTarget([move], doc) === null || !await tagHasMoved(move)) continue;
        return followTags([move], tabId(doc)).moved.length > 0 ? docInTab(tabId(doc)) ?? null : null;
      }
      return null;
    }
    for (const move of uncertainMoves.current) {
      if (moveTarget(move, doc) === null) continue;
      if (!hasMoved(move, await readListing(move.kind, move.project))) continue;
      return followTo(move, tabId(doc)).moved.length > 0 ? docInTab(tabId(doc)) ?? null : null;
    }
    return null;
  }, [docInTab, followTags, followTo, readListing]);

  /**
   * Rename or move something on the gateway, and take its open tabs along with everything unsaved in them.
   *
   * In the turn of every tab it moves: a save that was already going out finishes on the old path first,
   * and one asked for meanwhile goes to the new one. Without that, a save that had read its path before
   * the rename wrote to it after, and the old script came back.
   */
  const runMove = useCallback(<T,>(
    move: Move, listed: string | undefined, send: (signature: string | undefined) => Promise<T>
  ): Promise<{ result?: T; left: string }> => {
    const held = docsRef.current.filter((doc) => moveTarget(move, doc) !== null);
    const before = new Map(held.map((doc) => [tabId(doc), doc.etag]));
    return inTurn(held.map(tabId), async () => {
      // A save of ours that this waited for has moved the signature the listing gave.
      const saved = move.folder ? undefined : docsRef.current.find((doc) => (
        before.has(tabId(doc)) && before.get(tabId(doc)) !== doc.etag));
      let result: T | undefined;
      try {
        result = await send(saved?.etag ?? listed);
      } catch (e: unknown) {
        if (!isUncertain(e)) throw e;
        const landed = await readListing(move.kind, move.project)
          .then((entries) => hasMoved(move, entries), () => false);
        if (!landed) {
          uncertainMoves.current.push(move);
          throw e;
        }
      }
      const { moved, left } = followTo(move);
      await Promise.all(moved.map(async (uri) => {
        const doc = docsRef.current.find((d) => d.uri === uri);
        if (!doc) return;
        await readCurrent(doc).then((current) => adoptCopy(uri, current), () => {
          /* the old signature stays, so a save is refused and compared then */
        });
      }));
      return { result, left };
    });
  }, [adoptCopy, followTo, inTurn, readCurrent, readListing]);

  /**
   * Rename or move tags for the Tags view, and take open tabs along. In the turn of every tab it moves, for
   * the reason `runMove` is. After a refusal the gateway is asked what became of each tag that has a tab: a
   * move of several can land in part. After no answer it is asked about every one, since whoever sent the move
   * is told it failed unless all of it landed.
   */
  const moveTags = useCallback((
    moves: TagMove[], send: () => Promise<TagMutationResult>
  ): Promise<TagMutationResult> => {
    const held = docsRef.current.filter((doc) => tagMoveTarget(moves, doc) !== null);
    return inTurn(held.map(tabId), async () => {
      let result: TagMutationResult = { ok: true, results: [] };
      let unanswered: unknown = null;
      try {
        result = await send();
      } catch (e: unknown) {
        if (!isUncertain(e)) throw e;
        unanswered = e;
      }
      let landed = moves;
      if (unanswered !== null || !result.ok) {
        const asked = unanswered !== null ? moves
          : moves.filter((move) => docsRef.current.some((doc) => tagMoveTarget([move], doc) !== null));
        const found = await Promise.all(asked.map(tagHasMoved));
        landed = asked.filter((_move, i) => found[i]);
        if (unanswered !== null) uncertainTagMoves.current.push(...asked.filter((_move, i) => !found[i]));
      }
      const { moved, left } = followTags(landed);
      if (left) setNotice({ kind: 'error', text: left.trim() });
      await Promise.all(moved.map(async (uri) => {
        const doc = docsRef.current.find((d) => d.uri === uri);
        if (!doc) return;
        await readCurrent(doc).then((current) => {
          const now = docsRef.current.find((d) => d.uri === uri);
          if (now && !compareTab(now, current).undecided) takeCopy(uri, current);
        }, () => {
          /* the old signature stays, so a save is refused and compared then */
        });
      }));
      if (unanswered !== null && landed.length < moves.length) throw unanswered;
      return result;
    });
  }, [compareTab, followTags, inTurn, readCurrent, takeCopy]);

  /**
   * What the gateway's refusal of a write means for its tab. Runs inside the tab's turn.
   *
   * A changed copy is merged, and the save can be sent again; only an overlap is put to the user. A
   * resource that is gone is followed if this page renamed it, and otherwise said to be gone: writing it
   * anyway would bring back what somebody renamed or deleted.
   */
  const settleRefusal = useCallback(async (
    uri: string, what: string, e: unknown, saved = ''
  ): Promise<SaveOutcome> => {
    const failed = `${saved}Could not save ${what}: ${describe(e)}`;
    const doc = docsRef.current.find((d) => d.uri === uri);
    try {
      if (doc && e instanceof ApiError) {
        if (e.isUnauthenticated) {
          // NOT a notice. A notice is a line of text in a strip that the next
          // one replaces, and this is the one failure where the user has
          // unsaved work and no way to write it.
          saveRefused(doc);
          return NOT_SAVED;
        }
        if (e.isLocked && doc.kind !== 'tag') {
          // Not a conflict, whatever the parent's copy holds: nothing here can be saved over it. The listing is
          // read again for the note above the editor, which then says so as well.
          setNotice({ kind: 'error', text: failed });
          await readListing(doc.kind === 'named-query' ? doc.kind : 'script', doc.project).catch(() => []);
          return NOT_SAVED;
        }
        const followed = e.isConflict || e.isGone ? await followLateMove(doc) : null;
        // A followed tab is read again too: a signature names the path it was given for, so the one it
        // holds is refused at the new one.
        // 428 is a create raced by somebody else's: the gateway reads it as a modify with no signature.
        if (followed || e.isConflict || e.isMissingBaseSignature) {
          let current: Current;
          try {
            current = await readCurrent(followed ?? doc);
          } catch (unread: unknown) {
            if (!(unread instanceof ApiError && unread.isGone && doc.kind === 'script')) throw unread;
            const listing = await fetchScriptTree(doc.project);
            if (doc.project === project) setTree(listing);
            const missing = missingMethod(doc, listing.scripts);
            if (!missing) throw unread;
            setNotice({ kind: 'error', text: `${saved}Could not save ${what}: ${missing}` });
            return NOT_SAVED;
          }
          const now = docInTab(tabId(doc)) ?? followed ?? doc;
          // With the signature we already hold, the refusal was about something else: say what it said.
          if (!sameSignature(current.etag, now.etag)) {
            const found = compareTab(now, current);
            if (found.undecided) {
              askAbout(now.uri, current);
              return NOT_SAVED;
            }
            takeCopy(now.uri, current);
            return { landed: false, again: true, taken: found.taken };
          }
        } else if (e.isGone && (doc.kind === 'script' || doc.kind === 'named-query')) {
          const entries = await readListing(doc.kind, doc.project);
          if (!entries.some((entry) => entry.path === doc.path)) {
            setGone({ uri, label: doc.label });
            return NOT_SAVED;
          }
        }
      }
      setNotice({ kind: 'error', text: failed });
    } catch (again: unknown) {
      setNotice({ kind: 'error', text: `${failed}. Re-reading it also failed: ${describe(again)}` });
    }
    return NOT_SAVED;
  }, [askAbout, compareTab, docInTab, followLateMove, project, readCurrent, readListing, saveRefused, takeCopy]);

  /**
   * A signature that moved without the CONTENT moving is not a change.
   *
   * 04/09/2026: *"I know for a fact that no changes were made via the
   * designer because I am the only one with access and I don't even have the
   * designer open. when i click on the compare I couldn't see any
   * differences"* — and then, after reloading the page, *"it stopped showing
   * me any need to pull"*. Both observations say the same thing: the resource
   * signature had moved and the bytes had not.
   *
   * It happens for real reasons — a gateway restart re-stamps resources, and
   * this session had just lost its login to one. The listing carries only the
   * signature, so the watch cannot tell that case from a genuine edit, and
   * until 1.13.0 it announced both. A bar that says a file changed, over a
   * diff with nothing in it, is worse than no bar: it trains the reader to
   * dismiss the one that matters.
   *
   * So every newly-stale document is VERIFIED once, by reading it. Text
   * identical to what this tab is based on: adopt the new signature, with any
   * setting that moved there and not here, and say nothing — there is nothing
   * to tell anyone, and adopting it is also what stops the next save 409'ing on
   * a signature that describes the same bytes. Different: leave the bar up, it
   * has something to show.
   *
   * One read per document per signature change, not per poll — `verified`
   * remembers, and forgets a document as soon as it is no longer stale so a
   * later, real change is checked again.
   */
  const verifiedRef = useRef(new Map<string, string>());
  useEffect(() => {
    for (const uri of [...verifiedRef.current.keys()]) {
      if (!staleAt.has(uri)) verifiedRef.current.delete(uri);
    }
    setUnpulled((all) => ([...all.keys()].every((uri) => staleAt.has(uri))
      ? all : new Map([...all].filter(([uri]) => staleAt.has(uri)))));
    for (const [uri, listed] of staleAt) {
      if (verifiedRef.current.get(uri) === listed) continue;
      verifiedRef.current.set(uri, listed);
      const doc = docsRef.current.find((d) => d.uri === uri);
      if (!doc || doc.origin === 'new') continue;
      void readCurrent(doc)
        // In the tab's turn, but only the comparison: a read nobody asked for must not hold up a save.
        // If a save has moved the tab on since, this copy is not newer than it: look again.
        .then((current) => inTurn([tabId(doc)], async () => {
          if (docInTab(tabId(doc))?.etag === doc.etag) adoptCopy(uri, current);
          else verifiedRef.current.delete(uri);
        }))
        .catch(() => {
          /* Unreadable: leave the bar up. A read that fails is not evidence
             that the file is unchanged, and the save path still has If-Match
             behind it. */
        });
    }
  }, [adoptCopy, docInTab, inTurn, readCurrent, staleAt]);

  /**
   * Pull every open document that has moved on.
   *
   * Where nothing overlaps there is nothing to decide: the gateway's changes
   * are taken and unsaved work stays. A tab changed in the same place on both
   * sides is NOT touched and is named instead: the conflict dialog handles one
   * document at a time, and quietly resolving several on the user's behalf is
   * the one thing a pull-all must never do.
   */
  const pullAll = useCallback(async () => {
    const candidates = docsRef.current.filter((d) => staleUris.has(d.uri));
    if (candidates.length === 0) {
      setNotice({ kind: 'info', text: 'Every open document is up to date.' });
      return;
    }
    let pulled = 0;
    const undecided: string[] = [];
    const failed: string[] = [];
    for (const candidate of candidates) {
      const { label } = candidate;
      const tab = tabId(candidate);
      await inTurn([tab], async () => {
        const doc = docInTab(tab);
        if (!doc) return;
        const current = await readCurrent(doc);
        const now = docInTab(tab);
        if (!now) return;
        if (compareTab(now, current).undecided) {
          undecided.push(label);
        } else {
          takeCopy(now.uri, current);
          pulled += 1;
        }
      }).catch(() => { failed.push(label); });
    }
    const parts: string[] = [];
    if (pulled > 0) parts.push(`Pulled ${pulled} document(s).`);
    if (undecided.length > 0) {
      parts.push(`Left ${undecided.join(', ')} alone — `
        + 'changed here and on the gateway. Pull each from its tab to compare.');
    }
    if (failed.length > 0) parts.push(`Failed: ${failed.join(', ')}.`);
    setNotice({
      kind: undecided.length > 0 || failed.length > 0 ? 'error' : 'info',
      text: parts.join(' '),
    });
  }, [compareTab, docInTab, inTurn, readCurrent, staleUris, takeCopy]);

  /**
   * Write a tag's own configuration, against the signature it was opened at.
   *
   * Its own path rather than a branch inside the script save: none of that
   * path's checks (parse via the language server, call-site impact, project
   * mutability) mean anything for JSON in a tag provider. A buffer that is not
   * JSON is refused here rather than sent, and a stale signature comes back as
   * the ordinary conflict dialog.
   */
  const saveTagDoc = useCallback(
    async (doc: OpenDoc): Promise<SaveOutcome> => {
      if (!tagsWritable) return NOT_SAVED;
      const source = doc.text;
      try {
        JSON.parse(source);
      } catch (e: unknown) {
        setNotice({ kind: 'error', text: `${doc.label} is not valid JSON, so it was not saved: ${describe(e)}` });
        return NOT_SAVED;
      }
      setSaving(true);
      beginSaving(doc.uri);
      setNotice(null);
      let outcome = NOT_SAVED;
      try {
        const result = await saveTagConfig(doc.path, source, doc.etag, session.csrfToken);
        if (result.notKept) {
          // Written, but not as typed. The tab goes on from what the gateway holds now, with the typed text kept
          // as an unsaved change, so the next save is of the corrected value and not a conflict with this one.
          setNotice({
            kind: 'error',
            text: `${doc.label}: ${result.results.filter((each) => each !== 'Good').join('. ')}. `
              + 'What you typed is still in this tab.',
          });
          setTagTreeNonce((n) => n + 1);
          takeCopy(doc.uri, await readCurrent(doc));
          return NOT_SAVED;
        }
        if (!result.ok) {
          setNotice({ kind: 'error', text: `The gateway refused ${doc.label}: ${result.results.join(', ')}` });
          return NOT_SAVED;
        }
        commitSaved(doc.uri, source, result.signature);
        outcome = { landed: true };
        // Saved, but the gateway did not answer the read that follows: say which half failed.
        setNotice(result.warning
          ? { kind: 'error', text: `Saved ${doc.label}. ${result.warning}` }
          : { kind: 'info', text: `Saved ${doc.label}.` });
        setTagTreeNonce((n) => n + 1);
        // The resolved config moves with an override; the buffer and signature
        // are already what the gateway agreed to, so only that half is re-read.
        // Awaited: "Save and close" decides from the document ref once this
        // returns, and the ref only catches up with commitSaved on a render.
        await fetchTagEdit(doc.path)
          .then((info) => setDocs((all) => all.map((d) => (d.uri === doc.uri
            ? { ...d, tag: tagDocInfo(info) }
            : d))))
          .catch(() => { /* cosmetic: the save itself landed */ });
      } catch (e: unknown) {
        if (e instanceof ApiError && e.isOutcomeUnknown) {
          // The write may have landed, so "could not" would be untrue, and the tree may be behind it.
          setNotice({ kind: 'error', text: e.message });
          setTagTreeNonce((n) => n + 1);
        } else outcome = await settleRefusal(doc.uri, doc.label, e);
      } finally {
        setSaving(false);
        endSaving(doc.uri);
      }
      return outcome;
    },
    [beginSaving, commitSaved, endSaving, readCurrent, session.csrfToken, settleRefusal, tagsWritable, takeCopy]
  );

  /**
   * Write a named query: SQL first, then settings against the signature that
   * write returned.
   *
   * ONE resource, one signature, and therefore one order — the settings write
   * must carry the signature the SQL write produced or it 409s against a
   * version it made itself. Each half is skipped when it is unchanged: posting
   * settings nobody touched is a write to a live gateway (and a git diff) for
   * nothing.
   *
   * Ctrl+S and the button both come through here, so both halves save together
   * whichever way the user asks.
   */
  const saveQueryDoc = useCallback(
    async (doc: OpenDoc, source: string): Promise<SaveOutcome> => {
      let signature: string | undefined = doc.etag;
      // A query to be created again starts with its SQL, empty or not: settings alone create nothing.
      if (doc.text !== doc.baseText || doc.origin === 'new') {
        const written = await saveNamedQuerySql({
          project: doc.project,
          path: doc.path,
          sql: source,
          baseSignature: signature ?? '',
          csrfToken: session.csrfToken,
        });
        signature = written.signature ?? signature;
        // Recorded now: if the settings write below fails, a retry must carry the signature this
        // write produced, or the gateway refuses it as a conflict with our own save.
        commitSaved(doc.uri, source, signature);
      }
      let savedSettings: NamedQuerySettings | undefined;
      // A LEGACY resource is written even when nothing was edited: the settings
      // write is what puts it back through `toResource`, which stamps version 2
      // and makes the query runnable again. Skipping it because the form was
      // untouched would leave the repair undone with a save reported as done.
      if (doc.settings && (doc.legacy || !settingsEqual(doc.settings, doc.baseSettings))) {
        const written = await saveNamedQuerySettings({
          project: doc.project,
          path: doc.path,
          settings: doc.settings,
          baseSignature: signature ?? '',
          csrfToken: session.csrfToken,
        }).catch(async (e: unknown) => {
          // The SQL may have landed, so the listing is behind our own write. Not after a conflict: there
          // the listing has moved because somebody else wrote, and the save's error path deals with it.
          if (!(e instanceof ApiError && e.isConflict)) await refreshQueries();
          throw e;
        });
        signature = written.signature ?? signature;
        savedSettings = doc.settings;
      }
      commitSaved(doc.uri, source, signature, savedSettings);
      setNotice({ kind: 'info', text: `Saved ${doc.label}.` });
      // A first save against an inherited query created the local override, so
      // the listing's origin and signature for this row are both stale.
      await refreshQueries();
      return { landed: true };
    },
    [commitSaved, refreshQueries, session.csrfToken]
  );

  const saveDocNow = useCallback(
    async (uri: string, force = false): Promise<SaveOutcome> => {
      const doc = docsRef.current.find((d) => d.uri === uri);
      // A tool tab has nothing to save; without this a Ctrl+S or a stray
      // "Save" would reach the script write path with an empty path.
      if (doc && toolOf(doc)) return NOT_SAVED;
      // Before the project gate below: a tag is not in any project.
      if (doc?.kind === 'tag') return saveTagDoc(doc);
      // Locked as well as read-only: without this, Ctrl+S on an inherited tab
      // would fork the parent's script even though the buffer refused to be
      // typed into — the keybinding does not go through the disabled button.
      if (!doc || readOnly || isReadOnlyDoc(doc)) return NOT_SAVED;

      // Code that does not PARSE gets one question before it reaches a running
      // gateway. Not a refusal: saving broken code deliberately is legitimate —
      // stopping halfway through a refactor is the ordinary case — so this asks
      // once and remembers nothing. Only an ERROR stops here; warnings never do.
      // Judged on the text being saved: the last verdict the page has can be for the text before the
      // last keystroke, which asked about valid code or let broken code through. If the verdict for this
      // text does not come, the last known one is all there is.
      let fatal: string | undefined = syntaxErrorsRef.current[uri];
      // True when the save goes ahead without a verdict on this text: the language server is not
      // connected, or did not answer in time. The "Saved" notice then says so.
      let unchecked = false;
      if (!force && lsp && isPythonDoc(doc)) {
        // Ten seconds: a publish normally lands in milliseconds, but a language server busy with a
        // reference search answers after it, and review 3 saw that take five. The wait is shown, so a
        // late verdict is not ten seconds of a Ctrl+S that seems to do nothing.
        setNotice({ kind: 'info', text: `Checking that ${doc.label} parses before saving…` });
        const settled = await lsp.settledDiagnostics(lspUri(doc.project, doc.path, doc.scriptKey), 10_000);
        if (settled) {
          fatal = fatalOf(settled);
        } else {
          unchecked = true;
          fatal = syntaxErrorsRef.current[uri];
        }
        setNotice(null);
      }
      if (!force && fatal) {
        setSaveWarning({ uri, detail: fatal, label: doc.label });
        return NOT_SAVED;
      }
      setSaveWarning(null);

      // What this save is about to break elsewhere. Library modules only: a
      // gateway event script is called by the platform, not by name, so there
      // are no call sites to warn about.
      if (!force && lsp && isPythonDoc(doc) && moduleNameFor(doc.path)) {
        const impact = signatureImpact(doc.baseText, doc.text);
        if (hasImpact(impact)) {
          const names = [...impact.removed, ...impact.changed];
          let callSites = 0;
          try {
            for (const name of names) {
              const found = await lsp.references(doc.project, name);
              // The definition's own line is a hit. One hit means nothing else
              // in the project writes the name, which is not worth stopping for.
              callSites += Math.max(0, found.length - 1);
            }
          } catch {
            // A references lookup that fails must not block a save. Better to
            // write the file than to refuse it over a question nobody asked.
            callSites = 0;
          }
          if (callSites > 0) {
            setImpactWarning({
              uri,
              label: doc.label,
              names,
              detail: describeImpact(impact, callSites),
            });
            return NOT_SAVED;
          }
        }
      }
      setImpactWarning(null);
      setSaving(true);
      beginSaving(uri);
      setNotice(null);
      // Capture the text being written: the user can keep typing during the
      // round trip, and baseText must become what the gateway actually stored.
      const source = doc.text;
      let outcome = NOT_SAVED;
      try {
        if (doc.kind === 'named-query') return await saveQueryDoc(doc, source);
        const result = await saveScriptContent({
          project: doc.project,
          path: doc.path,
          source,
          key: doc.scriptKey,
          baseSignature: doc.etag,
          csrfToken: session.csrfToken,
        });
        commitSaved(uri, source, result.signature);
        outcome = { landed: true };
        // The server does nothing with didSave today, but it is the notification
        // a future diagnostics pass will hang off, and sending it is free. Note
        // the LSP document URI is NOT this workspace `uri`: documents are keyed
        // `ignition://<project>/<path>` on the wire and `project::path` here.
        lsp.didSave(lspUri(doc.project, doc.path, doc.scriptKey));
        setNotice(unchecked
          ? { kind: 'error', text: `Saved ${doc.label} without a parse check: the language server did not `
              + 'answer for this text, so whether it parses is not known.' }
          : { kind: 'info', text: `Saved ${doc.label}.` });
        // ALWAYS re-read the tree, and always BEFORE this document leaves
        // `savingUris` — which is why it is awaited here rather than left to the
        // background poll.
        //
        // Two windows would otherwise show the pull affordance over the user's
        // own save. The first is the round trip, which `savingUris` covers. The
        // second is after it: the document now carries the signature the write
        // returned while the listing still holds the one from before, and
        // `isStale` compares for DIFFERENCE, so a listing that is merely behind
        // reads exactly like someone else's edit. There is no way to tell those
        // apart from two opaque signatures, so the fix is to not be in that
        // state: refresh, then stop suppressing.
        //
        // For a 'new' draft this is load-bearing for a second reason that
        // predates the staleness one — nothing in `tree` knows the resource
        // exists until now, so the row stays a click-to-create placeholder with
        // no signature for the settings strip or a later delete.
        try {
          setTree(await fetchScriptTree(project));
        } catch {
          /* the save itself succeeded; a stale tree is cosmetic, not lost work */
        }
      } catch (e: unknown) {
        // A query is two writes. With its SQL on the gateway, what was refused is the settings.
        const now = docsRef.current.find((d) => d.uri === uri);
        const sqlDone = doc.kind === 'named-query' && now?.origin !== 'new' && now?.baseText === source;
        const sqlSaved = sqlDone && (doc.origin === 'new' || doc.baseText !== source);
        outcome = {
          ...await settleRefusal(uri, sqlDone ? `the settings of ${doc.label}` : doc.label, e,
            sqlSaved ? `The SQL of ${doc.label} was saved. ` : ''),
          textSaved: sqlSaved,
        };
      } finally {
        setSaving(false);
        endSaving(uri);
      }
      return outcome;
    },
    [beginSaving, commitSaved, endSaving, lsp, project, readOnly,
      saveQueryDoc, saveTagDoc, session.csrfToken, settleRefusal]
  );

  /**
   * Sort/dedupe the open buffer's leading import block and offer suggestions
   * for names it reads but never binds.
   *
   * An ordinary edit, not a save: the result replaces `doc.text` through the
   * same `handleChange` a keystroke goes through, so Ctrl+Z undoes it and
   * nothing reaches the gateway. Mirrors the History dialog's own "load a
   * different body into this buffer" pattern rather than Save's — a locked,
   * inherited buffer can still be organised in the tab; it just cannot be
   * written back until it is overridden, exactly as typing into one already
   * behaves.
   */
  const organiseImportsDoc = useCallback(async () => {
    const doc = activeDoc;
    if (!doc || !isPythonDoc(doc)) return;
    setNotice(null);
    try {
      const result = await organiseImports(doc.project, doc.text, session.csrfToken);
      const changed = result.source !== doc.text;
      if (changed) {
        handleChange(doc.uri, result.source);
      }

      const parts: string[] = [];
      if (result.removed.length > 0) {
        parts.push(
          `Removed ${result.removed.length} unused import${result.removed.length === 1 ? '' : 's'}.`
        );
      }
      if (result.notes.length > 0) {
        parts.push(...result.notes);
      }
      if (parts.length > 0) {
        setNotice({ kind: 'info', text: parts.join(' ') });
      } else if (changed) {
        setNotice({ kind: 'info', text: 'Imports reorganised.' });
      } else {
        setNotice({ kind: 'info', text: 'Imports are already organised — nothing to change.' });
      }

      setImportSuggestions(
        result.suggestions.length > 0 ? { uri: doc.uri, items: result.suggestions } : null
      );
    } catch (e: unknown) {
      setNotice({ kind: 'error', text: `Could not organise imports: ${describe(e)}` });
    }
  }, [activeDoc, handleChange, session.csrfToken]);

  /** Removes one offer from the list — the whole bar goes once none are left. */
  const dropSuggestion = useCallback((statement: string) => {
    setImportSuggestions((current) => {
      if (!current) return current;
      const items = current.items.filter((s) => s.statement !== statement);
      return items.length > 0 ? { ...current, items } : null;
    });
  }, []);

  /**
   * Insert one suggested import at the top of the buffer's leading import
   * block — the first column-0 line that is already `import`/`from`, or line
   * 0 when the file has no leading block yet. A simple insertion, not a full
   * reorganise: the user can press "Organise imports" straight after to sort
   * and de-duplicate, and that button stays one click away because this one
   * does not try to be it.
   */
  const insertSuggestedImport = useCallback(
    (statement: string) => {
      if (!importSuggestions) return;
      const doc = docsRef.current.find((d) => d.uri === importSuggestions.uri);
      if (!doc) return;
      handleChange(doc.uri, insertImportAtTopOfBlock(doc.text, statement));
      dropSuggestion(statement);
    },
    [dropSuggestion, handleChange, importSuggestions]
  );

  const conflict = conflicts[0] ?? null;

  /** Take the gateway's side of what both changed. What only this tab changed was never in question. */
  const resolveReloadTheirs = useCallback(() => {
    if (!conflict) return;
    const { uri, theirs, ask } = conflict;
    takeCopy(uri, theirs, 'theirs', ask);
    dropConflict(uri);
    const doc = docsRef.current.find((d) => d.uri === uri);
    setNotice({
      kind: 'info',
      text: doc && hasUnsaved(doc, attrsRef.current[uri])
        ? 'Took the gateway\'s side where you had both changed the same thing. Your other changes are still '
          + 'here, not saved.'
        : 'Reloaded the gateway copy. Your edits were discarded.',
    });
    void fetchScriptTree(project).then(setTree).catch(() => {});
  }, [conflict, dropConflict, project, takeCopy]);

  /** Edit one query's settings. Same derivation as the buffer: no dirty flag. */
  const changeQuerySettings = useCallback((uri: string, settings: NamedQuerySettings) => {
    updateDocs((current) => current.map((d) => (d.uri === uri ? { ...d, settings } : d)));
  }, [updateDocs]);

  /** Write this tab's side of what both changed, over the gateway's — and only that, and what was unsaved. */
  const resolveKeepMine = useCallback(async () => {
    if (!conflict) return;
    const { uri, theirs, ask } = conflict;
    const asked = docsRef.current.find((d) => d.uri === uri);
    if (!asked) {
      dropConflict(uri);
      return;
    }
    const settled = await inTurn([tabId(asked)], async () => {
      const doc = docsRef.current.find((d) => d.uri === uri);
      if (!doc) return false;
      try {
        // Re-read rather than reusing the copy the dialog opened with: the gateway may have been written
        // again while the user read the diff. What they have not seen, they have not agreed to overwrite.
        const current = await readCurrent(doc);
        const question = (copy: Current) => {
          const { textConflict, settings } = compareTab(doc, copy, ask);
          return canonical([textConflict ? comparable(doc, copy.text) : null, settings]);
        };
        if (compareTab(doc, current, ask).undecided && question(current) !== question(theirs)) {
          askAbout(uri, current, ask);
          setNotice({
            kind: 'error',
            text: 'The gateway copy changed again while this dialog was open. Review the new diff.',
          });
          return false;
        }
        // The tab is now based on that copy, so what differs from it is exactly what is to be written, and
        // any later save (a parse or call-site bar's "Save anyway") carries the current signature instead
        // of reopening this dialog.
        takeCopy(uri, current, 'mine', ask);
        dropConflict(uri);
        return true;
      } catch (e: unknown) {
        if (!(e instanceof ApiError && e.isGone)) {
          setNotice({ kind: 'error', text: `Could not overwrite: ${describe(e)}` });
          return false;
        }
        dropConflict(uri);
        return (await settleRefusal(uri, doc.label, e)).again === true;
      }
    });
    if (settled) await saveAllRef.current(uri);
  }, [askAbout, compareTab, conflict, dropConflict, inTurn, readCurrent, settleRefusal, takeCopy]);

  const changeAttribute = useCallback((uri: string, name: string, value: AttributeValue) => {
    updateAttrs((current) => {
      const state = current[uri];
      if (!state) return current;
      return { ...current, [uri]: { ...state, attributes: { ...state.attributes, [name]: value } } };
    });
  }, [updateAttrs]);

  /** Writes a script's settings, against the signature the document carries. */
  const saveAttributesNow = useCallback(
    async (uri: string): Promise<SaveOutcome> => {
      const doc = docsRef.current.find((d) => d.uri === uri);
      const state = attrsRef.current[uri];
      // Same rule as the body. The attributes route refuses an inherited
      // resource outright ("cannot write attributes on an inherited resource
      // without first overriding it"), so sending one is a guaranteed 4xx the
      // user reads as a bug in this IDE.
      if (!doc || !state || readOnly || isReadOnlyDoc(doc)) return NOT_SAVED;
      setSavingAttrs(true);
      setNotice(null);
      let outcome = NOT_SAVED;
      try {
        const result = await saveScriptAttributes({
          project: doc.project,
          path: doc.path,
          attributes: state.attributes,
          // The resource signature is one value covering body AND attributes, so
          // an attribute write uses the document's ETag and updates it in turn.
          baseSignature: doc.etag,
          csrfToken: session.csrfToken,
        });
        outcome = { landed: true };
        updateDocs((all) => all.map((d) => (d.uri === uri ? { ...d, etag: result.signature ?? d.etag } : d)));
        // Keep whatever the form holds NOW and move only its baseline: a setting changed while the
        // save was in flight must stay in the form, and show as unsaved, not be put back.
        updateAttrs((all) => ({ ...all, [uri]: { ...(all[uri] ?? state), base: state.attributes } }));
        setNotice({ kind: 'info', text: `Saved the settings of ${doc.label}.` });
        // The tree shows some of these (the Disabled badge) and the listing's signature has moved:
        // re-read it now rather than waiting for the background poll to notice our own write.
        try {
          setTree(await fetchScriptTree(project));
        } catch {
          /* cosmetic: the settings were written */
        }
      } catch (e: unknown) {
        outcome = await settleRefusal(uri, `the settings of ${doc.label}`, e);
      } finally {
        setSavingAttrs(false);
      }
      return outcome;
    },
    [project, readOnly, session.csrfToken, settleRefusal, updateAttrs, updateDocs]
  );

  const activeAttrs = activeUri ? attrs[activeUri] : undefined;
  /** The active tab when it holds a named query; null for a script or none. */
  const activeQueryDoc = activeDoc?.kind === 'named-query' ? activeDoc : null;
  /** The active tab when it holds a tag. */
  const activeTagDoc = activeDoc?.kind === 'tag' ? activeDoc : null;
  /**
   * Documents the language server actually holds.
   *
   * The Problems panel and the outline are both Python-only: a query's buffer is
   * SQL, the server is a Jython server, and asking it about either would answer
   * with a syntax error per line. Filtering here rather than inside each panel
   * keeps the reason in one place.
   */
  const scriptDocs = useMemo(() => docs.filter((d) => d.kind === 'script'), [docs]);
  // The tree entry behind the open tab, for its resource type. Looked up rather
  // than stored on the doc: the tree is re-read after every create and delete,
  // and a copy on the doc would go stale the first time that happened.
  /**
   * Web Dev endpoints, from the SAME listing as the scripts.
   *
   * They arrive together because the tree endpoint filters on "is this a script
   * resource this IDE edits", and Web Dev now is one. Splitting them client-side
   * costs a filter and saves a second round trip and a second cache to
   * invalidate after every create and delete.
   */
  const webDevEndpoints = useMemo(
    () => (tree?.scripts ?? []).filter((entry) => entry.typeId === 'resources'),
    [tree]
  );

  /** Create one more handler script on an existing endpoint. */
  const addWebDevMethod = useCallback(
    async (entry: ScriptEntry, method: string) => {
      const stub = WEBDEV_STUBS[method] ?? 'def ' + method + '(request, session):\n\t';
      try {
        await saveScriptContent({
          project,
          path: entry.path,
          key: `${method}.py`,
          source: stub,
          baseSignature: entry.signature,
          csrfToken: session.csrfToken,
        });
        const refreshed = await fetchScriptTree(project);
        setTree(refreshed);
        const updated = refreshed.scripts.find((e) => e.path === entry.path);
        if (updated) {
          // A tab still holding this method's text from before the endpoint was there is based on the stub now,
          // so its next save goes over that and nothing else.
          const kept = docUri(project, entry.path, `${method}.py`);
          updateDocs((all) => all.map((d) => (d.uri === kept && d.origin === 'new'
            ? { ...d, origin: updated.origin, etag: updated.signature, baseText: stub } : d)));
          await openScript({ ...updated, scriptKey: `${method}.py` });
        }
      } catch (e) {
        setNotice({ kind: 'error', text: describe(e) });
      }
    },
    [openScript, project, session.csrfToken, updateDocs]
  );

  const activeEntry = useMemo(
    () => tree?.scripts.find((entry) => entry.path === activeDoc?.path),
    [tree, activeDoc]
  );
  /**
   * Which project the open document actually comes from.
   *
   * Looked up in whichever listing owns it: a query is not in `tree.scripts`,
   * and reading the owner from there would name "a parent project" for a
   * resource whose parent this workspace knows perfectly well.
   */
  const activeOwner = activeDoc?.kind === 'named-query'
    ? queries?.queries.find((entry) => entry.path === activeDoc.path)?.owner
    : activeEntry?.owner;
  /**
   * The inheritance state, as one line for the settings row.
   *
   * The Designer says this with a `(Read-Only)` suffix on the editor header and
   * puts the remedy in a context menu you have to know is there. Said here
   * instead: the state, where the script actually comes from, and the one
   * button that changes it — but on a row that already exists, not a new one.
   */
  const activeListed = activeDoc?.kind === 'named-query'
    ? queries?.queries.find((entry) => entry.path === activeDoc.path) : activeEntry;
  const activeRefused = overrideRefused(activeListed);
  const inheritanceNotice = activeDoc && activeRefused && !activeLocked ? (
    // Overridden here, before the parent stopped allowing it: the gateway goes on using the parent's copy.
    <span className="inherited-note" role="status">
      <span className="inherited-note-text" title={activeRefused}>
        Cannot be saved — the gateway uses the copy from <strong>{activeOwner}</strong>, which does not allow it to
        be overridden
      </span>
    </span>
  ) : activeDoc && activeLocked ? (
    <span className="inherited-note" role="status">
      <span className="inherited-note-text" title={activeRefused ?? undefined}>
        Read-only — inherited from <strong>{activeOwner ?? 'a parent project'}</strong>
        {activeRefused && ', which does not allow it to be overridden'}
      </span>
      {!readOnly && !activeRefused && (
        <button
          type="button"
          className="inherited-note-action"
          onClick={() => overrideDoc(activeDoc.uri)}
        >
          Override in {project}
        </button>
      )}
    </span>
  ) : activeDoc?.overridden && activeDoc.origin === 'inherited' ? (
    // Overridden but not yet saved. The local copy does not exist on the
    // gateway until the save, so saying "overridden" alone would claim a
    // resource that is not there.
    <span className="inherited-note is-override" role="status">
      <span className="inherited-note-text">
        Overriding <strong>{activeOwner ?? 'the parent'}</strong>&rsquo;s copy — the local
        copy is created when you save
      </span>
    </span>
  ) : undefined;

  /**
   * The one Save: the document, then its settings, in that order, as Ctrl+S, the toolbar button and
   * the "…" menu all mean it. The settings go against the signature the body write left on the document
   * (one signature covers both), and are not sent at all if the body write did not land: a conflict, a
   * parse-error question or a call-site warning has stopped it, and the settings must not outrun it.
   * The pair takes one turn in the tab's queue. True when nothing it set out to write is left unsaved.
   *
   * A refusal the tab has been put right after — merged, or moved to where the script now is — is sent
   * once more in the same turn. Once: a resource that keeps changing is for the user to look at.
   */
  const saveAll = useCallback((at: string, force = false): Promise<boolean> => {
    const asked = docAt(at);
    if (!asked) return Promise.resolve(false);
    // The tab, not the uri: a rename queued ahead of this moves it.
    const tab = tabId(asked);
    return inTurn([tab], async () => {
      const taken: string[] = [];
      let settingsOnly = true;
      let textSaved = false;
      for (let attempt = 1; ; attempt += 1) {
        const doc = docInTab(tab);
        if (!doc) return false;
        const textUnsaved = doc.origin === 'new' || doc.text !== doc.baseText;
        if (textUnsaved) settingsOnly = false;
        const settings = settingsDirty(attrsRef.current[doc.uri]);
        // This save's own result: it can be queued behind another, whose landing says nothing about it.
        let outcome: SaveOutcome = settings && !isDirty(doc) ? { landed: true } : await saveDocNow(doc.uri, force);
        if (textUnsaved && (outcome.landed || outcome.textSaved)) textSaved = true;
        if (settings && outcome.landed) outcome = await saveAttributesNow(doc.uri);
        taken.push(...(outcome.taken ?? []));

        const now = docInTab(tab);
        if (!now) return outcome.landed;
        const merged = taken.length > 0 ? ` Also taken from the gateway: ${listChanged(taken)}.` : '';
        if (outcome.landed) {
          dropConflict(now.uri);
          saveLanded(now.uri);
          setGone((current) => (current?.uri === now.uri ? null : current));
          if (merged) {
            setNotice((current) => ({
              kind: current?.kind ?? 'info', text: `${current?.text ?? `Saved ${now.label}.`}${merged}`, stays: true,
            }));
          }
          return true;
        }
        if (!outcome.again) return false;
        if (!hasUnsaved(now, attrsRef.current[now.uri])) {
          setNotice({
            kind: 'info',
            text: `${now.label} is as the gateway has it: nothing of yours was left to save.${merged}`,
            stays: merged !== '',
          });
          return true;
        }
        if (attempt === 2) {
          const what = textSaved ? `The text of ${now.label} was saved, but its settings were not`
            : settingsOnly ? `The settings of ${now.label} were not saved` : `${now.label} was not saved`;
          setNotice({
            kind: 'error',
            text: `${what}: it changed on the gateway again while it was being saved. `
              + `Your changes are still here. Save again.${merged}`,
          });
          return false;
        }
      }
    });
  }, [docAt, docInTab, dropConflict, inTurn, saveAttributesNow, saveDocNow, saveLanded]);
  const saveAllRef = useRef(saveAll);
  saveAllRef.current = saveAll;

  /** Write a tab whose resource is gone as a new one: asked for, so it carries no signature. */
  const recreate = useCallback((uri: string) => {
    setGone(null);
    updateDocs((all) => all.map((d) => (d.uri === uri
      ? { ...d, origin: 'new', etag: '', baseText: '', ...(d.baseSettings ? { baseSettings: undefined } : {}) }
      : d)));
    updateAttrs((all) => (all[uri] ? { ...all, [uri]: { ...all[uri], base: {} } } : all));
    void saveAll(uri);
  }, [saveAll, updateAttrs, updateDocs]);

  const conflictDoc = conflict ? docs.find((d) => d.uri === conflict.uri) : undefined;
  const conflictFound = conflict && conflictDoc
    ? compare(conflictDoc, attrs[conflict.uri], conflict.theirs, conflict.ask) : null;
  const activeUnpulled = activeUri ? unpulled.get(activeUri) : undefined;
  /** The tabs the session banner is about, by name. One closed or undone since is nobody's unsaved work. */
  const refusedLabels = (signedOut?.uris ?? [])
    .flatMap((uri) => docs.filter((d) => d.uri === uri && hasUnsaved(d, attrs[uri])).map((d) => d.label));

  // ---- create ----------------------------------------------------------

  const doCreate = useCallback(
    async (name: string, template?: string) => {
      const typeId = creating ?? 'script-python';
      setCreateBusy(true);
      setCreateError(null);
      // Web Dev lives under a DIFFERENT module id, so the path cannot be built
      // from the type alone. Getting this wrong creates `ignition/resources/x`,
      // which the platform accepts as a resource nothing will ever serve.
      const moduleId = typeId === 'resources' ? 'com.inductiveautomation.webdev' : 'ignition';
      const path = `${moduleId}/${typeId}/${name}`;
      try {
        await createScript({
          project,
          path,
          // A chosen template wins; without one it is the measured stub, which
          // for a library script is the empty file the Designer writes.
          source: template ?? handlerStub(typeId),
          csrfToken: session.csrfToken,
        });
        setCreating(null);
        // Re-read the tree rather than splicing the new entry in: the server
        // decides the signature and the data key, and inventing either here
        // would give the first save a base it never agreed to.
        const refreshed = await fetchScriptTree(project);
        setTree(refreshed);
        const entry = refreshed.scripts.find((candidate) => candidate.path === path);
        if (entry) {
          await openScript(entry);
        }
        setNotice({ kind: 'info', text: `Created ${name}.` });
      } catch (e) {
        setCreateError(describe(e));
      } finally {
        setCreateBusy(false);
      }
    },
    [creating, openScript, project, session.csrfToken]
  );

  // ---- delete ----------------------------------------------------------

  const doDelete = useCallback(async () => {
    const entry = pendingDelete;
    if (!entry) return;
    setDeleteBusy(true);
    try {
      await deleteScript({
        project,
        path: entry.path,
        baseSignature: entry.signature,
        csrfToken: session.csrfToken,
      });
      setPendingDelete(null);
      // Close the tab too — leaving an editor open on a resource that no longer
      // exists means the next Ctrl+S recreates it, silently undoing the delete.
      // Close every tab on this resource, not just one: a Web Dev endpoint has
      // up to eight, and leaving the others open means the next Ctrl+S recreates
      // the resource we just deleted.
      closeDeletedDocs((doc) => doc.project === project && doc.path === entry.path);
      setTree(await fetchScriptTree(project));
      setNotice({ kind: 'info', text: `Deleted ${entry.name || entry.typeLabel}.` });
    } catch (e) {
      const message =
        e instanceof ApiError && e.isConflict
          ? 'That script changed on the gateway since this list was loaded. '
            + 'Nothing was deleted — reopen it to see the current version.'
          : describe(e);
      setNotice({ kind: 'error', text: message });
      setPendingDelete(null);
    } finally {
      setDeleteBusy(false);
    }
  }, [closeDeletedDocs, pendingDelete, project, session.csrfToken]);

  // ---- named queries: create, rename, delete ---------------------------

  const doCreateQuery = useCallback(
    async (name: string) => {
      setQueryDialogBusy(true);
      setQueryDialogError(null);
      // The name IS the path: these routes take the query's path inside the
      // project, with no `ignition/named-query/` prefix.
      const path = name;
      try {
        // Created with empty SQL and the SERVER's own measured defaults — type
        // Query, enabled, maxReturnSize 100, cacheAmount 1 — rather than a
        // settings body invented here. The Settings tab is where they are then
        // chosen, and a create that named a type would be this client guessing
        // at a value the platform already has an answer for.
        await createNamedQuery({ project, path, csrfToken: session.csrfToken });
        setCreatingQuery(false);
        // Re-read rather than splicing the new entry in: the server decides the
        // signature, and inventing one would give the first save a base it
        // never agreed to.
        const refreshed = await fetchNamedQueries(project);
        setQueries(refreshed);
        const entry = refreshed.queries.find((candidate) => candidate.path === path);
        if (entry) {
          await openQuery(entry);
        }
        setNotice({ kind: 'info', text: `Created ${name}.` });
      } catch (e) {
        setQueryDialogError(describe(e));
      } finally {
        setQueryDialogBusy(false);
      }
    },
    [openQuery, project, session.csrfToken]
  );

  /** The question whether an inherited resource may be overridden, with what to do on a yes. */
  const [overriding, setOverriding] = useState<{ items: InheritedName[]; go: () => void } | null>(null);
  /**
   * Put a rename's refusal to the user when it is that question: true if it was. `again` sends the same rename
   * with the paths they confirmed. A cancel sends nothing, and the rename dialog is still there underneath.
   */
  const askToOverride = useCallback((
    e: unknown, again: (paths: string[]) => void, named: (path: string) => string = (path) => path
  ): boolean => {
    const items = e instanceof ApiError ? e.refusal.overrides ?? [] : [];
    if (items.length === 0) return false;
    setOverriding({
      items: items.map((item) => ({ ...item, name: named(item.path) })),
      go: () => again(items.map((item) => item.path)),
    });
    return true;
  }, []);

  /** Finish a rename that landed. Failing to re-read the list afterwards does not make it "could not". */
  const sayMoved = useCallback(async (done: string, left: string, refresh: () => Promise<void>) => {
    try {
      await refresh();
      setNotice({ kind: left ? 'error' : 'info', text: `${done}.${left}` });
    } catch (e: unknown) {
      setNotice({ kind: 'error', text: `${done}, but the list could not be refreshed: ${describe(e)}.${left}` });
    }
  }, []);

  const doRenameQuery = useCallback(
    async (name: string, override?: string[]) => {
      const entry = renamingQuery;
      if (!entry) return;
      setQueryDialogBusy(true);
      setQueryDialogError(null);
      const newPath = name;
      const listed = queries?.queries.find((candidate) => candidate.path === entry.path) ?? entry;
      try {
        // The tab follows the query, unsaved work and all.
        const { left } = await runMove(
          { kind: 'named-query', project, from: entry.path, to: newPath },
          // A QUERY carries its precondition: the move destroys the old path,
          // so a caller who has not read it must not move one that changed
          // underneath them.
          listed.signature,
          (baseSignature) => renameNamedQuery({
            project, path: entry.path, newPath, baseSignature, override, csrfToken: session.csrfToken,
          })
        );
        setRenamingQuery(null);
        await sayMoved(`Renamed to ${name}`, left, async () => {
          const refreshed = await fetchNamedQueries(project);
          setQueries(refreshed);
          const moved = refreshed.queries.find((candidate) => candidate.path === newPath);
          if (moved) await openQuery(moved);
        });
      } catch (e) {
        if (!askToOverride(e, (paths) => void doRenameQueryRef.current(name, paths))) setQueryDialogError(describe(e));
      } finally {
        setQueryDialogBusy(false);
      }
    },
    [askToOverride, openQuery, project, queries, renamingQuery, runMove, sayMoved, session.csrfToken]
  );
  const doRenameQueryRef = useRef(doRenameQuery);
  doRenameQueryRef.current = doRenameQuery;

  /**
   * Move a folder, and every query the project owns under it.
   *
   * No precondition unless the gateway holds a folder RESOURCE for it: a folder
   * is usually implied by the paths beneath it, and there is no signature to
   * assert for something that is not a resource. The server moves the children
   * with it, so this re-lists rather than trying to track where each one went.
   */
  const doRenameFolder = useCallback(
    async (name: string, override?: string[]) => {
      const target = renamingFolder;
      if (!target) return;
      setQueryDialogBusy(true);
      setQueryDialogError(null);
      try {
        // Every tab under the folder follows its query, unsaved work and all. A tab on an inherited query
        // stays: the parent's copy did not move.
        const { left } = await runMove(
          { kind: 'named-query', project, from: target.folder, to: name, folder: true },
          target.entry?.signature,
          (baseSignature) => renameNamedQuery({
            project, path: target.folder, newPath: name, baseSignature, override, csrfToken: session.csrfToken,
          })
        );
        setRenamingFolder(null);
        await sayMoved(`Moved ${target.folder} to ${name}`, left,
          async () => setQueries(await fetchNamedQueries(project)));
      } catch (e) {
        if (!askToOverride(e, (paths) => void doRenameFolderRef.current(name, paths))) setQueryDialogError(describe(e));
      } finally {
        setQueryDialogBusy(false);
      }
    },
    [askToOverride, project, renamingFolder, runMove, sayMoved, session.csrfToken]
  );
  const doRenameFolderRef = useRef(doRenameFolder);
  doRenameFolderRef.current = doRenameFolder;

  const doDeleteQuery = useCallback(async () => {
    const entry = pendingQueryDelete;
    if (!entry) return;
    setDeleteBusy(true);
    try {
      await deleteNamedQuery({
        project,
        path: entry.path,
        baseSignature: entry.signature,
        csrfToken: session.csrfToken,
      });
      setPendingQueryDelete(null);
      // Close the tab too — an editor left open on a resource that no longer
      // exists means the next Ctrl+S recreates it, silently undoing the delete.
      closeDeletedDocs((doc) => doc.project === project && doc.path === entry.path);
      await refreshQueries();
      setNotice({ kind: 'info', text: `Deleted ${entry.name}.` });
    } catch (e) {
      const message =
        e instanceof ApiError && e.isConflict
          ? 'That query changed on the gateway since this list was loaded. '
            + 'Nothing was deleted — reopen it to see the current version.'
          : describe(e);
      setNotice({ kind: 'error', text: message });
      setPendingQueryDelete(null);
    } finally {
      setDeleteBusy(false);
    }
  }, [closeDeletedDocs, pendingQueryDelete, project, refreshQueries, session.csrfToken]);

  // ---- navigation ------------------------------------------------------

  /**
   * Move the caret to a zero-based line — in the active editor, or in the
   * document named by `uri`.
   *
   * The editor owns its CodeMirror views, so the jump is published as a DOM
   * event rather than plumbed through five components. `uri` is the WORKSPACE
   * document key, and passing one matters for every cross-file jump: the tab is
   * opened by React state, so the view may not exist yet when this runs. The
   * editor holds a reveal it cannot apply and applies it when the view appears
   * (see CodeEditor's pending-reveal effect), which is why nothing here waits or
   * retries.
   */
  const jumpToLine = useCallback((line: number, character: number, uri?: string) => {
    window.dispatchEvent(
      new CustomEvent('scriptide:reveal', { detail: { line, character, uri } })
    );
  }, []);

  /**
   * Open the place a language-server result points at.
   *
   * This is the join the server has been waiting for since P4: go-to-definition,
   * quick-open, search and references all answer with an `ignition://…` URI, and
   * nothing turned one back into an open tab before 1.6.0.
   *
   * Three answers, all of them real:
   *
   * - **A script this tree has** — open it and reveal the line.
   * - **A script it does not** — the AST index covers INHERITED library modules,
   *   and the definition of a helper can legitimately live in a parent project's
   *   module that the tree is not listing. Say which module, rather than opening
   *   the wrong file or doing nothing.
   * - **Another project entirely** — refuse, and say so. Switching the project
   *   selector under someone mid-edit is not a navigation.
   */
  const openLocation = useCallback(
    async (uri: string, line: number, character: number) => {
      const location = parseLocationUri(uri);
      if (!location) {
        setNotice({ kind: 'error', text: `Cannot open ${uri} — not a script on this gateway.` });
        return;
      }
      if (location.project !== project) {
        setNotice({
          kind: 'info',
          text: `That result is in project "${location.project}". Switch to it to open the file.`,
        });
        return;
      }
      // A named query addresses itself with the same `ignition://` scheme and
      // is resolved against its OWN listing — the script tree does not carry
      // one, so falling through would report a query as "not in this project's
      // script list", which is true and useless.
      //
      // BOTH path forms are accepted. The routes and the listing use the path
      // inside the project (`Orders/Totals`); a caller holding a resource-shaped
      // `ignition/named-query/Orders/Totals` — an older link, an LSP location —
      // means the same query, and refusing it would be pedantry with a dead
      // link on the end of it.
      const queryPath = stripResourcePrefix(location.path);
      const query = (queries?.queries ?? []).find(
        (candidate) => !candidate.isFolder && candidate.path === queryPath
      );
      if (query) {
        await openQuery(query);
        jumpToLine(line, character, docUri(project, query.path, QUERY_DATA_KEY));
        return;
      }
      if (isNamedQueryResourcePath(location.path)) {
        setNotice({
          kind: 'info',
          text: `${queryPath} is not a named query in this project.`,
        });
        return;
      }
      const entry = entryForLocation(tree?.scripts ?? [], location);
      if (!entry) {
        setNotice({
          kind: 'info',
          text: `${location.path} is indexed on the gateway but is not in this project's `
            + 'script list — it is most likely inherited from a parent project. '
            + 'Open it there to edit it.',
        });
        return;
      }
      await openScript(entry);
      jumpToLine(line, character, docUri(project, entry.path, entry.scriptKey));
    },
    [jumpToLine, openQuery, openScript, project, queries, tree]
  );

  /**
   * Replace across the project, from the Search view.
   *
   * The orchestration lives here rather than in `SearchPanel` because this is
   * where every other write lives: the CSRF token, the tree that says which
   * scripts are inherited, and the open documents that say which have unsaved
   * changes are all state of this component. The panel decides nothing — it
   * hands over the URIs it is showing and renders the report.
   *
   * Each file is written through the ORDINARY save route, with the If-Match
   * from its own read. Nothing here is a bulk path with its own rules: a
   * replace obeys inheritance, CSRF, byte fidelity and optimistic concurrency
   * because it is the same write, done several times.
   */
  const replaceAcrossProject = useCallback(
    async (
      uris: string[],
      term: string,
      replacement: string,
      caseSensitive: boolean
    ): Promise<ReplaceReport> => {
      const targets: ReplaceTarget[] = [];
      for (const uri of uris) {
        const location = parseLocationUri(uri);
        if (!location || location.project !== project) continue;
        const label = labelForLocation({ uri });

        // A named query's SQL is searched (1.16.0) and cannot be written through
        // the script route — it has its own, with settings against the same
        // signature. Skipping it LOUDLY rather than dropping it: a replace that
        // silently ignored half its own results would be the worst kind of
        // half-feature.
        if (isNamedQueryResourcePath(location.path)) {
          targets.push({
            uri, project, path: location.path, label, skip: 'named-query',
          });
          continue;
        }

        // Resolved from the URI, not from the script tree. The tree does not list
        // Web Dev endpoints at all — they have their own view — so a tree lookup
        // dropped every Web Dev hit without a word. The tree is still consulted,
        // but only for what it alone knows: whether a resource is inherited.
        const entry = entryForLocation(tree?.scripts ?? [], location);
        const path = entry?.path ?? location.path;
        const scriptKey = entry?.scriptKey ?? location.scriptKey;
        const key = docUri(project, path, scriptKey);
        const open = docs.find((doc) => doc.uri === key);
        targets.push({
          uri,
          project,
          path,
          key: scriptKey,
          label,
          skip:
            entry?.origin === 'inherited'
              ? overrideRefused(entry) ? 'locked' : 'read-only'
              : open && open.text !== open.baseText
                ? 'unsaved-changes'
                : undefined,
        });
      }
      const report = await runReplaceAll(targets, term, replacement, caseSensitive, {
        read: (target) => readScriptContent(target.project, target.path, target.key),
        write: (target, source, baseSignature) =>
          saveScriptContent({
            project: target.project,
            path: target.path,
            source,
            key: target.key,
            baseSignature,
            csrfToken: session.csrfToken,
          }),
      });
      if (report.wrote) {
        // Every open tab of a changed file now holds the OLD text against a
        // signature that has moved. The 20 s watch would find that on its own
        // within the minute; nudging it means the pull bar appears while the
        // user is still looking at the report that caused it.
        setWatchNonce((n) => n + 1);
        setNotice({ kind: 'info', text: summariseReplace(report) });
      }
      return report;
    },
    [docs, project, session.csrfToken, tree]
  );

  /**
   * Rename the active script, then OFFER to update its call sites.
   *
   * Two writes, never one: the move is a single resource push, and updating
   * imports is the ordinary project-wide replace with its preview, its skipping
   * of inherited and dirty documents, and its per-file report. A rename that
   * silently rewrote every file that mentioned the old name would be a bulk
   * write with none of those guards behind a button that says "Rename".
   */
  const doRename = useCallback(
    async (entry: ScriptEntry, newName: string, updateCallSites: boolean, override?: string[]) => {
      const parts = entry.path.split('/');
      parts[parts.length - 1] = newName;
      const newPath = parts.join('/');
      const oldModule = moduleNameFor(entry.path);
      setRenameBusy(true);
      try {
        // The rename moves what the gateway holds, not what an open tab has unsaved: the tab follows the
        // script to its new path, still unsaved if it was.
        const listed = tree?.scripts.find((candidate) => candidate.path === entry.path) ?? entry;
        const { result, left } = await runMove(
          { kind: 'script', project, from: entry.path, to: newPath },
          listed.signature,
          (baseSignature) => renameScript({
            project, path: entry.path, newPath, baseSignature: baseSignature ?? '', override,
            csrfToken: session.csrfToken,
          })
        );
        setRenaming(null);
        await sayMoved(`Renamed to ${newName}`, left,
          async () => setTree(await fetchScriptTree(project)));

        // Without an answer to read it from, the module name follows from the path.
        const newModule = result ? result.newModule : moduleNameFor(newPath);
        if (updateCallSites && oldModule && newModule) {
          // Straight into the Search view with the old name in the box: the user
          // sees every call site and confirms the replace, exactly as if they
          // had searched for it themselves.
          setView('search');
          setReferencesRequest(null);
          setPendingReplace({ from: oldModule, to: newModule });
        }
      } catch (e: unknown) {
        if (!askToOverride(e, (paths) => void doRenameRef.current(entry, newName, updateCallSites, paths),
          displayName)) {
          setNotice({ kind: 'error', text: `Could not rename: ${describe(e)}` });
        }
      } finally {
        setRenameBusy(false);
      }
    },
    [askToOverride, project, runMove, sayMoved, session.csrfToken, tree]
  );
  const doRenameRef = useRef(doRename);
  doRenameRef.current = doRename;

  /**
   * A references request, raised from the editor's Shift+F12.
   *
   * The nonce is what makes a second Shift+F12 on the same identifier re-run the
   * search: the name alone compares equal and the panel would ignore it.
   */
  const [referencesRequest, setReferencesRequest] =
    useState<{ name: string; nonce: number } | null>(null);

  /** Ctrl+P / Ctrl+T. Null when closed; the string is the palette's initial query. */
  const [quickOpen, setQuickOpen] = useState<string | null>(null);

  /** True while the local-history dialog is open for the ACTIVE document. */
  const [historyOpen, setHistoryOpen] = useState(false);

  /** True while the parent-comparison dialog is open for the ACTIVE document. */
  const [parentDiffOpen, setParentDiffOpen] = useState(false);

  /**
   * A replace the Search view should offer, set by a rename.
   *
   * The rename does not perform it — it hands the two names over and the user
   * confirms in the panel, seeing every file first.
   */
  const [pendingReplace, setPendingReplace] =
    useState<{ from: string; to: string } | null>(null);

  /** The tree entry being renamed, or null. */
  const [renaming, setRenaming] = useState<ScriptEntry | null>(null);
  const [renameBusy, setRenameBusy] = useState(false);

  // A history dialog belongs to the document it was opened on. Switching tabs
  // with it open would leave it showing one file's versions above another
  // file's editor, and "Load into editor" would then put the wrong text in.
  useEffect(() => {
    setHistoryOpen(false);
    setParentDiffOpen(false);
  }, [activeUri]);

  useEffect(() => {
    function onOpenLocationEvent(event: Event) {
      const detail = (event as CustomEvent<OpenLocationDetail>).detail;
      if (detail) void openLocation(detail.uri, detail.line, detail.character);
    }
    function onFindReferences(event: Event) {
      const detail = (event as CustomEvent<FindReferencesDetail>).detail;
      if (!detail?.name) return;
      // Show the results before they arrive: the panel renders its own busy
      // state, and a keystroke that appears to do nothing for a second reads as
      // a keystroke that did nothing.
      setView('search');
      setRailOpen(true);
      setReferencesRequest({ name: detail.name, nonce: Date.now() });
    }
    window.addEventListener(OPEN_LOCATION_EVENT, onOpenLocationEvent);
    window.addEventListener(FIND_REFERENCES_EVENT, onFindReferences);
    return () => {
      window.removeEventListener(OPEN_LOCATION_EVENT, onOpenLocationEvent);
      window.removeEventListener(FIND_REFERENCES_EVENT, onFindReferences);
    };
  }, [openLocation]);

  /**
   * The three navigation shortcuts that are not the editor's.
   *
   * Bound on the window rather than in CodeMirror because they must work from
   * the tree, the console and the search box as well as from a buffer — and
   * because with no script open there is no CodeMirror view to have bound them.
   *
   * Ctrl+P and Ctrl+T are both browser bindings (print, new tab), so both
   * preventDefault. Ctrl+T is refused by Chrome and cannot be intercepted at
   * all, which is exactly why `#` in the Ctrl+P palette does the same job: the
   * shortcut is a convenience, the prefix is the guarantee.
   */
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === 'p' && !event.shiftKey) {
        event.preventDefault();
        setQuickOpen('');
      } else if (key === 't' && !event.shiftKey) {
        event.preventDefault();
        setQuickOpen('#');
      } else if (key === 'f' && event.shiftKey) {
        event.preventDefault();
        setView('search');
        setRailOpen(true);
      } else if (key === 's' && !event.shiftKey) {
        // Where no editor took it (a tag's form, a query's settings): the browser's own "save page"
        // must not open, and this saves the document in front instead.
        // Read BEFORE preventDefault: an editor that took the key has already prevented it, and
        // this must not save a second time; calling preventDefault first made the test always true.
        const takenByAnEditor = event.defaultPrevented;
        event.preventDefault();
        const uri = paneStateRef.current.activeUri;
        if (uri && !takenByAnEditor) void saveAllRef.current(uri);
      } else if (key === 'b' && !event.shiftKey) {
        // VS Code's side bar toggle.
        event.preventDefault();
        setRailOpen((open) => !open);
      } else if (key === 'j' && !event.shiftKey) {
        // VS Code's panel toggle.
        event.preventDefault();
        setPanelOpen((open) => !open);
      } else if (event.key === '`' && !event.shiftKey) {
        // The terminal, started on first use like the panel tab does, never on
        // page load: opening the IDE must not start a shell on the gateway.
        event.preventDefault();
        setTerminalStarted(true);
        setPanelTab('terminal');
        setPanelOpen(true);
      } else if (key === '\\') {
        // VS Code's split binding, and it toggles: pressing it again on the
        // document you just moved brings it back. Nothing in the browser claims
        // Ctrl+\, so the preventDefault is only for a host that might.
        event.preventDefault();
        const focused = paneStateRef.current.activeUri;
        if (focused) moveToOtherPane(focused);
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [moveToOtherPane]);

  /**
   * Activity-bar click on a side-bar view.
   *
   * Clicking the ACTIVE view collapses the side bar; clicking any other opens it
   * on that view. That is VS Code's behaviour, and it is the only way one strip
   * both switches views and toggles the panel it sits beside.
   */
  const selectView = useCallback((next: ViewId) => {
    setView((current) => {
      if (current === next) {
        setRailOpen((open) => !open);
        return current;
      }
      setRailOpen(true);
      return next;
    });
  }, []);

  /** Open the panel on a given tab, without the toggle-off behaviour. */
  const showPanel = useCallback((tab: PanelId) => {
    if (tab === 'terminal') setTerminalStarted(true);
    setPanelTab(tab);
    setPanelOpen(true);
  }, []);

  const layout: LayoutState = {
    sideBar: railOpen,
    panel: panelOpen,
    secondary: outlineVisible(outlineOpen, activeDoc),
  };
  // The stored preference (outlineOpen) is untouched; only the toggle's view of it changes.
  const secondaryUnavailable =
    activeDoc !== null && activeDoc.kind !== 'script'
      ? 'the outline only shows for scripts'
      : undefined;

  const toggleRegion = useCallback((region: keyof LayoutState) => {
    if (region === 'sideBar') setRailOpen((open) => !open);
    else if (region === 'panel') setPanelOpen((open) => !open);
    else setOutlineOpen((open) => !open);
  }, []);

  const resetLayout = useCallback(() => {
    setRailOpen(true);
    setOutlineOpen(true);
    setPanelOpen(false);
    setPanelMaximised(false);
    setRailWidth(260);
    setOutlineWidth(240);
    // Reset means "the height this viewport would have opened at", not the
    // height some other viewport once did.
    const panel = defaultPanelHeight(window.innerHeight);
    setPanelHeight(panel);
    rememberWidth('rail', 260);
    rememberWidth('outline', 240);
    rememberWidth('panel', panel);
  }, []);

  /**
   * Open a tool's tab, or bring it forward if it is already open.
   *
   * A singleton: one console and one Query Browser per workspace, each with
   * its state in one mounted component (see toolTabs.tsx). A new tab lands in
   * the left pane like any other document opened from the side; Split moves it.
   */
  const openTool = useCallback((tool: ToolId) => {
    const uri = toolDocUri(tool);
    if (!docsRef.current.some((d) => d.uri === uri)) {
      const next = [...docsRef.current, newToolDoc(tool)];
      // Through the ref as well, so a select in the same tick sees the tab.
      docsRef.current = next;
      setDocs(next);
    }
    selectDoc(uri);
  }, [selectDoc]);

  /** Open the console in its own browser tab, on the current project. */
  const popOutConsole = useCallback(() => {
    const url = `${window.location.pathname}?view=console&project=${encodeURIComponent(project)}`;
    const handle = window.open(url, '_blank');
    if (handle) {
      try {
        handle.opener = null;
      } catch {
        /* same-origin, so this is hygiene rather than an exposure */
      }
      // Popped out means popped out — leaving a second console in this tab
      // would give two REPLs that look alike and do not share locals.
      forceCloseDoc(toolDocUri('console'));
    } else {
      setNotice({
        kind: 'error',
        text: 'The browser blocked the pop-out. Allow popups for this gateway, '
          + 'or keep using the console in this tab.',
      });
    }
  }, [forceCloseDoc, project]);

  /** Open the Query Browser in its own browser tab, on the current project. */
  const popOutQuery = useCallback(() => {
    const url = `${window.location.pathname}?view=query&project=${encodeURIComponent(project)}`;
    const handle = window.open(url, '_blank');
    if (handle) {
      try {
        handle.opener = null;
      } catch {
        /* same-origin, so this is hygiene rather than an exposure */
      }
      forceCloseDoc(toolDocUri('query'));
    } else {
      setNotice({
        kind: 'error',
        text: 'The browser blocked the pop-out. Allow popups for this gateway, '
          + 'or keep using the Query Browser in this tab.',
      });
    }
  }, [forceCloseDoc, project]);

  /**
   * Open a DRAFT for a gateway-event singleton that does not exist yet.
   *
   * Until 1.5.0 this called `createScript` on the click itself — the real
   * Designer creates nothing until you save, and a click here was writing to
   * the live project with no confirmation (02/09/2026: browsing the
   * tree should not add resources, or git diffs, to a project). Separate from
   * `doCreate` because a singleton has no name to ask for — its resource path
   * is `<module>/<type>` with no third segment — and unlike a NAMED create
   * from the "New script…" dialog, a bare click on a tree row is not an
   * explicit "make this now".
   */
  const openSingletonDraft = useCallback(
    (typeId: ScriptTypeId) => {
      const path = `ignition/${typeId}`;
      const scriptKey = SINGLETON_KEYS[typeId] ?? 'code.py';
      const uri = docUri(project, path, scriptKey);
      if (docsRef.current.some((d) => d.uri === uri)) {
        selectDoc(uri);
        return;
      }
      const typeLabel = TYPE_LABELS[typeId] ?? typeId;
      setDocs((current) => [
        ...current,
        newUnsavedDoc({ project, path, scriptKey, typeLabel, label: typeLabel }),
      ]);
      selectDoc(uri);
      setNotice(null);
    },
    [project, selectDoc]
  );

  /** The open query in one pane, or null — see the per-pane `hidden` above. */
  function queryDocIn(uri: string | null) {
    const doc = uri ? docs.find((d) => d.uri === uri) : null;
    return doc && doc.kind === 'named-query' ? doc : null;
  }

  /** The open tag in one pane, or null. */
  function tagDocIn(uri: string | null) {
    const doc = uri ? docs.find((d) => d.uri === uri) : null;
    return doc && doc.kind === 'tag' ? doc : null;
  }

  /**
   * A pane's tag editor, for the tag that pane is showing.
   *
   * Per PANE rather than in the focused-pane chrome: a tag has no CodeMirror
   * buffer underneath to fall back on, so a tag parked in the unfocused pane
   * would otherwise show nothing at all. Keyed on the document so each tag gets
   * its own editor state.
   */
  function tagEditorFor(uri: string | null) {
    const doc = tagDocIn(uri);
    if (!doc) return null;
    return (
      <TagEditor
        key={tabId(doc)}
        doc={doc}
        onChange={(text) => handleChange(doc.uri, text)}
        onSave={() => void saveAll(doc.uri)}
        onReload={() => void pullDoc(doc.uri)}
        saving={saving && savingUris.has(doc.uri)}
        dirty={isDirty(doc)}
        readOnly={!tagsWritable}
        csrfToken={session.csrfToken}
      />
    );
  }

  /** The tool a pane is showing, or null. */
  function toolIn(uri: string | null): ToolId | null {
    return toolOf(uri ? docs.find((d) => d.uri === uri) : null);
  }

  /** Where a pane shows its tool tab — see toolTabs.tsx. */
  function toolSlotFor(uri: string | null) {
    const tool = toolIn(uri);
    if (!tool) return null;
    return <ToolSlot key={tool} element={tool === 'console' ? consoleElement : queryElement} />;
  }

  /** The pop-out action for the tool a pane is showing. */
  function toolActionsFor(uri: string | null) {
    const tool = toolIn(uri);
    if (tool === 'console') return <ToolPopOutButton label="console" onClick={popOutConsole} />;
    if (tool === 'query') return <ToolPopOutButton label="Query Browser" onClick={popOutQuery} />;
    return null;
  }

  const activeTool = toolOf(activeDoc);
  const consoleOpen = docs.some((d) => d.uri === toolDocUri('console'));
  const queryOpen = docs.some((d) => d.uri === toolDocUri('query'));
  const showOutline = outlineVisible(outlineOpen, activeDoc);

  /**
   * Everything above the buffer that describes the FOCUSED document.
   *
   * Built once and rendered into whichever pane holds that document. It is not
   * a component: it closes over a dozen derivations that would otherwise all
   * become props, and it is rendered in exactly one place at a time.
   */
  const paneChrome = (
    <>
              {/* First of all the bars, and the only one about something that
                  has ALREADY happened. Everything below it is about what is
                  about to happen. */}
              {myDrafts.length > 0 && (
                <div className="workspace-recover" role="status">
                  <IconAlert size={16} />
                  <div className="workspace-signedout-text">
                    <strong>
                      {draftLabels.length === 1
                        ? `Unsaved work in ${draftLabels[0]} from a previous session.`
                        : `Unsaved work in ${draftLabels.length} scripts from a previous session.`}
                    </strong>{' '}
                    {/* Says where it was kept, because that is the limit of the
                        promise: this browser, on this machine. None of it was
                        ever sent to the gateway. */}
                    Kept in this browser only — {draftLabels.join(', ')}.
                  </div>
                  <button type="button" className="button" onClick={() => void restoreDrafts()}>
                    Restore
                  </button>
                  <button type="button" className="button button-quiet" onClick={forgetDrafts}>
                    Discard
                  </button>
                </div>
              )}
              {/* Above every other bar here: the others are about what YOU are
                  about to do, this one is about somebody else already doing it. */}
              <PresenceBar peers={activePresence} designerFeed={presence.designerFeed} />
              {/* A bar on the document itself, not only a marker in the strip.
                  The tab's arrow and the toolbar count were both missable
                  (04/09/2026: "a bit to easy to miss"), and neither is
                  where you are looking — which is at the code. This sits between
                  the tab and the buffer it is about, and only for the document
                  actually on screen. */}
              {impactWarning !== null && impactWarning.uri === activeUri && (
                /* The one thing the Designer cannot tell you, at the one moment
                   it matters. Not a refusal — changing a signature on purpose is
                   ordinary — but the call sites are named BEFORE the write, not
                   discovered at run time by whatever imported it. */
                <div className="workspace-savewarn" role="alert">
                  <IconAlert size={16} />
                  <div className="workspace-signedout-text">
                    <strong>Other files call into {impactWarning.label}.</strong>{' '}
                    {impactWarning.detail} Matched by NAME, so an unrelated
                    member that only shares the name is included — check each
                    call site before relying on the count.
                  </div>
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      // Straight to the list, with the save still pending. The
                      // bar stays up behind it, so the decision is still there
                      // to take when they come back.
                      setView('search');
                      setReferencesRequest({
                        name: impactWarning.names[0],
                        nonce: Date.now(),
                      });
                    }}
                  >
                    Show the call sites
                  </button>
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      const uri = impactWarning.uri;
                      setImpactWarning(null);
                      void saveAll(uri, true);
                    }}
                  >
                    Save anyway
                  </button>
                  <button
                    type="button"
                    className="button"
                    onClick={() => setImpactWarning(null)}
                  >
                    Keep editing
                  </button>
                </div>
              )}
              {saveWarning !== null && saveWarning.uri === activeUri && (
                /* One question, in the same place as the session bar and with the
                   same shape: what is wrong, what happens next, and both answers
                   as buttons. It does NOT refuse — stopping halfway through a
                   refactor and saving is ordinary — it just makes writing code
                   that cannot run a deliberate act rather than an accident. */
                <div className="workspace-savewarn" role="alert">
                  <IconAlert size={16} />
                  <div className="workspace-signedout-text">
                    <strong>{saveWarning.label} does not parse.</strong>{' '}
                    {saveWarning.detail}. Saving it puts it on the gateway as it
                    is — a gateway event script would start failing on its next
                    run.
                  </div>
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      const uri = saveWarning.uri;
                      setSaveWarning(null);
                      void saveAll(uri, true);
                    }}
                  >
                    Save anyway
                  </button>
                  <button
                    type="button"
                    className="button"
                    onClick={() => setSaveWarning(null)}
                  >
                    Keep editing
                  </button>
                </div>
              )}
              {gone !== null && gone.uri === activeUri && (
                /* The refusal is the point: writing it anyway would bring back a
                   script somebody had renamed or deleted. Bringing it back can
                   still be what is wanted, so it is offered as what it is. */
                <div className="workspace-savewarn" role="alert">
                  <IconAlert size={16} />
                  <div className="workspace-signedout-text">
                    <strong>{gone.label} is no longer on the gateway.</strong>{' '}
                    It was renamed or deleted since you opened it, so it was not
                    saved. What you have here is still in this tab. If it was
                    renamed, open it under its new name and bring your changes
                    across.
                  </div>
                  <button type="button" className="button" onClick={() => recreate(gone.uri)}>
                    Create it again
                  </button>
                  <button type="button" className="button" onClick={() => setGone(null)}>
                    Keep editing
                  </button>
                </div>
              )}
              {signedOut !== null && (
                /* Above the stale bar and above the editor, and it does not go
                   away on its own. Everything the user needs is here: that the
                   work is safe, a way back in, and the retry. */
                <div className="workspace-signedout" role="alert">
                  <IconAlert size={16} />
                  <div className="workspace-signedout-text">
                    <strong>
                      {signedOut.retrying ? 'Still to be saved.' : 'Your gateway session has ended.'}
                    </strong>{' '}
                    {refusedLabels.length === 0
                      ? 'Anything unsaved is still here. Nothing has been lost.'
                      : refusedLabels.length === 1
                        ? `${refusedLabels[0]} was not saved — nothing has been lost, the text is still in this tab.`
                        : `${refusedLabels.join(', ')} were not saved — nothing has been lost, the text is still in their tabs.`}
                    {!signedOut.retrying && ' The gateway most likely restarted. Sign in again in the new '
                      + 'tab, come back, and save.'}
                  </div>
                  <button
                    type="button"
                    className="button primary"
                    onClick={() => window.open(window.location.href, '_blank', 'noopener')}
                  >
                    Sign in again
                  </button>
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      // Let them try. If the session is still gone the save
                      // says so again here, which is the honest outcome —
                      // nothing here pretends to know the answer.
                      // The tabs whose saves were refused, not whichever is in front now. Each is brought
                      // forward, so a question its save raises is on screen — and the next waits until
                      // that is answered and this is pressed again: moving on would put its bar out of sight.
                      const failed = signedOut.uris.length ? signedOut.uris : activeUri ? [activeUri] : [];
                      setSignedOut((current) => (
                        current && current.uris.length > 0 ? { ...current, retrying: true } : null));
                      void (async () => {
                        for (const uri of failed) {
                          const doc = docAt(uri);
                          // Closed or undone since: saving it would send the gateway its own text.
                          if (!doc || !hasUnsaved(doc, attrsRef.current[doc.uri])) {
                            saveLanded(uri);
                            continue;
                          }
                          selectDoc(doc.uri);
                          if (!await saveAll(doc.uri)) return;
                        }
                      })();
                    }}
                    disabled={!activeUri && signedOut.uris.length === 0}
                  >
                    Retry the save
                  </button>
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() => setSignedOut(null)}
                    aria-label="Dismiss"
                  >
                    ×
                  </button>
                </div>
              )}
              {activeDoc && staleUris.has(activeDoc.uri) && (
                <div className="workspace-stale-bar" role="status">
                  <IconAlert size={14} />
                  <span>
                    <strong>{activeDoc.label}</strong> has changed on the gateway
                    {hasUnsaved(activeDoc, attrs[activeDoc.uri])
                      ? ' — and you have unsaved edits here.'
                      : '. You are looking at an older copy.'}
                  </span>
                  <button type="button" className="button" onClick={() => void pullDoc(activeDoc.uri)}>
                    {!hasUnsaved(activeDoc, attrs[activeDoc.uri]) ? 'Pull the current copy'
                      : activeUnpulled && !compare(activeDoc, attrs[activeDoc.uri], activeUnpulled).undecided
                        ? 'Pull it and keep my changes' : 'Compare…'}
                  </button>
                </div>
              )}
              {activeDoc && importSuggestions && importSuggestions.uri === activeDoc.uri && (
                <div className="import-suggestions-bar" role="status">
                  <span className="import-suggestions-label">Suggested imports:</span>
                  <ul className="import-suggestions-list">
                    {importSuggestions.items.map((suggestion) => (
                      <li key={suggestion.statement} className="import-suggestion">
                        <button
                          type="button"
                          className="import-suggestion-insert"
                          onClick={() => insertSuggestedImport(suggestion.statement)}
                          title={`Insert "${suggestion.statement}" at the top of the import block`}
                        >
                          <span className="import-suggestion-origin">{suggestion.origin}</span>
                          {suggestion.statement}
                        </button>
                        <button
                          type="button"
                          className="import-suggestion-dismiss"
                          onClick={() => dropSuggestion(suggestion.statement)}
                          aria-label={`Dismiss the suggestion for ${suggestion.name}`}
                        >
                          ×
                        </button>
                      </li>
                    ))}
                  </ul>
                  <button
                    type="button"
                    className="import-suggestions-close"
                    onClick={() => setImportSuggestions(null)}
                    aria-label="Dismiss all suggestions"
                  >
                    ×
                  </button>
                </div>
              )}
              {activeUri && activeQueryDoc && activeQueryDoc.settings && (
                /* Keyed on the document so each query opens its own editor state
                   — a parameter table left mid-edit must not follow you to the
                   next tab. */
                <NamedQueryEditor
                  key={tabId(activeQueryDoc)}
                  project={activeQueryDoc.project}
                  path={activeQueryDoc.path}
                  sql={activeQueryDoc.text}
                  settings={activeQueryDoc.settings}
                  legacy={activeQueryDoc.legacy}
                  databases={activeQueryDoc.databases ?? []}
                  editable={activeQueryDoc.editableSettings ?? []}
                  tab={queryTab}
                  onTabChange={setQueryTab}
                  onChange={(next) => changeQuerySettings(activeUri, next)}
                  readOnly={!activeWritable}
                  csrfToken={session.csrfToken}
                  leading={inheritanceNotice}
                />
              )}
              {activeUri && !activeQueryDoc && activeAttrs && (
                <ConfigStrip
                  // The inheritance state shares the settings row rather than
                  // taking one of its own. Two chrome rows above the code cost
                  // ~70px for two short sentences that are never both true
                  // (02/09/2026).
                  leading={inheritanceNotice}
                  editable={activeAttrs.editable}
                  attributes={activeAttrs.attributes}
                  onChange={(name, value) => changeAttribute(activeUri, name, value)}
                  readOnly={!activeWritable}
                  typeId={activeEntry?.typeId}
                />
              )}
    </>
  );

  return (
    <main className="workspace">
      {renaming && (
        <RenameDialog
          entry={renaming}
          moduleName={moduleNameFor(renaming.path) ?? undefined}
          busy={renameBusy}
          onCancel={() => setRenaming(null)}
          onRename={(newName, updateCallSites) =>
            void doRename(renaming, newName, updateCallSites)
          }
        />
      )}

      {parentDiffOpen && activeDoc && activeDoc.kind === 'script' && (
        <ParentDiffDialog
          project={activeDoc.project}
          path={activeDoc.path}
          scriptKey={activeDoc.scriptKey}
          label={activeDoc.label}
          mine={activeDoc.text}
          onClose={() => setParentDiffOpen(false)}
        />
      )}

      {historyOpen && activeDoc && activeDoc.kind === 'script' && (
        <HistoryDialog
          project={activeDoc.project}
          path={activeDoc.path}
          scriptKey={activeDoc.scriptKey}
          label={activeDoc.label}
          currentText={activeDoc.text}
          onClose={() => setHistoryOpen(false)}
          onLoad={(text) => handleChange(activeDoc.uri, text)}
        />
      )}

      {docMenu && activeDoc && (
        <ContextMenu
          x={docMenu.x}
          y={docMenu.y}
          heading={activeDoc.label}
          onClose={() => setDocMenu(null)}
          items={[
            {
              label: 'History',
              // Only for a script document. A named query is two halves against one signature and the
              // history store keeps one body per document, so offering it there would restore the SQL and
              // silently leave the settings.
              enabled: activeDoc.kind === 'script',
              title: activeDoc.kind === 'script'
                ? 'Versions this IDE has saved of this file'
                : 'History is kept for scripts only',
              onSelect: () => setHistoryOpen(true),
            },
            {
              label: 'Organise imports',
              // Python documents only: a named query is SQL and a Web Dev text resource is HTML.
              enabled: isPythonDoc(activeDoc),
              title: isPythonDoc(activeDoc)
                ? 'Sort and de-duplicate the leading import block, and suggest imports for unknown names'
                : 'Only for Python scripts',
              onSelect: () => void organiseImportsDoc(),
            },
            {
              label: 'Compare with parent',
              // `override` means this project owns a copy of a resource a parent also has.
              enabled: activeDoc.kind === 'script' && activeDoc.origin === 'override',
              title: activeDoc.kind === 'script' && activeDoc.origin === 'override'
                ? 'What this override changes, compared with the project it inherits from'
                : 'This document does not override a parent project\'s',
              onSelect: () => setParentDiffOpen(true),
            },
            {
              label: 'Rename',
              // Not a singleton (the platform names those) and not inherited: the two the server refuses.
              enabled: Boolean(activeEntry) && !readOnly && !activeEntry?.singleton
                && activeEntry?.origin !== 'inherited',
              title: activeEntry && !readOnly && !activeEntry.singleton && activeEntry.origin !== 'inherited'
                ? `Rename ${activeEntry.name}`
                : 'This document cannot be renamed here',
              onSelect: () => activeEntry && setRenaming(activeEntry),
            },
          ]}
        />
      )}

      <div className="workspace-toolbar">
        <label className="workspace-project">
          <span className="config-label">Project</span>
          <select
            value={project}
            onChange={(e) => setProject(e.target.value)}
            disabled={projects.length === 0}
          >
            {projects.length === 0 && <option value="">No projects</option>}
            {projects.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name}
                {p.mutable ? '' : ' (read-only)'}
              </option>
            ))}
          </select>
        </label>

        {/* Absent on a tool tab: there is nothing there to save. */}
        {!activeTool && (
          <button
            type="button"
            className="button workspace-save"
            onClick={() => activeUri && void saveAll(activeUri)}
            disabled={!activeDoc || !activeWritable || saving || savingAttrs || !hasUnsaved(activeDoc, activeAttrs)}
          >
            {saving ? 'Saving…' : activeQueryDoc ? 'Save query' : activeTagDoc ? 'Save tag' : 'Save script'}
          </button>
        )}

        {/* Everything else a document can do lives behind one "…", the way the Designer keeps them
            off the toolbar: History, Organise imports, Compare with parent and Rename. */}
        {activeDoc && !activeTool && (
          <button
            type="button"
            className="button workspace-doc-menu"
            aria-label="Document actions"
            aria-haspopup="menu"
            title="History, Organise imports, Compare with parent, Rename"
            onClick={(event) => {
              const box = event.currentTarget.getBoundingClientRect();
              setDocMenu({ x: box.left, y: box.bottom + 2 });
            }}
          >
            …
          </button>
        )}

        {/* Pull is offered ONLY when there is something to pull. A permanently
            visible "Pull" button trains people to press it on a schedule; a
            button that appears with a count is the notification. */}
        {staleUris.size > 0 && (
          <button
            type="button"
            className="button workspace-stale"
            onClick={() => void pullAll()}
            title="These open documents changed on the gateway — most likely edited in the Designer."
          >
            {`Pull ${staleUris.size} change${staleUris.size === 1 ? '' : 's'}`}
          </button>
        )}

        {readOnly && (
          <span className="workspace-readonly" role="status">
            {readOnlyReason}
          </span>
        )}

        <span className="workspace-toolbar-gap" />

        {/* The four VS Code layout glyphs replace the 1.2.0 "Console" and
            "Outline" text buttons: one control set for all three regions,
            in the place a VS Code user already looks for them. */}
        <LayoutControls
          layout={layout}
          onToggle={toggleRegion}
          onReset={resetLayout}
          secondaryUnavailable={secondaryUnavailable}
        />
      </div>
      {notice && (
        // A strip of its own, not a span in the toolbar: a result or an error is
        // a sentence, and in the toolbar it was ellipsised to a few words with
        // no way to read the rest. Errors stay until dismissed; successes time out.
        <div className={`workspace-notice-strip is-${notice.kind}`}>
          <span
            className={`workspace-notice is-${notice.kind}`}
            role={notice.kind === 'error' ? 'alert' : 'status'}
            title={notice.text}
          >
            {notice.text}
          </span>
          <button
            type="button"
            className="workspace-notice-dismiss"
            aria-label="Dismiss message"
            title="Dismiss"
            onClick={() => setNotice(null)}
          >
            ×
          </button>
        </div>
      )}

      <div className="workspace-body">
        <ActivityBar
          active={view}
          expanded={railOpen}
          onSelect={selectView}
          activeTool={activeTool}
          onSelectTool={openTool}
        />

        {/* The rail is a column, not just the tree: the tree scrolls inside it
            and the footer stays pinned to the bottom edge, so a project with
            eight scripts no longer leaves half the rail as bare background. */}
        {railOpen && (
          <>
            <div className="workspace-rail" style={{ width: railWidth, flex: `0 0 ${railWidth}px` }}>
              <div className="rail-head">
                <div className="rail-title">{RAIL_TITLES[view]}</div>
                {view === 'scripts' && (
                  // Import and Export for the whole project, where they are found
                  // without a right-click. The tree's own menu still exports a
                  // chosen package or selection.
                  <div className="rail-actions">
                    <button
                      type="button"
                      className="rail-action"
                      disabled={readOnly}
                      title={readOnly
                        ? 'Importing writes resources, which needs the Administrator role'
                        : 'Read a resource zip and choose what to write'}
                      onClick={() => importInputRef.current?.click()}
                    >
                      Import…
                    </button>
                    <button
                      type="button"
                      className="rail-action"
                      disabled={!(tree?.scripts ?? []).some((entry) => !entry.isFolder)}
                      title="Download every script in this project as a Designer-compatible resource zip"
                      onClick={() => void doExport(
                        (tree?.scripts ?? []).filter((entry) => !entry.isFolder).map((entry) => entry.path),
                        project,
                      )}
                    >
                      Export all…
                    </button>
                  </div>
                )}
              </div>
              {view === 'tags' ? (
                <TagTree
                  csrfToken={session.csrfToken}
                  isAdmin={session.writable}
                  executionEnabled={session.executionEnabled !== false}
                  activePath={activeTagDoc?.path ?? null}
                  clipboard={tagClipboard}
                  onClipboard={setTagClipboard}
                  onOpen={(path) => void openTag(path)}
                  onMove={moveTags}
                  onDeleted={closeTagDocs}
                  onNotice={(kind, text) => setNotice({ kind, text })}
                  refreshKey={tagTreeNonce}
                />
              ) : view === 'named-queries' ? (
                queries ? (
                  <NamedQueryTree
                    queries={queries.queries}
                    selectedPath={activeQueryDoc?.path ?? null}
                    onSelect={(entry) => void openQuery(entry)}
                    // Create, rename and delete are offered only when the
                    // session can actually perform them. A visible button that
                    // always 403s teaches people the tool is broken rather than
                    // that they lack a role.
                    onCreate={readOnly ? undefined : () => {
                      setQueryDialogError(null);
                      setCreatingQuery(true);
                    }}
                    onRename={readOnly ? undefined : (entry) => {
                      setQueryDialogError(null);
                      setRenamingQuery(entry);
                    }}
                    onRenameFolder={readOnly ? undefined : (folder, entry) => {
                      setQueryDialogError(null);
                      setRenamingFolder({ folder, entry });
                    }}
                    onDelete={readOnly ? undefined : (entry) => setPendingQueryDelete(entry)}
                  />
                ) : (
                  <nav className="file-tree" aria-label="Named Queries">
                    <p className="file-tree-empty muted">
                      {queriesError ? queriesError : 'Loading named queries…'}
                    </p>
                  </nav>
                )
              ) : view === 'search' ? (
                <SearchPanel
                  project={project}
                  lsp={lsp}
                  referencesRequest={referencesRequest}
                  onOpenLocation={(uri, line, character) =>
                    void openLocation(uri, line, character)
                  }
                  // Undefined for a reader who cannot write, so the replace row
                  // is absent rather than a button that 403s. `readOnly` is the
                  // same gate the save path uses.
                  onReplaceAll={readOnly ? undefined : replaceAcrossProject}
                  pendingReplace={pendingReplace}
                  onPendingReplaceHandled={() => setPendingReplace(null)}
                />
              ) : view === 'webdev' ? (
                <WebDevTree
                  endpoints={webDevEndpoints}
                  selectedPath={activeDoc?.path ?? null}
                  selectedKey={activeDoc?.scriptKey ?? null}
                  // A Web Dev row opens ONE file, so the data key is chosen by
                  // the row rather than by the resource's default — a verb
                  // handler here, and any other file below.
                  onOpen={(entry, method) =>
                    void openScript({ ...entry, scriptKey: `${method}.py` })
                  }
                  onOpenFile={(entry, dataKey) =>
                    void openScript({ ...entry, scriptKey: dataKey })
                  }
                  onCreate={readOnly ? undefined : () => {
                    setCreateError(null);
                    setCreating('resources');
                  }}
                  onDelete={readOnly ? undefined : (entry) => setPendingDelete(entry)}
                  onAddMethod={readOnly ? undefined : (entry, method) => {
                    void addWebDevMethod(entry, method);
                  }}
                  onEditConfig={(entry) => setConfigEntry(entry)}
                />
              ) : tree ? (
                <FileTree
                  scripts={tree.scripts}
                  gitMarks={gitMarks}
                  selectedPath={activeDoc?.path ?? null}
                  onSelect={(entry) => void openScript(entry)}
                  // Create and delete are offered only when the session can
                  // actually perform them. A visible button that always 403s
                  // teaches people the tool is broken rather than that they
                  // lack a role.
                  onCreate={
                    readOnly
                      ? undefined
                      : (typeId) => { setCreateError(null); setCreating(typeId); }
                  }
                  onDelete={readOnly ? undefined : (entry) => setPendingDelete(entry)}
                  onRename={readOnly ? undefined : (entry) => setRenaming(entry)}
                  extraMenuItems={treeExtraItems}
                  onCreateSingleton={
                    readOnly ? undefined : (typeId) => openSingletonDraft(typeId)
                  }
                />
              ) : (
                <nav className="file-tree" aria-label="Scripts">
                  <p className="file-tree-empty muted">
                    {treeError ? treeError : 'Loading scripts…'}
                  </p>
                </nav>
              )}
              {/* Only when there is something to say. A permanent "0 changes"
                  line is chrome, and chrome in this spot is what teaches people
                  to stop reading it. */}
              {gitSummary && (
                <p
                  className={`git-summary${git.error ? ' is-error' : ''}`}
                  title={
                    git.error
                      ? 'The project has a .git directory that could not be read.'
                      : 'Changes since the last commit. Read-only — commit from the command line.'
                  }
                >
                  {gitSummary}
                </p>
              )}
            </div>
            <Resizer
              value={railWidth}
              min={170}
              max={520}
              side="left"
              label="Resize the side bar"
              onChange={(width) => {
                setRailWidth(width);
                rememberWidth('rail', width);
              }}
            />
          </>
        )}

        {/* Editor above, panel below — the panel spans the editor's width and
            stops at the side bars, exactly as VS Code's does. Maximising hides
            the editor rather than resizing it to nothing, so restoring returns
            to the height the user had chosen. */}
        <div className="workspace-center">
          <section className="workspace-editor" hidden={panelOpen && panelMaximised}>
            {/* The chrome — stale bar, settings, the named-query editor —
                belongs to the FOCUSED document and is rendered into whichever
                pane is holding it, never duplicated. Two settings rows side by
                side would halve the width of a row nobody edits often, for the
                same reason the inheritance note shares that row rather than
                taking one of its own; and what was asked to compare is the
                CODE. */}
            <div className={`workspace-panes${splitUris.size > 0 ? ' is-split' : ''}`}>
              <div
                className="workspace-pane"
                style={splitUris.size > 0
                  ? { flex: `0 0 ${splitWidth}px`, width: splitWidth }
                  : undefined}
              >
                <TabStrip
                  docs={leftDocs}
                  activeUri={leftActive}
                  staleUris={staleUris}
                  presence={presenceByUri}
                  onSelect={selectDoc}
                  onClose={closeDoc}
                  onPull={(uri) => void pullDoc(uri)}
                  onSplit={leftDocs.length > 0 ? moveToOtherPane : undefined}
                  splitLabel={splitUris.size > 0
                    ? 'Move this document to the right-hand editor'
                    : 'Open this document in a second editor beside this one'}
                  splitText={splitUris.size > 0 ? 'Move right' : 'Split'}
                  actions={toolActionsFor(leftActive)}
                  isUnsaved={(d) => hasUnsaved(d, attrs[d.uri])}
                />
                {!focusedPaneIsRight && paneChrome}
                {tagEditorFor(leftActive)}
                {toolSlotFor(leftActive)}
                {docs.length === 0 && <StartPage />}
                <CodeEditor
                  // Never a tag: CodeEditor builds a Jython view, language
                  // server and all, for every document it is handed.
                  docs={leftEditorDocs}
                  activeUri={leftActive}
                  readOnly={readOnly}
                  onChange={handleChange}
                  onSave={(uri) => void saveAllRef.current(uri)}
                  onCaret={recordCaret}
                  lsp={lsp}
                  // A ruler mark: put the caret on the problem AND open Problems
                  // on it, so the message is readable and copyable in one click —
                  // the Designer stops at the hover (03/09/2026).
                  onRevealProblem={(line, character) => {
                    jumpToLine(line, character);
                    showPanel('problems');
                  }}
                  // Hidden, never unmounted, while a query's Settings or Testing
                  // tab has the area: unmounting would destroy every open
                  // document's view along with its undo history. Per PANE, so a
                  // query's Settings tab does not blank the script beside it.
                  hidden={tagDocIn(leftActive) !== null || toolIn(leftActive) !== null
                    || (queryDocIn(leftActive) ? !showsBuffer(queryTab) : false)}
                />
              </div>

              {splitUris.size > 0 && (
                <Resizer
                  value={splitWidth}
                  min={240}
                  max={2000}
                  // The pane it sizes is on its LEFT, so dragging right grows
                  // it. `side` names where the panel is, not where the drag is.
                  side="left"
                  label="Resize the editors"
                  onChange={(width) => {
                    setSplitWidth(width);
                    rememberWidth('split', width);
                  }}
                />
              )}

              {splitUris.size > 0 && (
                <div className="workspace-pane">
                  <TabStrip
                    docs={rightDocs}
                    activeUri={rightActive}
                    staleUris={staleUris}
                    presence={presenceByUri}
                    onSelect={selectDoc}
                    onClose={closeDoc}
                    onPull={(uri) => void pullDoc(uri)}
                    onSplit={moveToOtherPane}
                    splitLabel="Move this document back to the left-hand editor"
                    splitText="Move left"
                    actions={toolActionsFor(rightActive)}
                    isUnsaved={(d) => hasUnsaved(d, attrs[d.uri])}
                  />
                  {focusedPaneIsRight && paneChrome}
                  {tagEditorFor(rightActive)}
                  {toolSlotFor(rightActive)}
                  <CodeEditor
                    docs={rightEditorDocs}
                    activeUri={rightActive}
                    readOnly={readOnly}
                    onChange={handleChange}
                    onSave={(uri) => void saveAllRef.current(uri)}
                    onCaret={recordCaret}
                    lsp={lsp}
                    onRevealProblem={(line, character) => {
                      jumpToLine(line, character);
                      showPanel('problems');
                    }}
                    hidden={tagDocIn(rightActive) !== null || toolIn(rightActive) !== null
                      || (queryDocIn(rightActive) ? !showsBuffer(queryTab) : false)}
                  />
                </div>
              )}
            </div>
          </section>

          {panelOpen && !panelMaximised && (
            <Resizer
              value={panelHeight}
              min={90}
              max={900}
              side="below"
              label="Resize the panel"
              onChange={(height) => {
                setPanelHeight(height);
                rememberWidth('panel', height);
              }}
            />
          )}

          {panelOpen && (
            <div
              className="workspace-panel-slot"
              style={
                panelMaximised
                  ? { flex: '1 1 auto', minHeight: 0 }
                  : { flex: `0 0 ${panelHeight}px`, height: panelHeight }
              }
            >
              <Panel
                activeId={panelTab}
                onSelect={(id) => showPanel(id as PanelId)}
                onClose={() => setPanelOpen(false)}
                maximised={panelMaximised}
                onToggleMaximise={() => setPanelMaximised((on) => !on)}
                tabs={[
                  {
                    id: 'problems',
                    label: 'Problems',
                    content: (
                      <ProblemsPanel
                        docs={scriptDocs}
                        lsp={lsp}
                        project={project}
                        // Already-open documents only, so this is a reveal in a
                        // view that exists — no location parsing needed.
                        onOpen={(uri, line, character) => {
                          selectDoc(uri);
                          jumpToLine(line, character, uri);
                        }}
                      />
                    ),
                  },
                  {
                    id: 'terminal',
                    label: 'Terminal',
                    actions: (
                      <button
                        type="button"
                        className="panel-icon-button"
                        onClick={() => {
                          setTerminalStarted(true);
                          setTerminalKey((n) => n + 1);
                        }}
                        aria-label="New terminal"
                        title="New terminal"
                      >
                        <IconPlus size={14} />
                      </button>
                    ),
                    content: terminalStarted ? (
                      /* The key is what restarts a shell: the component owns the
                         emulator and the connection, so a remount is the only
                         honest way to end one and begin another. */
                      <TerminalView
                        key={terminalKey}
                        csrfToken={session.csrfToken}
                        canOpen={session.canExecute !== false}
                      />
                    ) : (
                      <p className="terminal-notice">Starting a shell…</p>
                    ),
                  },
                  {
                    id: 'tests',
                    label: 'Tests',
                    content: (
                      /* Keyed on the project, like the console: a listing and a
                         set of results both belong to one project, and carrying
                         either across a switch shows the old project's answer
                         under the new project's name. */
                      <TestsPanel
                        key={project}
                        project={project}
                        csrfToken={session.csrfToken}
                        // The same gate the console uses. A Run button that
                        // always 403s teaches people the tool is broken rather
                        // than that they lack a role.
                        canRun={session.canExecute !== false && !readOnly}
                        onOpenTest={(moduleName, line) => {
                          const path = `ignition/script-python/${moduleName.replace(/\./g, '/')}`;
                          const entry = tree?.scripts.find((c) => c.path === path);
                          if (entry) {
                            void openScript(entry).then(() => jumpToLine(line, 0));
                          }
                        }}
                      />
                    ),
                  },
                ]}
              />
            </div>
          )}
        </div>

        {showOutline && (
          <>
            <Resizer
              value={outlineWidth}
              min={160}
              max={520}
              side="right"
              label="Resize the outline"
              onChange={(width) => {
                setOutlineWidth(width);
                rememberWidth('outline', width);
              }}
            />
            <OutlinePanel
              // Null for a named query: the outline is the Jython symbol table
              // and SQL has none. An outline that stayed on the last script
              // would describe a file nobody is looking at.
              uri={activeUri && activeDoc?.kind === 'script'
                ? lspUri(activeDoc?.project ?? project, activeDoc?.path ?? '', activeDoc?.scriptKey)
                : null}
              revision={docRevision}
              lsp={lsp}
              onJump={jumpToLine}
              width={outlineWidth}
              onClose={() => setOutlineOpen(false)}
            />
          </>
        )}
      </div>

      {/* The tools themselves, mounted once each for as long as their tab is
          open, rendered into elements the panes adopt — see toolTabs.tsx. */}
      {consoleOpen && createPortal(
        /* NOT keyed on the project (unlike QueryBrowser below): the console
           owns its own project picker (1.29.0), so a switch of the IDE's own
           project must not remount it — that would drop the picker's choice
           and the buffer along with it. `project` only ever seeds the
           picker's initial default. */
        <ScriptConsole
          project={project}
          csrfToken={session.csrfToken}
          canExecute={session.canExecute !== false && !readOnly}
          activeSource={activeSource}
          onOpenFrame={(path, line) => {
            const entry = tree?.scripts.find((c) => c.path === path);
            if (entry) {
              void openScript(entry).then(() => jumpToLine(line - 1, 0));
            }
          }}
        />,
        consoleElement
      )}
      {queryOpen && createPortal(
        /* Keyed on the project: the remembered datasource and buffer are per
           viewer, not per project, but a fresh mount on switching projects
           still avoids a run in flight outliving the project it was sent to. */
        <QueryBrowser
          key={project}
          project={project}
          csrfToken={session.csrfToken}
          // Role only, not `readOnly` — that flag also covers an immutable
          // PROJECT, which has no bearing on running raw SQL against a
          // datasource; folding it in here would attribute a denial to the
          // wrong reason.
          isAdmin={session.writable}
          executionEnabled={session.executionEnabled !== false}
          // Without these the "Open in editor" offer after Save as Named Query never appeared in the
          // workspace's own Query tab (only a pop-out is meant to lack it).
          onNamedQuerySaved={() => void refreshQueries()}
          onOpenNamedQuery={async (path) => {
            try {
              const fresh = await fetchNamedQueries(project);
              setQueries(fresh);
              const entry = fresh.queries.find((candidate) => candidate.path === path);
              if (entry) await openQuery(entry);
            } catch (e: unknown) {
              setNotice({ kind: 'error', text: `Could not open ${path}: ${describe(e)}` });
            }
          }}
        />,
        queryElement
      )}

      {quickOpen !== null && (
        <QuickOpen
          project={project}
          scripts={tree?.scripts ?? []}
          queries={queries?.queries ?? []}
          lsp={lsp}
          initialQuery={quickOpen}
          onOpenEntry={(entry) => void openScript(entry)}
          onOpenQuery={(entry) => void openQuery(entry)}
          onOpenLocation={(uri, line, character) => void openLocation(uri, line, character)}
          onClose={() => setQuickOpen(null)}
        />
      )}

      {creating && (
        <NewScriptDialog
          typeId={creating}
          typeLabel={
            tree?.scripts.find((entry) => entry.typeId === creating)?.typeLabel
              ?? TYPE_LABELS[creating]
              ?? creating
          }
          existingNames={
            tree?.scripts
              .filter((entry) => entry.typeId === creating)
              .map((entry) => entry.name) ?? []
          }
          busy={createBusy}
          error={createError}
          onCreate={(name, source) => void doCreate(name, source)}
          onCancel={() => setCreating(null)}
        />
      )}

      {/* Off-screen rather than hidden: a `display:none` input cannot be
          clicked programmatically in every browser, and `.click()` on it is the
          only way to open a file chooser from a menu item. */}
      <input
        ref={importInputRef}
        type="file"
        accept=".zip,application/zip"
        aria-label="Choose a resource zip to import"
        className="visually-hidden"
        onChange={(event) => {
          const file = event.target.files?.[0];
          // Cleared so choosing the SAME file twice fires change again —-
          // otherwise a failed import cannot be retried without picking a
          // different file first.
          event.target.value = '';
          if (file) void beginImport(file);
        }}
      />

      {importing && (
        <ImportDialog
          project={project}
          fileName={importing.file.name}
          inspection={importing.inspection}
          busy={importBusy}
          outcome={importOutcome}
          error={importError}
          onImport={(paths) => {
            const items = importing.inspection.entries.filter((e) => e.inheritedFrom && paths.includes(e.path))
              .map((e) => ({ path: e.path, owner: e.inheritedFrom ?? '', name: displayName(e.path) }));
            if (items.length === 0) void doImport(paths);
            else setOverriding({ items, go: () => void doImport(paths, items.map((item) => item.path)) });
          }}
          onClose={() => {
            setImporting(null);
            setImportOutcome(undefined);
            setImportError(undefined);
          }}
        />
      )}

      {pendingDelete && (
        <Dialog backdropClass="newscript-backdrop" dialogClass="newscript-dialog" role="alertdialog"
                label="Delete script" labelledBy="delete-title" closeOnBackdrop={false}
                onClose={() => { if (!deleteBusy) setPendingDelete(null); }}>
            {/* Two different actions behind one route.
                DELETE on an overridden resource removes only THIS project's
                copy, and the script keeps working — inherited from the parent
                again. The Designer does not call that Delete; its menu on an
                overridden resource has no Delete at all, only `Discard
                Overrides`, and its dialog says "return to its inherited state".
                Wording a reversible action as a permanent one is how people
                learn to click past confirmations. */}
            {pendingDelete.origin === 'override' ? (
              <>
                <h2 id="delete-title">
                  Discard overrides on {pendingDelete.name || pendingDelete.typeLabel}?
                </h2>
                <p className="muted">
                  This removes <strong>{project}</strong>&rsquo;s copy and returns the script
                  to the version inherited from <strong>{pendingDelete.inheritedFrom ?? pendingDelete.owner}</strong>. The
                  script keeps working; the local changes are lost.
                </p>
              </>
            ) : (
              <>
                <h2 id="delete-title">Delete {pendingDelete.name || pendingDelete.typeLabel}?</h2>
                <p className="muted">
                  This removes the script from <strong>{project}</strong> on the gateway.
                  It cannot be undone from here.
                </p>
              </>
            )}
            <div className="newscript-actions">
              <button type="button" onClick={() => setPendingDelete(null)} disabled={deleteBusy}>
                Cancel
              </button>
              <button type="button" className="danger" onClick={() => void doDelete()} disabled={deleteBusy}>
                {pendingDelete.origin === 'override'
                  ? deleteBusy ? 'Discarding…' : 'Discard overrides'
                  : deleteBusy ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </Dialog>
      )}

      {pendingClose && (
        <Dialog backdropClass="newscript-backdrop" dialogClass="newscript-dialog" role="alertdialog"
                label="Save before closing" labelledBy="close-title" closeOnBackdrop={false}
                onClose={() => setPendingClose(null)}>
            <h2 id="close-title">
              Save {pendingClose.label} before closing?
            </h2>
            <p className="muted">
              {pendingClose.origin === 'new'
                ? 'This script has never been saved to the gateway. Closing it '
                  + 'discards it entirely.'
                : 'It has unsaved changes. Closing it discards them; the copy on '
                  + 'the gateway is unaffected.'}
            </p>
            {/* Three buttons, not two. "Cancel or lose it" is a false choice —
                the answer someone almost always wants is to save and then
                close, and making them cancel, save, and close again is how a
                confirmation becomes something people click past. */}
            <div className="newscript-actions">
              <button type="button" onClick={() => setPendingClose(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="danger"
                onClick={() => {
                  // An explicit discard is a decision, so the draft goes too.
                  // Keeping it would offer the work back at the next reload,
                  // having just been told to throw it away.
                  dropDraft(pendingClose.uri);
                  forceCloseDoc(pendingClose.uri);
                  setPendingClose(null);
                }}
              >
                Discard changes
              </button>
              <button
                type="button"
                className="primary"
                disabled={!activeWritable && pendingClose.uri === activeUri}
                onClick={() => {
                  const tab = tabId(pendingClose);
                  setPendingClose(null);
                  void saveAll(pendingClose.uri).then((saved) => {
                    // Only close if THIS save landed, settings included, and nothing was typed while it
                    // was on the wire. A 409 leaves the conflict dialog up, and a parse or call-site bar
                    // leaves the text unwritten: closing would throw the buffer away.
                    const doc = docInTab(tab);
                    if (saved && doc && !hasUnsaved(doc, attrsRef.current[doc.uri])) forceCloseDoc(doc.uri);
                  });
                }}
              >
                Save and close
              </button>
            </div>
          </Dialog>
      )}

      {configEntry && (
        <WebDevConfigDialog
          project={project}
          path={configEntry.path}
          name={configEntry.name}
          csrfToken={session.csrfToken}
          readOnly={readOnly}
          onClose={() => setConfigEntry(null)}
          // The tree holds each resource's signature; a stale one makes the next delete a 409.
          onSaved={() => void fetchScriptTree(project).then(setTree).catch(() => {})}
        />
      )}

      {(creatingQuery || renamingQuery || renamingFolder) && (
        <NamedQueryDialog
          mode={renamingFolder ? 'rename-folder' : renamingQuery ? 'rename' : 'create'}
          initialName={renamingFolder?.folder ?? renamingQuery?.path ?? ''}
          // Only a QUERY name can collide with a query name. A folder path may
          // legitimately match nothing in this list, so the check is skipped
          // rather than made up.
          existingNames={
            renamingFolder
              ? []
              // A rename to an inherited name can go ahead, once it is confirmed: the gateway says when to ask.
              : queries?.queries.filter((entry) => !entry.isFolder && !(renamingQuery && entry.origin === 'inherited'))
                .map((entry) => entry.path) ?? []
          }
          busy={queryDialogBusy}
          error={queryDialogError}
          onSubmit={(name) => {
            if (renamingFolder) void doRenameFolder(name);
            else if (renamingQuery) void doRenameQuery(name);
            else void doCreateQuery(name);
          }}
          onCancel={() => {
            setCreatingQuery(false);
            setRenamingQuery(null);
            setRenamingFolder(null);
          }}
        />
      )}

      {pendingQueryDelete && (
        <Dialog backdropClass="newscript-backdrop" dialogClass="newscript-dialog" role="alertdialog"
                label="Delete named query" labelledBy="delete-query-title" closeOnBackdrop={false}
                onClose={() => setPendingQueryDelete(null)}>
            {/* The same two-actions-one-route distinction the script tree draws:
                deleting an OVERRIDE removes only this project's copy and the
                query keeps working, inherited from the parent. */}
            {pendingQueryDelete.origin === 'override' ? (
              <>
                <h2 id="delete-query-title">
                  Discard overrides on {pendingQueryDelete.name}?
                </h2>
                <p className="muted">
                  This removes <strong>{project}</strong>&rsquo;s copy and returns the query to
                  the version inherited from{' '}
                  <strong>{pendingQueryDelete.inheritedFrom ?? pendingQueryDelete.owner}</strong>. The
                  query keeps working; the local changes are lost.
                </p>
              </>
            ) : (
              <>
                <h2 id="delete-query-title">Delete {pendingQueryDelete.name}?</h2>
                <p className="muted">
                  This removes the named query from <strong>{project}</strong> on the gateway.
                  Anything calling <code>{pendingQueryDelete.path}</code> stops
                  working. It cannot be undone from here.
                </p>
              </>
            )}
            <div className="newscript-actions">
              <button
                type="button"
                onClick={() => setPendingQueryDelete(null)}
                disabled={deleteBusy}
              >
                Cancel
              </button>
              <button
                type="button"
                className="danger"
                onClick={() => void doDeleteQuery()}
                disabled={deleteBusy}
              >
                {pendingQueryDelete.origin === 'override'
                  ? deleteBusy ? 'Discarding…' : 'Discard overrides'
                  : deleteBusy ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </Dialog>
      )}

      {overriding && (
        /* After the dialog that led to it, which stays open underneath. */
        <OverrideDialog
          project={project}
          items={overriding.items}
          onCancel={() => setOverriding(null)}
          onOverride={() => {
            setOverriding(null);
            overriding.go();
          }}
        />
      )}

      {conflict && conflictDoc && conflictFound && (
        <ConflictDialog
          label={conflictDoc.label}
          textConflict={conflictFound.textConflict}
          settings={conflictFound.settings}
          taken={conflictFound.taken}
          kept={conflictFound.kept}
          mine={conflictDoc.text}
          theirs={conflict.theirs.text}
          noun={({ tag: 'tag', 'named-query': 'named query' } as Record<string, string>)[
            conflictDoc.kind] ?? 'script'}
          busy={saving}
          onReloadTheirs={resolveReloadTheirs}
          onKeepMine={() => void resolveKeepMine()}
          onCancel={() => dropConflict(conflict.uri)}
        />
      )}

      <StatusFooter
        scripts={tree?.scripts ?? []}
        transport={transport}
        gateway={environmentText(environment)}
        production={environment.production}
        project={project}
        user={session.username}
        caret={activeDoc && isPythonDoc(activeDoc) ? carets[activeDoc.uri] ?? null : null}
        problems={problemTotals}
        onShowProblems={() => showPanel('problems')}
      />
    </main>
  );
}

/**
 * The handler stub a new event script starts with.
 *
 * The Designer names the FILE after the handler function — `handleTimerEvent.py`
 * holds `def handleTimerEvent():` — and seeds a single tab-indented body line.
 * Measured for timer, message and startup (web-designer SCRIPTING.md §5.1–5.3);
 * scheduled and tag-change follow the same naming rule rather than a
 * measurement, which is safe because it is the BODY, not a resource attribute:
 * a wrong stub is visible and editable, where a wrong attribute is silent.
 *
 * A tab, never spaces — see the byte-fidelity rule in CodeEditor.
 */
const HANDLER_STUBS: Record<string, string> = {
  timer: 'def handleTimerEvent():\n\t',
  message: 'def handleMessage(payload):\n\t',
  scheduled: 'def handleScheduleEvent():\n\t',
  'tag-change': 'def onTagChange(tagPath, previousValue, currentValue, initialChange, missedEvents):\n\t',
  startup: 'def onStartup():\n\t',
  shutdown: 'def onShutdown():\n\t',
  update: 'def onUpdate():\n\t',
};

/**
 * The stub a new Web Dev handler starts with.
 *
 * `def doGet(request, session):` is the signature every Ignition Web Dev example
 * uses, and the file is named after the function exactly as the gateway event
 * scripts are. As with those stubs this is the BODY, not a resource attribute:
 * a wrong stub is visible and editable where a wrong attribute is silent.
 */
const WEBDEV_STUBS: Record<string, string> = Object.fromEntries(
  ['doGet', 'doPost', 'doPut', 'doDelete', 'doHead', 'doOptions', 'doTrace', 'doPatch'].map(
    (method) => [method, `def ${method}(request, session):\n\treturn {'json': {'ok': True}}`]
  )
);

/**
 * The `.py` data key a fresh singleton is created with — the type's own
 * `createKey`, mirrored from `ScriptResourceTypes` because the client has
 * nothing to read one off until the resource exists.
 */
/** The heading above the rail, per side-bar view. */
const RAIL_TITLES: Record<ViewId, string> = {
  scripts: 'Scripting',
  search: 'Search',
  webdev: 'Web Dev',
  'named-queries': 'Named Queries',
  tags: 'Tags',
};

const SINGLETON_KEYS: Record<string, string> = {
  startup: 'onStartup.py',
  shutdown: 'onShutdown.py',
  update: 'onUpdate.py',
};

/** Fallback labels, for a type the current tree happens to hold none of. */
const TYPE_LABELS: Record<string, string> = {
  'script-python': 'Library',
  timer: 'Timer',
  message: 'Message Handler',
  scheduled: 'Scheduled',
  'tag-change': 'Tag Change',
  startup: 'Startup',
  shutdown: 'Shutdown',
  update: 'Update',
  resources: 'Web Dev',
};

/**
 * Why a Web Dev handler could not be created again where its endpoint has come back without that method, and what
 * to do instead; null for anything else. Read off a listing, since the content route only says there is no such file.
 */
function missingMethod(doc: OpenDoc, scripts: ScriptEntry[]): string | null {
  const entry = scripts.find((each) => each.path === doc.path && each.typeId === 'resources');
  if (!entry || entry.dataKeys.includes(doc.scriptKey)) return null;
  const method = doc.scriptKey.replace(/\.py$/, '');
  const from = entry.origin === 'inherited' ? `, inherited from ${entry.owner}` : '';
  const said = `${entry.name} is in ${doc.project} again${from}, without ${method}. Nothing was written, and your `
    + 'text is still in this tab.';
  return entry.webdevKind === 'text' || !WEBDEV_STUBS[method] ? said
    : `${said} Press ${method} under ${entry.name} in the Web Dev tree to add it, then save this tab.`;
}

function handlerStub(typeId: string): string {
  // The project library starts EMPTY, matching the zero-byte code.py the
  // Designer writes — a stub there would be this module inventing house style
  // for somebody else's codebase.
  if (typeId === 'script-python') {
    return '';
  }
  if (typeId === 'resources') {
    return WEBDEV_STUBS.doGet;
  }
  return HANDLER_STUBS[typeId] ?? '';
}

/**
 * The first error among a document's diagnostics, as the does-not-parse question words it, or undefined.
 * Severity 1 is Error, and only the gateway's real Jython parser reports one for Python: a warning never
 * stops a save.
 */
function fatalOf(diagnostics: LspDiagnostic[]): string | undefined {
  const fatal = diagnostics.find((d) => (d.severity ?? 1) === 1);
  return fatal ? `${fatal.message} (line ${fatal.range.start.line + 1})` : undefined;
}

/** What a merge took from the gateway, in words: `text` and setting names, as `compare` lists them. */
function listChanged(names: string[]): string {
  const settings = [...new Set(names)].filter((name) => name !== 'text');
  return [
    names.includes('text') ? 'the text' : '',
    settings.length > 0 ? `${settings.length === 1 ? 'setting' : 'settings'} ${settings.join(', ')}` : '',
  ].filter(Boolean).join(' and ');
}

/** Human-readable text for anything thrown by the client. */
function describe(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  return e instanceof Error ? e.message : String(e);
}
