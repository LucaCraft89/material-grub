# Plan: make the installer and TUI smaller without breaking them

Status: **plan, nothing changed yet.** Written 2026-12-02 after the review of 1.2.0 (main at 8243098). Decide the open questions at the end before step 2.

## Why

`install/installer.py` (1,267 lines, one class of 1,165), `install/tui.py` (1,112), `install/bin/cmd_ventoy.py` (882, one `main()` of 387 lines) and `install/bin/cmd_classes.py` (433, `customise()` 129 and `main()` 129) are the files nobody dares to touch. Two of them overlap with the core, which already has a unified installer (`material_boot/installer.py`, 785 lines) and its own TUI (`material_boot/tui.py`, 1,055 lines) that read each part's `manifest.json` (`install.options`, `install.questions`). The overlap is the real cost: every installer feature is written twice, and the two can disagree (the install-guide inconsistency fixed in this branch was one symptom).

## What must not change (the contract)

1. `sudo ./install.sh [flags]` and every flag in `docs/install.md` behave exactly as now. The core calls the same engine through `install/part_grub.py` (hooks `detect`, `plan`, `install`, `uninstall`, `verify`, `doctor`).
2. The rollbacks: `grub.cfg` is validated and restored, the theme directory is swapped in with the old one kept, backups go to `/var/backups/material-grub`.
3. `--progress json` events (the core's UI reads them).
4. The packages' `%posttrans` / `postinst` / `post_install` calls.

## Safety net first (step 0, before any move)

Characterisation tests that fail if behaviour changes, written against the **current** code:

- `install.sh --dry-run` output for each distro golden (`tests/golden/*.cfg`) and each of the 12 resolutions, saved as text and compared.
- The `--progress json` event sequence of `--stage-only` and of an install into a scratch root (`tests/test_installer.py` already has the scratch root).
- The TUI answers for a scripted key sequence (`tests/test_tui.py::drive`) for every question, saved as the command line it prints.
- The existing container jobs (7 distros, 3 package formats, upgrade matrix) stay required.

Exit criterion: the tests exist and pass on the unchanged code. Nothing else starts before that.

## Steps (each one a PR that changes no behaviour)

1. **Cut `Installer` along its steps, by moving whole methods, not rewriting.** Modules under `install/` (names are proposals): `inst_system.py` (distro detection, dependency install: `check_system`, `dependencies`), `inst_build.py` (`build_here`, `detect_res`, the package/dist handling), `inst_grub.py` (`grub_install`, hooks, the rollback), `inst_ventoy.py` (`ventoy_install`, `wait_job`). `Installer` keeps `parse`, `run_all` and the state, and calls the modules. Pure moves: the diff is reviewable as "same lines, new file". Target: no file above 500 lines.
2. **`cmd_ventoy.main()` (387 lines) into `scan`, `plan`, `render`, `write` functions** with the same inputs and outputs; the Ventoy QEMU jobs (`tests/ventoy_smoke.py`, `ventoy_features.py`) are the net.
3. **Questions move to the manifest.** The core's TUI already reads `install.questions`. Move the GRUB-only questions (resolution, raw name, countdown, timeout, Ventoy stick/mode) from `tui.py`'s `build_steps` / `ventoy_steps` (183 + 166 lines) into `material-boot-part.json` and let the core ask them. `tui.py` stays only as the stand-alone screen for `./install.sh` without the core, and shrinks to a thin loop over the same question table. This is the step that removes the duplication; it needs the core's question types to cover "monitor list" and "Ventoy stick list" (see open questions).
4. **Delete what the core replaced**, one thing per PR, each with its test moved to the core: the existing-install notice (`mgdetect.notice`, `Installer.existing_install`), the state record helpers, `mgmigrate`. The stand-alone `./install.sh` then needs the core present anyway (it already refuses to run without it), so nothing is lost.

## Order and size

Step 0 about a day; step 1 a day (moves only); step 2 half a day; step 3 two to three days and a core change; step 4 a day per item. Steps 1 and 2 are independent of the core and can go first.

## Risks

- A moved method that used `self` state through a module global. Mitigation: step 1 passes `self` explicitly and the dry-run goldens catch changes.
- The packages call paths (`/usr/share/material-grub-src/install.sh`). Mitigation: file moves are inside `install/`, `install.sh` stays; `tests/containers/pkg_smoke.sh` runs on all three formats.
- The core's TUI and this one disagree on defaults during step 3. Mitigation: a test that feeds both the same answers and compares the final command line.

## Open questions (your call)

1. Is the stand-alone `./install.sh` (no core) worth keeping at all? It already refuses to run without the core; if the answer is no, step 3 becomes "delete `tui.py`" and the plan is much shorter.
2. Is it acceptable that step 3 changes the core (new question types)? That is a second repository, with its own release.
3. Should `cmd_ventoy.py` stay in this repository? Ventoy support is GRUB-specific, so yes by default.
