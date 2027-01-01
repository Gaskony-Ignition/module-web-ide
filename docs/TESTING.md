# Testing

Two kinds of test live here. The unit suites run anywhere with a JDK 17 toolchain and Node, with no gateway.
The live suites drive a real Ignition gateway with the module installed. Unit tests are extra: no row of the
action inventory below counts as covered by one, because a mock or an in-process Jython stands in for the
gateway or the browser the row names.

## Unit suites

```bash
./gradlew --no-daemon :gateway:test      # Java (JUnit 5); no test is skipped
./gradlew --no-daemon :web:frontendTest  # Vitest on the real Vite 8 / TypeScript 7 tree
./gradlew --no-daemon :web:frontendLint  # oxlint over web/
./gradlew --no-daemon :gateway:verifyPackaging   # opens the built .modl
./gradlew --no-daemon clean build        # all of the above, plus Checkstyle and SpotBugs
```

`:gateway:test` is JUnit 5 with Mockito and AssertJ. It covers the route handlers, the language server, the
execution service and its private Jython state, the test harness, the terminal policy, presence, history and
the Git status probe. The real-scripts checks in `PlatformApiRealScriptsTest` and `UnknownNamesRealScriptsTest`
run over `gateway/src/test/resources/real-scripts/`: project scripts copied unchanged from the public
`Gaskony-Ignition/demo-alarms` (92d42a4) and `demo-3d-cad` (ec2d5f3) repos. `SI_REAL_SCRIPTS=<folder>` runs
them over another folder of `.py` files.

Two Java tests were racy and were fixed in 2.1.0 rather than listed: `GitStatusRegistryTest.aChangeNotifiesExactlyOnce` rewrote a
file with the same length inside the commit's mtime second, which git's index cannot tell from an unchanged file (the test now
moves the mtime on, as a real later edit does), and `ExecutionServiceTest` "submit returns while the script is still running,
and Stop then lands" read the running count before the worker had removed its entry (it now waits for it, which is the design:
the entry stays while the thread can still be stopped). The test heap needs no setting: the suite passes at the default.

`:web:frontendTest` runs Vitest under jsdom (no test is skipped): components, the API clients against fakes,
the workspace state and the SQL and CSV helpers. The HTML syntax check reads
`web/src/components/__fixtures__/cell3d.html` (from `demo-3d-cad` at ec2d5f3); `SI_HTML_CORPUS=<file>` points it
at another page. `npm ci` runs first whenever `web/package.json` or
`web/package-lock.json` change.

`:web:frontendLint` is `npm run lint`: oxlint with `web/.oxlintrc.json`, and any finding fails `./gradlew build`. ESLint is not
used because typescript-eslint does not support TypeScript 7. On are oxlint's `correctness` rules for TypeScript and React, with
`rules-of-hooks` and `exhaustive-deps`; a dependency left out on purpose has a disable comment giving the reason. Off are:

- the accessibility plugin (`jsx-a11y`), whole. It reports about 70 places, most of them `prefer-tag-over-role`,
  `no-noninteractive-element-interactions` and `no-noninteractive-element-to-interactive-role` on the trees, menus and dialogs,
  whose roles and keyboard handling the live suites check;
- the React Compiler's rules (`refs`, `set-state-in-effect`, `immutability`, `preserve-manual-memoization`): this app does
  not use the compiler;
- `no-unsafe-optional-chaining` in tests, where the throw it warns of is a failed test.

`:gateway:verifyPackaging` runs `ModuleJarPackagingTest` against the `.modl` that `zipModule` builds, and
fails if there is none. It is wired into `check`, and `:gateway:test` excludes that class so the guard cannot
skip quietly. It asserts no Jython, Jetty, servlet API, SLF4J or Ignition class is packaged, that the SPA is
in the jar and that both Jython test-harness resources are.

## Two files: 8.3 and 2027

Each release from 2.1.0 carries both files. Ignition 2027 is a beta (pre-release) from Inductive Automation,
and the 2027 file is tested on 2027.2.0-beta5 only. `./gradlew build` builds the 8.3 file (`WebIDE-<version>.modl`, requires Ignition
8.3.0); `./gradlew build -Ptarget2027` builds the 2027 file (`WebIDE-<version>-ignition2027.modl`, requires
2027.2.0); `-Ptarget2027=false` builds the 8.3 file. Same source and bytecode (8.3 SDK, Java 17); only
`module.xml`'s `requiredIgnitionVersion` and the file name differ. JUnit runs in whichever build comes first. In the same
checkout, with no `clean` in between, the second finds the same classes and reports `:gateway:test` UP-TO-DATE, which means the
first build's pass stands for both, not that the tests ran again (`--rerun-tasks` runs them). In another checkout, or after a
`clean`, they run again. Vitest, the lint and `verifyPackaging` run in every build. A gateway refuses a module whose required
version is another major, so each file is tested on its own version, one gateway at a time:

```bash
python scripts/testing/run_live.py                                                          # 8.3.10, the 8.3 file
IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5 python scripts/testing/run_live.py # 2027, the 2027 file
```

`IGNITION_IMAGE` picks the gateway (default `inductiveautomation/ignition:8.3.10`). `run_live.py` picks the
unsigned file for that version by exact name (`WebIDE-<version>.unsigned.modl`, or
`WebIDE-<version>-ignition2027.unsigned.modl` for a 2027 image: a glob of `WebIDE-*.unsigned.modl` matches
both), and `docker_rig.py up` refuses, before a container starts, a file whose `module.xml` requires another
major than the image. The Suites rows `live-release` and `live-release-2027` are the signed runs of each.
Every action row of the inventory names three suites: its 8.3 suite (`live-tag-editor` and so on, run against
an 8.3.10 gateway), `live-release`, the whole run on 8.3.10 with the signed 8.3 file, and `live-release-2027`, the
whole run on 2027.2.0-beta5 with the signed 2027 file. The one exception is the Install row for the refusal runs,
which names `refusal83` and `refusal2027`. Every action is covered on both versions, and `modules/test-gate.sh`
needs a pass of each suite for HEAD.

Each gateway must also refuse the other version's file (the Suites rows `refusal83` and `refusal2027` do this
with the signed files):

```bash
python scripts/testing/docker_rig.py refuse build/WebIDE-<version>-ignition2027.unsigned.modl                     # 8.3.10
IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5 \
  python scripts/testing/docker_rig.py refuse build/WebIDE-<version>.unsigned.modl                                # 2027
```

`refuse` installs the file the same way, clicks through commissioning, and passes only if the gateway logs
`Module "Web IDE" requires Ignition ... and is not compatible with Ignition ...` and `/data/scriptide/` answers
404 (no answer at all is a failure); it then removes the container.

The source also compiles against IA's 2027 SDK (`2027.2.0-beta1`, which needs JDK 25: set `ignition` in
`gradle/libs.versions.toml` and the toolchains to 25). That is a manual check, not part of the build; the
shipped bytecode stays on the 8.3 SDK and Java 17. On 2027 the gateway UI is under `/app/...` and login is two
steps; the harness's login, commissioning and module checks work on both versions unchanged.

## Live suites

Each script logs in to a real gateway with Playwright at a 1366x640 viewport and drives it (every suite at 1366x640; only the login helpers use a larger window). **One command**, with
only Docker and Python (the module must be built first: `./gradlew zipModule`, which needs a JDK and Node):

```bash
python scripts/testing/run_live.py                 # every suite, then check_inventory.py, then clean up
python scripts/testing/run_live.py shell console   # chosen suites only (short names or file names; deploy_gate always runs first; an unknown name stops the run)
python scripts/testing/run_live.py --keep          # leave the gateway running to look at it
IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5 python scripts/testing/run_live.py   # the same on 2027 with the 2027 file
SI_SIGNED_MODL=$PWD/build/WebIDE-<version>.modl python3 scripts/testing/run_live.py   # release run on the signed file (below; the Suites rows pick it by name)
```

It makes `scripts/testing/.venv` with Playwright and Chromium on first use, runs `docker_rig.py up` (below),
requires `deploy_gate.py` to print PASS before it goes on, runs the suites, and removes the containers. Its exit
status is 0 only if every suite and the inventory check passed. The suites create the fixtures they destroy and
clear their own first.

A release run on signed files that were built somewhere else still needs a build of the same commit here first:
`deploy_gate.py` compares the bundle the gateway serves with `web/build/generated-resources/mounted/index.html`, and
without one it stops at `FAIL: no local build to compare against`. Check out the commit, run `./gradlew :web:viteBuild`
(or the whole `./gradlew build`, which builds unsigned when no keystore is set), then copy the signed
`WebIDE-<version>.modl` and `WebIDE-<version>-ignition2027.modl` into `build/`. The gate's FRONTEND line then names
the `index-<hash>.js` that the signed file's `web-<version>.jar` carries under `mounted/`.

At 2.1.0 a full run is 16 suites plus the inventory check and records 1011 checks (`validate_flows.py` 28 of them),
on `inductiveautomation/ignition:8.3.10` with the unsigned 8.3 file and on `inductiveautomation/ignition:2027.2.0-beta4`
with the unsigned 2027 file: the same check names on both.

To use a gateway you already have instead, copy `scripts/testing/config.local.json.template` to
`scripts/testing/config.local.json` and fill in the gateway URL, container name and an Administrator login, install
the module (`install_via_webui.py` for a signed one) and confirm `deploy_gate.py` prints PASS. The rest of this
section says what each suite needs of that gateway; `docker_rig.py` provides all of it.

Beyond that:

- `live-deploy-gate` needs only the gateway and a local build to compare the served bundle against.
- `live-p1-p2` needs a mutable project, and `docker exec` access to the container to read the saved bytes.
- `live-lsp` needs a mutable project.
- `live-query-browser` needs a database connection named `Postgres_Test` (set `SI_QB_DATASOURCE` to
  `MySQL_QB_Test` or `MSSQL_QB_Test` for the other dialects; Refresh tables is checked on all three), the
  `Template` project, and `docker exec` access. It creates and deletes temporary gateway users and edits
  `policy.properties` then restores it.
- `live-query-browser-mysql` needs two datasources on one MySQL database, `MySQL_QB_Test` and `MySQL_QB_Multi`, the
  second with `allowMultiQueries=true` on its connect URL. `docker_rig.py` makes both on a throwaway MySQL
  (`qb-mysql-<rig>`) with the MariaDB driver the stock image ships. It creates and drops only `scriptide_qbm_*` tables.
- `live-console` needs a mutable project and writes then deletes the library module `e2e_run.runfile_probe`.
- `live-tests-panel` needs the same, plus the `default` tag provider, `Postgres_Test` with the `oi_customer` table, and
  `docker exec` on the rig's Postgres (`qb-postgres-<rig>`). It writes then deletes `e2e_run.test_framework`, the tag
  `ZZ_e2e_run_tag` and the row `E2E-RUN-ROW`.
- `live-terminal` needs `docker exec` on the gateway container, to check a closed shell's process is gone.
- `live-named-queries` needs `Template` and `Other` (it makes `Template` inherit from `Other` for the discard-override check and puts both `project.json` files back), `Postgres_Test`, and `docker exec` access. It creates only `NQ_V/` queries.
- `live-web-dev` needs `Template` and `docker exec` access. It creates endpoints `wd_validate` and `wd_text`; the gateway must have the Web Dev module (the stock image does).
- `live-workbench` needs `Template`, `Postgres_Test` and `docker exec` access, and Chrome's own headless mode (`channel="chromium"`, which Playwright installs with Chromium) for the pop-up blocker check. It creates only `wbx/` library scripts and logs one WARN line.
- `live-editor-library` needs a mutable project `Template` (and `Other`) and `docker exec` access. When missing it writes two
  scratch projects, `EdParent` (inheritable) and `EdChild` (inherits it), into the gateway's projects folder and picks them
  up with `system.project.requestScan()` run from the IDE's own console. It removes its scripts and event scripts from
  those projects before and after, and uses a fresh package name per run because the save history it creates outlives the files. `SI_ONLY=t_inherit,...` runs chosen sections.
- `live-editor-buffer` needs the same projects, `docker exec`, and a local `git` (the gateway image has none, so it builds a
  repository from a copy of `EdChild` and streams the `.git` folder in). It records every WebSocket frame the page sends and
  receives and asserts on them, opens a second logged-in browser for the presence checks and a third, with its cookies cleared,
  for the session-ended banner. Its scripts live in the package `edbuf`. `SI_ONLY=t_sync,t_navigation` runs chosen sections.
- `live-shell` needs `Template` and `docker exec` access. It writes `policy.properties` (environment label and production
  on) and removes it again, and creates only `shellx/` library scripts.
- `live-flows` needs `Template` with a Postgres datasource `Postgres_Test`, and `docker exec`. It creates `shellflow/` library scripts, a `ShellFlow/` named query and a timer script `shellx_timer`, and removes them.
- `live-tag-editor` needs the `default` tag provider with a writable `[default]` and `[default]_types_`, and
  edits `policy.properties` then restores it. It creates only `ZZ_e2e_*` tags.

To prove a live check can fail, put the old product behaviour back in the source, build, and run the suite: the check
must fail. Say in the commit which source change was used. No suite or product switch does this. The changes
worked out so far, for `live-shell`, `live-tag-editor`, `live-editor-library` and `live-named-queries`, are listed below.

`route_probe.py`, the ROUTES check in `deploy_gate.py` and the FRONTEND check only show that a route is mounted or
the bundle is current. They do not check what a route returns, so they carry no row here except the SPA
catch-all. A `<...>` in a Test cell stands for a name the script builds at run time. A covered row means the
named check does the action on the real gateway, over REST or a socket, or by clicking the real page, and asserts
the result.

### Source breaks for live-shell

One source change per check. Make it, build with `./gradlew zipModule` (add `-Ptarget2027` for the 2027 file), and run
`live-shell` on a throwaway gateway: the named check must be the first to fail, or, where its row says "must fail", fail
after an earlier check that shares the change. `zipModule` compiles the page and writes the unsigned file `run_live.py`
picks; Vitest, the lint and the Java tests, which some of these changes fail, hang from `check`, which only `build` runs.
The page does not compile with an import, parameter or variable left unused, so a row names those to remove too.
A later step that needs the missing control can then stop the suite, so changes in different groups are not combined. *Run* is the date and commit of the last run that showed it, or "not run". Paths are under `web/src/` unless a
row says otherwise. Checks not listed have no source change worked out yet.

**Shortcuts** (`workspace/Workspace.tsx`, the window's `onKeyDown`)

| Check | Source change | Run |
| --- | --- | --- |
| shortcut: Ctrl+B hides and shows the side bar | The `key === 'b'` branch without `setRailOpen` | not run |
| shortcut: Ctrl+J toggles the panel and Ctrl+` opens the terminal tab | The `key === 'j'` branch without `setPanelOpen` | not run |
| one Save: Ctrl+S writes the script's text and its settings, each on the gateway's disk | `saveAll` without the line that calls `saveAttributesNow` | not run |
| one Save: Ctrl+S with the focus in the script settings strip writes the setting | The `key === 's'` branch without its `saveAllRef.current(uri)` line, and without `uri` and `takenByAnEditor`, then unused | not run |
| one Save: Ctrl+S with the focus in the named query's settings writes them | The same; must fail | not run |

**Production question**

| Check | Source change | Run |
| --- | --- | --- |
| production: the first run asks which gateway, and nothing is sent while it is open | `components/ScriptConsole.tsx`, `doRun` without the `productionUnconfirmed()` block | not run |
| production: Continue runs it on the gateway (output 42), and the second run is not asked again | `components/ScriptConsole.tsx`, `doRun` without `if (ok) runRef.current(selectionOnly)`, and its unused `ok` parameter | not run |
| production: a shell asks before opening, and Cancel opens none | `components/Terminal.tsx`, `Promise.resolve(true)` in place of `confirmProduction()`, and without the unused import of it | not run |
| production: a Query Browser run asks first, and Escape sends no query | `components/QueryBrowser.tsx`, `doRun` without the `productionUnconfirmed()` block, and without the unused imports of it and of `confirmProduction` | not run |
| production: Continue runs the query on the gateway and the result is the database's answer | `components/QueryBrowser.tsx`, `doRun` without `if (ok) doRunRef.current(...)`, and its unused `ok` parameter | not run |
| production: Run all in the Tests panel asks first, Cancel has the focus, and Escape sends no run | `components/TestsPanel.tsx`, `start` without the `confirmProduction()` line, and without the unused import of it | not run |
| production: Continue runs the tests on the gateway and the test passes | `components/TestsPanel.tsx`, that line as `if ((await confirmProduction()) !== null) return;` | not run |
| production: a named query's test Run asks first, and Escape sends no query | `components/NamedQueryEditor.tsx`, the test's `run` without the `confirmProduction()` line, and without the unused import of it | not run |
| production: Continue sends the named query test to the gateway | `components/NamedQueryEditor.tsx`, that line as `if ((await confirmProduction()) !== null) return;` | not run |

**Dialogs and messages**

| Check | Source change | Run |
| --- | --- | --- |
| dialog: Escape closes it and focus returns to the button that opened it | `components/NewScriptDialog.tsx`, `onClose={() => {}}` | not run |
| messages: an import error is shown in full, wraps, and is still there after the success timeout | `workspace/Workspace.tsx`, the notice timer's effect without `notice.kind === 'error'` | not run |
| messages: Dismiss clears it | `workspace/Workspace.tsx`, the "Dismiss message" button's `onClick` does nothing | not run |
| beforeunload: closing the tab with an unsaved edit asks first | `workspace/Workspace.tsx`, `onBeforeUnload` with `if (false)` (the check with only settings unsaved fails too) | not run |
| import: Import… on the side bar header opens the file chooser, and the zip lists alpha as replacing it | `components/ImportDialog.tsx` without the `replaces` badge | not run |
| export: Export all… on the side bar header downloads a zip holding the new script's code.py | Gateway, `TransferRouteHandler.buildZip` without the loop that writes the data keys | not run |

**Trees**

| Check | Source change | Run |
| --- | --- | --- |
| scripts tree: F2 on a script opens its Rename dialog | `components/treeModel.tsx`, `case 'F2'` without its call | not run |
| scripts tree: Delete on a script asks first, and nothing is deleted yet | `components/treeModel.tsx`, `case 'Delete'` without its call | not run |
| scripts tree: ArrowDown moves from the package to its first script | `components/treeModel.tsx`, `case 'ArrowDown'` without `go(...)` | not run |
| named queries tree: F2 on a folder renames it, and the query's files move on the gateway | `components/NamedQueryTree.tsx`, `rename: undefined` for a folder | not run |
| Web Dev tree: Delete on an endpoint asks, and confirming removes it from the gateway | `components/WebDevTree.tsx`, `remove: undefined` (leaves `shellx_wd` on the gateway) | not run |

**Menus**

| Check | Source change | Run |
| --- | --- | --- |
| scripts tree: right-click lists New, Rename, Delete, then Export and Import | `components/treeModel.tsx`, `onContextMenu` without `openFor(...)` | not run |
| named queries tree: right-click lists New, Rename, Delete in the same order as scripts | The same; must fail | not run |
| Web Dev tree: right-click lists New, Rename (greyed, with the reason) and Delete | The same; must fail | not run |
| document menu: History, Organise imports, Compare with parent and Rename live behind one … | `workspace/Workspace.tsx`, the "Document actions" button's `onClick` does nothing | not run |
| console toolbar: one row at 1366x640 with its occasional controls behind More | `components/ScriptConsole.tsx`, the More menu without its `Times` item | not run |
| query browser toolbar: one row at 1366x640 with its occasional controls behind More | `components/QueryBrowser.tsx`, the More menu without its `History` item | not run |

**Panel, status bar, pull and theme**

| Check | Source change | Run |
| --- | --- | --- |
| panel: Maximise hides the editor and the panel takes its height | `workspace/Workspace.tsx`, `onToggleMaximise` does nothing | not run |
| panel: Close removes the panel and un-presses the layout toggle | `workspace/Workspace.tsx`, the Panel's `onClose` does nothing | not run |
| status bar: the problem count opens Problems | `workspace/Workspace.tsx`, `onShowProblems` does nothing | not run |
| pull: a script changed on the gateway offers Pull, and pulling puts the new text in the editor | `workspace/Workspace.tsx`, `pullAll` returns at once | not run |
| theme picker: each theme sets data-theme, changes the palette, is stored, and survives a reload | `components/ThemePicker.tsx`, `applyTheme` without `setAttribute`, and its unused parameter as `_id` (its callers still pass one) | not run |

### Source breaks for live-tag-editor

Read as the table above, with `live-tag-editor` as the suite.

| Check | Source change | Run |
| --- | --- | --- |
| a write and a save of 3000000000 and of 4.7 to an Int4 are a 400 saying what fits, and leave its value | Gateway, `TagRouteHandler.WHOLE_NUMBERS` with `"Int4", INT8`. Properties take that range too, so the three checks below that refuse a property or text fail with it | 30/12/2026, 26c9ce8 |
| 3000000000 and 4.7 typed as an Int4's value are refused, saying what fits, and saving leaves the value it had | `api/tags.ts`, `wholeRange` with `int4: 64n` | 30/12/2026, 26c9ce8 |
| a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag | Gateway, `TagRouteHandler.WHOLE_PROPERTIES` with `Integer.class, INT8` | 30/12/2026, 26c9ce8 |
| a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag | The same change: 3000000000 as text then passes. Both checks must fail | 30/12/2026, 26c9ce8 |
| 3000000000 typed on the JSON tab for a whole-number property is refused on saving, naming the property and the range, and the tag on the gateway is unchanged | The same change as the two above. Both checks must fail: the REST one above goes first, and this one because the page then saves the number | 30/12/2026, 26c9ce8 |
| text that is no plain whole number, typed on the JSON tab for one, is refused in the same way, and the tag on the gateway is unchanged | Gateway, `TagRouteHandler.isNotWhole` returning false for any text. This check must fail | 01/01/2027, ed992b0 |
| ...and the most it holds is saved from there | Gateway, `TagRouteHandler.WHOLE_PROPERTIES` with `Integer.class, WHOLE_NUMBERS.get("Int2")`. This check must fail. The two above fail as well, only because the range in the message is then Int2's | 30/12/2026, 26c9ce8 |
| a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value | Gateway, `TagRouteHandler.misfit` with `!primitive.isNumber()` in place of `primitive.isBoolean()` | 30/12/2026, 26c9ce8 |
| ...and 7 sent as text is kept as 7 | Gateway, `TagRouteHandler.misfit` with `primitive.isString()` added as the first alternative of its `return` | 30/12/2026, 26c9ce8 |
| a save and a write of 1e3, of 0x10 and of empty text to an Int4 are a 400 saying it is not a whole number, and leave its value | The same change. Both checks must fail | 01/01/2027, ed992b0 |
| a save of 4.7 as text to a tag whose data type is bound to a UDT parameter is accepted, and the stored configuration holds the text as typed | Gateway, `TagRouteHandler.valueRangeProblem` with `"Int4"` in place of the `null` after `named.getAsString()` | 30/12/2026, 26c9ce8 |
| 4.7 typed in the Value box of a tag whose data type is bound to a UDT parameter is saved as typed, with no error | The same change. Both checks must fail | 30/12/2026, 26c9ce8 |
| a UDT parameter of type Double is shown as Double with a note that the gateway treats it as Integer, only the gateway's types are offered, and one picked from them is saved | `components/TagPropertyForm.tsx`, `PARAM_TYPES` with `'Long'`, `'Double'` and `'Boolean'` added | 30/12/2026, 26c9ce8 |
| a new parameter changed to Integer and saved with no value is on the gateway with none, not 0 | `components/TagPropertyForm.tsx`, the data type's `SelectField` with `onSet={(v) => put('dataType', v)}`, and `putType` removed | 30/12/2026, 26c9ce8 |
| Reset of a Value overridden with the definition's own 3.5 drops the text the box refused and shows 3.5 | `components/TagPropertyForm.tsx`, `useFreshOnReset` with `setResets((n) => n)` | 30/12/2026, 26c9ce8 |
| a save of a number an instance's member cannot hold, its data type bound to a UDT parameter, is a 400 naming the range of the type the parameter gives, and leaves the member | Gateway, `TagRouteHandler.rangeProblem` with `null` for `Readings.property(provider, path, "DataType")` | 01/01/2027, 06a6eff |
| a write of one to such a member is refused in the same way, and leaves its value | The same change. This check must fail | 31/12/2026, 09942d1 |
| 40000 typed in the Value box of an instance's member, its data type bound to a parameter that says Int2, is refused with Int2's range, and the box keeps it | The same change. This check must fail | 31/12/2026, 09942d1 |
| a save that changes the binding as well, so the type is not known before it, is not called a success when the gateway keeps another value: it says which | Gateway, `TagRouteHandler.sayNotKept` returning at once | 31/12/2026, 4fee798 |
| a create over an instance's member is refused by the type that it has, and an import that stored no value answers ok: false and says so | The same change. This check must fail | 31/12/2026, 4fee798 |
| a save of an instance whose changed parameter makes the gateway drop a member's value says so, and is not called a success | The same change. This check must fail | 31/12/2026, 4fee798 |
| a value the gateway did not keep is said on the page, not called saved, and what was typed stays in the tab | The same change. This check must fail | 31/12/2026, 7c33e63 |
| ...and the corrected value then saves with no conflict | `workspace/Workspace.tsx`, `saveTagDoc` without its `notKept` branch | 31/12/2026, 09942d1 |
| ...and that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 7c33e63 |
| a create and an import of a new UDT instance with a child value its type cannot hold are a 400 naming the range, and make nothing | Gateway, `NewTags.rangeProblem` without its `Definitions` block | 31/12/2026, 4fee798 |
| importing a file with a new instance whose member cannot hold its value is refused on the page, naming the range, and makes nothing | The same change. This check must fail | 31/12/2026, 7c33e63 |
| ...one whose type is not known before the write is not called a success by a create or an import, with Abort and Ignore too: the member is named, and reads another value | Gateway, `NewTags.misread` returning an empty list; or, for Abort and Ignore, `NewTags.of` taking no tags unless the policy is Overwrite or MergeOverwrite | 31/12/2026, 4fee798 |
| ...and where the type is not known before the write, the page says which value was not kept and never that it was imported | The first of those. This check must fail | 31/12/2026, 7c33e63 |
| ...and with Ignore, where the platform leaves out a new instance's own values even when they fit, the one that differs is named | Gateway, `NewTags.notInherited` without its sentence on a value | 31/12/2026, 4fee798 |
| ...and with Rename the tag that got the new name is the one judged and named | Gateway, `TagRouteHandler.importTags` never making a `KeepBoth` | 31/12/2026, 4fee798 |
| an import that skips an instance already there does not blame it for the values that were not written | Gateway, `NewTags.of` with `top.json()` in place of `withoutHeld(...)` | 31/12/2026, 4fee798 |
| an import that brings the definition with the instance judges each value by it: the one that fits is kept, the other named | Gateway, `NewTags.rangeProblem` without `!definesTypes(config)` | 31/12/2026, 4fee798 |
| a new tag, and an instance's parameter, given a value without the data type it needs are not called a success either | Gateway, `NewTags.misread` returning an empty list | 31/12/2026, 4fee798 |
| ...both messages are shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 7c33e63 |
| a JSON and an XML import with Rename of a folder whose name is taken make the new folder complete, its instances and folders in it, and leave the old one as it was | Gateway, `TagRouteHandler.importTags` never making a `KeepBoth` | 31/12/2026, 4fee798 |
| ...and two such folders in one file, one of them spelled in another case, get the next free name beside a folder and a tag of their own | The same change. This check must fail | 31/12/2026, 4fee798 |
| ...and two tags with one name in the file are both made | The same change; or `KeepBoth.newName` not seeing that a name came before, where only this check fails | 31/12/2026, 4fee798 |
| ...and so is a folder in the export of a whole tag provider | The first change; or `NewTags.isTag` and `TagXml.topTags` looking for `"none"` in place of `"Provider"` | 31/12/2026, 4fee798 |
| ...and so is a taken folder of UDT definitions, which an instance in the same file then goes by | The first change; or `KeepBoth.movedType` returning null, where only this check fails | 31/12/2026, 4fee798 |
| a pre-8 XML import with Rename gives the taken folder and tag new names under the chosen folder, and makes nothing elsewhere | The first change; or `TagRouteHandler.importTags` with `sentPolicy = policy` for a pre-8 file, where only this check fails | 31/12/2026, 4fee798 |
| broken XML with Rename is a 400 | The first change; or `SC_BAD_GATEWAY` for the `SAXException`, where only this check fails | 31/12/2026, 4fee798 |
| a create with Rename that brings _types_ is a 400 and changes no definition | Gateway, `TagRouteHandler.create` never asking `NewTags.bringsTypes` | 31/12/2026, 4fee798 |
| an import whose UDT definition the gateway leaves out of an ordinary folder is not called a success, and names it | Gateway, `NewTags.compare` not adding `notMade` | 31/12/2026, 4fee798 |
| a create and an import of a whole number beyond 2^53 for a new UDT instance's Int8, Int8Array and bound member keep every digit, negative too | Gateway, `ExactNumbers.asText` returning what it is given. The answer is then `ok: false` with "the gateway stored 9007199254740992" | 31/12/2026, 4fee798 |
| ...and so does a save, which hands back the signature of what is stored | The same change. This check must fail | 31/12/2026, 4fee798 |
| a save of the instance itself keeps every digit of its members | The same change. This check must fail | 31/12/2026, 4fee798 |
| a whole number sent as text with a space after it is kept as that number by a save, a write and a create | Gateway, `ValueTypes.NUMBER` without its two `\\s*` | 01/01/2027, 06504ce |
| text with a plus sign in front, which the gateway would drop, is a 400 on a save, a create and an import, and changes nothing | Gateway, `ValueTypes.plusProblem` returning null | 01/01/2027, 06a6eff |
| a UDT parameter that the definition does not have is named by a save, a create and an import, which are not called a success | Gateway, `TagRouteHandler.valuesNotKept` with `"none"` in place of `"UdtInstance"` | 31/12/2026, 4fee798 |
| with Ignore a value is named too where the definition has none, or another list: a number, text, a Boolean and an array, from JSON and from XML | Gateway, `NewTags.notInherited` without its sentence on a value | 31/12/2026, 4fee798 |
| ...and so is a property that a member was given | Gateway, `NewTags.notInherited` without its sentence on settings | 31/12/2026, 4fee798 |
| an import of 12000 tags that are there takes no more than sixteen times as long as one of 1500, with Ignore and with Overwrite | Gateway, `NewTags.withoutHeld` calling `byName(held)` for each child | 01/01/2027, 06504ce |
| Keep both on the page, for a folder that is there, makes the new folder with everything in it, from a JSON and an XML file, and says it was imported | The change for the first of these checks. This check must fail | 31/12/2026, 61b72ff |
| 9007199254740993 typed in the Value box of a UDT instance's Int8 member is saved digit for digit, and the next save meets no conflict | The change to `ExactNumbers.asText`. This check must fail | 31/12/2026, 61b72ff |
| the import dialog says that numbers in an XML file are not checked, for an XML file only | `components/TagTree.tsx`, the import dialog's `note` for `'json'` in place of `'xml'` | 31/12/2026, 61b72ff |
| ...and with that line it fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `components/TagTree.css`, `.tag-dialog` with `min-height: 700px` | 31/12/2026, 61b72ff |
| Skip on the page, with forty instances there and one new, says only which value was not kept | `api/tags.ts`, `tagProblems` leaving out only `'Good'` itself | 31/12/2026, 61b72ff |
| ...and with nine such values, the first three and how many more there are | The same change; or `SHOWN_PROBLEMS = 30`, where only this check fails | 31/12/2026, 61b72ff |
| ...both messages are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not | `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 61b72ff |
| an import with Abort of a file with _types_ and a folder beside it, none of it there, is a success: JSON, XML and the export of a whole provider | Gateway, `NewTags.sortOut` counting a folder that is there as a clash, and `isTypes` returning false: what 2.1.1 said | 31/12/2026, 4fee798 |
| ...and the same import again says which were there, that nothing was made, and changes nothing | Gateway, `NewTags.thereAlready` without its `newTags == 0` case; or `namingThose` keeping `false` | 31/12/2026, 4fee798 |
| ...and so is one that only adds to folders that are there | Gateway, `NewTags.sortOut` counting a folder that is there as a clash | 31/12/2026, 4fee798 |
| ...while one that meets a definition and a tag that are there names those two and no other, says the rest was made, and leaves them as they were | Gateway, `NewTags.thereAlready` without its `restMade` case; or `namingThose` keeping `false` | 31/12/2026, 4fee798 |
| ...and with something else refused as well it does not say that the rest was made | Gateway, `NewTags.checkKept` with `restMade` always true | 31/12/2026, 4fee798 |
| ...but not what the definition, or the default, has in the same way: a property and a table; of the others only the one that differs is | Gateway, `NewTags.notInherited` without `isCovered`; or naming every table | 31/12/2026, 4fee798 |
| an import with Ignore of a definition that is there adds the member that only the file's has, and names nothing | Gateway, `NewTags.namingThose` keeping `true` for every policy | 31/12/2026, 4fee798 |
| Stop on the page, for a file with _types_ and tags that are not there, makes them all and says it was imported | The change for the first of these checks. This check must fail | 31/12/2026, 0902c41 |
| ...and where one definition is there, says that this one was not imported and everything else was made | Gateway, `NewTags.namingThose` keeping `false` | 31/12/2026, 0902c41 |
| ...both of these are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not | `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 0902c41 |
| choosing a file opens the import dialog with the collision choice | `components/TagTree.tsx`, `COLLISION_LABELS` with the old text for `Abort` | 31/12/2026, 0902c41 |
| an explicit null in a member's value and settings and in a Document is kept by an import and a create with every choice that writes it, beside a large number too | Gateway, `HandlerSupport.WHOLE_GSON` without `serializeNulls()` | 31/12/2026, 4fee798 |
| a save of a member with a null, and of its instance, for another setting keeps every null | The same change. This check must fail | 31/12/2026, 4fee798 |
| a Documentation typed and saved on the page leaves the tag's null, where its definition has 5 | The same change. This check must fail | 31/12/2026, 4fee798 |
| ...and with Ignore, which leaves it out, it is named | Gateway, `NewTags.compareSettings` passing over nulls | 31/12/2026, 4fee798 |
| the JSON export writes every null, and importing it gives the same | Gateway, `TagRouteHandler.WHOLE_PRETTY` without `serializeNulls()` | 31/12/2026, 4fee798 |
| a null in a member's list of whole numbers, which the gateway stores as 0, is named | Gateway, `TagRouteHandler.holdsNull` returning false | 31/12/2026, 4fee798 |
| ten numbered instances whose names are taken are all made with Rename, each with its own value, five times over | Gateway, `KeepBoth.rename` giving only folders a new name | 31/12/2026, 4fee798 |
| ...and where only some are taken every tag is made and nothing is said to be lost | The same change. This check must fail | 31/12/2026, 4fee798 |
| Keep both on the page, for ten numbered instances that are there, makes ten more, each with its own value and one with none | The same change. This check must fail | 31/12/2026, 4fee798 |
| with Rename a taken definition gets a new name too, and the file's instances go by the file's own; one it does not have stays the gateway's | The same change; or `KeepBoth.moved` keeping a definition `Other` that the file does not have, where only this check fails | 31/12/2026, 4fee798 |
| four imports of one file at the same time, with Rename, each make a whole folder of their own | Gateway, `TagRouteHandler.turnIn` making a new lock for each request | 31/12/2026, 4fee798 |
| an import with MergeOverwrite of one kind of tag over another, which the gateway leaves as it is, names each and is not called a success | Gateway, `NewTags.compare` without the comparison of `tagType` | 31/12/2026, 4fee798 |
| a large whole number in a list in a list, which only a Document holds, stays a number | Gateway, `ExactNumbers.text` going into lists in a list | 31/12/2026, 4fee798 |
| a tag that is in a folder of the file twice is named, with every choice but Rename, which keeps the first | Gateway, `NewTags.compare` without `seen` | 31/12/2026, 4fee798 |
| a new value that comes with, or without, an explicit enabled: true is stored by an import with Overwrite, a create and a save | Gateway, `NewTags.MAX_TRIES` at 0 | 31/12/2026, 4fee798 |
| a value saved on the page together with enabled: true, and one with it taken out, are both stored | The same change. This check must fail | 31/12/2026, 4fee798 |
| a merge that gives an instance another definition says that its members' own values are not kept | Gateway, `NewTags.compare` without the sentence on another definition | 31/12/2026, 4fee798 |
| a tag with a Document that becomes a DataSet, by a merge or because its definition did, is still read, saved and exported, with the Document as text in the table | Gateway, `TagJson.withTextCells` returning the table it is given, or not looking into a folder. The answers are then 500 | 31/12/2026, 0fc56e3 |
| a member whose definition went from Document to DataSet opens on the page and is saved there, its value kept in the table | The same change. This check must fail | 31/12/2026, 0fc56e3 |
| text for a date and for a Boolean, over tags with other values, is stored and called a success by an import with Overwrite and MergeOverwrite | Gateway, `ValueTypes.isConverted` returning false | 31/12/2026, 0fc56e3 |
| Replace on the page with a file that has text for a date and a Boolean says Imported | The same change. This check must fail | 31/12/2026, 0fc56e3 |
| a value that a script writes while an import with Overwrite runs, or just after it, stays, though another tag has to be saved again | Gateway, `NewTags.compareValue` taking any value for the old one, and `writtenSince` finding none | 31/12/2026, 0fc56e3 |
| a tag that becomes a memory tag again, from an expression or OPC, has the value it was sent by an import with Overwrite, with MergeOverwrite and a save | Gateway, `NewTags.isAnotherSort` not looking at the value source | 31/12/2026, 0fc56e3 |
| a tag set back to Memory in the form with another value than it once had is saved with that value | The same change. This check must fail | 31/12/2026, 0fc56e3 |
| 0 and 1 for a Boolean are false and true, by a create, an import, a merge, a save, a write and for an instance's member | Gateway, `ValueTypes.asKept` returning what it is given | 31/12/2026, 0fc56e3 |
| ...and in a Boolean array | The same change. This check must fail | 31/12/2026, 0fc56e3 |
| 0 and 1 for a Boolean in the JSON tab are saved as false and true | The same change. This check must fail | 31/12/2026, 0fc56e3 |
| a value that its data type cannot hold is a 400 on a create, an import, a merge, a save and a write, and changes nothing | Gateway, `ValueTypes.problem` returning null | 31/12/2026, 0fc56e3 |
| ...and an import of XML, which is not checked before, names those it did not keep, new or not, and not the yes that is true | Gateway, `NewTags.fits` returning true for XML | 31/12/2026, 0fc56e3 |
| the text null in an XML file is stored as that text by an import with Overwrite, for a tag and for an instance's member that had another | Gateway, `TagXml.outline` leaving out a value of that text | 31/12/2026, 0fc56e3 |
| a table in an XML file, with a date and an empty row, is stored over another one, and over none, that the platform would have left there | Gateway, `TagXml.table` without the types of the columns | 31/12/2026, 0fc56e3 |
| an import with Overwrite of an instance without a member's value takes that member's own away, a number beyond 2^53 with a bound type too | Gateway, `NewTags.unconfirmed` without `askOld` | 01/01/2027, 2ecd9fb |
| ...and a table of a member is stored over the one it had, which an explicit enabled: true would leave there | Gateway, `NewTags.compareValue` taking a stored table for the text of what was sent | 01/01/2027, 2ecd9fb |
| an import of XML with a list of such numbers, which has commas in it, keeps every digit and names nothing | Gateway, `ValueTypes.NUMBER` without commas between the thousands | 01/01/2027, ed992b0 |
| a save, and an import with Overwrite or MergeOverwrite, that gives a definition's member another data type names the instance whose own value changed | Gateway, `OwnValues.changed` returning an empty list | 31/12/2026, 0fc56e3 |
| ...and so does a save of an instance whose parameter is its member's data type | The same change; or `OwnValues.retyped` without its line on parameters, where only this check fails | 31/12/2026, 0fc56e3 |
| a definition's Data Type changed in the form names the instance whose own value is another one now, whole at 1366x640 and 1920x1080 | The first change | 31/12/2026, 0fc56e3 |
| an import of a file with no tag in it says so and is not called a success | Gateway, `TagRouteHandler.importTags` not looking whether anything was imported | 31/12/2026, 0fc56e3 |
| ...and a tag without a name beside others is said to be left out | Gateway, `NewTags.checkKept` without `nameless` | 31/12/2026, 0fc56e3 |
| a tag without a value that is given another data type can be saved again at once | Gateway, `TagRouteHandler.save` comparing the signature with the platform's null in it | 01/01/2027, fa69175 |
| a new memory tag whose Data Type was changed and saved can be changed and saved again, with no question about somebody else | The same change. Both checks must fail | 01/01/2027, fa69175 |
| an expression, OPC, reference or derived tag that still has a value of an earlier data type can be saved, and nothing is said of that value | Gateway, `ValueTypes.usesValue` returning true | 01/01/2027, 06a6eff |
| ...and the gateway's own export of them all, with an instance that has such a value, can be imported again with every choice | The same change. Both checks must fail | 01/01/2027, 06a6eff |
| a list written to an array tag, and a word for a Boolean, 1,234, 5d and 1E3, are stored as what they say | Any of: `ValueTypes.listIn` giving the text back; `ValueTypes.NUMBER` taking digits and a point only; `ValueTypes.isBoolean` with one reading for both. This check must fail with each | 01/01/2027, fa69175 |
| Write Value writes a list to an array tag | The first of these | 01/01/2027, fa69175 |
| ...and one that the platform would store as another list is a 400, and leaves the tag's | Gateway, `ValueTypes.listProblem` taking any written text or number | 01/01/2027, 06a6eff |
| an import of such forms, for tags and for an instance's members, stores them and is called a success | Each of the three changes for the written ones | 01/01/2027, fa69175 |
| a definition's member gets a larger data type while a script counts in the instances: what it wrote is not called changed by that | Gateway, `OwnValues.changed` without `holds`: every value that is another one is then named. Only this check fails | 01/01/2027, fa69175 |
| ...and with a smaller one the value that was lost is named, and not the one in whose place somebody wrote another after it | Gateway, `OwnValues.changed` without `writtenSince`. Only this check fails | 01/01/2027, fa69175 |
| a tag without a name inside a folder of the file is said to be left out, at any depth | Gateway, `NewTags.compare` without its sentence on a name | 01/01/2027, 06a6eff |
| an import of 500 instances with sixty members each over themselves takes a part of the time of one read of their configurations | Gateway, `NewTags.unconfirmed` giving every tag back, so that each configuration is read | 01/01/2027, fa69175 |
| ...and one of a definition that changes no data type takes a small part of it, however many instances there are | Gateway, `OwnValues.canRetype` returning true. Only this check fails | 01/01/2027, fa69175 |
| an import with Overwrite over tags and members that read another value than they have, scaled, limited, in a deadband or of no good quality, stores what the file has | Any of: `Before.isStored` without the scale mode, or without the deadband; `Readings.isUntold` for a good quality only; `NewTags.isOldValue` without the default deadband. This check must fail with each | 01/01/2027, NEWSHA |
| ...also where the file brings the scaling with it | Gateway, `NewTags.ask` without the scale mode | 01/01/2027, NEWSHA |
| ...and the value of a member that was switched off, or is in a folder of its instance, goes when the file has none for it | Gateway, `Readings.isUntold` for a good quality only; or `Before.askValues` leaving out members of a folder | 01/01/2027, NEWSHA |
| a value that somebody writes after an import, to a tag that got another data type by it, is not written over | Gateway, `NewTags.saveStayed` without `writtenSince` | 01/01/2027, NEWSHA |
| an import with MergeOverwrite of an alarm or a script leaves the tag's others and is called a success | Gateway, `NewTags.isKept` comparing the whole list with a merge too | 01/01/2027, NEWSHA |
| ...and one that the gateway drops, a script with no text, is named | Gateway, `NewTags.isKept` true for any of these lists | 01/01/2027, NEWSHA |
| an import with MergeOverwrite that gives a tag or a member another data type and no value names the value that was lost, and not one that fits | Gateway, `NewTags.sayRetyped` without the document's own tags | 01/01/2027, NEWSHA |
| an import that gives a definition another parameter, which a data type is bound to, names the instance's value that was lost | Gateway, `OwnValues.canRetype` without `parameters` | 01/01/2027, NEWSHA |
| ...and so does a Float4 for 16777217, which it has no room for | Gateway, `OwnValues.holds` true for every number a Float4 rounds | 01/01/2027, NEWSHA |
| a date with a part of a millisecond, which the gateway leaves out, is not called lost | Gateway, `ValueTypes.isSameMoment` returning false | 01/01/2027, NEWSHA |
| an expression tag that becomes a memory tag with a value can be saved again at once | Gateway, `TagRouteHandler.save` comparing the signature with a `defaultValue` that was not sent | 01/01/2027, NEWSHA |
| text for a list is refused as text, and [] written to a list of text as what it would be | Gateway, `ValueTypes.listProblem` without its line on `[]`; or with one sentence for text and for a number | 01/01/2027, NEWSHA |
| Replace on the page with the backup of a scaled tag that was switched off and on, and written to, puts its value back | The first change for the scaled tags in REST | 01/01/2027, NEWSHA |
| Merge on the page with a file that has one more alarm for a tag says Imported, and the tag has both | Gateway, `NewTags.isKept` comparing the whole list with a merge too | 01/01/2027, NEWSHA |
| a DataSet's Value emptied in the form is saved as no value | Gateway, `TagRouteHandler.save` without its lines on an empty DataSet | 01/01/2027, NEWSHA |
| locked: a delete and a rename of that copy with the signature the gateway lists give the same reason, not that it changed | Gateway, `HandlerSupport.changedOrLocked` always answering that it changed | 31/12/2026, 0fc56e3 |
| ...and one with Ignore that adds a member to a definition names what that member was given and did not get | Gateway, `NewTags.withoutHeld` not looking into a definition with Ignore | 31/12/2026, 4fee798 |
| ...and a whole number that differs from the definition's in its last digit is named by an import with Ignore | Gateway, `ExactNumbers.isOther` never comparing exactly | 31/12/2026, 4fee798 |
| an import of XML with Ignore does not name a table that is the definition's, and does name a large number, which such a file writes with commas | Gateway, `TagXml.table` taking every table with one column for a list | 31/12/2026, 4fee798 |
| ...and one with Abort takes that number as it is, and does not say that everything was made where a value became none | Gateway, `TagXml.KEPT_AT_ALL` without `value` | 01/01/2027, ed992b0 |
| a folder without a tag in it that is imported into the provider itself is made there, not among the definitions, from JSON and from XML | Gateway, `BareFolders.isOne` returning false | 31/12/2026, 4fee798 |
| ...and into another folder it is made as well, with what is beside it in the file | The same change. This check must fail | 31/12/2026, 4fee798 |
| 24 made-up files, each imported with all five choices onto a gateway that has part of it: what is stored is what the choice promises, or the answer says what is not | Any of: `HandlerSupport.WHOLE_GSON` without `serializeNulls()`; `KeepBoth.rename` giving only folders a new name; `NewTags.compare` without the comparison of `tagType`, or without the sentence on another definition; `ExactNumbers.text` going into lists in a list. This check must fail with each | 31/12/2026, 4fee798 |

### Source breaks for live-editor-library

Read as the table for live-shell, with `live-editor-library` as the suite.

| Check | Source change | Run |
| --- | --- | --- |
| rename route: a script onto an inherited name nobody confirmed is a 409 naming it and its project, and moves nothing | Gateway, `HandlerSupport.unconfirmedOverride` returning `Optional.empty()` | 31/12/2026, 7c33e63 |
| import route: a script over an inherited one nobody confirmed says failed, names the parent and writes nothing | Gateway, `TransferRouteHandler.writeResource`, the unconfirmed-override question only asked when `confirmed` holds an empty path | 31/12/2026, 09942d1 |
| rename: a name the parent has is asked about first, naming the script, this project and the parent | `workspace/Workspace.tsx`, `askToOverride` always returning false | 31/12/2026, 7c33e63 |
| rename: Cancel on that question changes nothing on the gateway, and the rename dialog is still there | `workspace/Workspace.tsx`, the OverrideDialog's `onCancel` calling `overriding.go()` as well | 31/12/2026, 7c33e63 |
| import: a script the parent has is asked about before anything is sent, and Cancel writes nothing | `workspace/Workspace.tsx`, the ImportDialog's `onImport` always calling `doImport(paths)`; or, for Cancel, `workspace/Workspace.tsx`, the OverrideDialog's `onCancel` calling `overriding.go()` as well when `importing` is set | 31/12/2026, 7c33e63 |
| import: the list marks the script that overrides, and one the parent locks cannot be ticked and says why | `components/ImportDialog.tsx`, `importable` without `!e.lockedBy`, and `locked` empty | 31/12/2026, 09942d1 |
| locked: saving a tab on the project's own copy, locked by the parent since, is refused, says the gateway uses the parent's copy, and keeps the text | Gateway, `HandlerSupport.refuseIfLocked` with `held ? Optional.empty() : merged` for `merged`, and in `TransferRouteHandler.writeResource` `locked.isPresent() && existingOpt.isEmpty()`; or `workspace/Workspace.tsx`, `settleRefusal` without its `isLocked` branch, which opens the conflict dialog | 31/12/2026, 7c33e63 |
| locked: the settings and import routes refuse the project's own copy for the same reason, and write nothing | The first of those. This check must fail | 31/12/2026, 7c33e63 |
| web dev: the settings route refuses a project's own copy of an endpoint the parent locks, says why and writes nothing | The same. This check must fail | 31/12/2026, 7c33e63 |
| locked: Override is not offered on a script the parent locks, and the tab says why | `api/scripts.ts`, `overrideRefused` always returning null | 31/12/2026, 7c33e63 |
| locked: the tree's menu greys Rename and gives the same reason, not to override it | The same change. This check must fail | 31/12/2026, 7c33e63 |
| web dev: no method can be added to an endpoint the parent locks, and its row says why | The same change. This check must fail | 31/12/2026, 7c33e63 |
| web dev: Create it again, when the parent has gained the endpoint without that method, says to add it from the tree and then save, and keeps the text | `workspace/Workspace.tsx`, `settleRefusal` with `null` for `missingMethod(...)`, and `addWebDevMethod` not taking the kept tab along | 31/12/2026, 09942d1 |
| web dev: adding the method from the tree and saving the kept tab writes its text, beside the parent's doGet | The same change. This check must fail | 31/12/2026, 09942d1 |
| rename: the override question fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `min-height: 700px` on `.newscript-dialog` and `.import-dialog`, `max-width: 200px` on `.inherited-note-text` | 31/12/2026, 09942d1 |
| import: the list with an override and a locked script fits at 1366x640 and 1920x1080 with no stray scroll bar | The same change. This check must fail | 31/12/2026, 09942d1 |
| locked: that note is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | The same change. This check must fail | 31/12/2026, 09942d1 |
| locked: the refusal and that note are shown whole at 1366x640 and 1920x1080 with no stray scroll bar | The same change; or `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 7c33e63 |
| web dev: that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `workspace/Workspace.css`, `.workspace-notice` with `min-width: 2200px` in place of `0` | 31/12/2026, 7c33e63 |

### Source breaks for live-named-queries

Read as the table for live-shell, with `live-named-queries` as the suite.

| Check | Source change | Run |
| --- | --- | --- |
| Rename route: a query, or a folder with one in it, onto an inherited name nobody confirmed is a 409 naming it, and nothing moves | Gateway, `HandlerSupport.unconfirmedOverride` returning `Optional.empty()` | 31/12/2026, 7c33e63 |
| Rename dialog: a name the parent has is asked about first, naming the query, this project and the parent, and Cancel moves nothing | `workspace/Workspace.tsx`, `askToOverride` always returning false; or `workspace/Workspace.tsx`, the OverrideDialog's `onCancel` calling `overriding.go()` as well | 31/12/2026, 7c33e63 |
| Locked query: Override is not offered, and the tab and the tree's menu say why | `api/scripts.ts`, `overrideRefused` always returning null | 31/12/2026, 7c33e63 |
| Locked query: saving the settings of Template's own copy, locked by the parent since, is refused, says the gateway uses the parent's copy, and keeps them and the tab's own SQL | Gateway, `HandlerSupport.refuseIfLocked` with `held ? Optional.empty() : merged` for `merged`; or `workspace/Workspace.tsx`, `settleRefusal` without its `isLocked` branch | 31/12/2026, 7c33e63 |
| Locked query: the content and settings routes refuse it with the project's own signature too, and write nothing | The first of those. This check must fail | 31/12/2026, 7c33e63 |
| Rename folder: every query it would override is listed first, and only those, and Cancel moves nothing | `workspace/Workspace.tsx`, the OverrideDialog's `onCancel` calling `overriding.go()` as well when `overriding.items.length > 1` | 31/12/2026, 09942d1 |
| Rename folder: the override question with its list fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | `min-height: 700px` on `.newscript-dialog` and `.import-dialog`, `max-width: 200px` on `.inherited-note-text` | 31/12/2026, 09942d1 |
| Locked query: the refusal, and the note that it cannot be saved, are shown whole at 1366x640 and 1920x1080 with no stray scroll bar | The same change. This check must fail | 31/12/2026, 09942d1 |

## Action inventory

*Suite* names the 8.3 suite that holds the check, then `live-release` and `live-release-2027`: the same check on
the signed 8.3 and 2027 files.

| Action | Surface | Test | Suite |
| --- | --- | --- | --- |
| Gateway Home tile "Web IDE" (click) | Gateway home page | `scripts/testing/deploy_gate.py`, TILE: one new tab at /data/scriptide/, Gateway tab back on Home | live-deploy-gate, live-release, live-release-2027 |
| Gateway Home tile with the pop-up refused | Gateway home page | `scripts/testing/deploy_gate.py`, TILE-BLOCKED: Gateway tab stays, "Open Web IDE" link shown (the block is simulated: Playwright's Chromium does not block pop-ups) | live-deploy-gate, live-release, live-release-2027 |
| Gateway Home tile with a real browser pop-up blocker (Chrome) | Gateway home page | `scripts/testing/validate_workbench.py`, Home tile, real pop-up blocker: Chrome's own blocker (channel chromium, Playwright's --disable-popup-blocking removed) refuses the render-time window.open, the Gateway tab stays and the "Open Web IDE" link opens the IDE | live-workbench, live-release, live-release-2027 |
| GET /api/auth/session | Gateway REST | `scripts/testing/deploy_gate.py`, AUTH | live-deploy-gate, live-release, live-release-2027 |
| GET /api/projects | Gateway REST | `scripts/testing/validate_query_browser.py`, Console: the project picker actually switches which project a run uses | live-query-browser, live-release, live-release-2027 |
| GET /api/scripts | Gateway REST | `scripts/testing/validate_editor_library.py`, picker: switching project loads that project's listing | live-editor-library, live-release, live-release-2027 |
| GET /api/scripts/content/:path | Gateway REST | `scripts/testing/validate_editor_library.py`, tree: GET /api/scripts/content/:path returns the script's exact source | live-editor-library, live-release, live-release-2027 |
| POST /api/scripts/content/:path | Gateway REST | `scripts/testing/validate_p1_p2.py`, P1 byte-identical | live-p1-p2, live-release, live-release-2027 |
| DELETE /api/scripts/content/:path | Gateway REST | `scripts/testing/validate_editor_library.py`, tree: DELETE /api/scripts/content/:path answers ok and names the path; locked: a delete and a rename of that copy with the signature the gateway lists give the same reason, not that it changed | live-editor-library, live-release, live-release-2027 |
| GET /api/scripts/attributes/:path | Gateway REST | `scripts/testing/validate_editor_library.py`, settings: GET /api/scripts/attributes reports the editable hintScope | live-editor-library, live-release, live-release-2027 |
| POST /api/scripts/attributes/:path | Gateway REST | `scripts/testing/validate_editor_library.py`, settings: POST /api/scripts/attributes accepts the change | live-editor-library, live-release, live-release-2027 |
| POST /api/scripts/rename | Gateway REST | `scripts/testing/validate_editor_library.py`, rename: POST /api/scripts/rename moves the script | live-editor-library, live-release, live-release-2027 |
| GET /api/scripts/inherited/:path | Gateway REST | `scripts/testing/validate_editor_library.py`, compare: GET /api/scripts/inherited returns the parent's source and names the parent | live-editor-library, live-release, live-release-2027 |
| POST /api/scripts/organise-imports | Gateway REST | `scripts/testing/validate_editor_buffer.py`, organise: POST /api/scripts/organise-imports drops the unused and duplicate imports | live-editor-buffer, live-release, live-release-2027 |
| GET /api/webdev/config/:path | Gateway REST | `scripts/testing/validate_web_dev.py`, GET /api/webdev/config/:path: returns the saved per-method settings and a signature | live-web-dev, live-release, live-release-2027 |
| POST /api/webdev/config/:path | Gateway REST | `scripts/testing/validate_web_dev.py`, POST /api/webdev/config/:path: Save doGet writes config.json, and the gateway then serves the endpoint | live-web-dev, live-release, live-release-2027 |
| GET /api/named-queries | Gateway REST | `scripts/testing/validate_named_queries.py`, GET /api/named-queries: the listing carries the new query and its folders | live-named-queries, live-release, live-release-2027 |
| GET /api/named-queries/content/:path | Gateway REST | `scripts/testing/validate_named_queries.py`, GET /api/named-queries/content/:path: opening a query returns the SQL that is on disk | live-named-queries, live-release, live-release-2027 |
| POST /api/named-queries/content/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the named query's SQL on disk matches exactly what was typed | live-query-browser, live-release, live-release-2027 |
| DELETE /api/named-queries/content/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the saved query is deleted afterward | live-query-browser, live-release, live-release-2027 |
| GET /api/named-queries/settings/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the CHOSEN query type (not just the sql) reached disk in one write | live-query-browser, live-release, live-release-2027 |
| POST /api/named-queries/settings/:path | Gateway REST | `scripts/testing/validate_named_queries.py`, POST /api/named-queries/settings/:path: the save answered 200 with a new signature and the files hold the settings | live-named-queries, live-release, live-release-2027 |
| POST /api/named-queries/rename | Gateway REST | `scripts/testing/validate_named_queries.py`, POST /api/named-queries/rename: the files move and the response names the destination | live-named-queries, live-release, live-release-2027 |
| POST /api/named-queries/test | Gateway REST | `scripts/testing/validate_named_queries.py`, POST /api/named-queries/test: the response carries columns n, label and the row [42, 'hello'] | live-named-queries, live-release, live-release-2027 |
| GET /api/db-queries/datasources | Gateway REST | `scripts/testing/validate_query_browser.py`, the filter box narrows the tree to matching table names (the UI section picks the datasource from the list this route fills) | live-query-browser, live-release, live-release-2027 |
| GET /api/db-queries/tables | Gateway REST | `scripts/testing/validate_query_browser.py`, A: tables route reports the scratch schema's tables with schema+type | live-query-browser, live-release, live-release-2027 |
| GET /api/db-queries/columns | Gateway REST | `scripts/testing/validate_query_browser.py`, clicking a column inserts its name at the cursor | live-query-browser, live-release, live-release-2027 |
| POST /api/db-queries/run | Gateway REST | `scripts/testing/validate_query_browser.py`, DDL: CREATE TABLE | live-query-browser, live-release, live-release-2027 |
| POST /api/db-queries/cancel | Gateway REST | `scripts/testing/validate_query_browser.py`, cancelling a running query answers ok:true | live-query-browser, live-release, live-release-2027 |
| GET /api/db-queries/history | Gateway REST | `scripts/testing/validate_query_browser.py`, history includes a run from THIS suite | live-query-browser, live-release, live-release-2027 |
| GET /api/tags/providers | Gateway REST | `scripts/testing/validate_tag_editor.py`, providers lists the default provider | live-tag-editor, live-release, live-release-2027 |
| GET /api/tags/browse | Gateway REST | `scripts/testing/validate_tag_editor.py`, browse returns each child with name, hasChildren, objectType, dataType | live-tag-editor, live-release, live-release-2027 |
| GET /api/tags/config | Gateway REST | `scripts/testing/validate_tag_editor.py`, config of a folder returns its recursive JSON | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/read | Gateway REST | `scripts/testing/validate_tag_editor.py`, write then read back an Int4 | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/write | Gateway REST | `scripts/testing/validate_tag_editor.py`, write then read back an Int4; a write and a save of a number longer than 64 bits to an Int8 are a 400 saying so, and leave its value; a write and a save of 3000000000 and of 4.7 to an Int4 are a 400 saying what fits, and leave its value; ...and a Float8 takes the same number; a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value; a save and a write of 1e3, of 0x10 and of empty text to an Int4 are a 400 saying it is not a whole number, and leave its value; unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/create | Gateway REST | `scripts/testing/validate_tag_editor.py`, each new tag shows in the tree and opens in an editor tab (the New Tag menu items create through this route); a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value; unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/delete | Gateway REST | `scripts/testing/validate_tag_editor.py`, delete removes several paths in one call | live-tag-editor, live-release, live-release-2027 |
| GET /api/tags/edit | Gateway REST | `scripts/testing/validate_tag_editor.py`, edit of an atomic tag: local, resolved, 64-hex signature, tagType, not inherited, not a member | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save | Gateway REST | `scripts/testing/validate_tag_editor.py`, save writes the edited properties and returns the new signature; a write and a save of a number longer than 64 bits to an Int8 are a 400 saying so, and leave its value; a write and a save of 3000000000 and of 4.7 to an Int4 are a 400 saying what fits, and leave its value; a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value; ...and 7 sent as text is kept as 7; a save and a write of 1e3, of 0x10 and of empty text to an Int4 are a 400 saying it is not a whole number, and leave its value; a save of 4.7 as text to a tag whose data type is bound to a UDT parameter is accepted, and the stored configuration holds the text as typed (the run prints the value and quality the gateway shows); unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/model | Gateway REST | `scripts/testing/validate_tag_editor.py`, model returns descriptors with name, type, default, allowedValues, category, label | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/rename | Gateway REST | `scripts/testing/validate_tag_editor.py`, rename moves the tag to its new name | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/move | Gateway REST | `scripts/testing/validate_tag_editor.py`, move relocates the tag: gone from the source, present in the destination; a move of two tags under Abort where one name is taken says so, overwrites nothing and loses neither (the run prints whether the other tag moved) | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import | Gateway REST | `scripts/testing/validate_tag_editor.py`, import of an export recreates it, and re-exporting gives the same configuration (round trip); a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag; a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value; unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| GET /api/tags/export | Gateway REST | `scripts/testing/validate_tag_editor.py`, export of one folder is its recursive config (not wrapped) | live-tag-editor, live-release, live-release-2027 |
| GET /api/history | Gateway REST | `scripts/testing/validate_editor_library.py`, history: GET /api/history lists the versions this IDE saved, newest first | live-editor-library, live-release, live-release-2027 |
| GET /api/history/content | Gateway REST | `scripts/testing/validate_editor_library.py`, history: GET /api/history/content returns the version's exact source | live-editor-library, live-release, live-release-2027 |
| GET /api/runs | Gateway REST | `scripts/testing/validate_console.py`, run history: the list the dialog loads is this user's runs newest first with source, output and outcome | live-console, live-release, live-release-2027 |
| GET /api/presence | Gateway REST | `scripts/testing/validate_editor_buffer.py`, presence: GET /api/presence reports both sessions, each with the script open | live-editor-buffer, live-release, live-release-2027 |
| GET /api/git/status | Gateway REST | `scripts/testing/validate_editor_buffer.py`, git: GET /api/git/status reports the same repository and marks | live-editor-buffer, live-release, live-release-2027 |
| GET /api/runtime/errors | Gateway REST | `scripts/testing/validate_workbench.py`, GET /api/runtime/errors: 200 with the warning grouped, level WARN, project in the message | live-workbench, live-release, live-release-2027 |
| GET /api/scripts/export | Gateway REST | `scripts/testing/validate_workbench.py`, GET /api/scripts/export: 200, a zip, named after the project | live-workbench, live-release, live-release-2027 |
| POST /api/scripts/import/inspect | Gateway REST | `scripts/testing/validate_workbench.py`, POST /api/scripts/import/inspect: answered 200 and the dialog lists alpha as existing and the view as not importable | live-workbench, live-release, live-release-2027 |
| POST /api/scripts/import | Gateway REST | `scripts/testing/validate_workbench.py`, POST /api/scripts/import: 200 and the Perspective view was not written to the project | live-workbench, live-release, live-release-2027 |
| GET /api/tests | Gateway REST | `scripts/testing/validate_tests_panel.py`, discovery lists the fixture module with its hooks, a @test function and a @skip test | live-tests-panel, live-release, live-release-2027 |
| POST /api/tests/run | Gateway REST | `scripts/testing/validate_tests_panel.py`, Run all, Run one and a failing run return the gateway's per-test status and message; every decorator, assertion and mock has a passing and a failing case | live-tests-panel, live-release, live-release-2027 |
| GET /* (SPA catch-all, served last) | Gateway REST | `scripts/testing/deploy_gate.py`, FRONTEND | live-deploy-gate, live-release, live-release-2027 |
| ping channel: ping answers pong | WebSocket | `scripts/testing/deploy_gate.py`, SOCKET | live-deploy-gate, live-release, live-release-2027 |
| lsp channel: initialize | WebSocket | `scripts/testing/validate_lsp.py`, P3 initialize | live-lsp, live-release, live-release-2027 |
| lsp channel: initialized | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp: the client sends initialized after initialize | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: shutdown | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp wire: shutdown is answered with a null result and no error | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: exit | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp wire: after exit the channel still answers requests | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/didOpen | WebSocket | `scripts/testing/validate_lsp.py`, P5 a real syntax error IS flagged | live-lsp, live-release, live-release-2027 |
| lsp channel: textDocument/didChange | WebSocket | `scripts/testing/validate_lsp.py`, P3 completion from the running gateway | live-lsp, live-release, live-release-2027 |
| lsp channel: textDocument/didClose | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp: closing a tab sends didClose for its document; lsp wire: after didClose the server has forgotten the document and offers nothing | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/didSave | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp: saving sends didSave for that document | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/completion | WebSocket | `scripts/testing/validate_lsp.py`, P3 completion from the running gateway | live-lsp, live-release, live-release-2027 |
| lsp channel: completionItem/resolve | WebSocket | `scripts/testing/validate_editor_buffer.py`, lsp: showing the highlighted item sends completionItem/resolve and gets documentation back | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/hover | WebSocket | `scripts/testing/validate_editor_buffer.py`, hover: documentation appears for the word under the pointer and matches the gateway's reply | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/signatureHelp | WebSocket | `scripts/testing/validate_lsp.py`, P3 signature help | live-lsp, live-release, live-release-2027 |
| lsp channel: textDocument/definition | WebSocket | `scripts/testing/validate_editor_buffer.py`, definition: F12 asks the gateway where the name is defined | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: textDocument/documentSymbol | WebSocket | `scripts/testing/validate_lsp.py`, P4 outline survives a half-typed line | live-lsp, live-release, live-release-2027 |
| lsp channel: workspace/symbol | WebSocket | `scripts/testing/validate_lsp.py`, P4 workspace symbol search | live-lsp, live-release, live-release-2027 |
| lsp channel: scriptide/searchText | WebSocket | `scripts/testing/validate_lsp.py`, P6 cross-file text search | live-lsp, live-release, live-release-2027 |
| lsp channel: scriptide/unusedSymbols | WebSocket | `scripts/testing/validate_editor_buffer.py`, unused: the gateway reports library functions nothing calls | live-editor-buffer, live-release, live-release-2027 |
| lsp channel: scriptide/references | WebSocket | `scripts/testing/validate_editor_buffer.py`, references: Shift+F12 asks the gateway for the name's references | live-editor-buffer, live-release, live-release-2027 |
| term channel: open | WebSocket | `scripts/testing/validate_terminal.py`, open frame sends the size and the gateway answers opened with a pty | live-terminal, live-release, live-release-2027 |
| term channel: input | WebSocket | `scripts/testing/validate_terminal.py`, typed commands reach the real shell and its output comes back | live-terminal, live-release, live-release-2027 |
| term channel: resize | WebSocket | `scripts/testing/validate_terminal.py`, the shell's own `stty size` equals the last resize frame | live-terminal, live-release, live-release-2027 |
| term channel: close | WebSocket | `scripts/testing/validate_terminal.py`, New terminal sends close and the old shell's process is gone from the container | live-terminal, live-release, live-release-2027 |
| exec channel: run | WebSocket | `scripts/testing/validate_p1_p2.py`, P2 isolation AAA | live-p1-p2, live-release, live-release-2027 |
| exec channel: stop | WebSocket | `scripts/testing/validate_console.py`, Stop ends a busy loop on the gateway: stopping frame, '— stopped —', the pool slot is free | live-console, live-release, live-release-2027 |
| exec channel: reset | WebSocket | `scripts/testing/validate_console.py`, Reset drops a console local: the next run gets a NameError | live-console, live-release, live-release-2027 |
| git channel: status frames for the open project | WebSocket | `scripts/testing/validate_editor_buffer.py`, git: the channel sends a status frame for the open project | live-editor-buffer, live-release, live-release-2027 |
| presence channel: who has a resource open | WebSocket | `scripts/testing/validate_editor_buffer.py`, presence: the presence channel pushed the peer to my socket | live-editor-buffer, live-release, live-release-2027 |
| scriptide @test decorator | Script API | `scripts/testing/validate_tests_panel.py`, a @test function not named test_* is discovered and passes | live-tests-panel, live-release, live-release-2027 |
| scriptide @skip decorator | Script API | `scripts/testing/validate_tests_panel.py`, the skipped test is reported skip with its reason and its body never runs | live-tests-panel, live-release, live-release-2027 |
| scriptide @timeout(seconds) decorator | Script API | `scripts/testing/validate_tests_panel.py`, over budget fails with 'over its 0.05 s budget', within budget passes | live-tests-panel, live-release, live-release-2027 |
| scriptide @cases(...) decorator | Script API | `scripts/testing/validate_tests_panel.py`, one result per row; the wrong row fails alone with its message | live-tests-panel, live-release, live-release-2027 |
| scriptide @beforeAll decorator | Script API | `scripts/testing/validate_tests_panel.py`, runs once before the module's tests (READY seen by every test) | live-tests-panel, live-release, live-release-2027 |
| scriptide @afterAll decorator | Script API | `scripts/testing/validate_tests_panel.py`, runs once after the last test (its output lands on it) | live-tests-panel, live-release, live-release-2027 |
| scriptide @beforeEach decorator | Script API | `scripts/testing/validate_tests_panel.py`, runs before each test (CUR seen by each) | live-tests-panel, live-release, live-release-2027 |
| scriptide @afterEach decorator | Script API | `scripts/testing/validate_tests_panel.py`, runs after each test, even a failing one, and clears state for the next | live-tests-panel, live-release, live-release-2027 |
| scriptide assertEquals | Script API | `scripts/testing/validate_tests_panel.py`, pass case and a failing case with 'expected 3, got 2'; custom message honoured | live-tests-panel, live-release, live-release-2027 |
| scriptide assertNotEquals | Script API | `scripts/testing/validate_tests_panel.py`, failing case 'expected something other than 5' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertTrue | Script API | `scripts/testing/validate_tests_panel.py`, failing case 'expected a true value, got 0' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertFalse | Script API | `scripts/testing/validate_tests_panel.py`, failing case 'expected a false value, got 1' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertNone | Script API | `scripts/testing/validate_tests_panel.py`, failing case 'expected None, got 1' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertNotNone | Script API | `scripts/testing/validate_tests_panel.py`, failing case 'expected something other than None' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertIn | Script API | `scripts/testing/validate_tests_panel.py`, failing case "'z' is not in 'abc'" | live-tests-panel, live-release, live-release-2027 |
| scriptide assertNotIn | Script API | `scripts/testing/validate_tests_panel.py`, failing case "'a' is in 'abc', and should not be" | live-tests-panel, live-release, live-release-2027 |
| scriptide assertAlmostEquals | Script API | `scripts/testing/validate_tests_panel.py`, pass to 3 places, failing case names the places | live-tests-panel, live-release, live-release-2027 |
| scriptide assertRaises | Script API | `scripts/testing/validate_tests_panel.py`, both forms pass; the with-form fails when nothing is raised | live-tests-panel, live-release, live-release-2027 |
| scriptide assertTagValue | Script API | `scripts/testing/validate_tests_panel.py`, a real memory tag read back as 7 on the gateway; a mocked mismatch fails with 'is 3, expected 4' | live-tests-panel, live-release, live-release-2027 |
| scriptide assertDbRowCount | Script API | `scripts/testing/validate_tests_panel.py`, a real insert counted in Postgres_Test and seen in Postgres; a mocked mismatch fails with the row counts | live-tests-panel, live-release, live-release-2027 |
| scriptide mockTags | Script API | `scripts/testing/validate_tests_panel.py`, read and recorded write; an unmocked read fails with 'mockTags has no value' | live-tests-panel, live-release, live-release-2027 |
| scriptide mockQuery | Script API | `scripts/testing/validate_tests_panel.py`, answers by fragment and records queries; an unanswered query fails with 'mockQuery has no answer' | live-tests-panel, live-release, live-release-2027 |
| Activity bar: Tags view | Web page | `scripts/testing/validate_tag_editor.py`, the Tags activity button opens the Tags view (role=tree, rail titled Tags) | live-tag-editor, live-release, live-release-2027 |
| Activity bar: Scripting | Web page | `scripts/testing/validate_editor_library.py`, activity bar: Scripting shows the script tree again | live-editor-library, live-release, live-release-2027 |
| Activity bar: Search | Web page | `scripts/testing/validate_editor_library.py`, activity bar: Search shows the search rail | live-editor-library, live-release, live-release-2027 |
| Activity bar: Named Queries | Web page | `scripts/testing/validate_workbench.py`, Activity bar: Named Queries shows the Named Queries tree in the side bar | live-workbench, live-release, live-release-2027 |
| Activity bar: Web Dev | Web page | `scripts/testing/validate_workbench.py`, Activity bar: Web Dev shows the Web Dev tree and un-presses Named Queries | live-workbench, live-release, live-release-2027 |
| Activity bar: Tests | Web page | `scripts/testing/validate_tests_panel.py`, the button opens the Tests tab and shows pressed | live-tests-panel, live-release, live-release-2027 |
| Activity bar: Problems | Web page | `scripts/testing/validate_workbench.py`, Activity bar: Problems opens the Problems panel at the bottom | live-workbench, live-release, live-release-2027 |
| Activity bar: Terminal | Web page | `scripts/testing/validate_terminal.py`, the button opens the Terminal tab and shows pressed | live-terminal, live-release, live-release-2027 |
| Activity bar: Script Console (opens as an editor tab) | Web page | `scripts/testing/validate_tag_editor.py`, Script Console opens as an editor-area tab (not in the bottom panel) | live-tag-editor, live-release, live-release-2027 |
| Activity bar: Query (opens as an editor tab) | Web page | `scripts/testing/validate_tag_editor.py`, Query opens as a second editor-area tab beside the console tab | live-tag-editor, live-release, live-release-2027 |
| Layout: toggle bottom panel | Web page | `scripts/testing/validate_tag_editor.py`, the bottom panel offers Problems, Terminal and Tests and no Console, Query or Tags | live-tag-editor, live-release, live-release-2027 |
| Layout: toggle primary side bar | Web page | `scripts/testing/validate_workbench.py`, Layout: the primary side bar toggle removes the side bar from the page and restores it | live-workbench, live-release, live-release-2027 |
| Layout: toggle secondary side bar (outline) | Web page | `scripts/testing/validate_tag_editor.py`, ...and the secondary side bar toggle is pressed and enabled again | live-tag-editor, live-release, live-release-2027 |
| Layout: customise layout menu | Web page | `scripts/testing/validate_workbench.py`, Layout: ticking Panel opens the panel and unticking Primary side bar removes the side bar; Reset layout brings it back | live-workbench, live-release, live-release-2027 |
| Resize the side bar, editors, outline and panel by dragging | Web page | `scripts/testing/validate_workbench.py`, Resize: each divider dragged with the mouse changes the element's width or height by the drag distance | live-workbench, live-release, live-release-2027 |
| Theme picker: choose a theme | Web page | `scripts/testing/validate_tag_editor.py`, theme <id>: Properties tab of the UDT member is showing with the tree expanded | live-tag-editor, live-release, live-release-2027 |
| Tab strip: one label for a library script, however it was opened | Web page | `scripts/testing/validate_editor_buffer.py`, tab labels: a library script opened from the tree, by Restore and by go to definition shows the tree's name on its tab, and its module path on the close button; tab labels: and its tooltip gives the project and the full path (the tab shows the last name, as the tree does; messages, dialogs and the close button name the script by its module path, so two scripts with one last name in different packages stay apart) | live-editor-buffer, live-release, live-release-2027 |
| Tab strip: close a tab with its x | Web page | `scripts/testing/validate_editor_buffer.py`, tabs: the x closes the tab and its editor | live-editor-buffer, live-release, live-release-2027 |
| Tab strip: close a tab whose settings alone are unsaved asks first | Web page | `scripts/testing/validate_editor_buffer.py`, tabs: closing a tab whose settings alone are unsaved asks first | live-editor-buffer, live-release, live-release-2027 |
| Tab strip: unsaved marker on a tab whose settings alone are unsaved | Web page | `scripts/testing/validate_shell.py`, labels: a tab whose settings alone are unsaved carries the unsaved-changes marker; unit: web/src/workspace/Workspace.save.test.tsx | live-shell, live-release, live-release-2027 |
| Closing the browser tab with only a setting unsaved | Browser | `scripts/testing/validate_shell.py`, beforeunload: closing the tab with only a script setting unsaved asks first; unit: web/src/workspace/Workspace.save.test.tsx | live-shell, live-release, live-release-2027 |
| Project Library tree: delete a script with unsaved settings (no question about saving them) | Web page | `scripts/testing/validate_editor_library.py`, tree: deleting a script with unsaved settings asks nothing about saving them; unit: web/src/workspace/Workspace.save.test.tsx | live-editor-library, live-release, live-release-2027 |
| Close dialog: Save and close writes text and settings, then closes the tab | Web page | `scripts/testing/validate_editor_buffer.py`, tabs: Save and close writes the settings and the text being saved to the gateway; tabs: Save and close closes the tab once text and settings are all on the gateway | live-editor-buffer, live-release, live-release-2027 |
| Close dialog: Save and close with text typed while it saves | Web page | `scripts/testing/validate_editor_buffer.py`, tabs: Save and close keeps the tab open while text typed during the save is unsaved (the body write's answer held 4 s in the page) | live-editor-buffer, live-release, live-release-2027 |
| Tab strip: close a dirty tag tab asks to save first | Web page | `scripts/testing/validate_tag_editor.py`, closing a dirty tab asks to save first | live-tag-editor, live-release, live-release-2027 |
| Tab strip: Move to the other editor (split) | Web page | `scripts/testing/validate_tag_editor.py`, Split on the console tab opens a second pane | live-tag-editor, live-release, live-release-2027 |
| Tab strip: New browser tab (pop out Script Console or Query) | Web page | `scripts/testing/validate_tag_editor.py`, New browser tab on <tool> opens ?view=<tool> in a new page | live-tag-editor, live-release, live-release-2027 |
| Tab strip: pull a document changed on the gateway | Web page | `scripts/testing/validate_editor_buffer.py`, pull: the tab arrow pulls that document's current text | live-editor-buffer, live-release, live-release-2027 |
| Pull all changed documents button | Web page | `scripts/testing/validate_editor_buffer.py`, pull: Pull all brought the remaining document up to date | live-editor-buffer, live-release, live-release-2027 |
| Restore or forget unsaved drafts after a reload | Web page | `scripts/testing/validate_editor_buffer.py`, drafts: Restore reopens it with the unsaved text, still unsaved; drafts: Discard removes the bar and forgets the draft | live-editor-buffer, live-release, live-release-2027 |
| Restore a draft after opening its script first | Web page | `scripts/testing/validate_editor_buffer.py`, drafts: opening the script before Restore keeps the draft and the bar; drafts: Restore then puts it in the open tab, unsaved; unit: web/src/workspace/drafts.test.ts, Workspace.save.test.tsx | live-editor-buffer, live-release, live-release-2027 |
| Restore a draft over text saved since | Web page | `scripts/testing/validate_editor_buffer.py`, drafts: one restored over text saved since is compared with it when saved, and nothing is written; unit: web/src/workspace/Workspace.save.test.tsx | live-editor-buffer, live-release, live-release-2027 |
| Restore a draft whose script is not on the gateway | Web page | `scripts/testing/validate_editor_buffer.py`, drafts: one whose script is gone opens as a new unsaved script, and nothing is created; drafts: and saving it creates the script with that text; unit: web/src/workspace/Workspace.save.test.tsx | live-editor-buffer, live-release, live-release-2027 |
| Restore a draft of an event script never saved | Web page | `scripts/testing/validate_editor_library.py`, events: Restore opens the draft of a Startup script never saved, unsaved, and writes nothing; unit: web/src/workspace/Workspace.save.test.tsx | live-editor-library, live-release, live-release-2027 |
| Two browser windows on one script: type, undo, close one, Restore in the other | Web page | `scripts/testing/validate_editor_buffer.py`, two windows: each keeps its own unsaved text of one script; two windows: undoing the edit in one clears its own draft and not the other's; two windows: what an open window is keeping is not offered in another; two windows: once that window is closed its unsaved text is offered, and Restore opens it; frozen window: its unsaved text is offered in another while it cannot answer, and no longer once it does; frozen window: a draft another window discarded meanwhile is kept again once it has the focus (the window's channel to the others is held in the page: Chromium ignores a CDP freeze of a page it shows, and drops what reaches a page paused in the debugger; the focus event is sent by the check, since a headless page always counts as focused. It proves that the product offers the draft while a window does not answer, withdraws the offer on a late answer and keeps the draft again on focus; it does not prove that a real browser freezes a page and delivers the held channel messages afterwards); unit: web/src/workspace/drafts.test.ts, Workspace.save.test.tsx. Unit only: a window shown again without the focus; the size limit on one draft; a full or blocked store and its two messages | live-editor-buffer, live-release, live-release-2027 |
| A window whose browser refuses the channel to other windows | Web page | `scripts/testing/validate_editor_buffer.py`, refused channel: the page still loads and connects; refused channel: what a closed window left is offered, and Restore opens it unsaved; refused channel: its own unsaved text is kept in the browser (an init script makes `new BroadcastChannel` throw a SecurityError, since Chromium never refuses it itself); unit: web/src/workspace/drafts.test.ts, Workspace.save.test.tsx | live-editor-buffer, live-release, live-release-2027 |
| Dismiss the gateway-session-ended banner | Web page | `scripts/testing/validate_editor_buffer.py`, banner: the dismiss button removes it | live-editor-buffer, live-release, live-release-2027 |
| Project Library tree: expand and collapse | Web page | `scripts/testing/validate_editor_library.py`, tree: clicking an expanded package collapses it again | live-editor-library, live-release, live-release-2027 |
| Project Library tree: open a script | Web page | `scripts/testing/validate_editor_library.py`, tree: clicking a script opens its source in the editor | live-editor-library, live-release, live-release-2027 |
| Project Library tree: New library script | Web page | `scripts/testing/validate_editor_library.py`, tree: New library script writes code.py on the gateway | live-editor-library, live-release, live-release-2027 |
| Project Library tree: delete a script | Web page | `scripts/testing/validate_editor_library.py`, tree: confirming the delete removes the file from the gateway | live-editor-library, live-release, live-release-2027 |
| Project Library tree: context menu | Web page | `scripts/testing/validate_editor_library.py`, tree: Export from the menu downloads a zip holding the package's scripts | live-editor-library, live-release, live-release-2027 |
| Gateway Events tree: create or open an event script | Web page | `scripts/testing/validate_editor_library.py`, events: clicking an undefined Startup row and saving writes onStartup.py on the gateway | live-editor-library, live-release, live-release-2027 |
| Gateway Events tree: delete an event script | Web page | `scripts/testing/validate_editor_library.py`, events: deleting Startup removes its files from the gateway | live-editor-library, live-release, live-release-2027 |
| Project picker: switch project | Web page | `scripts/testing/validate_editor_library.py`, picker: switching project loads that project's listing | live-editor-library, live-release, live-release-2027 |
| Save script button | Web page | `scripts/testing/validate_editor_library.py`, save: the bytes on the gateway are exactly the typed text, tab kept, no trailing newline | live-editor-library, live-release, live-release-2027 |
| Editor: Ctrl+S saves a script | Web page | `scripts/testing/validate_editor_buffer.py`, editor: Ctrl+S saves: the tab character is in the file on the gateway | live-editor-buffer, live-release, live-release-2027 |
| Editor: Tab indents and Shift+Tab outdents | Web page | `scripts/testing/validate_editor_buffer.py`, editor: Tab inserts a literal tab character; editor: Shift+Tab outdents | live-editor-buffer, live-release, live-release-2027 |
| Editor: completion popup from the gateway | Web page | `scripts/testing/validate_editor_buffer.py`, completion: the popup offers readBlocking from the running gateway | live-editor-buffer, live-release, live-release-2027 |
| Editor: hover documentation | Web page | `scripts/testing/validate_editor_buffer.py`, hover: documentation appears for the word under the pointer and matches the gateway's reply | live-editor-buffer, live-release, live-release-2027 |
| Editor: signature help while typing a call | Web page | `scripts/testing/validate_editor_buffer.py`, signature help: typing ( shows the call's signature, from the gateway | live-editor-buffer, live-release, live-release-2027 |
| Editor: go to definition | Web page | `scripts/testing/validate_editor_buffer.py`, definition: F12 opens the defining script | live-editor-buffer, live-release, live-release-2027 |
| Editor: live diagnostics and the problem ruler | Web page | `scripts/testing/validate_editor_buffer.py`, ruler: the problem ruler marks line 3 as an error | live-editor-buffer, live-release, live-release-2027 |
| Editor: save conflict dialog for a script (Reload theirs, Keep mine, Cancel) | Web page | `scripts/testing/validate_editor_buffer.py`, conflict: Keep mine overwrites the gateway copy with my text | live-editor-buffer, live-release, live-release-2027 |
| Editor: save conflict dialog for a tag (Reload theirs, Keep mine, Cancel) | Web page | `scripts/testing/validate_tag_editor.py`, 'Keep mine' overwrites: the gateway now holds my Documentation | live-tag-editor, live-release, live-release-2027 |
| History button: versions this IDE saved of a file, and restore | Web page | `scripts/testing/validate_editor_library.py`, history: saving the restored text puts the old version on the gateway | live-editor-library, live-release, live-release-2027 |
| Organise imports button | Web page | `scripts/testing/validate_editor_buffer.py`, organise: POST /api/scripts/organise-imports drops the unused and duplicate imports | live-editor-buffer, live-release, live-release-2027 |
| Import suggestion: insert or dismiss | Web page | `scripts/testing/validate_editor_buffer.py`, suggestions: Insert adds the import to the buffer | live-editor-buffer, live-release, live-release-2027 |
| Compare with parent project (inherited script) | Web page | `scripts/testing/validate_editor_library.py`, compare: the removed line is the parent's and the added line is the override's | live-editor-library, live-release, live-release-2027 |
| Override an inherited script | Web page | `scripts/testing/validate_editor_library.py`, inherit: saving creates the child's own copy on the gateway | live-editor-library, live-release, live-release-2027 |
| Override an inherited script: the child's copy keeps the parent's hint scope | Web page | `scripts/testing/validate_editor_library.py`, inherit: the child's copy keeps the parent's hint scope (Gateway), read from the gateway | live-editor-library, live-release, live-release-2027 |
| Override an inherited script: the child's copy has no modification stamp of the parent's (the parent's resource.json is stamped on disk as a Designer save leaves it; compared with a new script in the child) | Web page | `scripts/testing/validate_editor_library.py`, inherit: the child's copy has the modification stamp a new script gets, not the parent's | live-editor-library, live-release, live-release-2027 |
| Override an inherited script: the child's copy keeps the parent's documentation and is not restricted, as the Designer's own override leaves it | Web page | `scripts/testing/validate_editor_library.py`, inherit: the child's copy keeps the parent's documentation and is not restricted, as a Designer override is | live-editor-library, live-release, live-release-2027 |
| Save an override begun before the parent set `overridable: false`: refused (the gateway would go on running the parent's) | Web page | `scripts/testing/validate_editor_library.py`, inherit: saving over a script the parent does not let be overridden is refused, says so and writes nothing | live-editor-library, live-release, live-release-2027 |
| Rename a script to the name of an inherited one whose parent has `overridable: false`: refused (the route, called from the signed-in page) | Gateway REST | `scripts/testing/validate_editor_library.py`, inherit: a rename onto a script the parent does not let be overridden is refused and moves nothing | live-editor-library, live-release, live-release-2027 |
| Import a zip over an inherited script whose parent has `overridable: false`: that entry says failed and why (the route, called from the signed-in page) | Gateway REST | `scripts/testing/validate_editor_library.py`, inherit: an import over a script the parent does not let be overridden says failed and why, and writes nothing | live-editor-library, live-release, live-release-2027 |
| New library script with a name the page's list does not yet show as inherited (the page's reads of the list are answered with an older one): refused | Web page | `scripts/testing/validate_editor_library.py`, inherit: New library script on a stale listing is refused for an inherited name, names it and writes nothing | live-editor-library, live-release, live-release-2027 |
| First save of a Startup script the page's list does not yet show as inherited (the page's reads of the list are answered with an older one): refused, and the page shows both and asks (JUnit covers Shutdown and Update, and an inherited Startup that holds no script, which is still a create: `ScriptWriteHandlerTest`) | Web page | `scripts/testing/validate_editor_library.py`, inherit: the first save of a Startup script on a stale listing is refused when the parent has one, and asks | live-editor-library, live-release, live-release-2027 |
| Override an inherited timer: the child's copy keeps the parent's settings (JUnit covers the timer too, and is all that covers message handler, scheduled, tag change and startup scripts: `ScriptWriteHandlerTest`) | Web page | `scripts/testing/validate_editor_library.py`, inherit: the child's timer keeps the parent's delay, enabled and thread settings, read from the gateway | live-editor-library, live-release, live-release-2027 |
| Override an inherited Web Dev endpoint by saving doGet: the child's copy keeps config.json and doPost.py, read off the gateway's disk (fixture written to EdParent's disk: Require authentication, a role, doGet and doPost; served with a 401 before the override) | Web page | `scripts/testing/validate_editor_library.py`, inherit web dev: saving doGet keeps the parent's config.json and doPost in the child's copy, read from the gateway | live-editor-library, live-release, live-release-2027 |
| Override an inherited Web Dev endpoint: the child's endpoint still asks for a sign-in on GET and POST (401, not 500/405) | Web page | `scripts/testing/validate_editor_library.py`, inherit web dev: the child's endpoint still refuses GET and POST without sign-in | live-editor-library, live-release, live-release-2027 |
| Override an inherited Web Dev text resource by saving the file it serves: accepted; the child's config.json is the parent's with only the text changed (content type, sign-in and role keys kept) and the parent's is unchanged; the child serves the new text and the parent its own (Web Dev 8.3.10 asks no sign-in for a text resource) | Web page | `scripts/testing/validate_editor_library.py`, inherit web dev: the first save of an overridden text resource is accepted; inherit web dev: the child's config.json is the parent's with only the text changed, and the parent's is as it was, read from the gateway; inherit web dev: the child serves the new text with the parent's content type, the parent its own, neither asking for a sign-in | live-editor-library, live-release, live-release-2027 |
| Rename a script to an inherited name the parent lets be overridden: refused until the request confirms that path | Gateway REST | `scripts/testing/validate_editor_library.py`, rename route: a script onto an inherited name nobody confirmed is a 409 naming it and its project, and moves nothing; unit: `ScriptWriteHandlerTest` | live-editor-library, live-release, live-release-2027 |
| Rename a script to such a name in the dialog: the page asks, Cancel changes nothing, Override in <project> goes on | Web page | `scripts/testing/validate_editor_library.py`, rename: a name the parent has is asked about first, naming the script, this project and the parent; rename: Cancel on that question changes nothing on the gateway, and the rename dialog is still there; rename: Override in <project> moves the script there, and leaves the parent's copy alone; rename: the override question fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar; unit: web/src/components/OverrideDialog.test.tsx | live-editor-library, live-release, live-release-2027 |
| Import a script over an inherited one: refused for that entry until the request confirms its path | Gateway REST | `scripts/testing/validate_editor_library.py`, import route: a script over an inherited one nobody confirmed says failed, names the parent and writes nothing; unit: `TransferRouteHandlerTest` | live-editor-library, live-release, live-release-2027 |
| Import dialog: a script that overrides an inherited one, and one the parent locks | Web page | `scripts/testing/validate_editor_library.py`, import: the list marks the script that overrides, and one the parent locks cannot be ticked and says why; import: a script the parent has is asked about before anything is sent, and Cancel writes nothing; import: Override in <project> writes the ticked scripts, and leaves the parent's copies alone; import: the list with an override and a locked script fits at 1366x640 and 1920x1080 with no stray scroll bar; unit: web/src/components/ImportDialog.test.tsx | live-editor-library, live-release, live-release-2027 |
| Open an inherited script whose parent has `overridable: false`: Override is not offered, and the tab and the tree say why | Web page | `scripts/testing/validate_editor_library.py`, locked: Override is not offered on a script the parent locks, and the tab says why; locked: the tree's menu greys Rename and gives the same reason, not to override it; locked: that note is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | live-editor-library, live-release, live-release-2027 |
| Save a tab on the project's own copy of a script the parent has locked since: refused, the text kept | Web page | `scripts/testing/validate_editor_library.py`, locked: saving a tab on the project's own copy, locked by the parent since, is refused, says the gateway uses the parent's copy, and keeps the text; locked: the note above that tab then says it cannot be saved, and why; locked: the refusal and that note are shown whole at 1366x640 and 1920x1080 with no stray scroll bar; unit: `ScriptWriteHandlerTest`, web/src/workspace/Workspace.save.test.tsx | live-editor-library, live-release, live-release-2027 |
| Write the settings of such a copy, or import over it: refused | Gateway REST | `scripts/testing/validate_editor_library.py`, locked: the settings and import routes refuse the project's own copy for the same reason, and write nothing | live-editor-library, live-release, live-release-2027 |
| Create it again on a Web Dev method whose endpoint the parent has gained since without it: the page says what to do, and doing it saves the kept text | Web page | `scripts/testing/validate_editor_library.py`, web dev: Create it again, when the parent has gained the endpoint without that method, says to add it from the tree and then save, and keeps the text; web dev: adding the method from the tree and saving the kept tab writes its text, beside the parent's doGet; web dev: that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | live-editor-library, live-release, live-release-2027 |
| Web Dev tree: add a method to an endpoint whose parent has `overridable: false`: not offered, and the row says why | Web page | `scripts/testing/validate_editor_library.py`, web dev: no method can be added to an endpoint the parent locks, and its row says why; unit: web/src/components/WebDevTree.test.tsx | live-editor-library, live-release, live-release-2027 |
| Write the settings of a project's own copy of such an endpoint: refused | Gateway REST | `scripts/testing/validate_editor_library.py`, web dev: the settings route refuses a project's own copy of an endpoint the parent locks, says why and writes nothing | live-editor-library, live-release, live-release-2027 |
| Rename a named query (dialog) | Web page | `scripts/testing/validate_named_queries.py`, Rename dialog: opens on the current path, refuses an illegal name, and Rename moves the files on the gateway | live-named-queries, live-release, live-release-2027 |
| Rename a script (dialog) | Web page | `scripts/testing/validate_editor_library.py` rename section, through the dialog; unit: web/src/components/RenameDialog.test.tsx | live-editor-library, live-release, live-release-2027 |
| Script settings strip: edit and Save settings | Web page | `scripts/testing/validate_editor_library.py`, settings: resource.json on disk carries the new hint scope | live-editor-library, live-release, live-release-2027 |
| Outline panel: filter and jump to a symbol | Web page | `scripts/testing/validate_editor_buffer.py`, outline: clicking a symbol puts the caret on its line | live-editor-buffer, live-release, live-release-2027 |
| Outline panel: hide the outline | Web page | `scripts/testing/validate_editor_buffer.py`, outline: Hide the outline removes the panel | live-editor-buffer, live-release, live-release-2027 |
| Presence: another user has this open | Web page | `scripts/testing/validate_editor_buffer.py`, presence: another session opening the script shows the bar naming them | live-editor-buffer, live-release, live-release-2027 |
| Status footer | Web page | `scripts/testing/validate_editor_library.py`, footer: the count follows the project | live-editor-library, live-release, live-release-2027 |
| Quick open: Ctrl+P script palette | Web page | `scripts/testing/validate_editor_buffer.py`, quick open: Enter opens the chosen script | live-editor-buffer, live-release, live-release-2027 |
| Quick open: Ctrl+T or # symbol palette | Web page | `scripts/testing/validate_editor_buffer.py`, quick open: choosing a symbol opens its script at the definition | live-editor-buffer, live-release, live-release-2027 |
| Search: Ctrl+Shift+F project search | Web page | `scripts/testing/validate_editor_buffer.py`, search: clicking a hit opens the file on that line | live-editor-buffer, live-release, live-release-2027 |
| Search: Replace with and Replace all | Web page | `scripts/testing/validate_editor_buffer.py`, replace: Replace all rewrote every occurrence on the gateway | live-editor-buffer, live-release, live-release-2027 |
| Search: Unused library functions | Web page | `scripts/testing/validate_editor_buffer.py`, unused: the gateway reports library functions nothing calls | live-editor-buffer, live-release, live-release-2027 |
| Split editors: Ctrl+backslash | Web page | `scripts/testing/validate_editor_buffer.py`, split: Ctrl+\ moves the document to a second pane | live-editor-buffer, live-release, live-release-2027 |
| Problems panel: open a problem and Copy this message | Web page | `scripts/testing/validate_workbench.py`, Problems: opening a problem puts the caret on the reported line; Copy this message copies file:line:col and the message | live-workbench, live-release, live-release-2027 |
| Problems panel: Refresh runtime errors | Web page | `scripts/testing/validate_workbench.py`, Problems: Refresh reads the gateway log and shows the warning that was just logged | live-workbench, live-release, live-release-2027 |
| Tests panel: Run all | Web page | `scripts/testing/validate_tests_panel.py`, Run all posts an empty id list and the tally and row results are the gateway's | live-tests-panel, live-release, live-release-2027 |
| Tests panel: Run one test | Web page | `scripts/testing/validate_tests_panel.py`, the row's run button posts only its id; a failing one is reported failed | live-tests-panel, live-release, live-release-2027 |
| Tests panel: Why (show a failure) | Web page | `scripts/testing/validate_tests_panel.py`, Why opens the gateway's message, traceback and output for a failure and an error | live-tests-panel, live-release, live-release-2027 |
| Terminal panel: New terminal and typing into it | Web page | `scripts/testing/validate_terminal.py`, New terminal opens a fresh shell; typing runs commands in it | live-terminal, live-release, live-release-2027 |
| Import resources zip (Import...) | Web page | `scripts/testing/validate_workbench.py`, Import: replaced alpha is the archive's version on the gateway; a missing script returns byte-identical; the Perspective view is not written | live-workbench, live-release, live-release-2027 |
| Export resources zip | Web page | `scripts/testing/validate_workbench.py`, Export: the downloaded zip holds both scripts, each code.py byte-identical to the gateway's | live-workbench, live-release, live-release-2027 |
| Web Dev tree: New Web Dev endpoint | Web page | `scripts/testing/validate_web_dev.py`, Web Dev tree: New endpoint creates the resource on the gateway with a doGet.py stub | live-web-dev, live-release, live-release-2027 |
| Web Dev tree: endpoint settings dialog | Web page | `scripts/testing/validate_web_dev.py`, Endpoint settings: after saving, GET and POST return what the edited scripts return | live-web-dev, live-release, live-release-2027 |
| Web Dev tree: delete an endpoint | Web page | `scripts/testing/validate_web_dev.py`, Web Dev tree: confirming the delete removes the endpoint from the gateway and stops it being served | live-web-dev, live-release, live-release-2027 |
| Web Dev tree: add a method and edit its script | Web page | `scripts/testing/validate_web_dev.py`, Web Dev tree: Add doPost writes doPost.py and the edited script is saved | live-web-dev, live-release, live-release-2027 |
| Web Dev tree: edit the served text file | Web page | `scripts/testing/validate_web_dev.py`, Web Dev tree: saving the served text file rewrites config.json's text and the gateway serves it with its MIME type | live-web-dev, live-release, live-release-2027 |
| Named Queries tree: New named query dialog | Web page | `scripts/testing/validate_named_queries.py`, New named query: an illegal name is refused; Create writes an empty query.sql and a resource.json | live-named-queries, live-release, live-release-2027 |
| Named Queries tree: open, rename and delete | Web page | `scripts/testing/validate_named_queries.py`, Rename dialog moves the files; Tree delete removes the resource from the gateway and closes its tab | live-named-queries, live-release, live-release-2027 |
| Named Queries tree: discard a local override | Web page | `scripts/testing/validate_named_queries.py`, Discard override: Template's copy is gone from disk, the parent's stays, and the query is inherited again | live-named-queries, live-release, live-release-2027 |
| Override an inherited named query: the child's copy keeps the parent's description, settings and parameters | Web page | `scripts/testing/validate_named_queries.py`, Override: saving the SQL keeps the parent's description and settings in Template's copy | live-named-queries, live-release, live-release-2027 |
| Override an inherited named query by its SQL and clear its description, saved together with one Ctrl+S: cleared in the child's copy | Web page | `scripts/testing/validate_named_queries.py`, Override: editing the SQL and clearing the description in one Ctrl+S clears it in Template's copy, not the parent's | live-named-queries, live-release, live-release-2027 |
| Save an override of a named query, begun before the parent set `overridable: false`, by its SQL or its settings: refused (the gateway would go on using the parent's) | Web page | `scripts/testing/validate_named_queries.py`, Override: saving the SQL of a query the parent does not let be overridden is refused, says so and writes nothing; Override: saving the settings of a query the parent does not let be overridden is refused, says so and writes nothing | live-named-queries, live-release, live-release-2027 |
| New named query with a name the page's list does not yet show as inherited (the page's reads of the list are answered with an older one): refused | Web page | `scripts/testing/validate_named_queries.py`, New named query: on a stale list, a name inherited since is refused, named, and nothing is written | live-named-queries, live-release, live-release-2027 |
| Rename a named query to the name of an inherited one whose parent has `overridable: false`, on such a list: refused | Web page | `scripts/testing/validate_named_queries.py`, Rename dialog: a name the parent does not let be overridden is refused, and the query stays where it was | live-named-queries, live-release, live-release-2027 |
| Rename a named query, or move a folder, onto inherited names the parent lets be overridden: refused until the request confirms every path | Gateway REST | `scripts/testing/validate_named_queries.py`, Rename route: a query, or a folder with one in it, onto an inherited name nobody confirmed is a 409 naming it, and nothing moves; unit: `NamedQueryRouteHandlerTest` | live-named-queries, live-release, live-release-2027 |
| Rename a named query to such a name in the dialog: the page asks | Web page | `scripts/testing/validate_named_queries.py`, Rename dialog: a name the parent has is asked about first, naming the query, this project and the parent, and Cancel moves nothing; Rename dialog: Override in <project> moves the query there, and leaves the parent's copy alone | live-named-queries, live-release, live-release-2027 |
| Move a named query folder onto inherited queries: the page lists them and asks once | Web page | `scripts/testing/validate_named_queries.py`, Rename folder: every query it would override is listed first, and only those, and Cancel moves nothing; Rename folder: Override in <project> moves the whole folder, and leaves the parent's copies alone; Rename folder: the override question with its list fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | live-named-queries, live-release, live-release-2027 |
| Open an inherited named query whose parent has `overridable: false`: Override is not offered | Web page | `scripts/testing/validate_named_queries.py`, Locked query: Override is not offered, and the tab and the tree's menu say why | live-named-queries, live-release, live-release-2027 |
| Save a tab on the project's own copy of a query the parent has locked since, settings or SQL: refused, what was typed kept | Web page | `scripts/testing/validate_named_queries.py`, Locked query: saving the settings of Template's own copy, locked by the parent since, is refused, says the gateway uses the parent's copy, and keeps them and the tab's own SQL; Locked query: saving its SQL is refused in the same way, and the typed SQL stays in the tab; Locked query: the refusal, and the note that it cannot be saved, are shown whole at 1366x640 and 1920x1080 with no stray scroll bar | live-named-queries, live-release, live-release-2027 |
| Write the SQL or the settings of such a copy: refused | Gateway REST | `scripts/testing/validate_named_queries.py`, Locked query: the content and settings routes refuse it with the project's own signature too, and write nothing; unit: `NamedQueryRouteHandlerTest` | live-named-queries, live-release, live-release-2027 |
| Named query editor: Save query | Web page | `scripts/testing/validate_named_queries.py`, Save query: query.sql holds the typed SQL; parameters, database, description and security are on disk; Save query: a row limit beyond 2^53 is written digit for digit, and stays so when only the description is edited | live-named-queries, live-release, live-release-2027 |
| Named query editor: clear the description | Web page | `scripts/testing/validate_named_queries.py`, Save query: clearing the description of the project's own query clears it on the gateway | live-named-queries, live-release, live-release-2027 |
| Named query editor: Save query again after the settings write was refused | Web page | `scripts/testing/validate_named_queries.py`, Save query: a settings write refused after the SQL landed says so and leaves only the SQL saved; Save query: retrying after a refused settings write raises no conflict and the gateway holds the SQL and the settings (the refusal is made in the page; the first of the two passes on the code before the fix too, it only proves the setup) | live-named-queries, live-release, live-release-2027 |
| Named query editor: the query's settings change on the gateway while the form holds unsaved ones (a refused save, and the watch) | Web page | `scripts/testing/validate_named_queries.py`, named query: a save refused because the gateway settings moved keeps the unsaved settings in the form; named query: the watch leaves unsaved settings alone when the gateway settings move and says the query changed; unit: web/src/workspace/Workspace.save.test.tsx | live-named-queries, live-release, live-release-2027 |
| Named Queries tree: delete a query with unsaved settings (no question about saving them) | Web page | `scripts/testing/validate_named_queries.py`, Tree delete: a query with unsaved settings is deleted with no question about saving them; unit: web/src/workspace/Workspace.save.test.tsx | live-named-queries, live-release, live-release-2027 |
| Named query editor: add, reorder and remove parameters | Web page | `scripts/testing/validate_named_queries.py`, Parameters: Add, Move up and Remove change the order and rows written to resource.json | live-named-queries, live-release, live-release-2027 |
| Named query editor: add and remove security rows | Web page | `scripts/testing/validate_named_queries.py`, Security rows: Add and Remove change the permissions written to resource.json | live-named-queries, live-release, live-release-2027 |
| Named query editor: Run with parameter values | Web page | `scripts/testing/validate_named_queries.py`, Named query editor: Run with parameter values returns the rows the database computes; Named query editor: Run shows a whole number beyond 2^53 digit for digit | live-named-queries, live-release, live-release-2027 |
| Script Console: Run button | Web page | `scripts/testing/validate_tag_editor.py`, running `print 1+1` in the console tab prints 2 | live-tag-editor, live-release, live-release-2027 |
| Script Console: Run selection (Ctrl+Shift+Enter) | Web page | `scripts/testing/validate_console.py`, only the selected line runs, with a blank line of padding, and prints its output | live-console, live-release, live-release-2027 |
| Script Console: Run file | Web page | `scripts/testing/validate_console.py`, runs the open script (sent with its path as the target), not the console buffer | live-console, live-release, live-release-2027 |
| Script Console: Stop | Web page | `scripts/testing/validate_console.py`, Stop ends a busy loop on the gateway | live-console, live-release, live-release-2027 |
| Script Console: Reset | Web page | `scripts/testing/validate_console.py`, Reset drops a console local | live-console, live-release, live-release-2027 |
| Script Console: Clear script | Web page | `scripts/testing/validate_query_browser.py`, Console: Clear script resets to the starter text and forgets the saved buffer across a reload | live-query-browser, live-release, live-release-2027 |
| Script Console: Clear output | Web page | `scripts/testing/validate_console.py`, Clear output empties the output and disables Export | live-console, live-release, live-release-2027 |
| Script Console: output below or beside the editor | Web page | `scripts/testing/validate_console.py`, Output beside and Output below move the output panel (measured geometry) | live-console, live-release, live-release-2027 |
| Script Console: timestamps toggle | Web page | `scripts/testing/validate_console.py`, Times shows a clock time on every block and hides them again | live-console, live-release, live-release-2027 |
| Script Console: Export output | Web page | `scripts/testing/validate_console.py`, the downloaded file holds the project header and the run's real output | live-console, live-release, live-release-2027 |
| Script Console: run history dialog | Web page | `scripts/testing/validate_console.py`, the dialog lists the runs, shows source and output, and Load into console fills the buffer without running | live-console, live-release, live-release-2027 |
| Script Console: project picker | Web page | `scripts/testing/validate_query_browser.py`, Console: the picker's SELECTED project (not the IDE's) is what a run actually uses | live-query-browser, live-release, live-release-2027 |
| Script Console: script survives a reload | Web page | `scripts/testing/validate_query_browser.py`, Console: the script survives a reload (shared buffer autosave) | live-query-browser, live-release, live-release-2027 |
| Query Browser: choose a datasource (and it is restored on reload) | Web page | `scripts/testing/validate_query_browser.py`, datasource is restored after a reload | live-query-browser, live-release, live-release-2027 |
| Query Browser: filter tables box | Web page | `scripts/testing/validate_query_browser.py`, the filter box narrows the tree to matching table names | live-query-browser, live-release, live-release-2027 |
| Query Browser: expand a table to its columns | Web page | `scripts/testing/validate_query_browser.py`, keyboard-only (Tab focus order + Enter activation) expands the tree and inserts a name | live-query-browser, live-release, live-release-2027 |
| Query Browser: click a column to insert its name | Web page | `scripts/testing/validate_query_browser.py`, clicking a column inserts its name at the cursor | live-query-browser, live-release, live-release-2027 |
| Query Browser: double-click a table inserts SELECT * | Web page | `scripts/testing/validate_query_browser.py`, double-clicking a table inserts a SELECT * for it, schema-qualified where needed | live-query-browser, live-release, live-release-2027 |
| Query Browser: Refresh tables (Postgres in the ordinary run; MySQL and MSSQL with SI_QB_DATASOURCE) | Web page | `scripts/testing/validate_query_browser.py`, A: Refresh tables shows a table created since the tree loaded (Postgres) | live-query-browser, live-release, live-release-2027 |
| Query Browser: Run with Ctrl+Enter, selection only | Web page | `scripts/testing/validate_query_browser.py`, Ctrl+Enter with a selection runs only the selected line, recorded verbatim in history | live-query-browser, live-release, live-release-2027 |
| Query Browser: Run statement (Ctrl+Shift+Enter) | Web page | `scripts/testing/validate_query_browser.py`, G: Run statement runs only the statement containing the cursor | live-query-browser, live-release, live-release-2027 |
| Query Browser: Run button for the whole buffer | Web page | `scripts/testing/validate_workbench.py`, Query Browser: the Run button sends the whole buffer and returns one result per statement | live-workbench, live-release, live-release-2027 |
| Query Browser: Stop button | Web page | `scripts/testing/validate_workbench.py`, Query Browser: Stop cancels a 30 second query within seconds and the run is recorded as failed | live-workbench, live-release, live-release-2027 |
| Query Browser: Clear SQL | Web page | `scripts/testing/validate_query_browser.py`, Clear SQL: empties the editor and forgets the saved buffer across a reload | live-query-browser, live-release, live-release-2027 |
| Query Browser: Save as Named Query dialog | Web page | `scripts/testing/validate_query_browser.py`, C: the named query's SQL on disk matches exactly what was typed | live-query-browser, live-release, live-release-2027 |
| Query Browser: history dialog (open, search, reuse a query) | Web page | `scripts/testing/validate_workbench.py`, History dialog: open, search narrows the list, Load into editor puts the run's SQL in the editor | live-workbench, live-release, live-release-2027 |
| Query Browser: SQL completion popup | Web page | `scripts/testing/validate_query_browser.py`, B: typing a table prefix offers the table in the completion popup | live-query-browser, live-release, live-release-2027 |
| Query Browser: auto-refresh | Web page | `scripts/testing/validate_query_browser.py`, E: auto-refresh reruns the last executed SQL at the chosen interval | live-query-browser, live-release, live-release-2027 |
| Results grid: click a header to sort | Web page | `scripts/testing/validate_query_browser.py`, D: clicking a column header sorts ascending | live-query-browser, live-release, live-release-2027 |
| Results grid: filter box | Web page | `scripts/testing/validate_query_browser.py`, D: the filter box narrows rows and reports 'n of m rows' | live-query-browser, live-release, live-release-2027 |
| Results grid: open a cell in the cell viewer | Web page | `scripts/testing/validate_query_browser.py`, D: the cell viewer shows the full value; D: the cell viewer lays out a JSON value with its numbers as the database wrote them, and Copy copies that; unit: web/src/lib/cellText.test.ts | live-query-browser, live-release, live-release-2027 |
| Results grid: Export CSV | Web page | `scripts/testing/validate_query_browser.py`, F: the CSV filename follows <datasource>-<yyyyMMdd-HHmm>.csv | live-query-browser, live-release, live-release-2027 |
| Results grid: Copy as TSV | Web page | `scripts/testing/validate_query_browser.py`, Copy as TSV puts the exact digits into the legacy copy call's selected text | live-query-browser, live-release, live-release-2027 |
| Tags tree: expand and collapse with the chevron | Web page | `scripts/testing/validate_tag_editor.py`, clicking the chevron expands a provider | live-tag-editor, live-release, live-release-2027 |
| Tags tree: keyboard navigation (arrows, Home) | Web page | `scripts/testing/validate_tag_editor.py`, ArrowDown moves the selection down the rows | live-tag-editor, live-release, live-release-2027 |
| Tags tree: live value and quality, polled | Web page | `scripts/testing/validate_tag_editor.py`, an outside write appears inline on the next poll (~5 s) | live-tag-editor, live-release, live-release-2027 |
| Tags tree: New Memory, OPC, Expression, Query, Reference and Derived Tag | Web page | `scripts/testing/validate_tag_editor.py`, <menu item> creates a <source> AtomicTag (dialog titled '<title>') | live-tag-editor, live-release, live-release-2027 |
| Tags tree: New Folder | Web page | `scripts/testing/validate_tag_editor.py`, New Folder creates a Folder (and opens no tab) | live-tag-editor, live-release, live-release-2027 |
| Tags tree: New UDT Definition | Web page | `scripts/testing/validate_tag_editor.py`, New UDT Definition under Data Types creates a UdtType | live-tag-editor, live-release, live-release-2027 |
| Tags tree: New UDT Instance | Web page | `scripts/testing/validate_tag_editor.py`, New UDT Instance creates a UdtInstance of the chosen definition | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Rename (menu and F2) | Web page | `scripts/testing/validate_tag_editor.py`, Rename (F2 then Enter) renames | live-tag-editor, live-release, live-release-2027 |
| Rename a tag with its tab unsaved | Web page | `scripts/testing/validate_tag_editor.py`, the first save after a rename under unsaved edits writes them to the renamed tag, with no conflict over the page's own rename; the first save after a rename asks when somebody else had changed the tag before it, and writes nothing; a tag rename asked for while a save is under way waits for it: the edit is on the renamed tag and the old one does not come back; a tag rename that lands only after the page reported no answer is followed by the next save, which writes the new path and brings nothing back; unit: web/src/workspace/Workspace.save.test.tsx, web/src/components/TagTree.test.tsx. Unit only: a rename that has landed by the time the page is told there was no answer | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Duplicate (menu and Ctrl+D) | Web page | `scripts/testing/validate_tag_editor.py`, Duplicate (Ctrl+D) copies the selected tag: n_opc7 -> n_opc8 | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Copy, Cut and Paste (menu and Ctrl+C, Ctrl+X, Ctrl+V) | Web page | `scripts/testing/validate_tag_editor.py`, Paste after Cut moves the tag (source gone) | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Delete (menu and Delete key) with confirmation | Web page | `scripts/testing/validate_tag_editor.py`, the Delete key (then confirm) deletes the selected tag | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Copy Path | Web page | `scripts/testing/validate_tag_editor.py`, Copy Path copies the full path | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Export as JSON or XML | Web page | `scripts/testing/validate_tag_editor.py`, Export downloads <name>.json holding the tag's configuration | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Import (file chooser, collision choice) | Web page | `scripts/testing/validate_tag_editor.py`, Import (file chooser) creates the tag under the chosen folder | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Write Value | Web page | `scripts/testing/validate_tag_editor.py`, Write Value writes to the gateway; Write Value writes a list to an array tag; Write Value writes an Int8 beyond 2^53 digit for digit; Write Value refuses a number too long for an Int8, saying what fits, and the tag keeps its value; unit: web/src/api/tags.test.ts, TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| Cut several tags with their tabs unsaved and Paste, when only some of them move | Web page | `scripts/testing/validate_tag_editor.py`, a move of two tags where only one moves takes along the tab of the one that moved, leaves the other's, and each saves where its tag is (the check moves one tag through the gateway and answers for the other itself); unit: web/src/workspace/Workspace.save.test.tsx | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Refresh (toolbar button and menu item) | Web page | `scripts/testing/validate_tag_editor.py`, the Refresh menu item does too | live-tag-editor, live-release, live-release-2027 |
| Tags tree: multi-select with Ctrl-click and Shift-click | Web page | `scripts/testing/validate_tag_editor.py`, Shift-click selects the whole range | live-tag-editor, live-release, live-release-2027 |
| Tags tree: drag a tag onto a folder to move | Web page | `scripts/testing/validate_tag_editor.py`, drag-and-drop onto a folder moves the tag | live-tag-editor, live-release, live-release-2027 |
| Tags tree: Ctrl-drag a tag onto a folder to copy | Web page | `scripts/testing/validate_tag_editor.py`, Ctrl-drag onto a folder copies (the source stays) | live-tag-editor, live-release, live-release-2027 |
| Tag editor: Properties form edit and Save tag | Web page | `scripts/testing/validate_tag_editor.py`, the Save tag button saves too (Documentation) | live-tag-editor, live-release, live-release-2027 |
| Tag editor: type a value the tag's whole-number type cannot hold | Web page | `scripts/testing/validate_tag_editor.py`, 3000000000 and 4.7 typed as an Int4's value are refused, saying what fits, and saving leaves the value it had; unit: web/src/api/tags.test.ts, web/src/components/TagPropertyForm.test.tsx, TagRouteHandlerTest. Unit only: the same for an Integer or Short property, and a tag whose data type is bound to a UDT parameter, which takes both | live-tag-editor, live-release, live-release-2027 |
| Tag editor: edit one property of a tag whose value JavaScript's numbers round | Web page | `scripts/testing/validate_tag_editor.py`, editing only the tooltip of an Int8 tag holding 9007199254740993 leaves its value exact on the gateway; unit: web/src/lib/exactJson.test.ts, web/src/components/TagPropertyForm.test.tsx, web/src/workspace/merge.test.ts. Unit only: the same for an inherited UDT parameter, and for an unsaved value carried through a rename | live-tag-editor, live-release, live-release-2027 |
| Tag editor: Ctrl+S saves | Web page | `scripts/testing/validate_tag_editor.py`, Ctrl+S saves: the gateway's local config has value 20 | live-tag-editor, live-release, live-release-2027 |
| Tag editor: Reset an overridden field | Web page | `scripts/testing/validate_tag_editor.py`, saving after Reset reverts it on the gateway (key gone from local AND resolved) | live-tag-editor, live-release, live-release-2027 |
| Tag editor: Reset a number field holding text it refused | Web page | `scripts/testing/validate_tag_editor.py`, Reset after refused text shows the definition's Deadband 0.5 dimmed, not the refused text; Reset of a Value overridden with the definition's own 3.5 drops the text the box refused and shows 3.5; unit: web/src/components/TagPropertyForm.test.tsx. Unit only: a number with no default, which Reset empties (every numeric property the 8.3.10 gateway's model describes has a default) | live-tag-editor, live-release, live-release-2027 |
| Tag editor: Reload | Web page | `scripts/testing/validate_tag_editor.py`, Reload on a dirty tab raises the conflict dialog; 'Reload theirs' discards the edit | live-tag-editor, live-release, live-release-2027 |
| Tag editor: alarms (Add, Duplicate, Delete, edit) | Web page | `scripts/testing/validate_tag_editor.py`, saving an alarm: the gateway holds name, mode, setpoint and priority | live-tag-editor, live-release, live-release-2027 |
| Tag editor: history settings | Web page | `scripts/testing/validate_tag_editor.py`, saving history: historyEnabled true with the chosen provider and sample mode on the gateway | live-tag-editor, live-release, live-release-2027 |
| Tag editor: event scripts | Web page | `scripts/testing/validate_tag_editor.py`, saving a valueChanged script: the gateway holds its body, tab-indented | live-tag-editor, live-release, live-release-2027 |
| Tag editor: UDT parameters (add and remove) | Web page | `scripts/testing/validate_tag_editor.py`, adding a parameter and saving: name, type and value are on the gateway | live-tag-editor, live-release, live-release-2027 |
| Tag editor: type a value for a data type bound to a UDT parameter | Web page | `scripts/testing/validate_tag_editor.py`, 4.7 typed in the Value box of a tag whose data type is bound to a UDT parameter is saved as typed, with no error; unit: web/src/components/TagPropertyForm.test.tsx | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save and /write: a number for an instance's member whose data type is bound to a UDT parameter | Gateway REST | `scripts/testing/validate_tag_editor.py`, a save of a number an instance's member cannot hold, its data type bound to a UDT parameter, is a 400 naming the range of the type the parameter gives, and leaves the member; a write of one to such a member is refused in the same way, and leaves its value; ...and one that fits what the parameter gives, 3000000000 in an Int8 and 4.7 in a Float8 included, is saved as it is | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save, /create and /import: a value the gateway answers Good for and does not keep | Gateway REST | `scripts/testing/validate_tag_editor.py`, a save that changes the binding as well, so the type is not known before it, is not called a success when the gateway keeps another value: it says which; a create over an instance's member is refused by the type that it has, and an import that stored no value answers ok: false and says so; a save of an instance whose changed parameter makes the gateway drop a member's value says so, and is not called a success; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| Tag editor: type a value for an instance's member whose data type is bound to a UDT parameter | Web page | `scripts/testing/validate_tag_editor.py`, 40000 typed in the Value box of an instance's member, its data type bound to a parameter that says Int2, is refused with Int2's range, and the box keeps it | live-tag-editor, live-release, live-release-2027 |
| Tag editor: save a value the gateway does not keep: the page says so, keeps what was typed, and the corrected value saves | Web page | `scripts/testing/validate_tag_editor.py`, a value the gateway did not keep is said on the page, not called saved, and what was typed stays in the tab; ...and that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar; ...and the corrected value then saves with no conflict; unit: web/src/workspace/Workspace.save.test.tsx | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/create and /import: a new UDT instance's values that its members cannot hold, or that are not kept | Gateway REST | `scripts/testing/validate_tag_editor.py`, a create and an import of a new UDT instance with a child value its type cannot hold are a 400 naming the range, and make nothing; ...and values that fit, 3000000000 in the Int8 the instance's parameter gives included, are kept and read as they are; ...one whose type is not known before the write is not called a success by a create or an import, with Abort and Ignore too: the member is named, and reads another value; ...and with Ignore, where the platform leaves out a new instance's own values even when they fit, the one that differs is named; ...and with Rename the tag that got the new name is the one judged and named; an import that skips an instance already there does not blame it for the values that were not written; an import that brings the definition with the instance judges each value by it: the one that fits is kept, the other named; a new tag, and an instance's parameter, given a value without the data type it needs are not called a success either; unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| Tags view: import a file with a new UDT instance whose member cannot hold its value | Web page | `scripts/testing/validate_tag_editor.py`, importing a file with a new instance whose member cannot hold its value is refused on the page, naming the range, and makes nothing; ...and where the type is not known before the write, the page says which value was not kept and never that it was imported; ...both messages are shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with Rename (Keep both), where a folder or a tag has the name | Gateway REST | `scripts/testing/validate_tag_editor.py`, a JSON and an XML import with Rename of a folder whose name is taken make the new folder complete, its instances and folders in it, and leave the old one as it was; ...and two such folders in one file, one of them spelled in another case, get the next free name beside a folder and a tag of their own; ...and two tags with one name in the file are both made; ...and so is a folder in the export of a whole tag provider; ...and so is a taken folder of UDT definitions, which an instance in the same file then goes by; a pre-8 XML import with Rename gives the taken folder and tag new names under the chosen folder, and makes nothing elsewhere; broken XML with Rename is a 400; unit: `KeepBothTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/create with Rename that brings UDT definitions | Gateway REST | `scripts/testing/validate_tag_editor.py`, a create with Rename that brings _types_ is a 400 and changes no definition | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/create and /import: a tag of the document that the gateway did not make | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import whose UDT definition the gateway leaves out of an ordinary folder is not called a success, and names it | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save, /create and /import: whole numbers beyond 2^53 for a UDT instance's members | Gateway REST | `scripts/testing/validate_tag_editor.py`, a create and an import of a whole number beyond 2^53 for a new UDT instance's Int8, Int8Array and bound member keep every digit, negative too; ...and so does a save, which hands back the signature of what is stored; a save of the instance itself keeps every digit of its members; unit: `ExactNumbersTest`, `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save, /write, /create and /import: a number as text with a space after it or a plus sign in front | Gateway REST | `scripts/testing/validate_tag_editor.py`, a whole number sent as text with a space after it is kept as that number by a save, a write and a create; text with a plus sign in front, which the gateway would drop, is a 400 on a save, a create and an import, and changes nothing; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save, /create and /import: a UDT parameter that the definition does not have | Gateway REST | `scripts/testing/validate_tag_editor.py`, a UDT parameter that the definition does not have is named by a save, a create and an import, which are not called a success; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/create and /import with Ignore (Skip): what a new UDT instance's members are given | Gateway REST | `scripts/testing/validate_tag_editor.py`, with Ignore a value is named too where the definition has none, or another list: a number, text, a Boolean and an array, from JSON and from XML; ...and so is a property that a member was given | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with Abort (Stop): what was there, and what was made | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import with Abort of a file with _types_ and a folder beside it, none of it there, is a success: JSON, XML and the export of a whole provider; ...and the same import again says which were there, that nothing was made, and changes nothing; ...and so is one that only adds to folders that are there; ...while one that meets a definition and a tag that are there names those two and no other, says the rest was made, and leaves them as they were; ...and with something else refused as well it does not say that the rest was made | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with Ignore (Skip): what the definition has anyway, and a definition that is there | Gateway REST | `scripts/testing/validate_tag_editor.py`, ...but not what the definition, or the default, has in the same way: a property and a table; of the others only the one that differs is; an import with Ignore of a definition that is there adds the member that only the file's has, and names nothing | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import, /create and /save, GET /api/tags/export: explicit nulls | Gateway REST | `scripts/testing/validate_tag_editor.py`, an explicit null in a member's value and settings and in a Document is kept by an import and a create with every choice that writes it, beside a large number too; ...and with Ignore, which leaves it out, it is named; the JSON export writes every null, and importing it gives the same; a save of a member with a null, and of its instance, for another setting keeps every null; a null in a member's list of whole numbers, which the gateway stores as 0, is named; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with Rename: numbered names, a taken definition, several at once | Gateway REST | `scripts/testing/validate_tag_editor.py`, ten numbered instances whose names are taken are all made with Rename, each with its own value, five times over; ...and where only some are taken every tag is made and nothing is said to be lost; with Rename a taken definition gets a new name too, and the file's instances go by the file's own; one it does not have stays the gateway's; four imports of one file at the same time, with Rename, each make a whole folder of their own; unit: `KeepBothTest`, `NewTagsTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import, /create and /save: what the platform answers Good for, and does otherwise | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import with MergeOverwrite of one kind of tag over another, which the gateway leaves as it is, names each and is not called a success; a tag that is in a folder of the file twice is named, with every choice but Rename, which keeps the first; a new value that comes with, or without, an explicit enabled: true is stored by an import with Overwrite, a create and a save; a merge that gives an instance another definition says that its members' own values are not kept; ...and one with Ignore that adds a member to a definition names what that member was given and did not get; ...and a whole number that differs from the definition's in its last digit is named by an import with Ignore; a large whole number in a list in a list, which only a Document holds, stays a number; a folder without a tag in it that is imported into the provider itself is made there, not among the definitions, from JSON and from XML; ...and into another folder it is made as well, with what is beside it in the file | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import of XML: tables, numbers with commas, a value that became none | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import of XML with Ignore does not name a table that is the definition's, and does name a large number, which such a file writes with commas; ...and one with Abort takes that number as it is, and does not say that everything was made where a value became none; unit: `TagXmlTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with every choice, of files made up from fixed seeds (`tag_documents.py`) | Gateway REST | `scripts/testing/validate_tag_editor.py`, 24 made-up files, each imported with all five choices onto a gateway that has part of it: what is stored is what the choice promises, or the answer says what is not | live-tag-editor, live-release, live-release-2027 |
| Tags view and tag editor: Keep both for many, a save beside a null, a value together with enabled | Web page | `scripts/testing/validate_tag_editor.py`, Keep both on the page, for ten numbered instances that are there, makes ten more, each with its own value and one with none; a Documentation typed and saved on the page leaves the tag's null, where its definition has 5; a value saved on the page together with enabled: true, and one with it taken out, are both stored; a member whose definition went from Document to DataSet opens on the page and is saved there, its value kept in the table | live-tag-editor, live-release, live-release-2027 |
| GET /api/tags/config, /edit and /export, POST /api/tags/save: a DataSet that was a Document | Gateway REST | `scripts/testing/validate_tag_editor.py`, a tag with a Document that becomes a DataSet, by a merge or because its definition did, is still read, saved and exported, with the Document as text in the table; unit: `TagJsonTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import, /create, /save and /write: a value as another type has it, or that the type cannot hold | Gateway REST | `scripts/testing/validate_tag_editor.py`, text for a date and for a Boolean, over tags with other values, is stored and called a success by an import with Overwrite and MergeOverwrite; 0 and 1 for a Boolean are false and true, by a create, an import, a merge, a save, a write and for an instance's member; ...and in a Boolean array; a value that its data type cannot hold is a 400 on a create, an import, a merge, a save and a write, and changes nothing; ...and an import of XML, which is not checked before, names those it did not keep, new or not, and not the yes that is true; the text null in an XML file is stored as that text by an import with Overwrite, for a tag and for an instance's member that had another; a table in an XML file, with a date and an empty row, is stored over another one, and over none, that the platform would have left there; unit: `ValueTypesTest`, `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import and /save: a tag's old value, and somebody else's write | Gateway REST | `scripts/testing/validate_tag_editor.py`, a value that a script writes while an import with Overwrite runs, or just after it, stays, though another tag has to be saved again; a tag that becomes a memory tag again, from an expression or OPC, has the value it was sent by an import with Overwrite, with MergeOverwrite and a save; an import with Overwrite of an instance without a member's value takes that member's own away, a number beyond 2^53 with a bound type too; ...and a table of a member is stored over the one it had, which an explicit enabled: true would leave there; an import of XML with a list of such numbers, which has commas in it, keeps every digit and names nothing | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save and /import: a member's data type changes under the instances' own values | Gateway REST | `scripts/testing/validate_tag_editor.py`, a save, and an import with Overwrite or MergeOverwrite, that gives a definition's member another data type names the instance whose own value changed; ...and so does a save of an instance whose parameter is its member's data type; unit: `OwnValuesTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save: a tag without a value that gets another data type, and then another save | Gateway REST | `scripts/testing/validate_tag_editor.py`, a tag without a value that is given another data type can be saved again at once; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save and /import: a tag that has its value from elsewhere and still holds one of an earlier data type | Gateway REST | `scripts/testing/validate_tag_editor.py`, an expression, OPC, reference or derived tag that still has a value of an earlier data type can be saved, and nothing is said of that value; ...and the gateway's own export of them all, with an instance that has such a value, can be imported again with every choice | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/write and /import: lists as text, words for a Boolean and other forms of a number | Gateway REST | `scripts/testing/validate_tag_editor.py`, a list written to an array tag, and a word for a Boolean, 1,234, 5d and 1E3, are stored as what they say; ...and one that the platform would store as another list is a 400, and leaves the tag's; an import of such forms, for tags and for an instance's members, stores them and is called a success; unit: `ValueTypesTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/save and /import: a member's data type changes while a script writes in the instances | Gateway REST | `scripts/testing/validate_tag_editor.py`, a definition's member gets a larger data type while a script counts in the instances: what it wrote is not called changed by that; ...and with a smaller one the value that was lost is named, and not the one in whose place somebody wrote another after it; unit: `OwnValuesTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import: the time that the read-back takes | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import of 500 instances with sixty members each over themselves takes a part of the time of one read of their configurations; ...and one of a definition that changes no data type takes a small part of it, however many instances there are; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with Overwrite: a tag that reads another value than it has | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import with Overwrite over tags and members that read another value than they have, scaled, limited, in a deadband or of no good quality, stores what the file has; ...also where the file brings the scaling with it; ...and the value of a member that was switched off, or is in a folder of its instance, goes when the file has none for it; a value that somebody writes after an import, to a tag that got another data type by it, is not written over; unit: `TagRouteHandlerTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import with MergeOverwrite: alarms, scripts, and a data type without a value | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import with MergeOverwrite of an alarm or a script leaves the tag's others and is called a success; ...and one that the gateway drops, a script with no text, is named; an import with MergeOverwrite that gives a tag or a member another data type and no value names the value that was lost, and not one that fits; unit: `OwnValuesTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import, /save and /write: a definition's parameter, a Float4, a date, back to a memory tag, text for a list | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import that gives a definition another parameter, which a data type is bound to, names the instance's value that was lost; ...and so does a Float4 for 16777217, which it has no room for; a date with a part of a millisecond, which the gateway leaves out, is not called lost; an expression tag that becomes a memory tag with a value can be saved again at once; text for a list is refused as text, and [] written to a list of text as what it would be; unit: `OwnValuesTest`, `ValueTypesTest` | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import of a file with nothing in it, or a tag without a name | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import of a file with no tag in it says so and is not called a success; ...and a tag without a name beside others is said to be left out; a tag without a name inside a folder of the file is said to be left out, at any depth | live-tag-editor, live-release, live-release-2027 |
| Tags view and tag editor: the backup of a scaled tag, one more alarm, a DataSet's empty Value | Web page | `scripts/testing/validate_tag_editor.py`, Replace on the page with the backup of a scaled tag that was switched off and on, and written to, puts its value back; Merge on the page with a file that has one more alarm for a tag says Imported, and the tag has both; a DataSet's Value emptied in the form is saved as no value | live-tag-editor, live-release, live-release-2027 |
| Tags view and tag editor: a new tag's Data Type, and the next save | Web page | `scripts/testing/validate_tag_editor.py`, a new memory tag whose Data Type was changed and saved can be changed and saved again, with no question about somebody else | live-tag-editor, live-release, live-release-2027 |
| Tags view and tag editor: text for a date, back to Memory, 0 and 1 for a Boolean, a definition's Data Type | Web page | `scripts/testing/validate_tag_editor.py`, Replace on the page with a file that has text for a date and a Boolean says Imported; a tag set back to Memory in the form with another value than it once had is saved with that value; 0 and 1 for a Boolean in the JSON tab are saved as false and true; a definition's Data Type changed in the form names the instance whose own value is another one now, whole at 1366x640 and 1920x1080 | live-tag-editor, live-release, live-release-2027 |
| POST /api/tags/import of thousands of tags in one folder | Gateway REST | `scripts/testing/validate_tag_editor.py`, an import of 12000 tags that are there takes no more than sixteen times as long as one of 1500, with Ignore and with Overwrite | live-tag-editor, live-release, live-release-2027 |
| Tags view: import with Keep both, onto a folder that is there | Web page | `scripts/testing/validate_tag_editor.py`, Keep both on the page, for a folder that is there, makes the new folder with everything in it, from a JSON and an XML file, and says it was imported | live-tag-editor, live-release, live-release-2027 |
| Tags view: import an XML file: the dialog's line on numbers | Web page | `scripts/testing/validate_tag_editor.py`, the import dialog says that numbers in an XML file are not checked, for an XML file only; ...and with that line it fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar | live-tag-editor, live-release, live-release-2027 |
| Tags view: import with Stop, a file with UDT definitions | Web page | `scripts/testing/validate_tag_editor.py`, Stop on the page, for a file with _types_ and tags that are not there, makes them all and says it was imported; ...and where one definition is there, says that this one was not imported and everything else was made; ...both of these are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not | live-tag-editor, live-release, live-release-2027 |
| Tags view: import with Skip: which problems the message shows | Web page | `scripts/testing/validate_tag_editor.py`, Skip on the page, with forty instances there and one new, says only which value was not kept; ...and with nine such values, the first three and how many more there are; ...both messages are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not; unit: web/src/api/tags.test.ts | live-tag-editor, live-release, live-release-2027 |
| Tag editor: type a whole number beyond 2^53 for a UDT instance's member | Web page | `scripts/testing/validate_tag_editor.py`, 9007199254740993 typed in the Value box of a UDT instance's Int8 member is saved digit for digit, and the next save meets no conflict | live-tag-editor, live-release, live-release-2027 |
| Tag editor: read a refused number (field, alarm, gateway's notice, parameter) at 1366x640 and 1920x1080 | Web page | `scripts/testing/validate_tag_editor.py`, both fields are marked as refused, and the gateway's refusal is shown whole; no page scroll and no scroll bar except the intended surfaces, in each of the three states | live-tag-editor, live-release, live-release-2027 |
| Tag editor: change the data type of a UDT parameter | Web page | `scripts/testing/validate_tag_editor.py`, a UDT parameter of type Double is shown as Double with a note that the gateway treats it as Integer, only the gateway's types are offered, and one picked from them is saved; a new parameter changed to Integer and saved with no value is on the gateway with none, not 0; unit: web/src/components/TagPropertyForm.test.tsx | live-tag-editor, live-release, live-release-2027 |
| Tag editor: JSON tab edit and save | Web page | `scripts/testing/validate_tag_editor.py`, saving from the JSON tab writes it | live-tag-editor, live-release, live-release-2027 |
| Tag editor: type a number a property cannot hold on the JSON tab | Web page | `scripts/testing/validate_tag_editor.py`, 3000000000 typed on the JSON tab for a whole-number property is refused on saving, naming the property and the range, and the tag on the gateway is unchanged; text that is no plain whole number, typed on the JSON tab for one, is refused in the same way, and the tag on the gateway is unchanged; ...and the most it holds is saved from there; unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| Header: names the gateway and its site label (production style when marked production) | Web page | `scripts/testing/validate_shell.py`, header: names the gateway the gateway itself reports, with no label while none is set | live-shell, live-release, live-release-2027 |
| Header: environment label and production style from policy.properties | Web page | `scripts/testing/validate_shell.py`, header: shows the site's environment label, in the production style when marked production | live-shell, live-release, live-release-2027 |
| Run, Run selection, Run file: button titles name the gateway | Web page | `scripts/testing/validate_shell.py`, Run button: its title names the gateway and its label | live-shell, live-release, live-release-2027 |
| Production gateway: first run asks, Escape refuses and sends nothing | Web page | `scripts/testing/validate_shell.py`, production: the first run asks which gateway, and nothing is sent while it is open | live-shell, live-release, live-release-2027 |
| Production gateway: Continue runs on the gateway, the second run is not asked | Web page | `scripts/testing/validate_shell.py`, production: Continue runs it on the gateway (output 42), and the second run is not asked again | live-shell, live-release, live-release-2027 |
| Production gateway: a shell asks before opening, Cancel opens none | Web page | `scripts/testing/validate_shell.py`, production: a shell asks before opening, and Cancel opens none | live-shell, live-release, live-release-2027 |
| Production gateway: Query Browser run asks | Web page | `scripts/testing/validate_shell.py`, production: a Query Browser run asks first, and Escape sends no query | live-shell, live-release, live-release-2027 |
| Production gateway: Tests panel Run all and a named query's test Run ask | Web page | `scripts/testing/validate_shell.py`, production: Run all in the Tests panel asks first, Cancel has the focus, and Escape sends no run | live-shell, live-release, live-release-2027 |
| Terminal tab: shows the shell's user and elevation | Web page | `scripts/testing/validate_shell.py`, terminal tab: shows the shell's user and elevation, and the shell really runs as that user | live-shell, live-release, live-release-2027 |
| Message strip: an error stays and wraps; Dismiss clears it | Web page | `scripts/testing/validate_shell.py`, messages: an import error is shown in full, wraps, and is still there after the success timeout | live-shell, live-release, live-release-2027 |
| Message strip: a success times out by itself | Web page | `scripts/testing/validate_shell.py`, messages: a success message times out by itself | live-shell, live-release, live-release-2027 |
| Ctrl+B (side bar) | Keyboard | `scripts/testing/validate_shell.py`, shortcut: Ctrl+B hides and shows the side bar | live-shell, live-release, live-release-2027 |
| Ctrl+J (panel) and Ctrl+` (terminal) | Keyboard | `scripts/testing/validate_shell.py`, shortcut: Ctrl+J toggles the panel and Ctrl+` opens the terminal tab | live-shell, live-release, live-release-2027 |
| Status bar: gateway, project, user, language server | Web page | `scripts/testing/validate_shell.py`, status bar: gateway, project, user and the language-server state in one full-width bar | live-shell, live-release, live-release-2027 |
| Status bar: caret position | Web page | `scripts/testing/validate_shell.py`, status bar: the caret shows the editor's line and column | live-shell, live-release, live-release-2027 |
| Status bar: problem count, and a click opens Problems | Web page | `scripts/testing/validate_shell.py`, status bar: the problem count opens Problems | live-shell, live-release, live-release-2027 |
| Start page | Web page | `scripts/testing/validate_shell.py`, start page: an empty editor explains Run, the shortcuts and the activity icons | live-shell, live-release, live-release-2027 |
| Closing the browser tab with unsaved edits | Browser | `scripts/testing/validate_shell.py`, beforeunload: closing the tab with an unsaved edit asks first | live-shell, live-release, live-release-2027 |
| Dialogs: Escape closes, focus returns to the opener | Web page | `scripts/testing/validate_shell.py`, dialog: Escape closes it and focus returns to the button that opened it | live-shell, live-release, live-release-2027 |
| New library script (dialog, Create) | Web page | `scripts/testing/validate_shell.py`, create: New library script writes code.py on the gateway and says Created | live-shell, live-release, live-release-2027 |
| New Web Dev endpoint dialog wording | Web page | `scripts/testing/validate_shell.py`, Web Dev: the new-endpoint dialog says endpoint and names the handler it starts with | live-shell, live-release, live-release-2027 |
| Theme picker: each theme applies, is stored, survives a reload | Web page | `scripts/testing/validate_shell.py`, theme picker: each theme sets data-theme, changes the palette, is stored, and survives a reload | live-shell, live-release, live-release-2027 |
| Activity bar has no Problems, Terminal or Tests icons | Web page | `scripts/testing/validate_shell.py`, activity bar: no Problems, Terminal or Tests icons, and Query's glyph is not Named Queries' | live-shell, live-release, live-release-2027 |
| Side bar header: Export all… (whole project to a Designer zip) | Web page | `scripts/testing/validate_shell.py`, export: Export all… on the side bar header downloads a zip holding the new script's code.py | live-shell, live-release, live-release-2027 |
| Side bar header: Import… (file chooser, then the import dialog) | Web page | `scripts/testing/validate_shell.py`, import: Import… on the side bar header opens the file chooser, and the zip lists alpha as replacing it | live-shell, live-release, live-release-2027 |
| Panel: Maximise, Restore panel size | Web page | `scripts/testing/validate_shell.py`, panel: Maximise hides the editor and the panel takes its height | live-shell, live-release, live-release-2027 |
| Panel: Close panel | Web page | `scripts/testing/validate_shell.py`, panel: Close removes the panel and un-presses the layout toggle | live-shell, live-release, live-release-2027 |
| One Save: Ctrl+S writes the script and its settings | Keyboard | `scripts/testing/validate_shell.py`, one Save: Ctrl+S writes the script's text and its settings, each on the gateway's disk | live-shell, live-release, live-release-2027 |
| Document "…" menu: History, Organise imports, Compare with parent, Rename | Web page | `scripts/testing/validate_shell.py`, document menu: History, Organise imports, Compare with parent and Rename live behind one … | live-shell, live-release, live-release-2027 |
| Scripts tree: right-click menu, F2, Delete, arrow keys | Web page | `scripts/testing/validate_shell.py`, scripts tree: right-click lists New, Rename, Delete, then Export and Import | live-shell, live-release, live-release-2027 |
| Named Queries tree: right-click menu, F2 on a folder renames it | Web page | `scripts/testing/validate_shell.py`, named queries tree: F2 on a folder renames it, and the query's files move on the gateway | live-shell, live-release, live-release-2027 |
| Web Dev tree: right-click menu, Delete asks then removes the endpoint | Web page | `scripts/testing/validate_shell.py`, Web Dev tree: Delete on an endpoint asks, and confirming removes it from the gateway | live-shell, live-release, live-release-2027 |
| Query Browser (MySQL): a multi-statement batch with allowMultiQueries=true | Web page | `scripts/testing/validate_query_browser_mysql.py`, MySQL: with allowMultiQueries=true a ';'-separated batch runs both statements, SELECT then UPDATE, where the same batch without it is one SQL error | live-query-browser-mysql, live-release, live-release-2027 |
| Query Browser (MySQL): an uncommitted START TRANSACTION; UPDATE is rolled back | Web page | `scripts/testing/validate_query_browser_mysql.py`, MySQL: an uncommitted START TRANSACTION; UPDATE completes and is rolled back: the row is unchanged and no transaction is left open on the server (only PostgreSQL also reports it) | live-query-browser-mysql, live-release, live-release-2027 |
| Save: Show the call sites (the call-sites bar) | Web page | `scripts/testing/validate_flows.py`, Show the call sites opens the search view listing the caller | live-flows, live-release, live-release-2027 |
| Save: Save anyway on the call-sites bar | Web page | `scripts/testing/validate_flows.py`, Save anyway on the call-sites bar writes the script | live-flows, live-release, live-release-2027 |
| Save: Keep editing and Save anyway on the does-not-parse bar | Web page | `scripts/testing/validate_flows.py`, Save anyway on the does-not-parse bar writes the broken script as it is | live-flows, live-release, live-release-2027 |
| Save: Save anyway with a setting also unsaved (does-not-parse bar; the call-sites bar's button is covered by the unit test only) | Web page | `scripts/testing/validate_flows.py`, Save anyway with a setting also unsaved writes the script and the setting; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save: Retry the save after the session was refused | Web page | `scripts/testing/validate_flows.py`, Retry the save writes the tab whose save was refused, with its unsaved setting, from another tab (the 401 is made once in the page); unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save: Retry the save with several tabs refused | Web page | `scripts/testing/validate_flows.py`, Retry the save with two tabs refused stops at the first one's question, with that tab in front and the other not yet written; the banner drops a tab once it is saved, and Retry then writes the other and closes it; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save: my change and somebody else's do not overlap | Web page | `scripts/testing/validate_flows.py`, save: my setting and somebody else's text both end up on the gateway, with no conflict and no text of mine over theirs; save: my text and somebody else's setting both end up on the gateway, with no conflict and their setting not put back; save: the notice that my text was replaced by the gateway's stays until it is dismissed; unit: web/src/workspace/merge.test.ts, Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Bar over a changed script: Pull it and keep my changes | Web page | `scripts/testing/validate_flows.py`, pull: Pull it and keep my changes shows their text and keeps my unsaved setting in the form; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save to a script that is gone: Keep editing, Create it again | Web page | `scripts/testing/validate_flows.py`, save: a script somebody else renamed is not brought back at its old path: the page says it is gone and keeps the text; save: Keep editing on that bar closes it and writes nothing, and the next save asks again; save: Create it again writes the script back at its old path, and the renamed one is untouched; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| POST a script, a query's SQL or its settings with a signature where nothing exists | Gateway REST | `scripts/testing/validate_flows.py`, a script, a query's SQL and a query's settings written with a signature where nothing exists answer 404 and create nothing; unit: ScriptWriteHandlerTest, NamedQueryRouteHandlerTest | live-flows, live-release, live-release-2027 |
| Conflict dialog: the "Settings that differ" list, a script's settings changed on the gateway | Web page | `scripts/testing/validate_flows.py`, a setting changed on the gateway leaves the unsaved setting in the form and says the script changed; save: the conflict names the script setting that differs and writes nothing; unit: web/src/workspace/Workspace.save.test.tsx, web/src/components/ConflictDialog.test.tsx | live-flows, live-release, live-release-2027 |
| Conflict dialog: Keep mine on a script (writes what is in question and what was unsaved, nothing else) | Web page | `scripts/testing/validate_flows.py`, Keep mine on a script conflict writes the text and the unsaved setting; the conflict says a setting only they changed will be taken, and Keep mine writes my text and leaves that setting; Save anyway after Keep mine writes the script without reopening the conflict; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Conflict dialog: Reload theirs on a script | Web page | `scripts/testing/validate_flows.py`, Reload theirs on a script conflict shows the gateway's text and settings and leaves nothing unsaved; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Conflict dialog: Keep mine and Reload theirs on a named query's settings | Web page | `scripts/testing/validate_named_queries.py`, named query: the conflict over settings alone names the setting that differs; named query: Keep mine on a settings conflict writes the typed settings over the gateway ones; named query: Reload theirs on a settings conflict shows the gateway settings and leaves nothing unsaved; unit: web/src/workspace/Workspace.save.test.tsx | live-named-queries, live-release, live-release-2027 |
| Rename a script with its tab unsaved | Web page | `scripts/testing/validate_editor_library.py`, rename: the open tab follows the script to its new path; rename: unsaved text and settings go with the renamed tab, still unsaved; rename: saving the renamed tab writes its text and settings to the new path and recreates nothing; unit: web/src/workspace/Workspace.save.test.tsx | live-editor-library, live-release, live-release-2027 |
| Rename a script while its save is under way, with its answer lost, or onto a name another tab is open on | Web page | `scripts/testing/validate_flows.py`, rename: one asked for while a save is under way waits for it: the text is at the new path and the old script does not come back; rename: one that landed but got no answer still takes the tab with it, and the next save goes to the new path (the answer is replaced in the page); rename: onto a name another tab still shows leaves one tab there, with the renamed tab's unsaved text, and it saves; unit: web/src/workspace/moves.test.ts, Workspace.save.test.tsx, web/src/components/CodeEditor.test.tsx | live-flows, live-release, live-release-2027 |
| Save after a rename that landed only once the page had given up on it | Web page | `scripts/testing/validate_flows.py`, rename: one that lands only after the page reported no answer is followed by the next save, which writes the new path once and brings nothing back; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save a query's SQL or settings, or a Web Dev method's settings, as somebody else saves on top of it | Gateway REST | `scripts/testing/validate_flows.py`, a query's SQL save answers with its own signature, and with none when another user's settings landed on top of it; a query's settings save answers with its own signature, and with none when another user's SQL landed on top of it; a Web Dev settings save answers with its own signature, and with none when another user's handler landed on top of it; unit: WriteSignatureTest, NamedQueryRouteHandlerTest, web/src/workspace/Workspace.save.test.tsx. Unit only: the same for a tag save (TagRouteHandlerTest), since nothing on a real gateway holds one open long enough to write in between | live-flows, live-release, live-release-2027 |
| Save a UDT definition, instance or member, a folder, or a memory tag written at runtime: the answer carries its signature | Gateway REST | `scripts/testing/validate_tag_editor.py`, a save of a UDT definition nobody else touched answers with the tag's signature; a save of a UDT instance nobody else touched answers with the tag's signature; a save of an instance's member nobody else touched answers with the tag's signature; a save of a folder nobody else touched answers with the tag's signature; save writes the edited properties and returns the new signature (a memory tag written at runtime before it is read); unit: TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| Save: the settings refused twice after the text landed | Web page | `scripts/testing/validate_flows.py`, save: when only the settings are refused twice, the page says the text was saved and the settings were not, and keeps them (another user's write lands before each); unit: web/src/workspace/Workspace.save.test.tsx. A query's settings refused for another reason: the row "Save query again after the settings write was refused" | live-flows, live-release, live-release-2027 |
| Session banner: Reload theirs on a tab it names, then Retry the save | Web page | `scripts/testing/validate_flows.py`, Reload theirs drops the tab from the session banner, and Retry the save then sends nothing for it; unit: web/src/workspace/Workspace.save.test.tsx. Unit only: the banner dropping a tab through Pull | live-flows, live-release, live-release-2027 |
| Bar over a changed script: Compare… once the text is changed here too | Web page | `scripts/testing/validate_flows.py`, pull: the bar's button turns from Pull it and keep my changes to Compare once text is typed over theirs, and back when it is undone; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Rename a named query with its tab unsaved | Web page | `scripts/testing/validate_named_queries.py`, Rename dialog: a query renamed with settings unsaved keeps them in its tab and saves them to the new path; unit: web/src/workspace/Workspace.save.test.tsx | live-named-queries, live-release, live-release-2027 |
| Move a query folder with tabs unsaved | Web page | `scripts/testing/validate_named_queries.py`, Rename folder: every open query in it moves with its unsaved settings, and none is recreated at the old path; unit: web/src/workspace/Workspace.save.test.tsx | live-named-queries, live-release, live-release-2027 |
| Tags: a delete whose outcome the gateway does not know | Web page | `scripts/testing/validate_tag_editor.py`, a delete whose outcome is unknown says so in the gateway's words and re-reads the tree (the answer is replaced in the page); unit: web/src/components/TagTree.test.tsx | live-tag-editor, live-release, live-release-2027 |
| Tags: save a tag whose outcome or read back the gateway does not answer | Web page | `scripts/testing/validate_tag_editor.py`, a save whose outcome is unknown says so in the gateway's words; a save the gateway could not read back says it was saved and why it could not (both answers are replaced in the page); unit: web/src/workspace/Workspace.save.test.tsx, TagRouteHandlerTest | live-tag-editor, live-release, live-release-2027 |
| Tests panel: Re-run N failed | Web page | `scripts/testing/validate_flows.py`, Tests: Re-run 1 failed runs only the failing test, and it still fails | live-flows, live-release, live-release-2027 |
| Console: click a traceback frame | Web page | `scripts/testing/validate_flows.py`, a traceback frame in the console opens that script with the caret on the frame's line | live-flows, live-release, live-release-2027 |
| Query Browser: drag a result column's resize handle | Web page | `scripts/testing/validate_flows.py`, results: dragging a column's resize handle widens that column by about the drag distance | live-flows, live-release, live-release-2027 |
| Query Browser: Save as Named Query, then Open in editor | Web page | `scripts/testing/validate_flows.py`, Save as Named Query writes query.sql, and Open in editor opens that query | live-flows, live-release, live-release-2027 |
| Named Queries tree: the Disabled badge | Web page | `scripts/testing/validate_flows.py`, a disabled named query is marked off in the tree, and the resource says enabled false | live-flows, live-release, live-release-2027 |
| Script settings: two saves back to back (Ctrl+S while one is on the wire) | Web page | `scripts/testing/validate_flows.py`, a settings save started while another is on the wire waits for it, then writes the form as it is | live-flows, live-release, live-release-2027 |
| Script settings: a save refused because another tab saved first | Web page | `scripts/testing/validate_flows.py`, a settings save refused because another tab saved first takes what they changed and still writes this tab's own change; a settings-only save over a setting somebody else changed asks, keeps the typed value in the form and writes nothing; unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save: another user's save lands while mine is on the gateway, then I save again | Web page | `scripts/testing/validate_flows.py`, save: another user's save that lands while mine is on the gateway is not overwritten by my next save (the conflict dialog, their text kept) (a second logged-in session writes inside the window a 3 s project Update script holds open) | live-flows, live-release, live-release-2027 |
| Script settings: a refused settings save, then a body save in the same tab | Web page | `scripts/testing/validate_flows.py`, after a refused settings save, this tab's next body save keeps the other user's text on the gateway (the other user's body change made from a second logged-in session) | live-flows, live-release, live-release-2027 |
| Save: a second Ctrl+S while the first save is on the wire | Web page | `scripts/testing/validate_flows.py`, save: a second Ctrl+S while the first is on the wire waits for it: no conflict, the second text on disk, a clean tab (the first save's answer held 1.5 s in the page) | live-flows, live-release, live-release-2027 |
| Save: Ctrl+S straight after the last keystroke (judged on the text saved) | Web page | `scripts/testing/validate_flows.py`, save: code that stopped parsing on the last keystroke still raises the does-not-parse bar, and writes nothing; save: code that parses again on the last keystroke is written, with no does-not-parse bar (diagnostics held 1.5 s in the page) | live-flows, live-release, live-release-2027 |
| Save: the "Checking that … parses before saving…" notice while the verdict is on its way | Web page | `scripts/testing/validate_flows.py`, save: while the verdict on the saved text is still on its way, the page says it is checking that it parses (diagnostics held 1.5 s in the page) | live-flows, live-release, live-release-2027 |
| Save: the "Saved … without a parse check…" notice when no verdict comes in 10 s | Web page | `scripts/testing/validate_flows.py`, save: a verdict that does not come in time still lets the save through, and the notice says it was saved without a parse check (diagnostics held 13 s in the page) | live-flows, live-release, live-release-2027 |
| Save: script and settings saved together while another user's save lands | Web page | `scripts/testing/validate_flows.py`, save: when another user's save lands while my script and its settings are saving, their text stays, my settings are written and the notice says their text was taken (a second logged-in session writes inside the window a 3 s project Update script holds open) | live-flows, live-release, live-release-2027 |
| Scripting tree: the Disabled badge | Web page | `scripts/testing/validate_flows.py`, a disabled event script is marked off in the tree | live-flows, live-release, live-release-2027 |
| Ctrl+S with the focus in the settings strip or the named query settings | Keyboard | `scripts/testing/validate_shell.py`, one Save: Ctrl+S with the focus in the script settings strip writes the setting | live-shell, live-release, live-release-2027 |
| Audit of a script save (`script-ide-write`) | Gateway audit log | `scripts/testing/validate_flows.py`, the save above reached the gateway's audit table as script-ide-write, by the signed-in admin (reads the `audit_events` row back from the rig's database audit profile) | live-flows, live-release, live-release-2027 |
| Audit of a delete, rename, named query write, Web Dev settings write or import (`script-ide-write`) | Gateway audit log | `scripts/testing/validate_flows.py`, audit: a rename…, a delete…, a named query write…, a Web Dev settings write…, a resource zip import through the IDE reaches the audit table as script-ide-write (each write made on the page's own route, the row read back from `audit_events`) | live-flows, live-release, live-release-2027 |
| Save: text and settings both unsaved, a second Ctrl+S while the first is on the wire | Web page | `scripts/testing/validate_flows.py`, save: with text and settings both unsaved a second Ctrl+S during the first raises no conflict and the gateway holds the second text and the setting (the first save's answer held 4 s in the page); unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| Save: a save queued behind one on the wire that stops at the does-not-parse bar | Web page | `scripts/testing/validate_flows.py`, save: a save queued behind one on the wire that stops at the does-not-parse bar writes no settings and does not say Saved (the first save's answer held 4 s in the page); unit: web/src/workspace/Workspace.save.test.tsx | live-flows, live-release, live-release-2027 |
| A gateway refuses the other Ignition version's file: 8.3.10 given the 2027 file, 2027.2.0-beta5 given the 8.3 file | Install | `scripts/testing/docker_rig.py`, refuse: the gateway logs that the module requires another version and `/data/scriptide/` answers 404 (one run per direction) | refusal83, refusal2027 |

## Suites

Run from the repo root. Each needs the gateway setup above. `modules/test-mark.sh` records a pass only on exit 0.

| Suite | Command |
| --- | --- |
| live-deploy-gate | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/deploy_gate.py` |
| live-shell | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_shell.py` |
| live-flows | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_flows.py` |
| live-p1-p2 | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_p1_p2.py` |
| live-lsp | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_lsp.py` |
| live-query-browser | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_query_browser.py` |
| live-tag-editor | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_tag_editor.py` |
| live-named-queries | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_named_queries.py` |
| live-web-dev | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_web_dev.py` |
| live-workbench | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_workbench.py` |
| live-console | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_console.py` |
| live-tests-panel | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_tests_panel.py` |
| live-terminal | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_terminal.py` |
| live-editor-library | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_editor_library.py` |
| live-editor-buffer | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_editor_buffer.py` |
| live-query-browser-mysql | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_query_browser_mysql.py` |
| live-release | `bash -O extglob -c 'f=(build/WebIDE-!(*.unsigned|*-ignition2027).modl); [ ${#f[@]} -eq 1 ] && [ -f "${f[0]}" ] || { echo "need exactly one signed WebIDE-<version>.modl in build/" >&2; exit 1; }; SI_SIGNED_MODL="${f[0]}" python3 scripts/testing/run_live.py'` |
| live-release-2027 | `bash -O extglob -c 'f=(build/WebIDE-!(*.unsigned)-ignition2027.modl); [ ${#f[@]} -eq 1 ] && [ -f "${f[0]}" ] || { echo "need exactly one signed WebIDE-<version>-ignition2027.modl in build/" >&2; exit 1; }; SI_SIGNED_MODL="${f[0]}" IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5 python3 scripts/testing/run_live.py'` |
| refusal83 | `bash -O extglob -c 'f=(build/WebIDE-!(*.unsigned)-ignition2027.modl); [ ${#f[@]} -eq 1 ] && [ -f "${f[0]}" ] || { echo "need exactly one signed WebIDE-<version>-ignition2027.modl in build/" >&2; exit 1; }; env -u IGNITION_IMAGE scripts/testing/.venv/bin/python scripts/testing/docker_rig.py refuse "${f[0]}"'` |
| refusal2027 | `bash -O extglob -c 'f=(build/WebIDE-!(*.unsigned|*-ignition2027).modl); [ ${#f[@]} -eq 1 ] && [ -f "${f[0]}" ] || { echo "need exactly one signed WebIDE-<version>.modl in build/" >&2; exit 1; }; IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5 scripts/testing/.venv/bin/python scripts/testing/docker_rig.py refuse "${f[0]}"'` |

`refusal83` and `refusal2027` name the other version's signed file on purpose: each gateway must refuse it.
They use `scripts/testing/.venv`, which a `run_live.py` run makes.

The per-suite rows above run on Ignition 8.3 (8.3.10) against the gateway in `config.local.json`.
`live-release` is the whole 8.3 run on the signed 8.3 file; `live-release-2027` is the same run on Ignition
2027.2.0-beta5 with the signed 2027 file (`./gradlew build -Ptarget2027`), and every action row of the
inventory names both.
Each release row is a release run (*Release run on the signed file*, below): from the repository root, with the
signed file in `build/`; it stops with exit 1 if `build/` holds no signed file for its version or more than one.
Run them one after the other: each starts its own gateway. Everyday runs without a signed file use
`python scripts/testing/run_live.py` (8.3) and `IGNITION_IMAGE=inductiveautomation/ignition:2027.2.0-beta5
python scripts/testing/run_live.py` (2027), on the unsigned builds.

### Controls by label

Every static `aria-label` and `title` in `web/src`, by the name a person or a test finds the control by. `scripts/testing/check_inventory.py` fails if a label in the code is missing from this document, if a line below credits a suite whose source no longer mentions the label, or if `scripts/testing/checks.lock` (every check each live suite records) is stale. A suite credited here references the control by this label; the action rows above say what is asserted. Labels already named in a row above are not repeated.

| Label | Suite |
| --- | --- |
| Document actions | validate_shell.py |
| History, Organise imports, Compare with parent, Rename | via Document actions (validate_shell.py) |
| Download every script in this project as a Designer-compatible resource zip | validate_shell.py |
| Choose a resource zip to import | validate_shell.py |
| Choose a tag export to import | validate_tag_editor.py |
| Click to insert the name; double-click for SELECT * | validate_query_browser.py |
| Close panel | validate_shell.py |
| Console layout | validate_shell.py |
| Differences | validate_editor_buffer.py |
| Disabled — this query will not run | validate_flows.py |
| Disabled — this script will not run | validate_flows.py |
| Dismiss all suggestions | validate_editor_buffer.py |
| Dismiss message | validate_shell.py |
| Filter outline | validate_editor_buffer.py |
| Get started | validate_shell.py |
| Library functions and classes nothing in the project appears to call | validate_editor_buffer.py |
| Line and column | validate_shell.py |
| Open documents | validate_shell.py |
| Output below the editor | validate_console.py |
| Output beside the editor | validate_console.py |
| Panel views | validate_shell.py |
| Reload tables and columns from the database | validate_query_browser.py |
| Remove this override | validate_tag_editor.py |
| Resources to import | validate_shell.py |
| Scripts run in this project's scope | validate_shell.py |
| Search scripts, Web Dev and named queries | validate_editor_buffer.py |
| Search the query history | validate_workbench.py |
| Search the run history | validate_shell.py |
| Signed in as | validate_shell.py |
| Tag providers | validate_tag_editor.py |
| The export/copy only ever covers what was returned, not the full result | validate_query_browser.py |
| The gateway this tab is on | validate_shell.py |
| These open documents changed on the gateway — most likely edited in the Designer. | validate_shell.py |
| Toggle panel | validate_tag_editor.py |
| Unsaved changes | validate_tag_editor.py |
| Views | validate_editor_library.py |
| unsaved changes | validate_shell.py |

### README screenshots

`scripts/testing/capture_readme_shots.py` retakes the eight pictures in `docs/images/` that the README shows,
from the real pages of the module installed on a gateway, at a laptop-size 1366x640 window (device scale 2). It
writes only sample content into project `Template` (a `metallurgy` package with two scripts, a `mill_shift_log`
table in `Postgres_Test`, a few memory tags and a UDT) and removes it afterwards. It asserts nothing: look at
every picture before committing it.

```bash
python scripts/testing/run_live.py --keep deploy_gate     # a Docker rig with this build, and config.local.json
SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json \
  scripts/testing/.venv/bin/python scripts/testing/capture_readme_shots.py
python scripts/testing/docker_rig.py down
```

### Docker rig

`scripts/testing/docker_rig.py up <WebIDE-x.y.z.unsigned.modl>` starts `inductiveautomation/ignition:8.3.10` with
`-Dignition.allowunsignedmodules=true`, puts the module in `user-lib/modules` and `data/modules.json`, restarts, clicks
through the commissioning page (Trust Unsigned Module; Web IDE is a free module, so there is no licence step) with
Playwright, adds the stub projects `Template` and `Other` and the policy folder, starts a throwaway Postgres
(`qb-postgres-scriptide`, with `oi_customer`) and a throwaway MySQL (`qb-mysql-scriptide`), runs `rig_setup_gateway.py` (datasources `Postgres_Test`,
`Postgres_Faulted`, `MySQL_QB_Test` and `MySQL_QB_Multi`, the `temp` user source and an Administrator `admin`), and writes `scripts/testing/config.local.json`
with generated passwords (it is gitignored, mode 600, and nothing prints a password). `docker_rig.py down` removes the
containers and the network. No signing key is involved: the unsigned build is the only module it loads. A
release run (`SI_SIGNED_MODL`, below) takes the signed file instead and installs it another way. One gateway at
a time; `DOCKER_RIG_NAME` and `DOCKER_RIG_PORT` change the names and the port.

### Release run on the signed file

`live-release` is `run_live.py` on the signed 8.3 build on 8.3.10, and `live-release-2027` the same on the
signed 2027 build on 2027.2.0-beta5: every suite and the inventory check, on a gateway that loads only signed
modules. `SI_SIGNED_MODL` names the file. Each Suites row finds its file by exact name in `build/`
(`WebIDE-<version>.modl`, `WebIDE-<version>-ignition2027.modl`, never the `.unsigned` twins), so no version is
written there, and stops with exit 1 unless exactly one such file is there. Build both and run the rows one
after the other: each starts its own gateway. On 2027 a `certFingerprint` already in `modules.json` skips the
quarantine of a module whose certificate is not yet trusted, so the same install route serves both. Set at all, it makes the run a release run:

- it refuses a missing or empty file, and a `.modl` without `certificates.p7b` and `signatures.properties`
  (the unsigned build is refused, not installed). An empty value, a glob that matched nothing, is refused too;
- the gateway starts without `-Dignition.allowunsignedmodules`, and the run checks from `/proc` that the
  gateway's JVM is not root, before the install and after the restart;
- the module is installed without the commissioning page (on 8.3.10 a signed module shows no Trust step there):
  the file goes in `data/var/ignition/modl/`, and `data/modules.json` gets
  `{"com.gaskony.scriptide": {"filename": "/usr/local/bin/ignition/data/var/ignition/modl/<file>",
  "onStartup": "enabled", "certFingerprint": "<sha-1>"}}`, both owned by the gateway user, then a restart and
  a wait for `/system/gwinfo` to say `ContextStatus=RUNNING`. A gateway that stops at commissioning instead
  did not trust the fingerprint, and the run fails there;
- `certFingerprint` is the lowercase hex SHA-1 of the DER of the first certificate in the file's
  `certificates.p7b`. Our signed files carry a plain PEM bundle of `BEGIN CERTIFICATE` blocks there, which is
  read first; a PKCS#7 bundle goes through `openssl pkcs7` (it gives IA's own modules the fingerprint the
  gateway lists for them). `licenseAgreementHash`, the CRC32 of the licence file, is added only when
  `module.xml` names one; Web IDE names none, so that branch has not run.

What it does not show: that the shared Gaskony certificate is trusted this way. The route is proven with a
module signed by a throwaway self-signed certificate (the same PEM-bundle form), which the gateway loads with no
unsigned flag and no Trust step; signing keys are not on every host. A release run on the real signed file is
the check of the shared certificate.

### Rig setup on the owner's win-host rig

`scripts/testing/rig_setup.sh <rig-name> <signed WebIDE.modl>` takes a fresh rig gateway to the state the five suites assume, and writes `scripts/testing/config.local.json`. `scripts/testing/rig_teardown.sh <rig-name>` removes it. The win rig only: the suites call `docker exec` on the container, so export `DOCKER_HOST=ssh://win-host` before running them.

```bash
scripts/testing/rig_setup.sh webide-live /path/to/WebIDE-<version>.modl
export DOCKER_HOST=ssh://win-host
for s in live-deploy-gate live-p1-p2 live-lsp live-tag-editor live-query-browser; do ../test-mark.sh . $s; done   # from the repo root
scripts/testing/rig_teardown.sh webide-live
```

What it sets up, and why each is needed:

- `rig up`, then the signed module and stub projects `Template` and `Other` through `rig modl --project`. `Template` is the project the suites run against; `Other` lets the Console project-picker check run instead of skipping.
- The folder `data/modules/scriptide` in the container, which the policy checks write into and a fresh gateway lacks.
- A Postgres container `qb-postgres-<rig-name>` on its own docker network `qbnet-<rig-name>`, with an empty `oi_customer(customer_code, customer_name)` table. The suite uses only that table name and column; the repo defines no data for it.
- A database audit profile `rig_audit` on `Postgres_Test`, set as the gateway's audit profile, so `audit_events` holds what the module audits.
- Datasources `Postgres_Test` (to that Postgres) and `Postgres_Faulted` (an address that never answers, so the faulted-datasource check has one), added through the Web IDE's own script console.
- An internal user source `temp` with an `Administrator` role and an `admin` user, and the identity provider `default` pointed at it: `validate_query_browser.py` creates and deletes users in a source named `temp` and logs in through it. The new admin password is generated, because `temp` enforces a complexity rule the rig's own admin password fails; it goes into `config.local.json` and nowhere else.
- `config.local.json`: gateway URL, `container_name`, the login, and `module_folder`.

Needs: the signed `.modl` (signing keys are not on every host), a local build of the same commit for `live-deploy-gate`'s FRONTEND check (`./gradlew :web:jar`), and Chromium's system libraries (`sudo scripts/testing/.venv/bin/playwright install-deps chromium`, once per host). The `.venv` and the Chromium download are created if missing.
