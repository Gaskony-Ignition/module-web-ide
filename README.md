# Web IDE for Ignition

Write Ignition scripts in a real editor, in the browser, against the live gateway.

> **Not an Inductive Automation product, and not supported by Inductive Automation.** Independent work, largely built with AI tools and tested for one purpose on a limited subset of gateway versions and platforms. Take the ideas; fork and review it before it goes near production. Feedback is welcome in Issues; improvements are made where possible, but no support is guaranteed. [NOTICE.md](NOTICE.md) says more.

**Module ID**: `com.gaskony.scriptide` · Ignition 8.3; 2027 beta

---

## Why this exists

Ignition's Designer ships a script editor that amounts to syntax highlighting
and a completion popup in a Swing text area. Anyone who writes Python anywhere
else expects go-to-definition, symbol search, errors before you save, and a
console that runs what you just wrote.

So the gap is real, and it is worth filling from the other side: not "bring
your project to your IDE", but **bring a real IDE to the gateway** — no
install, no Designer, reading the API of the gateway that is actually running.

## What it looks like

![The Web IDE editing a project library script: a file tree on the left grouped by script type, a tab strip, and the Python source with syntax highlighting and line numbers](docs/images/editor.png)
*Editing a project library script. The left rail groups scripts by type and marks
inherited resources; the status bar shows the gateway, project and user, whether the language server is connected and the problem count.*

![Typing system.tag. brings up a completion list showing browse, configure, copy and more, each with its real parameter list, alongside a documentation panel describing the selected function](docs/images/completion.png)
*Completions come from **the gateway you are connected to** — real parameter names,
defaults and documentation, including functions from whichever modules that gateway
actually has installed. No static stub file can know that.*

![A deliberate syntax error: a marker on the right-hand ruler and a matching row in the Problems panel naming the error, the file and the line](docs/images/diagnostic.png)
*Errors are checked by the gateway's own Jython 2.7 parser, so Python-2 code —
`print "x"`, `except E, e:`, `10L` — is never wrongly flagged.*

![Two scripts open side by side in a split editor, each with its own tab strip, and a draggable divider between them](docs/images/split.png)
*Two scripts at once, in one window. Either pane can hold any open document, the
divider is draggable, and Ctrl+\\ splits and collapses it.*

![The Tests panel showing three discovered tests — two passed, one failed — with the failure expanded to show its assertion message and traceback](docs/images/tests.png)
*Jython tests, discovered and run on the gateway, failures kept apart from errors.*

![The Query tab against the Postgres_Test datasource: the schema tree expanded on a sample mill_shift_log table to show its columns, the SQL that was run, and a 20-row result grid with a Copy as TSV button](docs/images/query-browser.png)
*Ad hoc SQL against any configured datasource. Copy as TSV pastes a result grid
straight into a spreadsheet.*

![The Tags view in the side bar with a folder of memory tags and a UDT instance expanded, live values beside each tag, and the instance's Speed member open in an editor tab: a Properties form with Basic, Value and Numeric sections, the values inherited from the UDT definition shown in italic](docs/images/tag-editor.png)
*Tags edited the way the Designer edits them. A UDT member shows what it inherits
from its definition in italic; change one and it becomes an override with its own
Reset.*

![The Ignition Gateway home page navigation with a Web IDE entry alongside the other installed modules](docs/images/gateway-nav.png)
*It appears on the Gateway home page like any other module.*

## What it does

| Area | What it does |
| --- | --- |
| Editing | Project Library and Gateway event scripts (timer, message, startup, shutdown, scheduled, tag change), written through the platform's own resource API — no file stamping, no project scan |
| Execution | Run a buffer, a selection, or the active tab on the gateway, against the console's own project picker; streamed output, real tracebacks that open the failing frame, best-effort Stop, per-user isolation |
| Intelligence | Autocomplete and signature help from the running gateway's script registry; live error checking against the real Jython parser for Python, and CSS/JS/JSON/SQL/HTML by their own parsers |
| Navigation | Outline, go to definition (F12), quick open (Ctrl+P), project-wide search and replace, name-based find-references (Shift+F12), a Problems panel |
| Web Dev | All eight HTTP methods per endpoint, per-method settings, create and delete, plus the endpoint's static HTML/JS/CSS files |
| Named Queries | Create, rename and delete named queries and their folders in a project; edit the SQL, parameters, query type, database, caching and security; see an inherited query and override or discard the override; test with sample parameter values; the Python that calls a query sits in the next tab — see [docs/NAMED-QUERIES.md](docs/NAMED-QUERIES.md) |
| Query Browser | Pick a datasource, browse its schema-qualified tables and columns, and run ad hoc SQL with dialect-aware completion; sortable/filterable/resizable results with a cell viewer, Export CSV, auto-refresh, run-statement-under-cursor, and Save as Named Query; Stop on a long query, per-user history — Administrator only |
| Tags | A Designer-style tag browser in the side bar and tag editor tabs: create, rename, duplicate, copy/cut/paste, drag to move or copy, delete, write values, and import or export JSON or Designer XML. A Properties form follows the tag's value source, shows inherited UDT values with per-field Reset, refuses a number that does not fit the tag's data type and says what fits, and edits alarms, history, event scripts and parameters; a JSON tab shows the raw config — Administrator only, writes audited |
| Terminal | A real shell on a real pseudo-terminal on the gateway, gated separately from execution; root where the host already allows it, never more than the host allows |
| History | Per-user save history including the pre-edit version; unsaved buffers kept across a reload, crash or closed tab, one per browser window, and checked against the gateway's copy before saving; console run history kept across restarts |
| Safety rails | A save that fails to parse asks once; a save that removes or renames a function lists its call sites first |
| Export/import | Designer-compatible resource zips, proven by round-tripping through the real Designer |
| Split view | Two scripts side by side |
| Testing | Jython tests — decorators, twelve assertions, tag/query mocks, isolated per-run namespace — see [docs/TEST-FRAMEWORK.md](docs/TEST-FRAMEWORK.md) |
| Authoring aids | Eighteen snippets, six new-script templates, organise imports, live tag/schema completion inside strings, seven AST-based style checks |
| Console | ANSI colour, each run folds under its own header, export to a text file, optional timestamps |
| Collaboration | Presence — who else has a file open, from another browser or the Designer — and read-only git status in the tree; two people's changes to different parts of a script or query merge on save, and you are asked only where both changed one thing |
| Chrome | A VS Code-shaped shell: activity bar, side bar, editor tabs and a bottom panel |

Breakpoint debugging is deliberately **not** included: Ignition's only serious
debugger needs a running Designer.

The IDE's own chrome meets WCAG 2.1 AA except reflow below laptop width; press
**Escape then Tab** to leave the code editor. Details are in
[docs/INTERNALS.md](docs/INTERNALS.md#accessibility).

## How to use it

Download the signed `.modl` from the
[latest release](https://github.com/Gaskony-Ignition/module-web-ide/releases),
install it through the gateway's **Platform → System → Modules → Install or Upgrade Module**,
and restart the gateway — a newly installed module reports
`INACTIVE. PENDING RESTART` until you do.

`WebIDE-<version>.modl` is for Ignition 8.3,
`WebIDE-<version>-ignition2027.modl` for Ignition 2027 (same code). Each release
from 2.1.0 carries both files. Ignition 2027 is a beta (pre-release) from Inductive
Automation: the 2027 file is tested on 2027.2.0-beta4 only and may need rebuilding
for the final 2027 release. A gateway refuses the other version's file.

Then open **Web IDE** from the gateway's left-hand navigation. Sign in with an
account holding the Administrator role to edit and run; any authenticated user
gets navigation, completion and the problems list without the Run button.

You edit the gateway's own project library scripts, saved byte for byte as the
Designer saves them, so both can work on one project without noise in each
other's diffs.

---

## Requirements

- Ignition **8.3**, or the **2027 beta** with its own file
- A Gateway account with the **Administrator** role to edit or run scripts.

## Security

An Administrator using this module can do anything the Gateway JVM can do —
the Designer's existing threat model, not a new one. See [SECURITY.md](SECURITY.md)
for the threat model, what is enforced, and how to turn execution or the
terminal off.

## Build

```bash
./gradlew clean build          # the 8.3 file, build/WebIDE-<version>.modl; runs the frontend tests too
./gradlew build -Ptarget2027   # the 2027 file, build/WebIDE-<version>-ignition2027.modl
```

Requires JDK 17 and Node.js. Signing is skipped when no keystore is
configured; see `gradle.properties.template`.

## Licence

Apache-2.0 — see [LICENSE](LICENSE).
