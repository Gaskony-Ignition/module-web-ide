# Changelog

All notable changes to this module (Script IDE until 1.28.0). Format follows [Keep a Changelog](https://keepachangelog.com/).

## [2.1.2] — 2026-12-30

Numbers a tag cannot hold, and overriding what a project inherits (GAS-650).

- A number too large for a whole-number tag property, or a fraction, was stored as another number without a word when it
  came from the JSON tab or over REST: 3000000000 for `historyMaxAge` was kept as -1294967296. The gateway now refuses it
  on a save, a write, a create and a JSON import, and names the property and its range, as the Properties form does. The
  same goes for an alarm's properties. A create or a JSON import also refuses a value its named data type cannot hold.
  Numbers in an XML import are not checked (GAS-650).
- A number sent as text was rounded or dropped where a whole number is kept: "4.7" for an Int4 was stored as 5. It is now
  refused in the same way, and "7" is still taken as 7 (GAS-650).
- Text that is not a plain whole number was also kept as another number: "1e3" and "true" as 1, "0x10" and empty text
  as 0. For a whole-number tag, property or parameter it is now refused, and the message says it is not a whole number (GAS-650).
- A UDT parameter's data type is now read as the platform reads it, whatever its case. The platform keeps every type but
  Float, String, DateTime and DataSet as a 64-bit whole number, `Double` included, so 4.7 for one is refused where it
  was stored as 4 (GAS-650).
- The Properties form offered `Long`, `Double` and `Boolean` as UDT parameter types, which the gateway does not have. It
  now offers String, Integer and Float. A parameter that names another type is shown as typed, with a note, and
  becomes Integer when saved (GAS-650).
- A UDT parameter with no value, changed to Integer or Float and saved, was stored as 0. It is now saved with no value
  (GAS-650).
- Reset kept the text a field had refused when the override held the same value as what it overrides, such as an instance's
  5 over the definition's 5. The field now shows the value it goes back to. This covers a tag's properties, its alarms
  and its UDT parameters (GAS-650).
- On a UDT instance's member whose data type is bound to a parameter, a number the type cannot hold was answered with a
  success and stored as no value: 3000000000 for an Int4. The gateway now reads what the parameter gives that instance
  and refuses the number, naming the range, on a save and on a write. So a fraction such as 4.7 is refused there too,
  where it was stored as 5. On the UDT definition's own member the value is still kept as typed, because each instance
  reads it in its own way (GAS-650).
- Where the type cannot be known before the write, the gateway now compares what was stored with what was sent. A save, a
  create or a JSON import that left no value, or a save that left another number, is not called a success any more: the
  message says what was not kept. The same goes for a changed UDT parameter that makes a member's value no longer fit
  (GAS-650).
- A new UDT instance, created or imported, whose document gave a member a number its type cannot hold was answered with a
  success: 3000000000 for an Int4 was stored as no value, or as 3.0E9 and read as 0. The gateway now reads the type from
  the UDT definition and refuses it, naming the range. Where the definition cannot say, for example because it comes in
  the same import, the answer after the write names each value that was not kept. That goes for every choice of what to do
  with a tag that already exists. With "Skip" the platform leaves out all of a new instance's own
  values, and that is now said too: a value, also where the definition has none, and any other property. So is a new tag
  or a UDT parameter whose value was lost for want of a data type (GAS-650).
- An import with "Keep both" of a folder whose name was taken made an empty folder with a new name, put the folder's UDT
  instances in the old one, lost its other tags, and said "Imported". The new folder now has everything the file has, and
  the old one is left alone. That goes for JSON and XML files, and for several such folders in one file. A pre-8 XML file
  imported into a folder with "Keep both" gave the folder above it a new name; that is fixed too (GAS-650).
- "Keep both" for several numbered instances, such as `Motor1` to `Motor10`, could lose the values of some of them. Every tag
  whose name is taken now gets its new name in the file before the import. That includes a UDT definition, and the file's
  instances then go by the file's own definition, where they went by the one that was there. A reference, an expression or an
  alarm setpoint with a full path, such as `[default]Area/a`, is stored as the file has it and still points to the old tag (GAS-650).
- An explicit null, such as a member's value that is null where its definition has 5, was dropped by a save and by the JSON
  export, and the tag read 5 again. A save of an instance did that to all its members. Every null is now written (GAS-650).
- "Replace", a create and a save kept a tag's old value when the new value came together with an explicit `enabled: true` that
  only one of the two had, and said "Imported" or "Saved". So did "Merge", "Replace" and a save, also in the Properties form,
  for a tag that was made an expression or OPC tag and then a memory tag again: it got the value it had before. The new value
  is now stored, by saving only that tag again, and what somebody else wrote after the import stays. A tag made where another was deleted a moment before
  can get the deleted tag's value from the gateway: that is now said (GAS-650).
- 1 for a Boolean tag was stored as false, and so was [0, 1] for a Boolean array. 0 and 1 are now false and true in every way
  in (GAS-650).
- A value that its data type cannot hold is now refused, with the reason, where the gateway would store something else or no
  value: "true" for a Float8 (it became 1), two values for one, 5 for a list (it became 64 numbers), a number for a DataSet, text
  that is no date. That goes for a create, a JSON import, a save and a write. Forms that the gateway reads as what they say
  are taken as before: "1,234", "5d" and "1E3" for a number, [5] for 5 where the document names the data type, and in
  **Write Value** a list such as `[true, false]` or `[a, b]`. "yes" and 2 are true for a write and for a UDT instance's member, as
  they were. In a document that names the type they were stored as false, and there they are refused (GAS-650).
- The value that the gateway leaves in an expression, OPC, query, reference or derived tag from the time when it was a memory
  tag is not judged: nothing reads it (GAS-650).
- When a UDT definition's member got another data type, by a save or an import, the instances' own values were converted without
  a word: 70000 was 0 for an Int2. The gateway cannot keep such a value; the answer now names each instance's value that the
  new type does not hold, with what it was and what it is. The same goes for a changed parameter that a data type is bound to (GAS-650).
- A "Merge" that gives a tag another data type and no value did the same to the tag's own value, without a word. It is now named
  in the same way (GAS-650).
- A UDT instance's member that has its value from the definition, and gets another data type, lost that value without a word:
  70000 became 0 for an Int2, and the page said "Saved" and still showed 70000. The gateway makes the converted value the
  instance's own. A save with a type that does not hold the value is now refused with the reason, or, for a few types such as
  text that becomes a Document, names what was lost. When the value stays what it was, the next save and a Reset of the
  **Data Type** in the same tab no longer say that somebody else changed the tag. An import, or another
  parameter that the data type is bound to, names the values that were lost, and so does one of the definition. A "Merge" that
  gives the definition itself a data type that does not hold its value names that too (GAS-650).
- A DataSet tag whose value was emptied in the Properties form got its table back. It now stays empty, also with the next saves
  in that tab. After a save of the table of a UDT instance's DataSet member, the next save in that tab said that somebody else had
  changed the tag. It no longer does; such a member that is emptied has an empty table (GAS-650).
- "Replace" over a list with a deadband of its own could leave the list that a script had written. The file's is now stored (GAS-650).
- An import of a file with no tag in it said "Imported"; it now says that there was nothing. A tag without a name is named as
  left out (GAS-650).
- Over REST, a delete or a rename of a project's own copy that the parent project has locked since said that the script had
  changed. It now gives the real reason (GAS-650).
- An import of a folder with no tag in it was made among the UDT definitions, and into a folder it was refused with everything
  else in the file. It is now made where the file has it (GAS-650).
- A tag with a Document that became a DataSet, by a merge or because the UDT definition of an instance's member was changed,
  could not be opened or exported any more, nor could a folder it was in: an error 500. The gateway keeps the Document as
  the one cell of a table. The tag now opens with the Document as text in that table, and can be saved (GAS-650).
- Imports and creates into one tag provider now take turns: two "Keep both" at the same time could give a folder one name and
  mix their tags (GAS-650).
- An import that did not make every tag in the file is not called "Imported" any more: the message names what is missing. That
  includes a tag that is still another kind of tag after "Merge", a tag that is in a folder of the file twice, a setting or a
  null that was left out, and an instance that "Merge" gave another definition (GAS-650).
- A whole number beyond 2^53, such as 9007199254740993, given to a UDT instance's member was stored as another one
  (...992) by a save, a create and a JSON import, and the page said "Saved". Every digit is now kept, in an Int8 array and
  below zero too, and the check after the write compares whole numbers to the last digit (GAS-650).
- A UDT parameter that the definition does not have is dropped by the gateway. A save, a create or a JSON import now names
  it (GAS-650).
- Text with a plus sign in front, such as "+5", for a UDT instance's member was stored as no value. It is now refused.
  Text with a space after the number, such as "5 ", is taken as the number (GAS-650).
- The message after an import leaves out what went well, and shows the first three problems and how many more there are (GAS-650).
- An import with "Stop" said "Aborted: '_types_' already exists" for any file with UDT definitions beside tags, and named
  every folder that was there, although all its tags were made. It now says "Imported" when everything was made. Otherwise
  it names the tags that were there already and says whether everything else was made. The choice itself read "Stop, and
  change nothing", which was never so: it is now "Stop at each tag that exists, and make the rest" (GAS-650).
- An import with "Skip" does not name a property or a table that is the same as the UDT definition's. The choice now reads
  "Skip tags that exist, and add what they do not have", because a folder or a definition that is there gets what is new (GAS-650).
- The import dialog says that numbers in an XML file are not checked (GAS-650).

Overriding what a project inherits (GAS-650).

- Renaming a script, renaming or moving a named query or its folder, or importing a script, onto a name inherited from a
  parent project overrode the inherited one without a word. The page now asks first and names what would be overridden;
  Cancel changes nothing. The gateway itself refuses such a rename or import unless the request confirms each name.
- A tab holding the project's own copy, left open while the parent set `overridable: false`, said "Saved" while the gateway
  went on using the parent's copy. The save is now refused and says so, for a script, a named query, their settings and a
  Web Dev endpoint's settings, and for an import over such a copy. What was typed stays in the tab.
- **Override** is no longer offered on a script or named query whose parent does not allow it: the tab and the tree say why.
  The same goes for adding a method to such a Web Dev endpoint, and for ticking such a script in the Import dialog.
- **Create it again** on a Web Dev method, when the parent had since gained that endpoint without the method, ended in
  "Re-reading it also failed: No such data key". It now says to add the method from the Web Dev tree and then save, and
  that save writes the kept text without asking.

## [2.1.1] — 2026-12-29

Fixes from the independent review of 2.1.0 (GAS-636).

- A save queued behind one still on the wire was judged on the earlier save's result. If it then stopped at the
  does-not-parse or call-site question, the script's settings were still written (or the page said "Saved … but not its
  settings"), and **Save and close** closed the tab and lost the unsaved text. Each save now returns its own result.
- On Ignition 2027, a tag write whose result could not be read said "Could not write". It now says the write was sent
  and its outcome is unknown, and the gateway log keeps the cause.
- On Ignition 2027, a failure reading a tag's configuration lost its cause in the debug log.
- A tag write that got no answer within 10 s said "Could not write" although it had been sent. It now says its outcome
  is unknown.
- With a script's text and settings both unsaved, a second Ctrl+S during the first could send two writes with one
  signature: one was refused as a conflict, and if it was the settings, the form's changes were dropped. All writes of
  one document now go in turn.
- A named query whose SQL saved but whose settings write failed got a false conflict on the retry.
- **Save and close** now writes unsaved settings too, and keeps the tab open if the settings are refused or anything was
  typed while saving. Closing a tab whose settings alone are unsaved now asks first.
- `syncVersion` now updates `web/package-lock.json`.
- Tests: the queued-save live check now requires the first save to be still unanswered at the second Ctrl+S;
  `docker_rig.py refuse` handles the certificate step for a signed file.
- Tests: the inventory names `live-release`, so the release gate needs the signed 8.3 run; new Suites rows `refusal83`
  and `refusal2027`, and `docker_rig.py refuse` now requires a 404; the Pull check is back to a 10 s wait and records
  the click and the content requests.
- A named query with unsaved settings lost them to the gateway's when its settings changed there: after a refused
  (conflicting) save, or on the 20 s watch. The form now keeps what was typed.
- When you and somebody else changed the same script or query in different places (you a setting, they the text, or two
  different settings), your save either overwrote theirs or raised a conflict, and a refused save of settings alone
  dropped what you had typed. The two are now merged and saved, and the page says what it took from the gateway. You are
  asked only where both changed the same thing. The same goes for pulling, **Pull all** and the 20 s watch.
- The conflict dialog compared text only, so with just the settings changed it called the copies identical. It now lists
  each setting you both changed, and says what will simply be taken or kept. **Keep mine** and **Reload theirs** settle
  only what is in question: **Keep mine** no longer puts old text or an old setting back over somebody's change.
- Renaming a script or a named query, or moving a query folder, closed the open tab or left it on the old path: unsaved
  text and settings were lost, or a later save recreated the old resource. Open tabs now follow, unsaved work and all,
  and keep their undo history, caret and scroll position.
- A script or query renamed while its save was under way came back at its old path. A rename now waits for the save, and
  a save waits for the rename. The gateway also refuses a save to a script or query that has been renamed or deleted;
  the page says it is gone, keeps your text and offers **Create it again**.
- A rename that got no answer but went through left the tab on the old path, where its next save recreated the old
  script. The tab now follows. A rename that worked but whose list could not be refreshed no longer says "Could not
  rename".
- Renaming onto a name that another tab was still open on left two tabs that overwrote each other as you typed. The one
  with nothing unsaved now closes; if both have unsaved work, the renamed one stays where it was and the page says so.
- Opening a named query just as somebody saved it could pair its old settings with the new version, and your next save
  put the old ones back.
- An unsaved draft restored after a reload was saved over whatever had been written since. It is now compared first.
- A script's settings changed by somebody else were not re-read, so your next save reverted them. Pulling, reloading and
  the watch now read them, and never over settings you have not saved.
- **Save anyway** after **Keep mine** reopened the conflict every time. **Retry the save** saved whichever tab was in
  front, not the one that had failed. With several refused, it now stops at the first that has a question for you, and
  the banner drops each tab once it is saved.
- A tag change whose outcome was unknown was still worded "Could not save" or "Delete failed", and the tree was not
  re-read. A save that landed but could not be read back said its outcome was unknown, and a delete that stopped
  part-way did not say what it had already deleted.
- A tab with only its settings unsaved now counts as unsaved everywhere: the marker on the tab, the prompt on leaving
  the page and the Save button, not only closing it.
- Deleting a script or named query with unsaved settings no longer asks to save them.
- **Save anyway** and **Retry the save** now write unsaved settings with the text.
- A tag create, delete, save, rename, move or import that got no answer said "Could not …" although it had been sent.
  It now says its outcome is unknown.
- When somebody saved a named query, a tag or a Web Dev method's settings just as you did, your next save could overwrite
  theirs without a word. It is now compared with theirs first, as scripts already were.
- Opening a script before pressing **Restore** deleted its unsaved draft. The draft and the bar now stay until you
  restore or discard it, or the tab holds the same text. **Restore** no longer replaces other unsaved text in an open tab.
- A draft of an event script that was never saved, or of a script since renamed or deleted, could not be recovered.
  **Restore** now opens it as a new unsaved tab.
- With one script open in two browser windows, each cleared or replaced the other's unsaved draft. Each window now keeps its
  own, and what a window leaves behind when it closes or crashes is offered the next time the page is opened.
- When the browser's storage was full, older drafts were dropped and new ones not kept without a word. Drafts waiting to be
  restored now go last, and the page says when one was dropped or when unsaved text has no copy.
- The session-ended banner kept naming a tab with nothing left to save (after **Reload theirs** or a pull), and
  **Retry the save** sent the gateway's own text back to it.
- When a rename landed after the page had given up on it, the next save failed and gave a false reason. It now saves to
  the new path.
- The bar over a script changed on the gateway said what a pull would do as things stood when the change was noticed. It
  now goes by what is in the tab at the moment.
- Renaming or moving a tag while its save was under way could leave its tab on the old path, and the first save after
  renaming a tag with unsaved edits asked about a conflict with your own rename. Tag renames now wait for the save, and no
  longer cause that question.
- A tag rename or move that got no answer but went through, or a move of several tags that only partly worked, left open
  tabs on the old path, where they could not be saved. They now follow.
- A tag save or rename could ask about a conflict when the gateway had only written the tag's settings in another order.
- Editing any property of a tag that held a whole number beyond 9,007,199,254,740,991 (an Int8 value, a UDT
  parameter) also changed that number, by rounding it. So did **Write Value…** with such a number, and editing a named query
  with a row limit that big, and a named query's test run showed such a result rounded. Every digit is now kept.
- A number too long for an Int8 tag, an Integer or Long UDT parameter or a query's row limit was stored as a different
  number without a word. It is now refused, and the message says what fits.
- A number too big for an Int1, Int2 or Int4 tag was stored as another number without a word (3000000000 in an Int4 became
  -1294967296), and 4.7 in a whole-number tag or UDT parameter was stored as 4. Both are now refused, and the message
  says what fits.
- The tag form took a number too big for a tag property that holds 32 or 16 bits (an alarm's **Bit Position**, for one).
  It now refuses it, and the message says what fits.
- The Query Browser's cell viewer rounded long whole numbers and dropped trailing zeros inside a JSON value, and **Copy**
  copied them so. It now shows and copies the numbers as they are in the database.
- When the text of a script, or the SQL of a query, was saved but its settings were refused, the message said the whole tab
  was not saved. It now says which part was and was not.
- When a save puts somebody else's text or settings in your tab, the message saying so now stays until you dismiss it.
- Saving the text of a Project Library script put its **Script Hint Scope** back to the default (Designer), so a scope
  saved before it, by you or by somebody else, was lost on the next text save, and the first save of an override of an
  inherited script gave the child's copy the default, not the parent's scope. This was so in 2.1.0 too. The text is now
  written with the scope the script has, and an override starts with the scope of the copy it overrides.
- The first save of an override of an inherited gateway event script (a timer, message handler, startup script and so
  on) wrote the child's copy with none of the parent's settings, such as a timer's delay and enabled flag. This was so in
  2.1.0 too. The override now keeps them; only the text is the child's.
- The first save of an override also dropped the parent's documentation, for a script and for a named query. This was so in
  2.1.0 too. The child's copy now keeps it. The parent's `restricted` flag is not copied, as in the Designer.
- Clearing a named query's **Description** said "Saved" but the old text stayed. This was so in 2.1.0 too. It is now
  cleared, also when the same save creates the override of an inherited query.
- Saving an override of a script whose parent has `overridable: false` said "Saved", but the gateway went on running the
  parent's script. This was so in 2.1.0 too. It is now refused, and the message says why. The same goes for a named query's
  SQL and settings, for an import, and for renaming a script or a query to such a name, which also took it out of the
  project's tree.
- Creating a script or Web Dev endpoint with a name the project had just inherited, before the page's list showed it,
  overrode the inherited one with an empty script or a template. It is now refused, and the message says to refresh the
  page. The same goes for a new named query.
- The first save of a Startup, Shutdown or Update script that the project had just inherited, before the page's list showed
  it, overrode the inherited one without asking. The page now shows both and asks.
- The first save of an override of an inherited Web Dev endpoint wrote only the file being saved: the child's copy lost
  `config.json` (with **Require authentication** and the roles) and the other verbs' scripts, and the gateway then
  answered that endpoint with an error (500 for GET, 405 for POST) instead of asking for a sign-in. This was so in 2.1.0
  too. The override now starts from all of the inherited copy's files; only the one being saved is the child's.
- The first save of an override of an inherited Web Dev text resource was refused ("Invalid data key"), so the override could not be made from the page. It now writes the child's copy with the parent's settings and the new text.
- A Project Library script's tab showed its last name when opened from the tree, but its full module path when opened by
  **Restore**, go to definition, the Problems panel, search or quick open. The tab now always shows the last name, as the
  tree does, with the full path in its tooltip. Messages, the session banner, the recovery bar, the Problems panel and the
  conflict, history and compare dialogs name it by its module path (`util/helpers`) whichever way it was opened, so one
  read while another tab is in front cannot be taken for a script of the same name in another package.
  An unsaved draft kept by an older version is listed under its old label until it is edited.
- The message after a settings save said "Saved settings." without naming the script. It now names it, which matters
  when it also says what was taken from the gateway: that message stays until dismissed.
- Tests: the flows suite sends **Script Hint Scope** as a number, as the page does (the gateway refuses text, as in
  2.1.0), builds its "copy which is not there" URLs without `%` formatting, and lets a held request go before it removes
  the route. The editor-buffer suite expects the gone-script notice to name the script by its module path, and holds
  the frozen window's channel to the other windows in the page: Chromium ignores a CDP freeze of a page it shows.
- Tests: no test is skipped. The real-scripts and HTML syntax checks now run over copies held in the repo; the
  queued-save live check marks its save as held when it is sent; the signing rig sends a browser user agent.
- Tests: `SI_BREAK` is gone from every live suite. It skipped the action or changed the expected value, so it did not show
  that a check catches a broken product; `docs/TESTING.md` says how that is shown, and names the source change for each
  check of the shell suite that had a switch.
- Build: `npm run lint` runs oxlint and is part of `./gradlew build`. It named ESLint, which was never installed.
- Build: the gateway code compiles and is tested against Gson 2.8.9, the copy Ignition loads (8.3.10; 2027.2.0-beta5 also
  carries 2.10.1), and the module no longer ships its own Gson 2.15, which the gateway never used. A newer Gson call
  now fails the build.
- Tests: live checks for **Reset** on a number field holding text it refused, for a window whose browser refuses the
  channel to other windows, and for one tab label per library script, opened from the tree, by **Restore** and by go to
  definition (the flows, editor-buffer and editor-library suites expect the module path where a message names one);
  `docker_rig.py down` removes its Postgres and MySQL volumes, and `rig_teardown.sh` its Postgres volume; the 2027 suites run on
  2027.2.0-beta5.
- Tests: in the flows check that a setting only somebody else changed will be taken, the other user now writes the text
  before the setting. Setting first, the page's 20 s watch could take that setting into the tab between the two writes
  (correctly: nothing of yours conflicted with it), leaving the conflict nothing to name; the check was red in about one
  run in six.
- Tests: the tag editor's check that a save of a memory tag written at runtime answers with its signature is gone: the
  older check "save writes the edited properties and returns the new signature" is that same save, and fails first under
  every break of it.
- Tests: in the named-query suite, Keep mine that sends no settings write is a failed check, not the end of the run, so
  the refused-save check after it is still reached.

## [2.1.0] — 2026-12-24

The UI review's fixes (GAS-455), the test fixes of GAS-456, and a second file for the Ignition 2027 beta (GAS-459). Each release from 2.1.0 carries both files: `WebIDE-2.1.0.modl` for Ignition 8.3 and `WebIDE-2.1.0-ignition2027.modl` for Ignition 2027. Done on unattended runs. Items that were not finished are listed at the end.

**A second file, for Ignition 2027 (GAS-459)**
- **A file for the Ignition 2027 beta.** The same code builds two files: `WebIDE-<version>.modl` is for Ignition 8.3
  (required version 8.3.0, unchanged) and `WebIDE-<version>-ignition2027.modl` is for Ignition 2027 (required version
  2027.2.0). `./gradlew build -Ptarget2027` builds the 2027 file; `-Ptarget2027=false` and no flag build the 8.3 file.
  Ignition 2027 is a beta (pre-release) from Inductive Automation: the 2027 file is tested on 2027.2.0-beta4 only and
  may need rebuilding for the final 2027 release. A gateway refuses the other version's file. The live suite runs on
  2027.2.0-beta4 with the 2027 file (`live-release-2027` in `docs/TESTING.md`; every inventory row names it), and `docker_rig.py refuse` checks
  each gateway refuses the other file.
- On Ignition 2027, writing a tag answered 502 although the write landed (`writeAsync` gives `WriteResult` records
  there, not `QualityCode`); opening, editing, saving, renaming, moving and exporting a tag's configuration failed
  (`getTagConfigsAsync` takes a `TagConfigQuery` there); the Designer XML export answered 501 (`TagExport.exportTags`
  takes a `SecurityContext` there). Each now uses whichever form the gateway has; 8.3 is unchanged.
- `run_live.py` picks the unsigned file for the gateway's version by exact name, and `docker_rig.py up` refuses a file
  that requires another major than the image. The `live-release` row no longer matches the 2027 file
  (`WebIDE-*[0-9].modl` did).

**Which gateway, before anything runs**
- The header names the gateway (its system name) and an optional site label. Two new policy keys: `com.gaskony.scriptide.environment.label` and `com.gaskony.scriptide.environment.production`. A gateway marked production asks once per browser session, before the first run, query or shell, whether you mean to act on it. The Run buttons name the gateway in their titles, and the terminal tab shows the shell's user and how it was elevated. The session route returns `gatewayName`, `environment` and `production`; the terminal `opened` frame returns `shellUser` and `elevation`.

**Messages**
- A result or an error is a message strip under the toolbar that wraps. Errors stay until dismissed; successes go after 8 seconds. It was one ellipsised span with no way to read the rest.

**Layout**
- A full-width status bar (gateway, project, user, language server, caret, problem count) replaces the side bar footer. The problem count opens Problems.
- A start page replaces the empty editor: the activity icons, the shortcuts, and what Run does to this gateway.
- Ctrl+B toggles the side bar, Ctrl+J the panel, Ctrl+` opens the terminal.
- Closing the browser tab with unsaved edits asks first.
- Import… and Export all… are on the side bar header of the Scripting view (Import was only in the tree's right-click menu).
- The Problems, Terminal and Tests icons are gone from the activity bar (the panel has the same tabs); Query has its own icon. All ten themes and the pop-out Console and Query tabs are unchanged.

**Wording and consistency**
- The Web Dev dialog is "New web dev endpoint" and says what the name is; tag import collision choices are sentences; the search box names what it searches; Tag Change settings are no longer called uneditable; the call-site warning no longer says "do not trust the count"; × closes and ● marks unsaved in every place; the tab strip is "Open documents"; the one tool is "Query Browser" everywhere. The unused `PresenceList` is deleted.
- The nine dialog shells are one `Dialog` component with the focus trap, Escape and focus return that only some had.

**Audit and docs**
- Saves, deletes, renames, Web Dev settings writes and resource zip imports are now audited under the action `script-ide-write` (who, from where, which resource, the kind of change; no source).
- SECURITY.md covers the Query Browser, tag routes, Web Dev access settings, imports, what run history keeps on disk, the new policy keys, and no longer sends vulnerability reports to public Issues. README has a Named Queries row.

**Tests**
- `scripts/testing/docker_rig.py` brings up a throwaway gateway and Postgres from Docker alone and writes `config.local.json`; every suite runs at 1366x640. New live suite `validate_shell.py`. `check_inventory.py` fails when a control in `web/src` is missing from docs/TESTING.md, when a credited suite no longer mentions it, or when a suite's checks change without `checks.lock`.
- Fixed weak rows: the tag drag no longer falls back to synthetic events (Ctrl-drag copy passes with the real mouse once the message strip is dismissed before aiming: the strip had shifted the rows); Copy as TSV reads the real clipboard; Refresh tables runs on Postgres; the theme picker is asserted by what it does. The Query Browser suite no longer lets a not-applicable or missing-environment row pass.

**Trees, Save and toolbars (second pass)**
- The script, named query and Web Dev trees share one keyboard and menu model (`treeModel.tsx`): arrow keys, F2, Delete and the menu key, and a right-click menu that lists New, Rename and Delete in that order (greyed with a reason where a tree cannot), then Export and Import for scripts. The named query and Web Dev trees lose their second heading. Named query folders rename from the keyboard too. A script package still cannot be renamed: the gateway moves one script at a time and a loop of renames would half-move on a failure.
- One Save: Ctrl+S (also outside the editor), the toolbar button and the "Save" in every editor write the document and then its settings. The settings strip, the named query editor and the tag editor lose their own Save buttons. History, Organise imports, Compare with parent and Rename are in a "Document actions" menu.
- The console and Query Browser toolbars stay on one row; the occasional controls are behind "More".
- The delete and close-without-saving questions use the shared dialog, so Escape closes them.

**Fixes found by running the suites**
- A Stop is sent again every 250 ms until it lands. `ScriptManager.interrupt` is taken by the first frame it meets, and a run still setting up took it: about one Stop in a hundred, sent a few ms after the run started, ended no busy loop in 30 s. A Stop sent before the run's thread was known is now honoured when it starts.
- Ctrl+S in the tag editor with unparseable JSON now says so in the message strip instead of doing nothing.
- Two racy Java tests fixed (`GitStatusRegistryTest`, `ExecutionServiceTest`); the editor-buffer suite's git step failed because tar kept the gateway user's ownership ("dubious ownership", exit 128).

**Defects the new live tests found, fixed here**
- "Open in editor" after Save as Named Query never appeared in the workspace's Query tab (the callbacks were only ever passed to a pop-out).
- A result column's resize handle sat under the next header's sort button, so most of it could not be grabbed, and it started from the default width instead of the column's real width.
- The script tree did not refresh after a settings save, so the "Disabled" badge appeared only after a later poll.
- The status bar had lost its stylesheet (a file written empty by mistake): it rendered as stacked lines. It is one 24 px row again, and a check asserts its height and that its items share a line.
- Save and close in the tag editor decided from documents that had not re-rendered yet; Ctrl+S outside an editor read `defaultPrevented` after setting it, so never saved; a repeated Stop could stack and outlive the script's own code; a second production question left the first unanswered; the Tests panel and a named query's test did not ask on a production gateway, and "Continue" had the focus.

**Break-checks, against product code** (each: the product line was changed, the build deployed to the Docker rig, the named check failed, then restored): dialog Escape handler off (shell: "production: Escape refuses…"); Ctrl+B handler off; error auto-clear timer on errors; beforeunload listener off; F2 key dead in the tree model; confirmProduction always true; saveAll without the settings write; Save anyway sending force=false on both bars; Re-run sending no ids; traceback frame click a no-op; column resize direction inverted; Open in editor callback dead; tree refresh after settings removed; named-query Disabled badge off; Show the call sites not switching view. Unit-level: shared production question, repeater guard, repeats after the body returned, the repeated Stop, tree F2, status bar totals, notice timer.

**Review 2 (07bd9a7):** `docs/images/editor.png` recaptured at the current UI. The Docker rig now creates a database audit profile and `validate_flows.py` reads the `script-ide-write` row of a UI script save back from `audit_events` (break-check: `HandlerSupport.auditChange` returning at once, deployed to the rig; the check failed with 0 rows, then restored). The Stop repeater now checks and sends under the same lock the worker takes when the body returns and in its `finally`, so a repeat cannot reach the next run on that pool thread; `stopsDoNotStackRepeaters` counts repeaters on an observable scheduler instead of sleeping (break-check: guard `if (true)`, failed `expected: 1`, restored). Flow-suite waits: the fixed wait before the reload is gone, the named-query badge check asserts `"enabled": false`, and two timing races (the problems count, the settings untick racing the save's re-read) wait on their own signal.

The tag suite's audit checks now read `audit_events` (the rig's audit profile suppresses the old no-profile log line they matched) and poll for the row, since the profile writes in the background (break-check: `TagRouteHandler.audit` made a no-op; tag-write and tag-create audit checks FAILED, restored).

**Review 2, second pass:** an unused import failed `./gradlew clean build` under Checkstyle (now clean: 789 Java tests, 1200 Vitest). Saving a script's settings put back the form as it was when the save started, so a setting changed while the save finished was undone and not shown unsaved (the Workspace now keeps the live form and moves only its baseline; the timer-badge check in `validate_flows.py` caught it and was left as it was). `run_live.py <suite>` now maps short names, always runs `deploy_gate` first and stops on an unknown name; Playwright is pinned in `scripts/testing/requirements.txt`. The flow suite types into the callee's editor by its label, reports a step that throws as a failed check instead of ending, and ran twice on one gateway. The start page says runs are audited when the gateway has an audit profile. The settings save race behind the timer-badge failure was wider than the snapshot: a second Ctrl+S while a settings save was on the wire sent the old signature (a conflict) and the conflict recovery put the gateway's values back over the form. Settings saves now run one at a time and the second judges the form against the moved baseline; new check "a settings save started while another is on the wire waits for it…" (break: the pre-fix build deployed to the rig, check FAILED with the box ticked and the file `enabled: true`; the fixed build passes it, and the whole suite passed twice on one gateway). The terminal prompt check now waits for the page to draw the prompt. The shell suite's Pull check failed on two repeat runs and not on a quiet gateway; I could not reproduce it in six further runs, so its wait is 30 s (was 10) and its detail now records the button count and notices, to show the cause if it comes back.

The call-sites bar check fails now and then, on first runs and on re-runs alike: review 3 saw it pass on both first runs and fail on 2 of 10 re-runs, after this entry had said it failed only on a gateway's first run. The cause was not found in that pass; the "Review 3" paragraph below gives the cause and the fix.

**Review 3 (cdf272a):** a second Ctrl+S while a script save was on the wire sent the signature from before it, and the gateway refused it as a conflict the user had not caused (the dialog offered to reload "theirs", their own save). Body saves now queue per document, and a landed save moves the document's signature at once, so the second one waits and then sends the right one; new flows check "a second Ctrl+S while the first is on the wire…" (break: the cdf272a build on the rig, one 409 and the conflict dialog; the fix passes). The call-sites flake (finding 2) was the save judging "does not parse" on diagnostics for an earlier text: they trail each keystroke by a round trip, so a Ctrl+S straight after typing raised the does-not-parse bar over valid code, or let broken code past it. A save now waits for the verdict on the text it saves (up to 10 s, then the last known one); two new flows checks hold the diagnostics 1.5 s to make that window certain (break: the cdf272a build fails both), and the call-sites wait is back to 20 s with no retry. The whole flows suite then passed 10 of 10 back-to-back runs on one gateway, where review 3 saw 3 of 12 fail. A settings save refused because another tab saved first now says the tab's own change was not kept, as the form shows the gateway's values again (new check, break: cdf272a fails it). The live suite can run as a release run on the signed file (`SI_SIGNED_MODL`, `live-release` in docs/TESTING.md): no unsigned flag, a non-root gateway, and the module installed through `data/modules.json` with its `certFingerprint`, not the commissioning page. That route was proven with a throwaway self-signed certificate, not the shared one: the full release run passed on a module signed with it. Three inventory rows that were uncovered now have live checks: the audit rows of a rename, delete, named query write, Web Dev settings write and import are read back from `audit_events` (flows), and the two MySQL-only Query Browser rows run on a throwaway MySQL that the rig now starts, with a second datasource carrying `allowMultiQueries=true` (`validate_query_browser_mysql.py`). On MySQL an open transaction is rolled back silently, as `rollBackIfOpen` documents; the check asks the server that none is left open. Break: a build with the audit call made a no-op and the defensive `ROLLBACK` removed fails all five audit checks and the MySQL rollback check (one transaction left open), and nothing else in those suites.

**Review 4 (f48f0c7):** two ordinary sequences let another user's save be overwritten with no conflict, both older than 2.1.0. (1) A save's answer re-read the resource for its signature after the push; if someone else's write landed in between, the answer carried their signature and the next save passed `If-Match` over them. The script body and settings routes now hand back a signature only while the resource still holds what the request wrote, so that next save is refused and shows the conflict. (2) After a refused settings save the tab took the gateway's signature but kept its old body; it now re-reads the body too, and a tab with no unsaved edits takes the gateway's text while one with unsaved edits keeps its old signature. Each has a two-session flows check (a second session, logged in on its own, writes inside the window a 3 s project Update script holds open, or changes the body before the settings save); with both fixes reverted both checks fail, the other user's text replaced and no dialog, and nothing else does. A save waiting for its parse verdict now shows "Checking that … parses before saving…", does not wait while the language server is disconnected, and if no verdict comes says the file was saved without a parse check. The flows suite clears the ShellFlow named query's audit rows too; the rig removes its scratch folder; the comment above `describe()` is back in place. Left as they are: a queued save writes the buffer as it is when its turn comes, including text typed after its Ctrl+S, as most editors do (now in docs/INTERNALS.md, "Saving"); Java sources and tests are now compiled and run as UTF-8, but the POSIX-locale failure review 4 saw did not reproduce here with or without that setting; 2.0.2 to 2.0.8 were not tagged and have no GitHub release (the last released version before 2.1.0 is 2.0.1, which is what the README gate compares against), and this pass does not tag.

**Review 5 (64689ad):** a save of a script and its settings together that hits the same race (its body lands, and the answer carries no signature because another user's save reached the gateway meanwhile) still does not send the settings, and now says so: "Saved …, but not its settings: the script changed on the gateway while it was saving, so the settings were not saved." The two parse-check notices and this one each have a flows check (the verdict held 1.5 s, then 13 s past the save's 10 s wait; a second session writing inside the Update script's 3 s window); each break (that notice removed, its own build) fails only its own check, 27 of 28. Unsigned `clean build`: 789 Java tests (4 skipped), Vitest 1204 passed (2 skipped). The full live suite on `inductiveautomation/ignition:8.3.10` passed twice from fresh gateways: 17 of 17, 1011 checks, 0 failed, the same check names both times. The README screenshots were retaken at the new UI commit.

**GAS-456 (old review, two findings):** `:gateway:test` no longer comes near "Java heap space": the zip-bomb test held twenty separate 7 MB arrays where one shared array gives the same archive, and the test worker's peak old generation fell from 297-411 MB to 52-161 MB of Gradle's 512 MB default (five runs each; the live set after a full GC is ~50 MB, so there was no leak). `GitProbeTest`'s two-files-one-mark test moves its same-length rewrites' mtimes on, as `GitStatusRegistryTest` does (it failed once in ~36 runs, racy git). The npm install finding was already fixed: `:web:npmInstall` runs `npm ci` with `package.json` and `package-lock.json` as inputs, and a lockfile-only change re-ran it and installed the lockfile's Vite and TypeScript.

**Release branch (2.1.0, both files):** GAS-455, GAS-456 and GAS-459 merged with no change beyond what they held. Unsigned `./gradlew clean build`: 790 Java tests (4 skipped), Vitest 1204 passed (2 skipped); `./gradlew build -Ptarget2027` the same Vitest count (the Java test task was up to date: same code). The full live suite passed once on `inductiveautomation/ignition:8.3.10` with `WebIDE-2.1.0.unsigned.modl` and once on `inductiveautomation/ignition:2027.2.0-beta4` with `WebIDE-2.1.0-ignition2027.unsigned.modl`: 17 of 17 each, 1011 checks, 0 failed, the same check names. `docker_rig.py refuse` passed both ways: 8.3.10 logged that the 2027 file requires 2027.2.0 and 2027.2.0-beta4 that the 8.3 file requires 8.3.0, and `/data/scriptide/` answered 404 on each. The signed runs (`live-release`, `live-release-2027`) have not run: they need the release keystore.

**Still not done:** folder rename for script packages; the missing live check of a Stop landing in the flush on every shape; a release run on the shared signing certificate.

## [2.0.8] — 2026-12-12

2.0.2 to 2.0.8 were built and tested but not tagged or released; 2.1.0 follows 2.0.1 on the releases page.

- **Console and tests:** a Stop that lands in the first few milliseconds of a run no longer leaves its pool thread cancelling every later run. The run builds its private interpreter state before the script starts, and on a thread's first run that imports `encodings` and `codecs`; a Stop on those frames left the thread's frame pointing at the dead import with the stop trace attached, and the run took its restore point after that, so it restored the dead frame every time. The restore point is now taken before any Jython runs, and the setup is inside the same try as the script. 2.0.7 moved the restore after the flush, which was not where the Stop landed.

## [2.0.7] — 2026-12-12

- **Console and tests:** a Stop that lands while a run is finishing no longer leaves its pool thread cancelling every later run. The flush that runs after a script is Jython too; a Stop on it left a dead frame carrying the stop trace as the thread's frame, because the thread's frame state was restored before the flush instead of after. Every later run on that thread came back cancelled with no output (run history showed a failed `print`, the Tests panel "The test run was stopped before it finished"). Four threads, so a few such Stops took the whole pool.
- **Test:** `live-console` sends a Stop at a random few ms after each of 30 runs start and checks that 4 plain runs after each still print.

## [2.0.6] — 2026-12-11

- **Web Dev:** saving an endpoint's settings refreshes the script tree. The settings write changes the resource's signature, and the tree kept the old one, so deleting the endpoint afterwards was refused with a 409 ("changed on the gateway") and the endpoint kept being served.

## [2.0.4] — 2026-12-11

Fixes found by the Named Queries, Web Dev and workbench live suites.

- **Web Dev:** saving an endpoint's settings now writes `"resource-type": "python-resource"` into `config.json` when the file has none. An endpoint made in this IDE had no `config.json`, and the settings dialog wrote one without a resource type, so the gateway answered every call with 500 "Unknown resource factory" however it was configured.
- **Named queries:** the discard-override dialog and tooltip name the project the query returns to. The gateway lists the open project as `owner` of an override, so they said it was inherited from itself; the listing now carries `inheritedFrom`.
- **Test:** `live-named-queries`, `live-web-dev` and `live-workbench` cover the named-query tree and editor, the Web Dev tree and settings, the layout, activity bar and resize dividers, Query Browser Run, Stop and history, Problems, resource zip import and export, and the Home tile behind Chrome's real pop-up blocker.

## [2.0.3] — 2026-12-11

Fixes found by the live suites on a rig.

- **Home tile:** the launcher opens the IDE once per click, never redirects the Gateway tab after a tab opened, and goes back to the page it came from instead of leaving the blank `/app/script-ide` route showing. If the browser blocks the tab, the Gateway tab stays put and shows an "Open Web IDE" link (`target=_blank`) rather than being replaced.
- **Tags:** an Abort import of JSON whose top-level tags already exist now answers `ok:false` with an "Aborted: 'x' already exists" entry per name; before, the platform's silent skip read as success. XML imports are not checked.
- **Tag tree:** selected-row value and quality text uses the primary text colour, so it keeps 4.5:1 on the accent wash; `newsprint-night` uses a 20% wash instead of 30%.
- **Test:** `deploy_gate.py` clicks the real Home tile (TILE) and covers a refused pop-up (TILE-BLOCKED); `validate_tag_editor.py` no longer flags padded inputs as scroll bars and waits for the new tab and the Reset value.

## [2.0.2] — 2026-12-11

Build and test fixes. No change in behaviour of the shipped module.

- **Build:** `:web:npmInstall` now runs `npm ci` and re-runs when `package.json` or `package-lock.json` change, instead of only when `node_modules` was missing, so a bumped pin no longer leaves the bundle and Vitest on the old Vite and TypeScript. Its inputs are the two files, not a tree walk over `node_modules`.
- **Test:** `ModuleJarPackagingTest`, the guard against Jython, Jetty, the servlet API and SLF4J being packaged, no longer skips when there is no `.modl`. It runs as `:gateway:verifyPackaging`, which builds the `.modl` first and is part of `check`; `:gateway:test` excludes it.
- **Lint:** Checkstyle failures now fail the build (`isIgnoreFailures = false`, `maxWarnings = 0`; the config reports at warning severity, which never failed a build alone). Four existing violations in tests fixed.
- **Docs:** `docs/TESTING.md` lists every action with the test that covers it, and which have none.

## [2.0.1] — 2026-11-25

Dependencies upgraded to latest stable. No change in behaviour.

- **Build:** Gradle wrapper 8.10.2 → 9.9.2 (`io.ia.sdk.modl` stays 0.5.0, the latest); SpotBugs plugin 6.4.8 → 6.5.13; OWASP dependency-check plugin 12.2.0 → 13.0.0; Checkstyle 10.26.1 → 14.4.0, which needs Java 21, so only the Checkstyle tasks run on a 21 toolchain and compilation stays on 17; JaCoCo 0.8.11 → 0.8.16.
- **Shipped:** JGit 6.10.1.202505221210-r → 7.8.1.202611041320-r; Gson 2.14.0 → 2.15.0 (error_prone_annotations 2.48.0 → 2.50.0 with it).
- **Test:** Mockito 5.23.0 → 5.24.0; slf4j-simple 2.0.12 → 2.0.20, now on its own version line since it is test-only — the compileOnly `slf4j-api` stays on the platform's 2.0.12.
- **Web:** Vite 6 → 8, @vitejs/plugin-react 4 → 6, TypeScript 5.9 → 7.0, jsdom 26 → 31, @testing-library/jest-dom 6 → 8, @testing-library/dom 10.4.2 declared (peer of @testing-library/react 16), @types/node 26.6, CodeMirror and Lezer minor/patch updates. React stays on 18.3.1.
- `tsconfig.app.json` now includes `vite/client` types: TypeScript 7 checks side-effect imports, so every `.css` import needed a declaration.
- SpotBugs 4.10 flagged the drain loop in `DockerExec.runDetachedControlExec` (unchecked `read(byte[])`); it now drains with `transferTo(OutputStream.nullOutputStream())`.

## [2.0.0] — 2026-10-16

Tags are now edited the way the Designer edits them, and the console and Query Browser get the whole editor area.

- **Tag editor.**
  - A Tags view in the left side bar lists providers, folders, UDT definitions (under Data Types) and UDT instances, with live value and quality inline.
  - Right-click for New (memory, OPC, expression, query, reference and derived tags, folder, UDT definition, UDT instance), Rename, Duplicate, Copy, Cut, Paste, Delete, Copy Path, Export, Import and Write Value.
  - Keyboard: F2, Delete, Ctrl+C/X/V and Ctrl+D. Multi-select with Ctrl and Shift.
  - Drag a tag onto a folder to move it; hold Ctrl to copy.
- **Tag tabs.**
  - Clicking a tag opens it as an editor tab with a Properties form and a JSON tab.
  - The form's sections follow the Designer: Basic, Value, Numeric, Metadata, Security, Scripting, Alarms, History, Parameters. The fields shown follow the tag's value source.
  - Inherited values (UDT members) are shown in italic under a greyed label. Editing one overrides it, and Reset removes the override.
  - There are editors for alarm lists, history settings, event scripts and UDT parameters.
  - Ctrl+S saves. A tag changed on the gateway since it was opened raises the conflict dialog.
- **Import and export.** JSON, or XML exactly as the Designer writes it. Designer 8.x XML imports with nesting, UDTs, alarms and parameters intact; pre-8 XML lands under the chosen folder.
- **Script Console and Query** open as tabs in the editor area, in either split pane, and keep their state across tab switches. "New browser tab" is still on the tab strip. Problems, Terminal and Tests stay in the bottom panel.
- The Outline hides when the active tab is not a script.
- **Breaking:** the bottom-panel Tags tab from 1.30.7 is gone, replaced by the Tags view and tag tabs. The console and Query Browser are no longer bottom-panel tabs.
- **Fixed:**
  - A stray vertical scroll bar beside Split whenever a tab was open.
  - The conflict dialog said "script" for every kind of tab.
  - A single query result grid now uses the Query tab's full height instead of a 320px window.
  - CSS, JavaScript, JSON and SQL syntax checks no longer report an error on valid code when the editor's background parse hasn't reached the end of the file (seen on a busy machine).
  - Every embedded code editor (console, Query, tag JSON, event scripts) showed CodeMirror's own near-invisible dark dotted focus ring inside the real one. That ring is off now, and the tag JSON view and event-script editors get the accent focus ring the console and Query editor already had.

## [1.30.7] — 2026-10-15

- Tag Browser, in the bottom panel beside Query: a lazy tree of providers and folders with live value and quality (polled every 5 s for expanded folders only, and not at all while the tab is hidden), write, get configuration as JSON, create from configuration JSON with a collision policy, and delete with confirmation. Administrator only on every route; writes, creates and deletes need execution enabled and are audited.

## [1.29.1] — 2026-09-30

- The Query Browser's table tree has a refresh button, and reloads itself after a run that returns an update count (`CREATE`, `ALTER`, `DROP`, …), so a table made in the browser shows straight away instead of after the gateway's five-minute schema cache.

## [1.29.0] — 2026-09-29

Query Browser additions:

- The tree is schema-qualified: each table carries its own schema and JDBC type, and a table outside the datasource's default schema shows and inserts as `schema.table`, quoted only where the identifier actually needs it (a reserved character, a leading digit, a case the database would fold, or a name that is a reserved keyword in that dialect). Grouped under a schema heading when a datasource has several; a flat list otherwise, as before. Two same-named tables in different schemas each get their own row and columns.
- The SQL editor completes table and column names from the loaded schema, in the connection's own dialect (PostgreSQL, MySQL/MariaDB or SQL Server), via `@codemirror/lang-sql`'s schema completion, which quotes an inserted name itself. Columns for a table you type or qualify by hand load lazily, the same way expanding it in the tree does. Completion never blocks typing.
- **Save as Named Query**: a toolbar button opens a dialog for the target path, query type and datasource (preselected), and creates the query — sql and settings together, in one write — through the existing named-query write path, refusing a path that already exists as a query or a folder, or that would overlap one (a query cannot also be a folder, in either direction). In the main workspace it refreshes the Named Queries tree and offers to open the new query; in a pop-out it just confirms.
- Results: click a column header to sort (ascending, then descending, then off) — numeric or text is decided per column from its declared type, never guessed per cell, and a numeric column compares a value sent as a string (for bigint/decimal precision) exactly, without rounding through a float; nulls sort last. A per-result filter box narrows rows by substring and reports "n of m rows"; columns are drag-resizable; a roving tabindex moves between cells with the arrow keys, and Enter (or a click) opens a focus-trapped cell viewer showing the full value, pretty-printed if it is JSON, with a note when the server's 16 KB per-cell limit truncated it.
- Auto-refresh: Off/5/10/30/60 s, reruns the last executed SQL on its datasource (never the current buffer), sending a best-effort read-only hint to the driver, and only while that last run returned at least one result, none of it truncated, and every result was a result set — an update/DDL result, an empty or truncated run, or a failure turns it off with a visible reason (a "too many queries running" reply is treated as transient and left running). Never overlaps a running query, pauses while the tab is hidden, and stops on a datasource change, a manual run of different SQL, or Stop. A refresh run sends `recordHistory:false`; it is still audited, just not added to the per-user history list.
- Export CSV downloads the current (sorted, filtered) result as RFC 4180 — comma/quote/newline fields quoted, embedded quotes doubled, CRLF lines, a UTF-8 BOM — named `<datasource>-<yyyyMMdd-HHmm>.csv`, and says when the export only holds a capped result's returned rows. Copy as TSV follows the same sort and filter. Both prefix a cell that opens with `=`, `+`, `-`, `@`, a tab or a carriage return with `'`, unless the whole value is a plain number, so a spreadsheet never reads a cell as a formula.
- A "Clear SQL" button empties the editor as an ordinary edit — Ctrl+Z undoes it — and forgets the autosaved buffer; every keystroke still saves immediately, so a reload right after typing keeps it.
- Ctrl+Shift+Enter (and a toolbar button) runs only the statement containing the cursor, split per the connection's own dialect: `;` everywhere, plus PostgreSQL's `E'...'` backslash escapes, `$tag$...$tag$` strings and nesting `/* */` comments, MySQL/MariaDB's `\`-escaped strings and `#` line comments, and SQL Server's `GO` batch separator. A cursor right after the `;` it just typed (before the next line) still runs the statement just finished; a cursor on a blank line between statements runs nothing; a buffer ending inside an unterminated string or comment refuses rather than guess. Ctrl+Enter is unchanged.

Script Console:

- Its own project picker, independent of the workspace's — like the Query Browser's own datasource. Starts on the workspace's current project (or a pop-out's `?project=`), remembers the last choice, and from then on every Run, Reset, Export and traceback link acts on whatever the picker is set to; switching the workspace's own project no longer remounts the console or drops its buffer. Each run's own header now names the project it ran in, since a scrollback can span more than one.
- The script survives a reload, a sign-out, a closed pop-out or a project switch — one shared draft per browser, saved on every keystroke, not per project. A "Clear script" button resets it to the starter text (Ctrl+Z undoes it) and forgets the saved draft.

Script Console changes:

- The console has its own Project picker in its toolbar, independent of the IDE's own project switcher — the same shape as the Query Browser's datasource picker. Run, Reset, Export and a traceback link all act on whichever project is selected there. Starts on the workspace's current project (or `?project=` in a pop-out) and remembers the last choice; a remembered project no longer on the gateway falls back to that starting project instead. Switching the IDE's own project no longer remounts the console or clears its picker.
- The console's autosave buffer is one shared draft, not one per project — matching the Query Browser's own SQL buffer, which was never per-project either. "Clear script" resets it to the starter text and forgets the saved draft; Ctrl+Z undoes the clear, since it is an ordinary CodeMirror edit.

## [1.28.1] — 2026-09-29

- A popped-out console or Query Browser says which it is: the browser tab reads "Script Console · <project> — Web IDE" or "Database Query Browser · <datasource> — Web IDE", and the header shows the same next to the version. The main IDE tab carries the project name.

## [1.28.0] — 2026-09-29

The module is renamed **Web IDE** (was Script IDE):

- Its name in Config › Modules, the release file (`WebIDE-<version>.modl`, was `ScriptIDE-…`), the repo (`Gaskony-Ignition/module-web-ide`), the portal entry, and the docs.
- The module ID stays `com.gaskony.scriptide`, so an installed Script IDE upgrades in place and keeps its history, settings and policy file. The audit trail's originating system and action (`ScriptIDE`, `script-ide-execute`) are unchanged too, so existing audit queries keep matching.

## [1.27.5] — 2026-09-29

Query Browser fixes found testing MySQL 9.7 through Ignition's bundled MariaDB driver:

- The run's time limit is enforced by the module, not only by the driver's `setQueryTimeout`: a watchdog cancels the statement at the deadline. The MariaDB driver against a MySQL server ignored the timeout, and a 65 s query under a 60 s limit ran to the end. A timeout is now reported as `TimedOut`, not as a driver error.
- A run that was stopped is reported as Stopped even when the driver returns normally (MySQL's `SLEEP()` does when killed); it came back as a success before.
- A timestamp with no zone in its type (PostgreSQL `timestamp`, MySQL `DATETIME`/`TIMESTAMP`, SQL Server `DATETIME2`) renders as wall-clock time with no `Z`, whichever driver returns it. Zoned types (`timestamptz`, `DATETIMEOFFSET`) are unchanged.

## [1.27.4] — 2026-09-29

- Loading the schema tree no longer leaves a 30-second network timeout on the pooled connection it borrowed. Left there, the next query over 30 s on that connection — the historian's, a named query's, the Query Browser's — failed with a link failure. Introduced in 1.27.0; no earlier release has it.

## [1.27.3] — 2026-09-29

Query Browser fixes found testing against SQL Server 2025 with mssql-jdbc:

- A `USE otherdb` no longer sticks to the pooled connection: the connection is put back in the database it was borrowed in after every run. Before this, 8 of 8 later borrows on SQL Server landed in `master`, where the historian or a named query would have run next. `SET` options and temp tables still persist.
- SQL Server's `sys` and `INFORMATION_SCHEMA` views are left out of the schema tree (they were 499 of its 500 entries).
- A `DATETIMEOFFSET` renders as ISO-8601 (`2026-09-29T13:45:30.250+10:00`) instead of the driver's own format.

## [1.27.2] — 2026-09-29

Query Browser fixes found testing against MySQL 9.7 with Connector/J:

- A `TIME` column keeps its fractions of a second (`13:45:30.500` rendered as `13:45:30`).
- The schema tree lists only the connected database's tables and columns, not every database the user can see.

## [1.27.1] — 2026-09-29

- The gateway nav link, launch page, browser tab title and in-app wording now say "Web IDE". The module's name in Config › Modules, its ID and the repo are unchanged.

## [1.27.0] — 2026-09-28

feat: Database Query Browser — ad hoc SQL against any configured datasource.

- A new bottom-panel tab beside the Script Console: a schema tree (tables, views, lazily-loaded columns with their types, a filter box), a SQL editor, and a results area, with the same pop-out-to-a-new-tab action as the console.
- Runs plain JDBC directly — `Statement.execute` plus `getMoreResults()`/`getUpdateCount()` — so a `SELECT`, an `UPDATE`, a DDL statement or a `;`-separated batch all come back correctly with no keyword sniffing. Multiple results render as one section each.
- Stop cancels a running statement (`Statement.cancel()`) by a run id the browser generates itself, since the request is synchronous and a server-minted id would arrive too late to click.
- Gated exactly like a console run: Administrator, CSRF-checked, `ExecPolicy.executionEnabled()` re-checked live, and audited (hash, not source) before execution.
- Row cap is server-side (default 1000, hard ceiling 10000) via `Statement.setMaxRows`, so a large result is capped without ever being fully materialised; the client is told when it was truncated.
- Per-user query history, kept across restarts like console runs but in its own store — a query keeps its datasource and a row/affected summary rather than captured output.
- Results copy as TSV; a SQL error renders through the same traceback component a failed console run or named-query test uses.
- Bounded four ways, independent of the row cap: a cell's text past 16 KB is truncated with a visible marker (a CLOB is read via a bounded `getSubString`, never in full; a BLOB is only ever sized, never read; an SQL `ARRAY` is previewed, not materialised); a whole run's cell text stops at a 32 MB budget; no run returns more than 50 separate results — any of the three stops the run early and says `resultsTruncated` in the response rather than silently handing back less than it looks like.
- A `Long`/`BigInteger` outside JavaScript's safe-integer range, and a `BigDecimal` a `double` cannot hold exactly, are sent as strings rather than JSON numbers — otherwise the wire bytes are exact but the browser's own `JSON.parse` silently rounds them. A non-finite `double`/`float` (`NaN`, `Infinity`) is sent as a string too, since JSON itself has no token for either. Numeric columns still read right-aligned in the grid either way.
- Concurrent runs on this gateway are capped at `ExecPolicy.maxConcurrent()` (a 409 past the limit); a run also has an overall wall-clock deadline, not only a per-statement one, so a batch of many quick statements cannot add up to an unbounded total.
- A statement that leaves a transaction open is rolled back before the connection returns to Ignition's shared pool, and the response says so (`rolledBackTransaction`). Session settings a statement changes (`SET`, a temp table) are NOT rolled back — they persist on the pooled connection for whoever borrows it next, the same as running the same SQL by any other means against that pool.
- Multiple `;`-separated statements in one run work only as far as the JDBC driver allows: PostgreSQL's simple query protocol accepts a batch, MySQL needs `allowMultiQueries` on the datasource's connection URL, and Oracle rejects a trailing `;` outright. This module does not special-case any driver — whatever it accepts is forwarded, whatever it refuses comes back as an ordinary SQL error.
- Dates: `java.sql.Date` renders as a plain `yyyy-MM-dd` (no invented time-of-day, no UTC shift near midnight); `java.sql.Time` as `HH:mm:ss[.fff]`; `java.sql.Timestamp` keeps its sub-millisecond precision rather than being rounded to whole milliseconds.

## [1.26.1] — 2026-09-25

fix: WCAG 2.1 AA across the IDE chrome.

- The code editor and Script Console now name themselves to assistive tech, and Escape reliably drops focus out of them so Tab is never trapped — the README says which key.
- A real focus ring on the pane-resize divider and on five inputs that were missing one.
- The tab strip no longer claims to be an ARIA tablist it never behaved like; it is a labelled group instead, with the open tab marked by `aria-current`.
- Quick Open's result columns read at 3:1 on the highlighted row; raised to pass. Its list now has a name of its own.
- The import file picker and the file tree's git-status badge are readable by assistive tech; the outline panel's smallest text was under 11px.

## [1.26.0] — 2026-09-23

fix: console output no longer lost after the first use of a library module; runs fold.

- Fixed: on the first run after a project library was (re)built, everything printed after the first use of a library module went to the gateway log instead of the console. Ignition loads the module on first attribute access and leaves the thread on the platform's system state; each project's platform `sys.stdout`/`sys.stderr` is now wrapped once with a per-thread switch that sends a Script IDE run's writes to its own output and every other thread's to the original stream, unchanged. The originals are restored on module shutdown.
- Each console run is now a block whose `run N · time` header folds and unfolds its output — a button with `aria-expanded`, operable from the keyboard, expanded by default. Export still writes every run in full.

## [1.25.0] — 2026-09-07

feat: git status in the tree — which resources differ from the last commit.

- Read-only: shows changes since the last commit, never stages, commits or touches remotes.
- Reads `.git` with JGit in pure Java, since the rig has no `git` binary.
- A deleted resource's mark rolls up to the nearest surviving tree node; folders carry the worst mark below them.
- An unresolvable HEAD is reported rather than rendering every tracked file as untracked.
- Polls only for projects an IDE client has open, at a 10s interval.

## [1.24.0] — 2026-09-07

feat: templates, autosave and crash recovery, console export and timestamps.

- Autosave keeps every unsaved buffer in the browser and offers it back after a reload; restore loads over the gateway's current copy and never writes on its own.
- Six "New from…" templates for a new library script, each compiled against the live gateway's Jython before shipping.
- Console Export saves the output as a timestamped, ANSI-stripped text file.
- Console Times toggle, remembered per viewer, rendered outside the `<pre>` so copying the output never includes it.
- Fixed: a stale `web-<version>.jar` left in `build/moduleContent` failed `zipModule` with a multi-version library error; a clean build clears it.

## [1.23.0] — 2026-09-07

feat: presence — who else has this file open, and where they are working from.

- Other open IDE tabs are reported over the socket; a registry pushes changes to every client.
- Designer sessions are read from the platform's internal event bus (not SDK-stable; falls back to session-level presence if it stops matching).
- A warning, never a lock — `If-Match` is what prevents a lost update.
- Shown as a bar above the editor, a badge on the tab, and `GET /api/presence`.
- Run history is now searchable over source and output, and records duration.
- Fixed: two redundant null checks SpotBugs flagged on non-null SDK return values.

## [1.22.0] — 2026-09-07

feat: snippets, organise imports, live tag and schema completion, style lints, and colour in the console.

- Eighteen snippets with tab-stops in the completion popup.
- Organise imports: sorts, de-duplicates, removes unused; loaded as an ordinary undoable edit.
- Suggested imports for an undefined name, from the project's own modules first.
- Live tag-path completion inside a string literal, and table/column completion inside SQL-like strings.
- Seven AST-based style checks as warnings, built to zero false positives.
- `cprint`/`jsonPrint` and ANSI colour rendering in the console.
- Fixed: a `# -*- coding: utf-8 -*-` header broke the parse, the outline, go-to-definition and test discovery; the declaration is now neutralised without shifting any line or column.
- Fixed: the `tagchange` snippet named a non-existent `event.getTagPath()`.
- Fixed: a console ANSI reset left bold text coloured.

## [1.21.0] — 2026-09-07

feat: a Jython test framework — decorators, assertions, mocks, and a namespace per run.

- `@test`, `@skip`, `@cases`, `@beforeAll`/`@afterAll`/`@beforeEach`/`@afterEach`, `@timeout` (a budget, not an interrupt).
- Twelve assertions, each naming what it wanted and what it got.
- `mockTags`/`mockQuery` answer from a dict and record writes/calls; an unmocked read or query raises rather than returning `None`.
- A `skip` outcome, and re-run-failed-only.
- Each selected test module's source runs in a namespace private to the run, because importing returns the gateway's shared module object — a mock there would leak to every other user's scripts.
- `scriptide` (the test helper module) exists only during a run and is not importable outside one.

## [1.20.0] — 2026-09-07

feat: export and import code, in the Designer's own format.

- Right-click a script or package → Export, producing a Designer-compatible resource zip.
- Import lists the archive's contents, flags which resources already exist, and writes one push per resource.
- Every limit (traversal, per-entry/per-archive/total size, entry count, resource-type allowlist) is checked against the decompressed stream.
- Fixed: the first implementation built entry paths from `ResourcePath.getPath()`, which drops the module and type and makes the zip unimportable anywhere.
- `lastModification` is never carried across from the exporting gateway.

## [1.19.0] — 2026-09-07

fix: output written after an import was going to the gateway's console, not yours — plus a resizable, orientable console.

- Fixed: importing a project-library module moves the thread onto the platform's `PySystemState` and never restores it, so `print` and `sys.stdout.write` leaked to the gateway's own console from the first such import onward. Fixed with a private builtins table per run, restored in a `finally`.
- Console editor/output split is now a draggable divider, rows or columns, remembered as a proportional share.
- Fixed: the popped-out console showed a teal corner from the page glow leaking through unpadded chrome.
- Fixed: a document's own save briefly looked like somebody else's edit on the stale/pull UI; fixed by tracking in-flight saves and re-reading the tree before clearing that state.

## [1.18.0] — 2026-09-07

refactor: the compare-two-gateways feature is removed, and the split button is one you can see.

- Removed: the Compare view, `RemotePanel`, `RemoteGateways`, `RemoteClient`, `RemoteRouteHandler`, the `/api/remote/*` and `/api/scripts/digest` routes, the peer-or-session auth path, and the disposable second-gateway test rig.
- The test runner is unaffected.
- Split button now carries a label (`Split` / `Move left` / `Move right`) instead of a glyph alone.

## [1.17.0] — 2026-09-06

feat: two gateways side by side, and a Jython test runner.

- Compare view: pick a configured peer, see which bodies differ, open a differing one read-only beside your own. Read-only by construction — the client has no write path to a peer.
- Peers are named in `policy.properties`, never a client-supplied URL, to avoid a server-side request forgery primitive.
- A shared-secret token (`X-ScriptIDE-Remote-Token`) gates the peer-read surface; off unless configured, read-only, rejected under 24 characters.
- Test runner: discovers and runs Jython tests on the gateway, reporting pass/fail/error/elapsed/traceback/output; discovery is narrow by module-name convention.
- The decision to stay internal-only is recorded rather than assumed.
- Fixed: the peer gate originally covered the digest route only, leaving body reads open; a remote buffer could offer to overwrite the peer's file; the compare gesture could park the wrong pane.
- `scripts/testing/capture_readme_shots.py` retakes the README screenshots against whatever is deployed.
- A disposable second gateway (`dockers/peer.sh`) proves the Compare feature across two real machines and is destroyed after each run.

## [1.16.1] — 2026-09-06

feat: search that covers what the IDE actually edits, guards on the way out, and outstanding review items.

- Search, references and replace now cover gateway event scripts, Web Dev handlers/pages and named-query SQL, not just library scripts.
- A save that fails to parse asks once before writing.
- Rename a script, with call sites offered as a confirmed project-wide replace.
- Compare an override against its inherited parent chain, read-only.
- An "unused" report for top-level functions and classes nothing else names.
- Impact-before-save: a save removing or re-declaring a function lists its call sites first.
- Run history now survives a gateway restart, storing source and output per user.
- Tag change event scripts are fully editable (`paths`, `changeTypes`, `enabled`).
- The Administrator-role name is a policy key, not a hardcoded literal.
- Gateway event scripts show which are failing in the Problems panel (the SDK exposes no last-run/next-run data to build more on).
- Not done: two gateways side by side and a Jython test runner (shipped next release); internal/public status and a second-gateway proof are decisions, not code.

## [1.15.3] — 2026-09-05

feat: local save history, deprecation diagnostics, scope-aware checks, project-wide replace, and runtime errors in Problems.

- Local history: every save kept per user, including the pre-edit version, bounded and pruned; restore loads the buffer and never writes directly.
- Deprecated API calls now surface as a diagnostic, not just a hover note.
- Scope-aware checks flag `system.gui`/`system.nav` calls in contexts where the platform does not support them.
- Project-wide literal replace, written through the ordinary per-file save route.
- Problems panel gains a second list: runtime errors the gateway has actually logged, grouped by message.
- Fixed: local history was filed under the wrong data key; three new routes shipped with a hardcoded `/api/...` path instead of going through `apiUrl`; two new CSS classes collided with selectors the live suites count on.

## [1.14.4] — 2026-09-05

feat: diagnostics for every language the IDE opens, and the terminal keystroke bug root-caused.

- CSS, JavaScript, JSON, SQL and HTML documents now get error signalling, not just Python.
- Gateway write access is granted on the platform's `SESSION_WRITE` or the Administrator role, as a union.
- `terminal.docker` stays on by default.
- Terminal keyboard input, earlier marked "not root-caused" and removed from the suite, is confirmed working and restored — the earlier investigation never checked the socket itself.

## [1.13.0] — 2026-09-04

feat: undefined-name detection, ruler-to-line alignment, solid tooltips, a dedicated auth-error bar, stale-signature verification, and a collapsed Web Dev tree by default.

- `UnknownNames` reports a name bound nowhere in the module, excluding builtins and platform-injected names; tuned against the estate's own scripts to avoid false positives on script-library roots.
- The error ruler mark is now drawn on the line number itself rather than proportionally down the ruler.
- The hover tooltip uses a solid composited background instead of a glass film.
- A 401 on save now shows a dedicated bar saying the buffer is untouched, with sign-in and retry actions.
- A stale signature is verified once against the real bytes before the pull bar is raised, so a restart-only signature change does not trigger a false "pull" prompt.
- The Web Dev tree ships collapsed and remembers what you expand.

## [1.12.0] — 2026-09-04

fix: the status colours — three themes, not one.

- Three themes painted error/warning/success as a single hex or two near-identical greys.
- `pick_legible` now skips a candidate below a minimum chroma; `border.danger` is preferred over an amber "alarm-high" token for `--error`; status colours that resolved to one another by weight alone are now separated by hue.

## [1.11.0] — 2026-09-04

feat: the themes pass — colour in the grounds, the packs' own rails, and a syntax palette that distinguishes.

- Light theme grounds were nearly achromatic; raised to a visible chroma along each pack's own hue.
- The activity bar now takes a pack's own dark accent colour where the pack has one, instead of discarding it.
- Syntax highlighting separation is now scored on hue, weight and saturation together.
- The Run button's label no longer hardcodes white, which was unreadable on light-accent themes.

## [1.10.0] — 2026-09-04

feat: split editors — two scripts side by side.

- A second editor pane, toggled by a tab-strip button or Ctrl+\; a document moves between panes rather than duplicating.
- Draggable, remembered divider.
- Fixed: a 1px divider between flex children received no pointer events; widened to a 3px grab area, which also fixed the side-bar and panel dividers.

## [1.9.0] — 2026-09-04

feat: Web Dev's static resources — HTML, JavaScript and CSS, edited properly.

- Static (`text-resource`) Web Dev resources now open and save, with content-type-aware highlighting.
- Non-text data-key files (binary, oversized) are listed greyed rather than hidden.
- HTML, JavaScript, CSS and JSON editing surfaces alongside Python and SQL.
- Fixed: a static resource offered to add Python handlers to itself; the Jython language server ran over non-Python documents; only one tab per resource (not per file) tracked staleness.

## [1.8.10] — 2026-09-04

fix: the ruler marks the wrong line, closing a tab throws work away, and pull is missable.

- Ruler marks are now placed from CodeMirror's own layout rather than a line-count arithmetic approximation.
- Closing a dirty tab now asks, with Cancel / Discard / Save-and-close.
- A bar between the tab strip and the buffer now surfaces a pending pull for the active document.
- Escape now dismisses the conflict and close-confirmation dialogs.

## [1.8.7] — 2026-09-03

feat: the Designer's error ruler, with copy-to-clipboard on the mark and on every Problems row.

- An overview ruler beside the editor marks every problem line proportionally to the document, merging co-located problems and distinguishing severity by colour and width.
- Hover shows the parser's message with a Copy button; clicking jumps the caret and opens the Problems panel.
- Fixed: both Copy buttons silently did nothing over HTTP, because the async Clipboard API requires a secure context; replaced with an `execCommand('copy')` fallback that reports whether it actually worked.

## [1.8.5] — 2026-09-03

feat: a favicon, sidebar state that survives a view switch, and pull-from-gateway.

- A favicon, inlined as a data URI so the module works air-gapped.
- Pull from the gateway, per tab and for all at once, with a stale marker and a counted button; detection runs on focus, visibility and a 20s timer, and never replaces a buffer silently.
- Fixed: sidebar trees reset to default on every activity-bar view switch; each tree now keeps its open branches in `sessionStorage`.

## [1.8.4] — 2026-09-03

feat: the themes carry a material, not just a palette.

- Themes are now tiered (glass / soft / hard) by reading translucent-surface tokens from the pack itself, with translucent films, a lit ground gradient, and material-appropriate edge contrast.
- Fixed: native checkboxes and radios rendered in the browser default blue across all ten themes; the contrast sweep could not see alpha-composited surfaces and misjudged the glass pair as illegible.

## [1.7.2] — 2026-09-03

fix: the themes pass shipped geometry nobody could see.

- Radius and spacing clamp ceilings were set below where the packs actually live, collapsing most themes onto identical values; raised to span the packs' real range.
- Chrome bar heights now derive from `--control-height` instead of a hardcoded value in three files.
- `--row-height` now binds tree, palette, problems and outline rows consistently.
- Added a test asserting the ten themes yield enough distinct geometry signatures to catch this class of regression.

## [1.7.1] — 2026-09-03

Superseded within the hour by 1.7.2 — the clamp fix landed, then the row-padding half of the same defect was found.

## [1.7.0] — 2026-09-03

feat: named queries — the SQL and the Python that calls it, in one workspace.

- A Named Queries activity-bar view: folders, create, rename, delete, inherited/override badges.
- A SQL editor sharing the script editor's theme, gutters and byte-fidelity facets.
- Settings, Authoring and Testing tabs matching the Designer's own three concerns.
- Test run executes the draft (not the saved copy) through the prepared-statement route.
- Named queries appear in quick open, ranked with scripts.
- Fixed: a version-1 named query is unreadable by the platform itself; settings saves now repair it to version 2 without erasing the SQL.
- Theme geometry tokens (control/panel/row radius, marker width, row/control height, popup shadow, border colour, activity-bar background) are now taken from the packs, not just colour.

## [1.6.1] — 2026-09-02

fix: the console could not run a function or a class — every script with one raised NameError.

- `PrivateStateRunner` ran locals and globals as two separate dicts, so a function or class body could not see names the module itself had just defined. Fixed by running both in one dict.

## [1.6.0] — 2026-09-02

feat: the IDE navigates a project — go-to-definition, quick open, search, references and problems.

- Go to definition (F12/Ctrl-click) across files, silent on platform calls with no local source.
- Quick open (Ctrl+P), with `#` for project symbols.
- A Search view over project text search.
- Name-based references (Shift+F12), explicitly not type-aware, and labelled as such.
- A Problems panel over every open document's diagnostics.
- Fold gutter on files, go-to-line on Ctrl+G.
- The script tree ships collapsed and no longer lists Web Dev endpoints separately.
- `ETag` is now a quoted entity tag per RFC 9110; `If-Match` parsing is tolerant of `W/` and quoting.
- Fixed: a cross-file jump landed the caret on line 1 because the target CodeMirror view did not exist yet; fixed with a pending-reveal mechanism.

## [1.5.4] — 2026-09-02

feat: the project listing says where inherited scripts come from.

- `GET /api/projects` now carries `parent` and `inheritable` per project.

## [1.5.3] — 2026-09-02

fix: typed input never reached the terminal's shell, and closing it leaked a root shell.

- The hijacked Docker exec socket was wrapped in JDK stream adapters that share a lock between read and write, deadlocking input against the pump thread. Replaced with direct `SocketChannel` reads/writes using separate locks.

## [1.5.2] — 2026-09-02

fix: a terminal opened before its socket did, on a tab nothing else had used.

- `TermClient.open()` now defers its open frame to the transport's next connect event instead of sending on an unopened socket.

## [1.5.1] — 2026-09-02

fix: a stopped script poisoned its executor thread, and the next run on it was cancelled at once.

- `ScriptManager.interrupt` leaves the thread's frame/trace state pointing at a dead frame; `PrivateStateRunner` now snapshots and restores it around every run.

## [1.5.0] — 2026-09-02

fix: a socket that keeps listening, and a shell that actually dies.

- The exec frame handler no longer blocks the socket thread for the duration of a run; `started`/`output`/`finished` now arrive via callbacks, so Stop and every other frame are read promptly.
- Tracebacks are now unpacked from the structured payload instead of relying on client-invented field names.
- Docker exec resize now happens after attach, not before — the earlier order always timed out and silently skipped the resize.
- Closing a terminal now actively ends the shell: ETX/EOT/`exit`, then a root sweep that kills anything tagged with the terminal id, because the Docker Engine API has no "kill this exec".
- Policy switches (execution, terminal) are now read live from file/property/default instead of once at JVM start.
- An empty Project Library package no longer renders as an openable script; clicking an absent singleton event script opens a draft instead of writing a resource on click.
- `HintIndex` completion docs render the type name, not a raw data-class dump.

## [1.4.3] — 2026-09-02

fix: the Docker elevation route was never reachable, and the last terminal line was clipped.

- `SocketChannel.socket()` threw on a Unix-domain channel, making the Docker route report itself absent even when the socket was usable; timeouts now come from a watchdog that closes the channel instead.
- `FitAddon` did not subtract the fitted element's own padding, clipping the last terminal row; padding moved to the wrapper.
- The test rig is back on the stock Ignition image; the custom image and its Dockerfile are removed.

## [1.4.2] — 2026-09-02

feat: chrome sizing, one chrome row, and a Docker route to root.

- `--control-height` token applied across the toolbar's controls, fixing inconsistent heights and a Save button running into the border.
- The inheritance notice moved into the settings strip instead of its own row.
- A Docker-daemon exec route to root, with its own switch (`terminal.docker`) separate from sudo elevation.

## [1.4.1] — 2026-09-01

fix: Script Hint Scope is small, last on the strip, and silent.

- The control is now a small, unlabelled field at the trailing end of the editor header, matching the real Designer's footprint.

## [1.4.0] — 2026-09-01

feat: inherited scripts are read-only, and a root terminal.

- Inherited Project Library scripts are read-only until explicitly overridden, matching the real Designer's behaviour exactly (measured against it).
- The terminal elevates to root via `sudo -n` where the host already allows it; elevation happens inside the pty so the shell stays a process this JVM can signal.
- Script Hint Scope reordered to the Designer's own measured ordering (None · Designer · Gateway · All).

## [1.3.1] — 2026-09-01

Font rendering, measured side by side against VS Code.

- Removed `-webkit-font-smoothing: antialiased`, which is macOS advice and forces greyscale on Linux against the platform default.
- `ui-monospace` moved off the front of the mono font stack; alone it is not monospaced in Chrome on Linux.
- Code is now 14px at 1.4 line height, matching VS Code's split.

## [1.3.0] — 2026-09-01

feat: a terminal on the Gateway, a bottom panel, and Gateway Events measured against the real Designer.

- Terminal: a real shell on a real pseudo-terminal via `script(1)`, gated by Administrator + CSRF + same-origin with its own kill switch.
- A bottom dock panel holding Script Console and Terminal, plus the four VS Code layout glyphs.
- Startup/Shutdown/Update singleton scripts can now be created from the tree.
- Fixed: the two Glass Aurora theme variants were indistinguishable because the resolver fell through to a shared fallback token instead of lifting the pack's own accent.
- Fixed: `[hidden]` did not actually hide elements, because the user-agent rule lost to same-specificity app rules; forced globally.
- Fixed: Gateway Events tree order and singleton rendering did not match the real Designer; corrected against a measured reference.
- Typography: the UI font no longer comes from the theme pack.

## [1.2.0] — 2026-09-01

A VS Code-shaped shell, and Web Dev as a first-class view.

- Fixed: five of ten themes were illegible because neutrals were mapped from Perspective's semantic surface tokens rather than derived from the page colour; all ten now pass at 4.5:1.
- Fixed: a Web Dev endpoint's several tabs shared one language-server document, keyed only by path instead of by data key.
- Activity bar (Scripting / Web Dev / Search / Console), resizable and hideable panels.
- Web Dev as a full view: endpoints, methods, settings dialog, create/delete.
- Find and replace (Ctrl+F/Ctrl+H) in editor and console.
- Gateway event scripts can be created and deleted like the Designer's.

## [1.1.0] — 2026-09-01

Wiring the backend 1.0 had already built: Script Console, split panes and pop-out, an outline panel, create/delete scripts, a Designer-shaped tree, themes, gateway event settings.

- Fixed: an event-script folder resource was editable as if it were a script.
- Fixed: the first Run of a session always failed because the socket connects lazily.
- Fixed: themes did not apply, because `:root` and `[data-theme]` have identical specificity.
- Known limit: Tag Change settings are still refused; console output is not streamed.

## [1.0.0] — 2026-09-01

First complete release. Built and validated against Ignition 8.3.8.

- Editor: browser IDE served from the Gateway, file tree by script type, tabbed multi-file editing, CodeMirror 6, conflict dialog on concurrent edits.
- Resource editing: Project Library and Gateway event scripts, written through `ProjectManager.push()`, byte-identical to the Designer.
- Execution: run a buffer or selection with streamed output, structured traceback, best-effort Stop, per-user REPL console, per-execution audit.
- Language server: completions, signature help and hover over one authenticated WebSocket, sourced from the running gateway's own script registry.
- Navigation: go-to-definition through import bindings, outline, project-wide symbol search and text search.
- Diagnostics: syntax errors from the gateway's real Jython parser.
- Security: Administrator + session + CSRF + same-origin required for execution; no actor-string fallback; write routes type-gated to known script resources.
- Known limitations: no breakpoint debugging, no find-references, diagnostics are syntax-only, Perspective/Vision event scripts are not editable.
