# HANDOVER: macOS deployment (for a Claude Code agent)

Written 2026-12-08 at the end of a long session. Read CLAUDE.md first (project rules, seam rules,
pixi-only). The plan is docs/CROSS-PLATFORM-PLAN.md (WP0-WP8, §7 manual checklist).
This file = session state + open bugs + hypotheses. Not user documentation; delete or move once
the bugs are fixed.

## 0. Ground rules from the user (non-negotiable)
- User = Suyash-Naik (repo github.com/Suyash-Naik/DeskPets). Dev box: Windows 11 (agent runs here,
  PowerShell 5.1 + Git Bash). User tests on two Macs: Apple Silicon ("this macos") and Intel.
  The agent CANNOT run anything on macOS: every Mac-side result comes from the user (logs/screens).
- No Apple Developer account, no notarization. Ad-hoc signing only. Run-from-source via pixi is a
  first-class install path.
- The user commits/pushes in parallel themselves. Do NOT commit, push, open PRs or post issues
  without asking. `gh` is NOT authenticated on the Windows box.
- Always `pixi run ...`; never bare python/pip. Keep the 4-OS CI matrix green
  (.github/workflows/tests.yml: windows-latest, macos-latest, macos-15-intel, ubuntu-latest + Xvfb).
- Input detection must stay non-invasive (idle-time query only; no event taps / Accessibility).
- OS-specific code only in src/core/platform/ (AST-enforced by tests/test_seam_boundary.py).
- Ask before large redesigns; the user likes root-cause explanations backed by their log data.

## 1. Where things stand
Branch: `feat/macos-backend` (not merged to main). HEAD around 9f805d5 (user merges/commits).
Group A (groundwork, multi-platform pixi, seam hooks, CI matrix) is merged to main.

Done on this branch:
- WP5 `src/core/platform/macos.py` (MacOSBackend, pyobjc): click-through via
  `NSWindow.setIgnoresMouseEvents_` + read-back; `prepare_app` = accessory activation policy;
  `prepare_window` = `setHidesOnDeactivate_(False)` + collectionBehavior
  CanJoinAllSpaces|Stationary|IgnoresCycle|FullScreenAuxiliary (clears MoveToActiveSpace,
  FullScreenPrimary); idle = `Quartz.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF)`;
  `memory_pressure_percent` = sysctl `kern.memorystatus_vm_pressure_level` 1/2/4 -> 0/50/100
  (replaces swap% in the grumpy gate); ping = NSSound "Glass" / NSBeep. All window calls refuse
  off the main thread. Selected in `src/core/platform/__init__.py::_select_backend()`; on ANY
  import exception it falls back to `NullBackend("macOS backend failed to load: ...")` and logs
  a WARNING "macOS platform backend unavailable (...)".
  Tests: tests/test_platform_macos.py (fake objc/AppKit/Quartz modules on every OS + real tests
  `@requires_macos`), tests/_macos.py (independent pyobjc reader).
- First-Mac-run fixes: disk path `config.DISK_USAGE_PATH` (home), swap -> memory pressure,
  `_overlay.ui_font_families()` filters missing fonts.
- State machine (all OSes): CPU smoothing `config.CPU_SMOOTHING_SAMPLES = 4` (mean of last 4
  samples feeds BAND_CPU_HIGH / BAND_CPU_MODERATE only); `working-together` (PRIORITY 5) now
  outranks `running-playful-roll` (6); ladder = grumpy -> jump -> sleep -> working-together ->
  roll -> attentive. `_reconsider` logs at DEBUG "input active but staying in %s: %s" with the
  blocker (`_working_blocker`: missing row / override / dwell / gate with cpu=X% (avg Y%)).
  Reason: on the Mac, typing in Chrome holds system CPU ~30% (single samples 15-100%), so the
  roll used to block working-together. Verified FROM SOURCE on the Intel Mac by the user: OK.
- WP6 packaging (written; first real Mac build is what is now broken):
  `packaging/build_app_macos.py` (Nuitka `--mode=app --macos-app-mode=ui-element`, ad-hoc
  signed by Nuitka, then runs `Contents/MacOS/DeskPets --validate`, `codesign --verify`,
  `ditto` zip `DeskPets-<ver>-macos-<arch>.zip`). Reuses `ATLAS`, `EXCLUDED`, `version()` from
  `packaging/build_exe.py`. Task: `pixi run -e build build-app` ([feature.build.target.osx.tasks]).
  Icons: `packaging/make_icons.py` (`pixi run make-icons`, default env, Pillow) ->
  committed `packaging/DeskPets.icns` + `packaging/deskpets.png` (256, for Linux).
  `config.app_root()` falls back to `Contents/Resources` if `assets/` is not beside the binary.
  Nuitka pinned `>=4.4.1,<5` (conda-forge newest; 4.4.2 is PyPI-only) and both build scripts pass
  `--update-check=info` (user had seen an "outdated Nuitka" notice).
- Tests on Windows at last run: fast 269 passed / 10 skipped; full ~304 passed / 10 skipped;
  `--validate` PASS.
- Separate pending item: GitHub issue text for shipping the smoothing/ranking change in the next
  signed Windows build is at
  C:\Users\Suyash\AppData\Local\Temp\claude\d1410771ed8a83dc\ab4f6e68-70d6-42ec-9d08-5e0a670700f0\scratchpad\issue-windows-state-changes.md
  (not posted; gh unauthenticated). May be gone if temp was cleaned; it is easy to rewrite.

## 2. OPEN BUGS (user report, built .app on macOS, 2026-12-08)
"the built app on macos is completely broken":
  B1. Pets do not stay visible/active when another app is opened (vanish on app switch).
  B2. Tray "Reset position" does nothing.
  B3. `running-playful-roll` shows while the user is typing (working-together not recognised),
      i.e. the regression fixed from source is back in the frozen app.
Unknown: whether the user tested the .app on Apple Silicon or Intel, and whether running from
source on the same Mac still works (it did on Intel after the smoothing change). ASK if needed.

### Leading hypothesis: one root cause -> macOS backend not loaded in the frozen app
In the Nuitka build, `from .macos import MacOSBackend` most likely raises (pyobjc's `objc`,
`AppKit`, `Foundation`, `Quartz`, `CoreFoundation` use lazy/dynamic module loading and extension
modules + `_metadata.py` files that Nuitka does not follow automatically; also check that nothing
pyobjc needs is in `build_exe.EXCLUDED`: ssl, xml, bz2, lzma, http, email, urllib3, unittest,
pydoc, setuptools, pip ...). `_select_backend()` then silently degrades to NullBackend. That
explains ALL THREE symptoms:
  - B1: no `prepare_window` -> Qt.Tool window is an NSPanel with hidesOnDeactivate=YES, so it
    hides whenever another app activates. (From source the backend loads, so it worked there.)
  - B3: NullBackend.get_idle_seconds() -> None -> telemetry input sub-sampler never reports
    activity -> working-together unreachable -> moderate CPU (~30% while typing in a browser)
    shows the roll. Also sleep rows unreachable.
  - B2: `_on_reset_position` (src/main.py:236) only calls `PetWindow.reset_position()`
    (src/ui/pet_window.py:613, `self.move(default_position(self.size()))`). It never shows or
    raises the window, so if the panel is hidden (B1) the move is invisible. Also clicking the
    menu-bar item activates/deactivates apps, triggering the hide.
  Side effect expected: memory_pressure None -> swap% used -> possible blocked-grumpy at rest.

### How to confirm (ask the user to run on the Mac, from Terminal so stderr is visible)
A Finder-launched .app has no visible stderr; logging is `logging.basicConfig` to stderr
(src/main.py:312) and startup logs the backend name (src/main.py:344).
```bash
dist/DeskPets.app/Contents/MacOS/DeskPets --debug 2>&1 | tee ~/deskpets-frozen.log
# look for: "macOS platform backend unavailable (...)", the backend name line, tracebacks
grep -iE "backend|unavailable|Traceback|Error|objc|AppKit|Quartz" ~/deskpets-frozen.log | head -50
ls dist/DeskPets.app/Contents/MacOS | grep -iE "objc|AppKit|Quartz|Foundation|CoreFoundation"
```
Compare with source run: `pixi run -e pets pets --debug` on the same Mac.

### Fix direction (if confirmed)
1. `packaging/build_app_macos.py::command()`: include pyobjc explicitly, e.g.
   `--include-package=objc --include-package=AppKit --include-package=Foundation
    --include-package=CoreFoundation --include-package=Quartz --include-package=PyObjCTools`
   (check which top-level packages pyobjc-framework-cocoa/-quartz 13.x install in the build env
   on the Mac: `pixi run -e build python -c "import AppKit,Quartz,objc;print(AppKit.__file__)"`).
   Possibly also `--include-package-data=` for those packages if `_metadata`/bridgesupport files
   are needed. Check Nuitka docs/plugins for pyobjc support (Nuitka 4.4.x).
   If pyobjc needs a module listed in `EXCLUDED`, drop it from the macOS command only.
2. Make the failure loud in a frozen build: the build script already runs `--validate`; add a
   post-build check that imports the backend in the frozen binary, e.g. a hidden CLI flag or have
   `--validate` print/return `platform.backend_name()` and fail the build when it is not "macos"
   on darwin. (Seam rule: main.py may call `platform_seam.backend_name()`; it must not read
   sys.platform itself -- the build script can.)
3. Add a test in tests/test_packaging.py asserting the macOS build command includes the pyobjc
   packages (pattern: `test_macos_bundle_ships_the_atlas_and_no_dock_icon`).
4. B2 independent hardening: `_on_reset_position` should also `show()`/`raise_()` the pet (like
   the tray double-click "give me my pet back" handler does) and re-run `_apply_native_state`.
   Check what the double-click handler in src/main.py / tray does and reuse it.

### If the backend DOES load in the frozen app (hypothesis wrong)
- B1: check `prepare_window` return/log ("prepare_window read-back mismatch"), and whether it runs
  after the window is mapped (`PetWindow.showEvent` -> deferred `_apply_native_state`,
  pet_window.py ~830/882; `_apply_native_state` at ~472). In a bundle with LSUIElement the app
  activation differs from `python` from source. Consider also `window.setLevel_` (floating) and
  `NSWindowCollectionBehaviorTransient`. Qt may re-create the NSWindow on flag changes.
- B3: check telemetry `input_activity_changed` in the debug log and the
  "input active but staying in" lines (blocker reasons). If idle seconds work but activity
  never latches, look at telemetry's 250 ms sub-sampler (enter at >= 75% of 1 s window).
- B2: confirm `default_position` (pet_window.py:128) gets a screen; on macOS
  `availableGeometry` excludes the menu bar.

## 3. Key file map
- src/core/platform/{__init__,base,windows,macos}.py   seam + backends
- src/core/state_machine.py   PRIORITY, _advance_gates (smoothing), _ladder, _reconsider,
  _working_blocker
- src/core/telemetry.py   worker thread, input sub-sampler, _read_swap_pressure
- src/ui/pet_window.py   set_flag_override, _apply_native_state, reset_position, showEvent
- src/ui/tray.py   menu; macOS never sends DoubleClick (menu is the escape hatch)
- src/main.py   wiring; _on_reset_position (236); logging (312); backend log (344)
- src/config.py   tunables; app_root(); CPU_SMOOTHING_SAMPLES; DISK_USAGE_PATH
- packaging/build_app_macos.py, build_exe.py, make_icons.py, deskpets.py (entry)
- pixi.toml: pyobjc in [feature.{pets,dev,build}.target.osx.dependencies] (mirrored; tested)
- tests/test_platform_macos.py, tests/test_packaging.py, tests/_env.py (requires_macos)

## 4. After the bugs: remaining plan
- WP6 rest: §7 checklist on BOTH Macs with the .app (no Dock icon, every Space, over full-screen
  apps, click-through, dozy after 60 s, working-together while typing, Pomodoro ping,
  Reset position, position persists in ~/Library/Application Support/LC-pet-stat); record
  calibration (RAM %, pressure, idle) in docs/PHASE1-LOG.md "macOS" section; update CLAUDE.md
  (status, known gap 13). Only call macOS "built" after the checklist passes on both Macs.
- Then merge feat/macos-backend (user does it), fresh branch `feat/linux-backend` from main for
  WP7 (linux.py: qt-flag click-through, X11 XScreenSaver / DBus idle, preferred_qt_platform xcb
  on Wayland) and WP8 (packaging/build_linux.py tarball + deskpets.desktop + deskpets.png).
- Group D: v0.2.0 release with all artifacts + SHA256SUMS.
