# Internals reference

Detail behind the rules in `CLAUDE.md`. Read a rule there first; come here for
the mechanism.

## Execution isolation

Never execute user code through `ScriptManager.runCode()` — it leaks stdout
between concurrent users, because Jython's `sys.stdout` is a single shared
buffer. Use a private `PySystemState` per execution, with the manager's module
map copied and the copy's `sys` repointed at our own state. Both refinements
are load-bearing; removing either breaks isolation.

Catch `Throwable`, not `Exception`, around user code — a Stop raises a Java
`Error`, which escapes Jython's exception machinery entirely.

**An imported project-library module object is the gateway's, not the run's.**
`__import__` of a library module returns the manager's own object: the same
`id()` across separate runs, a module global set in one run read back by the
next, and `system` living in each module's own globals rather than in
builtins. Never write into one. The test runner executes each selected test
module's source into a namespace private to the run; when the source cannot be
read it falls back to importing and a mock then refuses rather than writing
into the shared copy. A mock reaches the test module's own namespace only —
production code the test calls has its own module globals and still reaches
the real gateway.

**Loading a library module moves the thread onto the platform's system state.**
Ignition loads a project-library module lazily, on first attribute access, by
running it through `ScriptManager.runCode` — which calls
`Py.setSystemState(manager.sys)` on the calling thread and never restores it.
The load can happen anywhere, including inside project code the console
called, so it cannot be intercepted; it happens only on a module's first use
after the library is (re)built.

- **Output: `RunOutputRouter`.** Each project manager's `sys.stdout` and
  `sys.stderr` are replaced, once, by an unbuffered `file` over a per-thread
  switch: a thread inside a Web IDE run writes to that run's capture, every
  other thread to the manager's original file. It stays a real `PyFile`
  because Jython's `print` fast path, including its flush after every print,
  only applies to one; it stays unbuffered so bytes are routed on the thread
  that produced them. The originals go back on module shutdown.
- **`sys`: `PrivateStateRunner.installImportHook`.** An import that loads a
  module itself (`from M import f`, `import P.sub`) is followed by a restore
  of the run's own state. A load at `M.f` is not, so after it the thread's
  system state is the platform's until the run ends.

There is no namespace-local builtins table in Jython — never write to
`__builtins__` in place. Every `PySystemState` shares
`PySystemState.getDefaultBuiltins()`, so a direct edit replaces a builtin for
the whole JVM. Copy the table, mutate the copy, set it on the state and in the
run's globals, and copy from the state's builtins, never from the namespace's
— the console's namespace outlives a run.

A test harness must never catch bare `except:` — a Stop and the execution
timeout arrive as a Java `Error`, not an `Exception`, and a bare handler
swallows it and carries on to the next test.

A test run's output needs three separate things, each of which fails
silently: run every import before any output (importing after printing loses
the whole run's output); re-assert the private system state after the imports
(an import leaves the thread on the platform's state); and flush from inside
the harness (Jython buffers `sys.stdout`, and the runner's tail-flush does not
reach that buffer on a batch run). A batch run passes no output listener —
streaming needs a socket, and a listener from an HTTP request thread is never
called.

## Byte fidelity and the export format

Scripts are written byte-identical to the Designer: no tab-to-space
conversion, no trailing newline added or removed.

The export zip's entry paths come from `HandlerSupport.encodePath`, never
`ResourcePath.getPath()` — the latter drops the module and type. In the
Designer's own format the paths are the index; there is no manifest. See
`docs/EXPORT-FORMAT.md` for the measured shape of that format.

An uploaded archive is checked decompressed, and traversal is refused rather
than sanitised — a `..`, an absolute path or a backslash names an error rather
than being stripped, because these become `ResourcePath`s, not filenames.
`ZipInputStream` does not throw on non-zip data; check the `PK` magic.

A PEP 263 coding declaration breaks the parse: everything here parses from a
`StringReader` (Unicode text), and Python 2 refuses a coding declaration in
one. `ModuleSymbols.neutraliseCodingDeclaration` changes only the word
`coding` to one of the same length, because every reported position is a
range in the editor. The same neutralisation is applied in the test-run path
(which compiles via `Py.java2py`, a Unicode string) and deliberately left
alone in the script console path (which compiles a Java String — a byte str —
and never had the problem).

## Terminal

The terminal tries for root and cannot force it — a process cannot raise its
own privilege. Two routes, both decided by the host: the Docker daemon (asks
for an exec with `User:"0"`), or `sudo -n` where the host grants it (`-n` is
load-bearing — without it a prompting host hangs the shell). These are not
the same risk: sudo grants root inside this container; the Docker socket is
the daemon's full API as root on the host, which is the larger grant despite
being the tidier mechanism. Keep them on separate switches.

Resize a Docker exec after the attach, never before — the daemon has no exec
session to size until the attach happens. `Tty: true` on a Docker exec both
gives the shell a real pty and makes the attached stream raw; `Tty: false`
multiplexes stdout/stderr behind a frame header that reaches xterm.js as
garbage.

Closing the hijacked attach does not kill the shell — the Engine API has no
"kill this exec", so the daemon keeps the process running, detached, under a
host pid this JVM cannot see or signal. A close sends ETX/EOT/`exit`, polls
briefly, then always runs a root sweep exec that walks `/proc/*/environ` for
the terminal's own tag and kills what it finds.

## Git status

`GitProbe` reads the working tree with JGit at
`<dataDir>/projects/<Project>/.git` — the same path `module-git`'s
`GitManager.getProjectFolderPath` resolves. An unresolvable HEAD makes JGit
report every tracked file as untracked; check `getFullBranch()` before asking
for status.

## Presence

The Designer feed reaches an internal platform type
(`DesignerResourceSessionEvent`, in `gateway.jar`, not the SDK) by class name,
and could stop matching after a patch release with nothing failing anywhere.
`PresenceSweep` from `GatewaySessionManager` is the supported floor under it.
A presence subscriber sees the whole gateway's event bus (Guava dispatches by
parameter type, so the listener subscribes to `Object`) and must never throw.
The registry is keyed on the resource path, never the session id, which stays
server-side.

## UI conventions

The UI font never comes from a theme pack — a pack names a typeface as part
of a brand, and applying one can set the whole IDE in a serif the palette
never intended. A theme here is a palette, not a typeface.

`[hidden]` is forced globally in `index.css`. Several components stay
mounted-but-hidden to keep state (the editor under a maximised panel, an
inactive panel tab, a non-active CodeMirror view), and the user agent's
`[hidden]` rule loses to any `display:` rule in our own stylesheet without the
`!important`.

Never set `-webkit-font-smoothing` — it is macOS advice; on Linux it forces
greyscale over the platform's subpixel default. `ui-monospace` must never
lead `--font-mono` — Chrome on Linux does not recognise it and can resolve it
to a proportional face.

### Dialogs, messages and the gateway's identity (2.1.0)

Every dialog is `components/Dialog.tsx`: backdrop, `role="dialog"` (or `alertdialog`), the Tab trap and Escape
from `dialogA11y.ts`, and focus returned to the opener. The opener is read during the first render, not in an
effect, because an `autoFocus` input has already taken focus by the time effects run. It takes each dialog's own
class names rather than owning a look, because a class name is a shared claim and the live suites select on them.

A result or an error is `Notice` state in the workspace, drawn as a strip under the toolbar. Errors have no timer,
nor does a save that took something from the gateway into the tab (`stays`);
anything else is cleared after `NOTICE_TIMEOUT_MS` (8 s). Live suites read `.workspace-notice` within that window.

`lib/environment.ts` holds the gateway name, the site's environment label and the production flag the session route
returns, and the once-per-session confirmation: `confirmProduction()` is awaited by the console's three run paths,
the Query Browser's manual runs and the terminal's open, never by an auto-refresh tick. The answer is remembered in
`sessionStorage` per gateway name (a pop-out tab inherits it from its opener). It is a prompt for the person at the
keyboard and the server enforces nothing extra.

Writes through the IDE (`push` in the script, named query and Web Dev handlers, the rename, and the import) call
`HandlerSupport.auditChange`, which records action `script-ide-write` with the actor, address, resource and kind of
change through the same `ExecAudit` profile lookup as an execution. It never carries source and never undoes a write.

### Trees, Save and Stop (2.1.0)

`components/treeModel.tsx` is the one keyboard and menu model for the script, named query and Web Dev trees. A row is
a button carrying `data-tree-key`; each tree gives `useTreeModel` a `resolve(row)` returning what can be done to it
(create, rename, remove, why not, and extras such as Export). Rows stay buttons and the container has no `tree` role: that
role needs `treeitem` children, which would change every row's accessible role and hide them from everything that
finds them as buttons.

`saveAll` in the workspace is the one Save. It writes the body, then the settings against the signature the body
write left on the document (one signature covers both), and does not send the settings if the body did not land. Body
and settings take one turn in a per-tab queue. Ctrl+S inside an editor calls it, a window-level Ctrl+S calls it where no
editor took the key, and so does Save and close.

`ExecutionService.requestStop` sends the Jython interrupt, then repeats it every 250 ms while the run is listed. The
interrupt is consumed by the first frame it meets, so one sent while the run is still setting up is lost and the script
then spins; the repeat is what makes a Stop reliable. It stops being sent when the entry goes or the run is abandoned.

## Saving

- **One write at a time per tab, body and settings alike.** A Ctrl+S while a save is on the wire waits for
  it, then sends the signature that save returned. The waiting save writes the buffer as it is when its turn comes, not as it
  was at its own Ctrl+S: text typed in between is written by it too, as most editors save the current
  buffer. Such text is still parse-checked, so half-typed code that does not parse gets the does-not-parse
  question rather than going straight to the gateway.
- **A save is judged on the parse verdict for the text it saves.** It waits for the language server's
  publish of the current document version (up to 10 s, and not at all while the socket is down), showing
  "Checking that … parses before saving…". With no verdict it uses the latest known one and the "Saved"
  notice says the file was saved without a parse check.
- **A write's answer carries a signature only while the gateway still holds what was written.** Another
  user's write can land between the push and the re-read for the signature; handing theirs back would let
  the next save pass `If-Match` over them. With no signature the client keeps the one it sent, so the next
  write is refused and merged. This holds for scripts, their settings, a query's SQL and settings, and Web Dev settings
  (`HandlerSupport.signatureIfStillOurs`, which compares the whole resource, since one signature covers it all), and for
  tags (`TagRouteHandler`, which compares what was sent with what was read back, both through the platform's parser).
- **A newer copy on the gateway is merged, by one rule** (`workspace/merge.ts`), for the text as a whole and for each
  setting: where mine is still what was last read, take theirs; where theirs is, keep mine; only where both moved, to
  different values, ask. A tag's text is compared as JSON, so key order and spacing are not a change. A refused save, the 20 s watch, a pull, Pull all, a rename and both answers of the conflict
  dialog all use it, and the text, the settings and the signature are only ever rebased together. A save with nothing
  to ask about is sent once more in the same turn. The watch takes settings without a word but leaves a text that moved
  to the bar. "Keep mine" reads the gateway again first, and asks again if what is in question has changed.
- **JSON the page reads and writes back goes through `lib/exactJson.ts`**, not `JSON.parse`: tag configurations, a named
  query's settings and its test run's result hold 64-bit whole numbers, which a JavaScript number rounds beyond 2^53. There they
  are a `bigint`; a Float4, Float8 or Double stays a plain number. Beyond 64 bits the page refuses the value and the
  gateway answers 400. Script and Web Dev settings hold none that big (the gateway caps them), and tag values and Query
  Browser results that big arrive as text. The results grid's cell viewer lays out JSON text without reading its numbers
  (`lib/cellText.ts`), so they show, and copy, as the database wrote them.
- **A write that names a signature never creates.** With `If-Match` and nothing at the path the gateway answers 404
  (`HandlerSupport.refuseUnlessCreating`): the script or query was renamed or deleted, and writing it would bring it
  back. A create sends no signature. An inherited resource counts as being there, so a first override still works.
  An unsigned create over one is a 409: the page had not seen it.
- **Nothing overrides an inherited resource unasked.** A rename or an import onto its name is refused until the request
  names that path in `override` (`HandlerSupport.unconfirmedOverride`); the page asks and sends it again
  (`OverrideDialog`). Every write over one the parent marks `overridable: false` is a 409 with `locked: true`, because the
  platform takes the copy and goes on using the parent's (`refuseIfLocked`). That holds for a copy the project already
  had, and comes before the signature check: the page has read the parent's signature, so a conflict would be the wrong
  reason. The page shows a `locked` refusal as it is and does not merge.
- **A tag's bound data type is read from the running tag** (its `DataType` property), which has every parameter filled in,
  also through nested instances. Where that cannot answer, the write is compared with what was stored
  (`TagRouteHandler.valuesNotKept`), since the platform answers Good and stores null.
- **A new UDT instance's own values are judged by the definition, then by the running tag** (`NewTags`). Before the write the
  definition's member gives the type, with a binding filled in from the instance's String parameters. That is skipped when
  the document brings definitions of its own, and does not reach into an instance inside another. After the write the
  running tag's `DataType` is there at once: the platform stores 3.0E9 in a bound Int4 member and reads 0, so comparing
  the stored configuration is not enough. Rename answers `Good("folder/new name")`, which is how the renamed tag is found.
  Every create and import is read back, XML too, and a tag of the document that is not there is named. That is one batch of
  readings (`Readings`): a tag's value, and each setting as the property of its name, `a/b.EngUnit`. Only a tag that does not
  read as it was sent, and what readings cannot tell (definitions, tables, documents, alarms, a tag that is switched off), has its
  configuration read and compared. A reading takes some 4 microseconds and a configuration 50, because the platform copies each
  one by way of a stream, one after the other. A reading does not wait for what the write has left to do, such as a tag's
  old value that comes back, so one configuration is read first: that one does.
  **A reading is not always the value that a tag has stored**: scaling shows another number, a deadband the last one that
  differed enough (0.0001 by default), and a tag that is off, beyond an engineering limit or of no good quality shows none or one
  that is not to be trusted. `Before` asks for those settings and reads the configuration of each tag that has one of them.
  `defaultValue` is no way round: it is the value of the last save, not of the last write. What was there before the write (`Before`) is read in the same way. With Ignore the
  platform leaves out all that a new instance's members are given, so what is missing is compared with the reading. Whether an instance that has a wrong value is there already, and so is
  left alone, is looked up only when a wrong value was found.
- **Abort stops at a tag, not the import**: the platform makes every other tag, puts what is new in folders that are there, and
  merges `_types_`. What was there is read before the write and what was made after it, and the answer is made from the two;
  the platform's own refusals of those tags are left out of it. Ignore even adds a definition's new members.
- **An import with Rename gets its new folder names from us** (`KeepBoth`). The platform's import (`importTagsAsync`,
  `system.tag.importTags`) renames a taken folder and then drops its tags and puts its instances and folders in the old one,
  and it can give two numbered instances one new name. The names of all taken top-level tags are therefore changed in the
  document, JSON or XML, before it is sent, and with them every type ID whose definition the document has. Full paths in
  references, expressions and alarms are left as they are. Creates and imports into one provider take turns, so a free name
  stays free; if another writer takes it, the platform's own renaming shows in its answer and is said. `saveTagConfigsAsync` renames a folder whole, but wants definitions in order: with a derived one
  first it makes `m_duplicate_1` beside the inherited `m`. It also replaces definitions when it is given `_types_` with
  Rename, so a create refuses that. A definition imported at a provider's root lands in `_types_`.
- **A whole number beyond 2^53 is sent as text where the document names no data type** (`ExactNumbers`): the platform reads
  a number there as a double, and text by the member's own type. That covers the children a save sends along.
- **An explicit null in a tag's configuration is an override**, and Gson leaves it out unless told otherwise. A document that
  goes on is written with `HandlerSupport.WHOLE_GSON`, and only when something in it changed.
- **A write can leave the old value**, and the platform answers Good. When only one of the two configurations says
  `"enabled": true` it goes on with the value the tag had, and a tag that becomes a memory tag again gets the one it once had
  as such, which nothing shows before. So a tag that still has its old value, or changed its value source or data type and has
  another value than the one sent, is saved again: a merge of the value alone, for that tag only (`NewTags.saveStayed`). It
  looks again after that, up to three times. What does not help is said. So is the value of a deleted tag that comes back in a new one: a tag made at a path
  where one was deleted a moment before gets the old one's value about once in 250 times. Tests must not use such a path. A value that is newer than the platform's answer is somebody else's and is left alone. What is not
  told apart: a write to a tag that stops being an expression, OPC or reference tag, while that very import still runs.
- **The platform's own parser says how it reads a value** (`TagRouteHandler.asRead`): what `toTagConfiguration` makes of a
  document is what an import of it stores. But it reads a value whose data type is named beside it in another way than a
  running tag reads one without, or a write: 1 and "yes" are false for a Boolean by the first and true by the second, "1e3" is 1000
  and 1, `[5]` for an Int4 is 5 and nothing, and the text `[1, 2]` is no list by the first and one by the second, with a comma and
  a space between two values (`[1,2]` is 12). `ValueTypes` holds which values each type keeps by either reading; one that would be
  stored as another is refused before the write, by the named type, the definition's, or the one that the tag has. 0 and 1 are
  sent as false and true. What the platform reads rightly is never refused, and nothing is said of a value whose tag has its value
  from elsewhere: the platform leaves the last one of a memory tag in the configuration of an expression or OPC tag.
- **A tag without a value that gets another data type gets `"value": null` from the platform.** That is not another user's save:
  the signature after a save is compared without it.
- **A member's new data type rewrites the instances' own values**, in their configuration too: 70000 is 0 for an Int2. A save or
  an import that changes a definition's data type, or a parameter that one is bound to, reads all own values of the provider
  before (`OwnValues`), and names those that are another value now and that the new type does not hold. That it is another value
  is not enough: a script may be counting there. The platform has no way to keep them. This one read of all configurations takes about
  0.2 ms an instance; it is left out when the document gives the definition the data types that it has.
- **A value from the definition becomes the instance's own with another data type** (`Inherited`): the platform converts it and
  stores the result in the instance, whether the type is the member's own, its definition's or a parameter's. Nothing is stored
  before, so the value is taken from the definition (`Before.members`, which follows derived definitions and nested instances) and
  compared with what the member has after the write. A save of the member is refused beforehand when the type does not hold it;
  when it does, the signature after the save is compared without the platform's copy, as with its null above. A value that the
  same document gives the definition or the instance is that document's doing and is not called lost. A definition keeps 70000
  in its configuration under an Int2, and its instances read 0: that is said as "still has", but only of a memory
  member of the definition that is written, and only when this write gave it another data type. What an earlier write left, or an
  OPC tag or an expression does not use, is nothing that this write did. A member's table is text in its configuration, so it is
  compared as JSON and not as text, and a Float4's 0.1 is 0.10000000149011612 in a Float8.
- **A merge joins alarms by their name and event scripts by their event**, and keeps those that the document does not name; an
  alarm's own settings are joined too. Every other list or object is replaced whole: permissions, custom properties, a Document.
- **The platform adds `defaultValue` to a tag that becomes a memory tag.** As with the null above, a save's signature is compared without
  one that was not sent. An empty DataSet field of the form takes any such copy out with it, or the platform would put it back: the
  tab goes on sending the one that it opened with.
- **A DataSet can hold a Document, and the platform cannot write that as JSON.** A Document's value that stays in a tag which
  becomes a DataSet, by a merge or through its definition, is a table with one cell of type `Document`. `TagUtilities.toJsonObject`
  then ends in a `StackOverflowError`. Read a tag's JSON through `TagJson` only: it writes such a cell as text. The stored
  value stays as it is until the tag is saved, so anything else that uses that writer still fails on it.
- **A folder without a tag in it is taken for one of definitions** by the platform's import. `BareFolders` takes it out of the
  document and saves it.
- **An XML export writes a member's number with commas** (`1,234,567`), a list as a table, and a null and an empty text alike.
  The read-back of an XML import says only what surely differs.
- **`scripts/testing/tag_documents.py` makes up files from a seed** and holds a model of the five choices, written from their
  words. The tag editor suite runs 24 of them with every choice. Raise the range in `random_documents` to look further.
- **Each browser window keeps its own drafts and clears only those** (`workspace/drafts.ts`). A page load is a new window
  with a new id, which is part of the key. The drafts of a window that is gone wait in the Restore bar until a tab holds
  their text or the user discards them. Which windows are open is asked on a BroadcastChannel (it works over plain HTTP,
  where Web Locks does not); one that answers late takes its drafts out of the bar, and one the browser had frozen writes
  its drafts again when it is shown or gets the focus. Where the browser refuses the channel (site data blocked) the window
  goes on as the only one. Restore never writes over other unsaved text in a tab; a draft whose script is
  not on the gateway opens as a new unsaved one.
- **A full store drops this window's other drafts first and waiting ones last**, since a waiting one may be the only copy.
  The page says so when a waiting draft went, or when unsaved text has no copy at all; a dropped draft can still be
  restored until the window closes.
- **Renames and folder moves, tags included, take the turn of every tab they move**, and the queue is kept by tab (`tabId`), not by path:
  a save under way finishes at the old path first and one asked for meanwhile goes to the new one. A rename with no
  answer is looked for in the listing, then and at the next refused save. A signature covers the path, so a tab that
  follows is read again before it is saved. Tags have no listing, so both ends of the move are read instead, tag by tag:
  a move of several can land in part. After a refusal only the tags with an open tab are read. `workspace/moves.ts` decides which tabs
  follow, and never leaves two tabs on one path: a tab at the destination with nothing unsaved closes, and if both hold
  unsaved work the renamed one stays at its old path and the page says so.

## Accessibility

The IDE's own chrome meets WCAG 2.1 AA — keyboard reach, focus rings, labels, contrast and text size — except
for reflow below laptop width, which this full-screen IDE layout does not target. The code editor (CodeMirror)
keeps its own keyboard model rather than fighting it: press **Escape then Tab** to leave it (Escape first closes
an open Find/Replace panel, if one is open).
