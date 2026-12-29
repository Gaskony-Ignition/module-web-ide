# Ignition 2027 (beta)

What is known of Web IDE on Inductive Automation's Ignition 2027 beta (GAS-459). Ignition 2027 is a pre-release. Except where a row
says otherwise, everything here comes from version 2.1.0 on `inductiveautomation/ignition:2027.2.0-beta4`, with `inductiveautomation/ignition:8.3.10` as
the control. The runs used the unsigned files. Version 2.1.1 was run in part on `inductiveautomation/ignition:2027.2.0-beta5`
(below), which the suites now pin.

## Two files

The same code and jars, built with the 8.3 SDK for Java 17, make one file per Ignition version. They differ only in their
name and in `module.xml`'s `requiredIgnitionVersion`. A release from 2.1.0 carries both.

| File | Build | Requires | For |
| --- | --- | --- | --- |
| `WebIDE-<version>.modl` | `./gradlew clean build` | 8.3.0 | Ignition 8.3 |
| `WebIDE-<version>-ignition2027.modl` | `./gradlew build -Ptarget2027` (after the 8.3 build, without `clean`) | 2027.2.0 | Ignition 2027 |

`-Ptarget2027=false` builds the 8.3 file. `run_live.py` picks the unsigned file by its exact name from `IGNITION_IMAGE`, and
`docker_rig.py up` refuses a file that requires another major than the image. The signed runs name theirs in the Suites table
of [TESTING.md](TESTING.md).

## What was checked

| Question | Answer | How |
| --- | --- | --- |
| Does it load and run? | Yes: the whole live suite passes. | `run_live.py` with the 2.1.0 unsigned 2027 file on beta4: 17 of 17 (16 suites and the inventory check), 1011 checks, 0 failed. The same check names pass on 8.3.10 with the 8.3 file. |
| 2.1.1 on beta5 | Passes the gate and the two suites run. | The 2.1.1 unsigned 2027 file on 2027.2.0-beta5, 29/12/2026: `deploy_gate.py` PASS (8), `validate_tag_editor.py` 434 of 434, `validate_shell.py` 66 of 66. beta5 carries `gson-2.8.9` (`lib/core/gateway`) and `gson-2.10.1` (`lib/core/common`); the module compiles against 2.8.9 and ships none. |
| Tags | Work, after three changes (below). | `validate_tag_editor.py`, in that run: write, open, edit, save, rename, move and export. |
| The wrong file | Refused, on both versions. | `docker_rig.py refuse`, both ways: the gateway logs that the module "is not compatible with Ignition ..." and `/data/scriptide/` answers 404. |
| Does the source compile against the 2027 SDK? | Yes, against `2027.2.0-beta1` with JDK 25. | By hand, not part of the build: the shipped files stay on the 8.3 SDK. |

## Breaks, each with its cause

1. **The 8.3 file does not load on 2027**, nor the 2027 file on 8.3. Cause: the platform refuses a module whose required
   version is another major. This is why there are two files.
2. **Writing a tag answered 502 although the write landed.** Cause: `writeAsync` gives `WriteResult` records on 2027, not
   `QualityCode`. `TagRouteHandler` reads the quality from either.
3. **Opening, editing, saving, renaming, moving and exporting a tag's configuration failed.** Cause: `getTagConfigsAsync`
   takes a `TagConfigQuery` on 2027. `TagRouteHandler` calls whichever form the gateway has.
4. **The Designer XML export of tags answered 501.** Cause: `TagExport.exportTags` takes a `SecurityContext` on 2027.
   `TagXmlExport` calls whichever form the gateway has.

On 2027 the gateway's own pages are under `/app/...` and its login has two steps. The test harness handles both versions.

## Not checked on 2027

- Version 2.1.1's other suites, on any beta: only the deploy gate, tags and shell ran on beta5.
- A signed 2027 file: the suite row `live-release-2027` has not run.
- Any beta after beta5. The final 2027 release may need a rebuild.
- ARM and Windows gateways: no run on either is recorded.
