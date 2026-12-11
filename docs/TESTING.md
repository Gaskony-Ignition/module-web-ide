# Testing

Two kinds of test live here. The unit suites run anywhere with a JDK 17 toolchain and Node, with no gateway.
The live suites drive a real Ignition gateway with the module installed. Unit tests are extra: no row of the
action inventory below counts as covered by one, because a mock or an in-process Jython stands in for the
gateway or the browser the row names.

## Unit suites

```bash
./gradlew --no-daemon :gateway:test      # Java: 778 pass, 4 skipped at 2.0.2
./gradlew --no-daemon :web:frontendTest  # Vitest on the real Vite 8 / TypeScript 7 tree
./gradlew --no-daemon :gateway:verifyPackaging   # opens the built .modl
./gradlew --no-daemon clean build        # all of the above, plus Checkstyle and SpotBugs
```

`:gateway:test` is JUnit 5 with Mockito and AssertJ. It covers the route handlers, the language server, the
execution service and its private Jython state, the test harness, the terminal policy, presence, history and
the Git status probe. Four tests skip: the real-scripts checks in `PlatformApiRealScriptsTest` and
`UnknownNamesRealScriptsTest` need project scripts that are not in the repo.

`:web:frontendTest` runs Vitest under jsdom (1178 pass, 2 skipped): components, the API clients against fakes,
the workspace state and the SQL and CSV helpers. `npm ci` runs first whenever `web/package.json` or
`web/package-lock.json` change.

`:gateway:verifyPackaging` runs `ModuleJarPackagingTest` against the `.modl` that `zipModule` builds, and
fails if there is none. It is wired into `check`, and `:gateway:test` excludes that class so the guard cannot
skip quietly. It asserts no Jython, Jetty, servlet API, SLF4J or Ignition class is packaged, that the SPA is
in the jar and that both Jython test-harness resources are.

## Live suites

Each script logs in to a real gateway with Playwright and drives it. Setup, once: copy
`scripts/testing/config.local.json.template` to `scripts/testing/config.local.json` and fill in the gateway
URL, container name and an Administrator login; create a venv at `scripts/testing/.venv` with `playwright`
installed and its Chromium downloaded to `~/.cache/ms-playwright`; install the built `.modl` with
`scripts/testing/install_via_webui.py` and confirm `scripts/testing/deploy_gate.py` prints PASS. The suites
create the fixtures they destroy and clear their own first.

Beyond that:

- `live-deploy-gate` needs only the gateway and a local build to compare the served bundle against.
- `live-p1-p2` needs a mutable project, and `docker exec` access to the container to read the saved bytes.
- `live-lsp` needs a mutable project.
- `live-query-browser` needs a database connection named `Postgres_Test` (set `SI_QB_DATASOURCE` to
  `MySQL_QB_Test` or `MSSQL_QB_Test` for the other dialects, which also run the Refresh tables checks), the
  `Template` project, and `docker exec` access. It creates and deletes temporary gateway users and edits
  `policy.properties` then restores it.
- `live-tag-editor` needs the `default` tag provider with a writable `[default]` and `[default]_types_`, and
  edits `policy.properties` then restores it. It creates only `ZZ_e2e_*` tags.

`route_probe.py`, the ROUTES check in `deploy_gate.py` and the FRONTEND check only show that a route is mounted or
the bundle is current. They do not check what a route returns, so they carry no row here except the SPA
catch-all. A `<...>` in a Test cell stands for a name the script builds at run time. A covered row means the
named check does the action on the real gateway, over REST or a socket, or by clicking the real page, and asserts
the result. The Query Browser suite does not click Run or Stop; those rows are uncovered.

## Action inventory

| Action | Surface | Test | Suite |
| --- | --- | --- | --- |
| Gateway Home tile "Web IDE" (click) | Gateway home page | `scripts/testing/deploy_gate.py`, TILE: one new tab at /data/scriptide/, Gateway tab back on Home | live-deploy-gate |
| Gateway Home tile with the pop-up refused | Gateway home page | `scripts/testing/deploy_gate.py`, TILE-BLOCKED: Gateway tab stays, "Open Web IDE" link shown (the block is simulated: Playwright's Chromium does not block pop-ups) | live-deploy-gate |
| Gateway Home tile with a real browser pop-up blocker (Chrome) | Gateway home page | uncovered (Playwright's Chromium does not block pop-ups; TILE-BLOCKED only stubs `window.open`) |  |
| GET /api/auth/session | Gateway REST | `scripts/testing/deploy_gate.py`, AUTH | live-deploy-gate |
| GET /api/projects | Gateway REST | `scripts/testing/validate_query_browser.py`, Console: the project picker actually switches which project a run uses | live-query-browser |
| GET /api/scripts | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/ProjectsListingTest.java) |  |
| GET /api/scripts/content/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryByteFidelityTest.java) |  |
| POST /api/scripts/content/:path | Gateway REST | `scripts/testing/validate_p1_p2.py`, P1 byte-identical | live-p1-p2 |
| DELETE /api/scripts/content/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/ScriptDeleteHandlerTest.java) |  |
| GET /api/scripts/attributes/:path | Gateway REST | uncovered |  |
| POST /api/scripts/attributes/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/TagChangeAttributesTest.java) |  |
| POST /api/scripts/rename | Gateway REST | uncovered |  |
| GET /api/scripts/inherited/:path | Gateway REST | uncovered |  |
| POST /api/scripts/organise-imports | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/ImportOrganiserTest.java) |  |
| GET /api/webdev/config/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/WebDevResourcesTest.java) |  |
| POST /api/webdev/config/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/WebDevResourcesTest.java) |  |
| GET /api/named-queries | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryRouteHandlerTest.java) |  |
| GET /api/named-queries/content/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryRouteHandlerTest.java) |  |
| POST /api/named-queries/content/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the named query's SQL on disk matches exactly what was typed | live-query-browser |
| DELETE /api/named-queries/content/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the saved query is deleted afterward | live-query-browser |
| GET /api/named-queries/settings/:path | Gateway REST | `scripts/testing/validate_query_browser.py`, C: the CHOSEN query type (not just the sql) reached disk in one write | live-query-browser |
| POST /api/named-queries/settings/:path | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryRouteHandlerTest.java) |  |
| POST /api/named-queries/rename | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryRouteHandlerTest.java) |  |
| POST /api/named-queries/test | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/NamedQueryTestRouteHandlerTest.java) |  |
| GET /api/db-queries/datasources | Gateway REST | `scripts/testing/validate_query_browser.py`, the filter box narrows the tree to matching table names (the UI section picks the datasource from the list this route fills) | live-query-browser |
| GET /api/db-queries/tables | Gateway REST | `scripts/testing/validate_query_browser.py`, A: tables route reports the scratch schema's tables with schema+type | live-query-browser |
| GET /api/db-queries/columns | Gateway REST | `scripts/testing/validate_query_browser.py`, clicking a column inserts its name at the cursor | live-query-browser |
| POST /api/db-queries/run | Gateway REST | `scripts/testing/validate_query_browser.py`, DDL: CREATE TABLE | live-query-browser |
| POST /api/db-queries/cancel | Gateway REST | `scripts/testing/validate_query_browser.py`, cancelling a running query answers ok:true | live-query-browser |
| GET /api/db-queries/history | Gateway REST | `scripts/testing/validate_query_browser.py`, history includes a run from THIS suite | live-query-browser |
| GET /api/tags/providers | Gateway REST | `scripts/testing/validate_tag_editor.py`, providers lists the default provider | live-tag-editor |
| GET /api/tags/browse | Gateway REST | `scripts/testing/validate_tag_editor.py`, browse returns each child with name, hasChildren, objectType, dataType | live-tag-editor |
| GET /api/tags/config | Gateway REST | `scripts/testing/validate_tag_editor.py`, config of a folder returns its recursive JSON | live-tag-editor |
| POST /api/tags/read | Gateway REST | `scripts/testing/validate_tag_editor.py`, write then read back an Int4 | live-tag-editor |
| POST /api/tags/write | Gateway REST | `scripts/testing/validate_tag_editor.py`, write then read back an Int4 | live-tag-editor |
| POST /api/tags/create | Gateway REST | `scripts/testing/validate_tag_editor.py`, each new tag shows in the tree and opens in an editor tab (the New Tag menu items create through this route) | live-tag-editor |
| POST /api/tags/delete | Gateway REST | `scripts/testing/validate_tag_editor.py`, delete removes several paths in one call | live-tag-editor |
| GET /api/tags/edit | Gateway REST | `scripts/testing/validate_tag_editor.py`, edit of an atomic tag: local, resolved, 64-hex signature, tagType, not inherited, not a member | live-tag-editor |
| POST /api/tags/save | Gateway REST | `scripts/testing/validate_tag_editor.py`, save writes the edited properties and returns the new signature | live-tag-editor |
| POST /api/tags/model | Gateway REST | `scripts/testing/validate_tag_editor.py`, model returns descriptors with name, type, default, allowedValues, category, label | live-tag-editor |
| POST /api/tags/rename | Gateway REST | `scripts/testing/validate_tag_editor.py`, rename moves the tag to its new name | live-tag-editor |
| POST /api/tags/move | Gateway REST | `scripts/testing/validate_tag_editor.py`, move relocates the tag: gone from the source, present in the destination | live-tag-editor |
| POST /api/tags/import | Gateway REST | `scripts/testing/validate_tag_editor.py`, import of an export recreates it, and re-exporting gives the same configuration (round trip) | live-tag-editor |
| GET /api/tags/export | Gateway REST | `scripts/testing/validate_tag_editor.py`, export of one folder is its recursive config (not wrapped) | live-tag-editor |
| GET /api/history | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/history/SaveHistoryTest.java) |  |
| GET /api/history/content | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/history/SaveHistoryTest.java) |  |
| GET /api/runs | Gateway REST | uncovered |  |
| GET /api/presence | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/presence/PresenceRegistryTest.java) |  |
| GET /api/git/status | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/git/GitStatusRegistryTest.java) |  |
| GET /api/runtime/errors | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/runtime/ScriptErrorsTest.java) |  |
| GET /api/scripts/export | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/TransferRouteHandlerTest.java) |  |
| POST /api/scripts/import/inspect | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/TransferRouteHandlerTest.java) |  |
| POST /api/scripts/import | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/routes/TransferRouteHandlerTest.java) |  |
| GET /api/tests | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestDiscoveryTest.java) |  |
| POST /api/tests/run | Gateway REST | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| GET /* (SPA catch-all, served last) | Gateway REST | `scripts/testing/deploy_gate.py`, FRONTEND | live-deploy-gate |
| ping channel: ping answers pong | WebSocket | `scripts/testing/deploy_gate.py`, SOCKET | live-deploy-gate |
| lsp channel: initialize | WebSocket | `scripts/testing/validate_lsp.py`, P3 initialize | live-lsp |
| lsp channel: initialized | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: shutdown | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: exit | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/didOpen | WebSocket | `scripts/testing/validate_lsp.py`, P5 a real syntax error IS flagged | live-lsp |
| lsp channel: textDocument/didChange | WebSocket | `scripts/testing/validate_lsp.py`, P3 completion from the running gateway | live-lsp |
| lsp channel: textDocument/didClose | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/didSave | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/completion | WebSocket | `scripts/testing/validate_lsp.py`, P3 completion from the running gateway | live-lsp |
| lsp channel: completionItem/resolve | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/hover | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/signatureHelp | WebSocket | `scripts/testing/validate_lsp.py`, P3 signature help | live-lsp |
| lsp channel: textDocument/definition | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/LanguageServerTest.java) |  |
| lsp channel: textDocument/documentSymbol | WebSocket | `scripts/testing/validate_lsp.py`, P4 outline survives a half-typed line | live-lsp |
| lsp channel: workspace/symbol | WebSocket | `scripts/testing/validate_lsp.py`, P4 workspace symbol search | live-lsp |
| lsp channel: scriptide/searchText | WebSocket | `scripts/testing/validate_lsp.py`, P6 cross-file text search | live-lsp |
| lsp channel: scriptide/unusedSymbols | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/UnusedSymbolsTest.java) |  |
| lsp channel: scriptide/references | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/ProjectIndexReferencesTest.java) |  |
| term channel: open | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/term/TerminalPolicyTest.java) |  |
| term channel: input | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/term/ChannelStreamsTest.java) |  |
| term channel: resize | WebSocket | uncovered |  |
| term channel: close | WebSocket | uncovered |  |
| exec channel: run | WebSocket | `scripts/testing/validate_p1_p2.py`, P2 isolation AAA | live-p1-p2 |
| exec channel: stop | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/exec/PrivateStateRunnerStopTest.java) |  |
| exec channel: reset | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/ws/ScriptIdeSocketExecTest.java) |  |
| git channel: status frames for the open project | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/git/GitStatusRegistryTest.java) |  |
| presence channel: who has a resource open | WebSocket | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/presence/PresenceRegistryTest.java) |  |
| scriptide @test decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @skip decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @timeout(seconds) decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @cases(...) decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @beforeAll decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @afterAll decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @beforeEach decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide @afterEach decorator | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertEquals | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertNotEquals | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertTrue | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertFalse | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertNone | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertNotNone | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertIn | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertNotIn | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertAlmostEquals | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertRaises | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertTagValue | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide assertDbRowCount | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide mockTags | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| scriptide mockQuery | Script API | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/testing/TestHarnessTest.java) |  |
| Activity bar: Tags view | Web page | `scripts/testing/validate_tag_editor.py`, the Tags activity button opens the Tags view (role=tree, rail titled Tags) | live-tag-editor |
| Activity bar: Scripting | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Search | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Named Queries | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Web Dev | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Tests | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Problems | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Terminal | Web page | uncovered (unit: web/src/components/ActivityBar.test.tsx) |  |
| Activity bar: Script Console (opens as an editor tab) | Web page | `scripts/testing/validate_tag_editor.py`, Script Console opens as an editor-area tab (not in the bottom panel) | live-tag-editor |
| Activity bar: Query (opens as an editor tab) | Web page | `scripts/testing/validate_tag_editor.py`, Query opens as a second editor-area tab beside the console tab | live-tag-editor |
| Layout: toggle bottom panel | Web page | `scripts/testing/validate_tag_editor.py`, the bottom panel offers Problems, Terminal and Tests and no Console, Query or Tags | live-tag-editor |
| Layout: toggle primary side bar | Web page | uncovered (unit: web/src/components/LayoutControls.test.tsx) |  |
| Layout: toggle secondary side bar (outline) | Web page | `scripts/testing/validate_tag_editor.py`, ...and the secondary side bar toggle is pressed and enabled again | live-tag-editor |
| Layout: customise layout menu | Web page | uncovered (unit: web/src/components/LayoutControls.test.tsx) |  |
| Resize the side bar, editors, outline and panel by dragging | Web page | uncovered |  |
| Theme picker: choose a theme | Web page | `scripts/testing/validate_tag_editor.py`, theme <id>: Properties tab of the UDT member is showing with the tree expanded | live-tag-editor |
| Tab strip: close a tab with its x | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Tab strip: close a dirty tag tab asks to save first | Web page | `scripts/testing/validate_tag_editor.py`, closing a dirty tab asks to save first | live-tag-editor |
| Tab strip: Move to the other editor (split) | Web page | `scripts/testing/validate_tag_editor.py`, Split on the console tab opens a second pane | live-tag-editor |
| Tab strip: New browser tab (pop out Script Console or Query) | Web page | `scripts/testing/validate_tag_editor.py`, New browser tab on <tool> opens ?view=<tool> in a new page | live-tag-editor |
| Tab strip: pull a document changed on the gateway | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Pull all changed documents button | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Restore or forget unsaved drafts after a reload | Web page | uncovered (unit: web/src/workspace/drafts.test.ts) |  |
| Dismiss the gateway-session-ended banner | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Project Library tree: expand and collapse | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Project Library tree: open a script | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Project Library tree: New library script | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Project Library tree: delete a script | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Project Library tree: context menu | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Gateway Events tree: create or open an event script | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Gateway Events tree: delete an event script | Web page | uncovered (unit: web/src/components/FileTree.test.tsx) |  |
| Project picker: switch project | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Save script button | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Editor: Ctrl+S saves a script | Web page | uncovered (unit: web/src/components/CodeEditor.test.tsx) |  |
| Editor: Tab indents and Shift+Tab outdents | Web page | uncovered (unit: web/src/components/CodeEditor.test.tsx) |  |
| Editor: completion popup from the gateway | Web page | uncovered (unit: web/src/components/lspExtension.test.tsx) |  |
| Editor: hover documentation | Web page | uncovered (unit: web/src/components/lspExtension.test.tsx) |  |
| Editor: signature help while typing a call | Web page | uncovered (unit: web/src/components/lspExtension.test.tsx) |  |
| Editor: go to definition | Web page | uncovered (unit: web/src/workspace/locations.test.ts) |  |
| Editor: live diagnostics and the problem ruler | Web page | uncovered (unit: web/src/components/ProblemRuler.test.tsx) |  |
| Editor: save conflict dialog for a script (Reload theirs, Keep mine, Cancel) | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Editor: save conflict dialog for a tag (Reload theirs, Keep mine, Cancel) | Web page | `scripts/testing/validate_tag_editor.py`, 'Keep mine' overwrites: the gateway now holds my Documentation | live-tag-editor |
| History button: versions this IDE saved of a file, and restore | Web page | uncovered (unit: web/src/components/HistoryDialog.test.tsx) |  |
| Organise imports button | Web page | uncovered (unit: gateway/src/test/java/com/gaskony/scriptide/gateway/lang/ImportOrganiserTest.java) |  |
| Import suggestion: insert or dismiss | Web page | uncovered (unit: web/src/workspace/insertImport.test.ts) |  |
| Compare with parent project (inherited script) | Web page | uncovered (unit: web/src/components/ParentDiffDialog.test.tsx) |  |
| Override an inherited script | Web page | uncovered (unit: web/src/workspace/Workspace.test.tsx) |  |
| Rename a script or named query (dialog) | Web page | uncovered (unit: web/src/components/RenameDialog.test.tsx) |  |
| Script settings strip: edit and Save settings | Web page | uncovered (unit: web/src/components/ConfigStrip.test.tsx) |  |
| Outline panel: filter and jump to a symbol | Web page | uncovered |  |
| Outline panel: hide the outline | Web page | uncovered (unit: web/src/components/LayoutControls.test.tsx) |  |
| Presence: another user has this open | Web page | uncovered (unit: web/src/components/Presence.test.tsx) |  |
| Status footer | Web page | uncovered (unit: web/src/components/StatusFooter.test.tsx) |  |
| Quick open: Ctrl+P script palette | Web page | uncovered (unit: web/src/components/QuickOpen.test.tsx) |  |
| Quick open: Ctrl+T or # symbol palette | Web page | uncovered (unit: web/src/components/QuickOpen.test.tsx) |  |
| Search: Ctrl+Shift+F project search | Web page | uncovered (unit: web/src/components/SearchPanel.test.tsx) |  |
| Search: Replace with and Replace all | Web page | uncovered (unit: web/src/workspace/replaceAll.test.ts) |  |
| Search: Unused library functions | Web page | uncovered (unit: web/src/components/SearchPanel.test.tsx) |  |
| Split editors: Ctrl+backslash | Web page | uncovered (unit: web/src/workspace/panes.test.ts) |  |
| Problems panel: open a problem and Copy this message | Web page | uncovered (unit: web/src/components/ProblemsPanel.test.tsx) |  |
| Problems panel: Refresh runtime errors | Web page | uncovered (unit: web/src/components/ProblemsPanel.test.tsx) |  |
| Tests panel: Run all | Web page | uncovered (unit: web/src/components/TestsPanel.test.tsx) |  |
| Tests panel: Run one test | Web page | uncovered (unit: web/src/components/TestsPanel.test.tsx) |  |
| Tests panel: Why (show a failure) | Web page | uncovered (unit: web/src/components/TestsPanel.test.tsx) |  |
| Terminal panel: New terminal and typing into it | Web page | uncovered (unit: web/src/api/termClient.test.ts) |  |
| Import resources zip (Import...) | Web page | uncovered (unit: web/src/components/ImportDialog.test.tsx) |  |
| Export resources zip | Web page | uncovered (unit: web/src/api/transfer.test.ts) |  |
| Web Dev tree: New Web Dev endpoint | Web page | uncovered (unit: web/src/components/WebDevTree.test.tsx) |  |
| Web Dev tree: endpoint settings dialog | Web page | uncovered (unit: web/src/components/WebDevTree.test.tsx) |  |
| Web Dev tree: delete an endpoint | Web page | uncovered (unit: web/src/components/WebDevTree.test.tsx) |  |
| Web Dev tree: add a method and edit its script | Web page | uncovered (unit: web/src/components/WebDevTree.test.tsx) |  |
| Web Dev tree: edit the served text file | Web page | uncovered (unit: web/src/components/WebDevTree.test.tsx) |  |
| Named Queries tree: New named query dialog | Web page | uncovered (unit: web/src/components/NamedQueryTree.test.tsx) |  |
| Named Queries tree: open, rename and delete | Web page | uncovered (unit: web/src/components/NamedQueryTree.test.tsx) |  |
| Named Queries tree: discard a local override | Web page | uncovered (unit: web/src/components/NamedQueryTree.test.tsx) |  |
| Named query editor: Save query | Web page | uncovered (unit: web/src/components/NamedQueryEditor.test.tsx) |  |
| Named query editor: add, reorder and remove parameters | Web page | uncovered (unit: web/src/components/NamedQueryEditor.test.tsx) |  |
| Named query editor: add and remove security rows | Web page | uncovered (unit: web/src/components/NamedQueryEditor.test.tsx) |  |
| Named query editor: Run with parameter values | Web page | uncovered (unit: web/src/components/NamedQueryEditor.test.tsx) |  |
| Script Console: Run button | Web page | `scripts/testing/validate_tag_editor.py`, running `print 1+1` in the console tab prints 2 | live-tag-editor |
| Script Console: Run selection (Ctrl+Shift+Enter) | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: Run file | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: Stop | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: Reset | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: Clear script | Web page | `scripts/testing/validate_query_browser.py`, Console: Clear script resets to the starter text and forgets the saved buffer across a reload | live-query-browser |
| Script Console: Clear output | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: output below or beside the editor | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: timestamps toggle | Web page | uncovered (unit: web/src/components/ScriptConsole.test.tsx) |  |
| Script Console: Export output | Web page | uncovered (unit: web/src/components/consoleExport.test.ts) |  |
| Script Console: run history dialog | Web page | uncovered (unit: web/src/components/RunHistoryDialog.test.tsx) |  |
| Script Console: project picker | Web page | `scripts/testing/validate_query_browser.py`, Console: the picker's SELECTED project (not the IDE's) is what a run actually uses | live-query-browser |
| Script Console: script survives a reload | Web page | `scripts/testing/validate_query_browser.py`, Console: the script survives a reload (shared buffer autosave) | live-query-browser |
| Query Browser: choose a datasource (and it is restored on reload) | Web page | `scripts/testing/validate_query_browser.py`, datasource is restored after a reload | live-query-browser |
| Query Browser: filter tables box | Web page | `scripts/testing/validate_query_browser.py`, the filter box narrows the tree to matching table names | live-query-browser |
| Query Browser: expand a table to its columns | Web page | `scripts/testing/validate_query_browser.py`, keyboard-only (Tab focus order + Enter activation) expands the tree and inserts a name | live-query-browser |
| Query Browser: click a column to insert its name | Web page | `scripts/testing/validate_query_browser.py`, clicking a column inserts its name at the cursor | live-query-browser |
| Query Browser: double-click a table inserts SELECT * | Web page | `scripts/testing/validate_query_browser.py`, double-clicking a table inserts a SELECT * for it, schema-qualified where needed | live-query-browser |
| Query Browser: Refresh tables (covered on the MySQL and MSSQL runs, SI_QB_DATASOURCE) | Web page | `scripts/testing/validate_query_browser.py`, A: Refresh tables shows tables created since the tree loaded | live-query-browser |
| Query Browser: Run with Ctrl+Enter, selection only | Web page | `scripts/testing/validate_query_browser.py`, Ctrl+Enter with a selection runs only the selected line, recorded verbatim in history | live-query-browser |
| Query Browser: Run statement (Ctrl+Shift+Enter) | Web page | `scripts/testing/validate_query_browser.py`, G: Run statement runs only the statement containing the cursor | live-query-browser |
| Query Browser: Run button for the whole buffer | Web page | uncovered (unit: web/src/components/QueryBrowser.test.tsx) |  |
| Query Browser: Stop button | Web page | uncovered (unit: web/src/components/QueryBrowser.test.tsx) |  |
| Query Browser: Clear SQL | Web page | `scripts/testing/validate_query_browser.py`, Clear SQL: empties the editor and forgets the saved buffer across a reload | live-query-browser |
| Query Browser: Save as Named Query dialog | Web page | `scripts/testing/validate_query_browser.py`, C: the named query's SQL on disk matches exactly what was typed | live-query-browser |
| Query Browser: history dialog (open, search, reuse a query) | Web page | uncovered (unit: web/src/components/QueryHistoryDialog.test.tsx) |  |
| Query Browser: SQL completion popup | Web page | `scripts/testing/validate_query_browser.py`, B: typing a table prefix offers the table in the completion popup | live-query-browser |
| Query Browser: auto-refresh | Web page | `scripts/testing/validate_query_browser.py`, E: auto-refresh reruns the last executed SQL at the chosen interval | live-query-browser |
| Results grid: click a header to sort | Web page | `scripts/testing/validate_query_browser.py`, D: clicking a column header sorts ascending | live-query-browser |
| Results grid: filter box | Web page | `scripts/testing/validate_query_browser.py`, D: the filter box narrows rows and reports 'n of m rows' | live-query-browser |
| Results grid: open a cell in the cell viewer | Web page | `scripts/testing/validate_query_browser.py`, D: the cell viewer shows the full value | live-query-browser |
| Results grid: Export CSV | Web page | `scripts/testing/validate_query_browser.py`, F: the CSV filename follows <datasource>-<yyyyMMdd-HHmm>.csv | live-query-browser |
| Results grid: Copy as TSV | Web page | `scripts/testing/validate_query_browser.py`, Copy as TSV puts the exact digits into the legacy copy call's selected text | live-query-browser |
| Tags tree: expand and collapse with the chevron | Web page | `scripts/testing/validate_tag_editor.py`, clicking the chevron expands a provider | live-tag-editor |
| Tags tree: keyboard navigation (arrows, Home) | Web page | `scripts/testing/validate_tag_editor.py`, ArrowDown moves the selection down the rows | live-tag-editor |
| Tags tree: live value and quality, polled | Web page | `scripts/testing/validate_tag_editor.py`, an outside write appears inline on the next poll (~5 s) | live-tag-editor |
| Tags tree: New Memory, OPC, Expression, Query, Reference and Derived Tag | Web page | `scripts/testing/validate_tag_editor.py`, <menu item> creates a <source> AtomicTag (dialog titled '<title>') | live-tag-editor |
| Tags tree: New Folder | Web page | `scripts/testing/validate_tag_editor.py`, New Folder creates a Folder (and opens no tab) | live-tag-editor |
| Tags tree: New UDT Definition | Web page | `scripts/testing/validate_tag_editor.py`, New UDT Definition under Data Types creates a UdtType | live-tag-editor |
| Tags tree: New UDT Instance | Web page | `scripts/testing/validate_tag_editor.py`, New UDT Instance creates a UdtInstance of the chosen definition | live-tag-editor |
| Tags tree: Rename (menu and F2) | Web page | `scripts/testing/validate_tag_editor.py`, Rename (F2 then Enter) renames | live-tag-editor |
| Tags tree: Duplicate (menu and Ctrl+D) | Web page | `scripts/testing/validate_tag_editor.py`, Duplicate (Ctrl+D) copies the selected tag: n_opc7 -> n_opc8 | live-tag-editor |
| Tags tree: Copy, Cut and Paste (menu and Ctrl+C, Ctrl+X, Ctrl+V) | Web page | `scripts/testing/validate_tag_editor.py`, Paste after Cut moves the tag (source gone) | live-tag-editor |
| Tags tree: Delete (menu and Delete key) with confirmation | Web page | `scripts/testing/validate_tag_editor.py`, the Delete key (then confirm) deletes the selected tag | live-tag-editor |
| Tags tree: Copy Path | Web page | `scripts/testing/validate_tag_editor.py`, Copy Path copies the full path | live-tag-editor |
| Tags tree: Export as JSON or XML | Web page | `scripts/testing/validate_tag_editor.py`, Export downloads <name>.json holding the tag's configuration | live-tag-editor |
| Tags tree: Import (file chooser, collision choice) | Web page | `scripts/testing/validate_tag_editor.py`, Import (file chooser) creates the tag under the chosen folder | live-tag-editor |
| Tags tree: Write Value | Web page | `scripts/testing/validate_tag_editor.py`, Write Value writes to the gateway | live-tag-editor |
| Tags tree: Refresh (toolbar button and menu item) | Web page | `scripts/testing/validate_tag_editor.py`, the Refresh menu item does too | live-tag-editor |
| Tags tree: multi-select with Ctrl-click and Shift-click | Web page | `scripts/testing/validate_tag_editor.py`, Shift-click selects the whole range | live-tag-editor |
| Tags tree: drag a tag onto a folder to move, Ctrl-drag to copy | Web page | `scripts/testing/validate_tag_editor.py`, drag-and-drop onto a folder moves the tag | live-tag-editor |
| Tag editor: Properties form edit and Save tag | Web page | `scripts/testing/validate_tag_editor.py`, the Save tag button saves too (Documentation) | live-tag-editor |
| Tag editor: Ctrl+S saves | Web page | `scripts/testing/validate_tag_editor.py`, Ctrl+S saves: the gateway's local config has value 20 | live-tag-editor |
| Tag editor: Reset an overridden field | Web page | `scripts/testing/validate_tag_editor.py`, saving after Reset reverts it on the gateway (key gone from local AND resolved) | live-tag-editor |
| Tag editor: Reload | Web page | `scripts/testing/validate_tag_editor.py`, Reload on a dirty tab raises the conflict dialog; 'Reload theirs' discards the edit | live-tag-editor |
| Tag editor: alarms (Add, Duplicate, Delete, edit) | Web page | `scripts/testing/validate_tag_editor.py`, saving an alarm: the gateway holds name, mode, setpoint and priority | live-tag-editor |
| Tag editor: history settings | Web page | `scripts/testing/validate_tag_editor.py`, saving history: historyEnabled true with the chosen provider and sample mode on the gateway | live-tag-editor |
| Tag editor: event scripts | Web page | `scripts/testing/validate_tag_editor.py`, saving a valueChanged script: the gateway holds its body, tab-indented | live-tag-editor |
| Tag editor: UDT parameters (add and remove) | Web page | `scripts/testing/validate_tag_editor.py`, adding a parameter and saving: name, type and value are on the gateway | live-tag-editor |
| Tag editor: JSON tab edit and save | Web page | `scripts/testing/validate_tag_editor.py`, saving from the JSON tab writes it | live-tag-editor |

## Suites

Run from the repo root. Each needs the gateway setup above. `modules/test-mark.sh` records a pass only on exit 0.

| Suite | Command |
| --- | --- |
| live-deploy-gate | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/deploy_gate.py` |
| live-p1-p2 | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_p1_p2.py` |
| live-lsp | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_lsp.py` |
| live-query-browser | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_query_browser.py` |
| live-tag-editor | `SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright scripts/testing/.venv/bin/python scripts/testing/validate_tag_editor.py` |

### Rig setup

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
- Datasources `Postgres_Test` (to that Postgres) and `Postgres_Faulted` (an address that never answers, so the faulted-datasource check has one), added through the Web IDE's own script console.
- An internal user source `temp` with an `Administrator` role and an `admin` user, and the identity provider `default` pointed at it: `validate_query_browser.py` creates and deletes users in a source named `temp` and logs in through it. The new admin password is generated, because `temp` enforces a complexity rule the rig's own admin password fails; it goes into `config.local.json` and nowhere else.
- `config.local.json`: gateway URL, `container_name`, the login, and `module_folder`.

Needs: the signed `.modl` (signing keys are not on every host), a local build of the same commit for `live-deploy-gate`'s FRONTEND check (`./gradlew :web:jar`), and Chromium's system libraries (`sudo scripts/testing/.venv/bin/playwright install-deps chromium`, once per host). The `.venv` and the Chromium download are created if missing.
