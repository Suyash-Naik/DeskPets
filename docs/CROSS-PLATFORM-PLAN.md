# DeskPets cross-platform port: macOS and Linux

Developer document. Self-contained: an agent with repo access and this file can execute it
end to end.

**Status (2026-12-01):** Group A merged, CI green on all four runners. **WP5 code written** on
`feat/macos-backend` (`src/core/platform/macos.py`, selector branch, `tests/_macos.py`,
`tests/test_platform_macos.py`); Windows full suite 275 passed / 9 skipped. WP5 decisions:

- Handle → window via `objc.objc_object(c_void_p=ctypes.c_void_p(handle)).window()`; the pointer
  cannot be validated, so only live `winId()` values may reach it (0 is rejected).
- Every AppKit window call checks `NSThread.isMainThread()` first and refuses off it.
- `prepare_window` also **clears** `MoveToActiveSpace` and `FullScreenPrimary` (AppKit rejects
  them alongside `CanJoinAllSpaces` / `FullScreenAuxiliary`).
- Constants are spelled out in `macos.py`; a macOS-only test checks them against pyobjc.
- Backend logic is tested on every OS by importing `macos.py` against fake `objc`/`AppKit`/`Quartz`.

Next: run the §7 checklist on both Macs, then WP6. Notes from Group A:

- The lock solved first time on all four platforms: Python 3.14.10, pyobjc 13.x (conda-forge,
  osx only), PyQt6 6.11 (macOS) / 6.12 (Linux). No platform restriction was needed on any env.
- **Measured Qt 6 behaviour:** on a top-level window, `WA_TransparentForMouseEvents` makes Qt
  re-add `WindowTransparentForInput` on every `setWindowFlags`. `PetWindow.set_click_through`
  in `qt-flag` mode therefore clears the attribute **before** clearing the flag override.
  Corollary for WP5/WP7: this attribute is set alongside every successful click-through, so on
  Linux the Qt flag is effectively set twice; that is consistent, not a conflict.
- **User docs are already written for the finished state** (docs site + root `README.md`). The
  builds must match what they promise. Contract for WP6/WP8/Group D:
  - Release asset names: `DeskPets-<ver>-macos-arm64.zip`, `DeskPets-<ver>-macos-x86_64.zip`,
    `DeskPets-<ver>-linux-x86_64.tar.gz`, alongside `DeskPets-Setup-<ver>.exe` and `SHA256SUMS.txt`.
  - macOS: zip holds `DeskPets.app` (ad-hoc signed, `LSUIElement`, made with `ditto`); no Dock
    icon; menu bar icon is the control surface; pets visible on all Spaces and over full-screen apps.
  - Linux: the tarball extracts to one folder containing an executable named `DeskPets` and a
    `deskpets.desktop` whose `Exec=` assumes extraction under `~/.local/opt`.
  - Settings paths, the macOS Gatekeeper steps (Open Anyway / `xattr -dr com.apple.quarantine`),
    the GNOME AppIndicator requirement, XWayland fallback, and Linux CPU temperature feeding
    `blocked-grumpy` are all stated in `docs/project/download.qmd` and
    `docs/project/known-limitations.qmd`. If a build deviates, change the docs in the same PR.

---

## 1. Goal

Ship DeskPets (Layla & Chico) on **macOS (Apple Silicon and Intel)** and **Linux (x86_64,
X11 and Wayland sessions)** from the **same codebase on `main`** that ships Windows today, with
feature parity where the OS allows it and an honest, logged degradation where it does not.

Definition of done:

- `pixi install && pixi run -e pets pets` runs the pets on macOS and Linux exactly as on Windows.
- Click-through, idle-driven sleep rows, `working-together`, Pomodoro ping, tray menu, hover
  card, drag, position persistence all work on macOS and on Linux/X11 (Linux/Wayland via XWayland).
- CI runs the test suite on Windows, macOS arm64, macOS x86_64 and Linux on every PR.
- Release assets: unsigned `.app` zips for macOS arm64 and x86_64, a Linux x86_64 tarball, plus
  the existing Windows installer, all listed in `SHA256SUMS.txt`.
- `CLAUDE.md`, `tests/README.md` and the docs site describe what is actually built.

## 2. Hard constraints

1. **No Apple Developer account. No notarization, no Developer ID signing.** macOS builds are
   ad-hoc signed (`codesign -s -`, free, required for arm64 binaries). Running from source via
   pixi is a first-class, documented install path, not a fallback.
2. **Windows must not regress.** After every work package: `pixi run -e dev test` stays at
   **239 passed, 1 skipped** (plus any new tests), `pixi run -e pets pets --validate` is `PASS`,
   and the Windows installer still builds.
3. **Platform seam rule (enforced by a test from WP2):** no file in `src/` outside
   `src/core/platform/` may import `ctypes`, `objc`, `AppKit`, `Foundation`, `Quartz`, `winsound`,
   `winreg`, or reference `sys.platform` / `os.name`. No file outside `telemetry.py` calls `psutil`.
4. All existing `CLAUDE.md` working conventions still apply: `pixi run` only (never bare
   `python`/`pip`), `from __future__ import annotations`, docstrings state thread affinity,
   frozen+slots dataclasses, tunables in `config.py`, no Qt/psutil across threads, tests never
   touch real settings (`$LC_PET_STAT_CONFIG_DIR`), round-trip any generated file.
5. Seam failure policy is unchanged: **no backend method raises**; failures return
   `False`/`None` plus one log line. A backend that fails to import degrades to `NullBackend`.
6. Click-through stays gated on a tray icon existing (`main.py:_on_tray_ready`). Do not weaken it.
7. Input detection stays **non-invasive**: system idle-time queries only. No keyboard hooks,
   event taps, accessibility permissions, or input monitoring permissions on any OS.
8. One fresh branch from `main` per work-package group, squash-merged, never reused.

## 3. Current state (facts the plan relies on)

- Seam: `src/core/platform/__init__.py` selects a backend once at import (`_select_backend()`,
  line 47); only `win32` → `WindowsBackend`, everything else → `NullBackend`. Package-level
  functions: `supports_click_through`, `unsupported_reason`, `native_handle(widget)`,
  `set_click_through(widget, bool)`, `set_always_on_top`, `get_idle_seconds`, `play_ping`,
  `backend`, `backend_name`.
- `PlatformBackend` ABC in `src/core/platform/base.py`; porting notes at lines 149-174.
- `WindowsBackend` (`windows.py`): `WS_EX_TRANSPARENT` with OS read-back; `GetLastInputInfo`
  idle; `winsound` ping.
- `PetWindow._apply_native_state()` (`src/ui/pet_window.py:472`) re-applies click-through after
  every show (deferred `QTimer.singleShot(0)`), every `set_flag_override()`, and every
  `screenChanged`. `set_flag_override()` (line 418) is the **only** flag-mutation path; it
  replays `_flag_overrides` over `BASE_FLAGS`.
- `BASE_FLAGS` (`src/ui/_overlay.py:34`): Frameless | StaysOnTop | `Qt.Tool` | NoDropShadow.
- Telemetry calls `platform_seam.get_idle_seconds()` on the worker thread every 250 ms (input
  sampler) and every poll. `_PsutilTempProvider` already exists for Linux (`coretemp`,
  `k10temp`, `cpu_thermal`, `acpitz`). NVML import is lazy and degrades to Null.
- `config.config_dir()` (`src/config.py:541`) branches on `os.name`; non-Windows uses
  `$XDG_CONFIG_HOME`/`~/.config`. `CARD_FONT_FAMILIES` (`config.py:459`) is Segoe/Inter only.
- `pixi.toml`: `platforms = ["win-64"]`; `pets`, `dev`, `build` mirror pins
  (python, pyqt6, psutil, nvidia-ml-py) in one solve-group; `no-default-feature = true` is load-bearing.
- Tests: `tests/_env.py` (`IS_WINDOWS`, `requires_windows`, `skip_without_tray`), marker
  `windows` in `pytest.ini`; `tests/test_packaging.py::test_platforms_are_still_win_64_only`
  pins the platform list on purpose; `test_dev_feature_mirrors_the_runtime_dependencies`
  checks only `[feature.X.dependencies]`. No test currently enforces the seam rule.
- CI: only `.github/workflows/docs.yml` (Quarto, `windows-latest`, `prefix-dev/setup-pixi@v0.11.3`, `locked: true`).
- Packaging: `packaging/build_exe.py` (Nuitka, Windows flags), `build_installer.py`,
  `DeskPets.iss`, launcher `packaging/deskpets.py`. `config.app_root()` resolves the exe dir when frozen.

## 4. Design decisions

| Concern | macOS | Linux |
| --- | --- | --- |
| Backend module | `src/core/platform/macos.py` (`MacOSBackend`, name `"macos"`) | `src/core/platform/linux.py` (`LinuxBackend`, name `"linux"`) |
| Native bindings | `pyobjc-framework-cocoa`, `pyobjc-framework-quartz` | `ctypes` → `libXss`/`libX11` (X11 idle); `PyQt6.QtDBus` (Wayland idle) |
| Click-through | **native**: `NSWindow.setIgnoresMouseEvents_`, read back `ignoresMouseEvents()` | **qt-flag**: `Qt.WindowType.WindowTransparentForInput` via `PetWindow.set_flag_override` (Qt's xcb plugin sets an empty X input shape) |
| Global idle | `Quartz.CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType)`; no permission needed; any thread | X11 session: `XScreenSaverQueryInfo().idle`; Wayland session: DBus `org.gnome.Mutter.IdleMonitor` `GetIdletime`, else `org.freedesktop.ScreenSaver.GetSessionIdleTime`; else `None` |
| Stay visible | `prepare_window`: `setHidesOnDeactivate_(False)`, `setCollectionBehavior_(CanJoinAllSpaces \| Stationary \| FullScreenAuxiliary \| IgnoresCycle)` | `Qt.Tool` (utility window); no extra work |
| No Dock/taskbar entry | `prepare_app`: `NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)`; bundle also sets `LSUIElement` | `Qt.Tool` (verify skip-taskbar in WP8) |
| Ping | `NSSound.soundNamed_("Glass").play()`, fall back to `NSBeep()` | `QApplication.beep()` is not reachable from the seam, so run `canberra-gtk-play -i complete` / `paplay` via `subprocess.Popen` if found on `PATH`, else `False` |
| Wayland | n/a | `preferred_qt_platform()` returns `"xcb"` when `WAYLAND_DISPLAY` and `DISPLAY` are set and `QT_QPA_PLATFORM` is unset; `main.py` exports it before `QApplication`. Native Wayland (no global positioning) stays unsupported and logged |
| Config dir | `~/Library/Application Support/LC-pet-stat` | `$XDG_CONFIG_HOME/LC-pet-stat` or `~/.config/LC-pet-stat` (unchanged) |
| Temperature | none (psutil has no sensors on macOS), Null provider | `psutil.sensors_temperatures()` (already implemented) |
| GPU | Null (NVML absent) | NVML if NVIDIA driver present, else Null |
| Distribution | from source via pixi; unsigned ad-hoc `.app` zip per arch (Nuitka `--mode=app --macos-app-mode=ui-element`) | from source via pixi; Nuitka standalone tarball + `.desktop` file |

Why the Linux click-through uses the Qt flag: it avoids hand-written XFixes/XShape ctypes, and
`set_flag_override` already persists overrides across native-window recreation. Why macOS stays
native: pyobjc is required anyway (Spaces, activation policy, idle), and native read-back keeps
the "tray reflects reality" contract identical to Windows.

## 5. Seam API after this work (`src/core/platform/base.py`)

New, **non-abstract** members on `PlatformBackend` (defaults keep `WindowsBackend` and
`NullBackend` unchanged in behaviour):

```python
click_through_strategy: str = "native"      # "native" | "qt-flag" | "none"
def prepare_app(self) -> None: ...          # default no-op. GUI thread, after QApplication exists, before any window.
def prepare_window(self, handle: WindowHandle) -> bool: ...   # default True no-op. GUI thread.
def preferred_qt_platform(self) -> str | None: ...            # default None. Before QApplication.
def config_base(self) -> Path: ...          # default: default_config_base(sys.platform, os.environ, Path.home())
```

- `NullBackend.click_through_strategy = "none"`.
- Pure helper `default_config_base(system: str, environ: Mapping[str, str], home: Path) -> Path`
  in `base.py`: `win32` → `%APPDATA%` (fallback `home/AppData/Roaming`); `darwin` →
  `home/Library/Application Support`; else `$XDG_CONFIG_HOME` or `home/.config`. Pure, so it is
  tested on every OS.
- Package-level wrappers in `__init__.py`, each never raising: `click_through_strategy()`,
  `prepare_app()`, `prepare_window(widget)` (reads `native_handle`, returns `False` on 0),
  `preferred_qt_platform()`, `config_base()`. Add them to `__all__`.
- `_select_backend()` gains `darwin` → `MacOSBackend` and `linux` → `LinuxBackend` branches,
  each wrapped in the same `try/except Exception` → `NullBackend(reason)` as Windows.
- Thread affinity documented per backend: macOS window calls are **main-thread only**;
  `get_idle_seconds` stays any-thread on every backend.

## 6. Work packages

Run `pixi run -e dev test -m "not slow"` after every step and the full suite at the end of
each WP. Commit per WP with a conventional message.

### Group A: groundwork (branch `feat/cross-platform-groundwork`, one PR)

#### WP0: baseline and document
1. `git switch main && git pull && git switch -c feat/cross-platform-groundwork`.
2. Record baseline: full test run, `--validate`. Abort if baseline differs from §2.2.
3. Copy this document to `docs/CROSS-PLATFORM-PLAN.md`. Check `docs/_quarto.yml` render
   list; exclude it from the site the same way `PHASE1-CONTRACT.md` is handled.

#### WP1: multi-platform environments
1. `pixi.toml`: `platforms = ["win-64", "osx-arm64", "osx-64", "linux-64"]`.
2. Add pyobjc for macOS to **each** of `pets`, `dev`, `build`:
   ```toml
   [feature.pets.target.osx.dependencies]
   pyobjc-framework-cocoa = "*"
   pyobjc-framework-quartz = "*"
   ```
   Pin to the solved major after the first lock (e.g. `">=12,<13"`), identically in all three.
3. `pixi lock` (solves all platforms from Windows). If a package has no build for a platform:
   - default (napari/jupyter) or `docs` feature fails → add `platforms = ["win-64", ...]` to that
     feature/env to restrict it; the runtime envs must still solve on all four.
   - pyobjc missing on conda-forge for Python 3.14 → use `[feature.X.target.osx.pypi-dependencies]`.
   - anything in `pets` missing for `osx-64` → stop and record "Intel macOS unsupported" in
     `CLAUDE.md` instead of downgrading Python.
4. `tests/test_packaging.py`:
   - Replace `test_platforms_are_still_win_64_only` with `test_platforms_cover_every_target`
     asserting the exact four-item list.
   - Extend the mirror test: for every `target.<sel>.dependencies` table under `feature.pets`,
     `feature.dev` and `feature.build` must carry the same table with identical specs.
   - Assert pyobjc never appears outside an `osx` target table.
5. `pixi install -e pets -e dev -e build`; run tests on Windows.

#### WP2: seam extension and leak removal
1. Implement §5 in `base.py` and `__init__.py`. `WindowsBackend.config_base()` uses the default
   helper (no behaviour change; settings stay in `%APPDATA%\LC-pet-stat`).
2. `src/config.py`: `config_dir()` keeps the `$LC_PET_STAT_CONFIG_DIR` override first, then
   returns `platform.config_base() / APP_NAME`. Remove the `os.name` branch. Import the seam
   lazily inside the function if a cycle appears (seam must not import `config`).
3. `CARD_FONT_FAMILIES`: append `".AppleSystemUIFont", "Helvetica Neue", "Cantarell",
   "Noto Sans", "DejaVu Sans"` after the existing entries (Windows resolution unchanged).
4. `src/main.py`, in this order: before `QApplication`, if `platform.preferred_qt_platform()`
   returns a value and `QT_QPA_PLATFORM` is unset, set `os.environ["QT_QPA_PLATFORM"]` and log it;
   after `QApplication` + `setQuitOnLastWindowClosed`, call `platform.prepare_app()`.
5. `src/ui/pet_window.py`:
   - `_apply_native_state()`: after the click-through block, call `platform.prepare_window(self)`.
   - `set_click_through()` and `_apply_native_state()` branch on
     `platform.click_through_strategy()`:
     - `"native"`: current behaviour.
     - `"qt-flag"`: `set_click_through` calls
       `self.set_flag_override(Qt.WindowType.WindowTransparentForInput, enabled)`;
       `ok = bool(self.windowFlags() & Qt.WindowType.WindowTransparentForInput) == enabled`;
       `_apply_native_state` skips the native call (the override persists in `_flag_overrides`).
     - `"none"`: return `False` as today.
   - Keep `WA_TransparentForMouseEvents` tied to `enabled and ok` in every mode.
6. `src/ui/stats_card.py`: in its `showEvent` (add one if absent), schedule
   `QTimer.singleShot(0, lambda: platform.prepare_window(self))`.
7. New test `tests/test_seam_boundary.py` (AST walk like `test_sprite_loader.py:97`): no
   forbidden import/attribute (§2.3) in any `src/**/*.py` outside `src/core/platform/`.
8. Tests in `tests/test_platform.py` (portable): `default_config_base` for all three systems
   with fake env/home; `NullBackend` strategy `"none"`; new package wrappers never raise with a
   stub widget whose `winId()` raises; backend name matches `sys.platform` expectation
   (`windows`/`macos`/`linux`, or `null` with a non-empty reason).
9. Tests in `tests/test_pet_window.py`: monkeypatch `platform.click_through_strategy` to
   `"qt-flag"` and assert the flag is set and cleared through `set_flag_override`, survives an
   always-on-top toggle, and `is_click_through()` follows.
10. `pytest.ini`: add markers `macos` and `linux` (same wording pattern as `windows`).
    `tests/_env.py`: `IS_MACOS`, `IS_LINUX`, `requires_macos`, `requires_linux`.

#### WP3: CI test matrix
New `.github/workflows/tests.yml`, triggered on push and pull_request (paths: `src/**`,
`tests/**`, `pixi.toml`, `pixi.lock`, `pytest.ini`, the workflow):

```yaml
strategy:
  fail-fast: false
  matrix:
    os: [windows-latest, macos-latest, macos-15-intel, ubuntu-latest]
steps:
  - uses: actions/checkout@v7
  - uses: prefix-dev/setup-pixi@v0.11.3
    with: { environments: dev, locked: true }
  - name: Linux GUI libs
    if: runner.os == 'Linux'
    run: sudo apt-get update && sudo apt-get install -y xvfb libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1 libxss1
  - name: Tests (Linux, under Xvfb)
    if: runner.os == 'Linux'
    run: xvfb-run -a pixi run -e dev test -m "not slow"
  - name: Tests
    if: runner.os != 'Linux'
    run: pixi run -e dev test -m "not slow"
  - name: Atlas
    run: pixi run -e dev python -m src.main --validate
```

`permissions: contents: read`. Slow tests stay local (timing tolerances are single-machine).
If `macos-15-intel` is unavailable, use the current GitHub Intel macOS label and note it in
`CLAUDE.md`. Any test that fails only on a new OS is either fixed or marked with a `skipif`
reason; never deleted.

#### WP4: CLAUDE.md and test docs for the groundwork
Edit `CLAUDE.md` (describe only what exists after Group A):
- **Current state**: add a line "Cross-platform port in progress; plan in
  `docs/CROSS-PLATFORM-PLAN.md`; groundwork (multi-platform envs, extended seam, CI matrix) done,
  macOS/Linux backends not yet built". Update the test count table.
- **Tech stack**: Windows APIs row → "Platform APIs: confined to `src/core/platform/`;
  Windows `ctypes`; macOS `pyobjc` (planned, WP5); Linux Qt flag + X11/DBus (planned, WP7)".
  Remove "PyObjC / macOS hooks are out of scope" sentence.
- **Environment**: "Windows only today" → supported/in-progress table per OS; platforms list;
  note pyobjc target tables and that mirrors include target tables.
- **Commands**: add the CI workflow name and `QT_QPA_PLATFORM` note.
- **Platform seam** bullet: list the new hooks (§5), the extended forbidden list, and that
  `tests/test_seam_boundary.py` enforces it.
- **Working conventions**: replace "Windows only; no macOS/Linux branches until..." with
  "OS-specific code only inside `src/core/platform/`; every change must keep the four-OS CI green".
- **Next goals** item 2: point to `docs/CROSS-PLATFORM-PLAN.md` and state the no-notarization decision.
- **Known gaps**: rewrite 13 as "macOS/Linux backends pending (WP5-WP8)".
Edit `tests/README.md` (markers, `_env.py` gates, CI matrix) and the `windows` marker text.
Open the PR; merge only with all four CI jobs green and the Windows full suite green locally.

### Group B: macOS (branch `feat/macos-backend`)

#### WP5: `MacOSBackend`
1. `src/core/platform/macos.py`. Importing it is the availability probe (imports `objc`,
   `AppKit`, `Quartz` at module level).
2. Helper `_nswindow(handle) -> NSWindow | None`:
   `objc.objc_object(c_void_p=handle).window()`; `None` if handle is 0 or window is nil
   (view not yet mapped; `_apply_native_state` runs again on show).
3. `supports_click_through() -> True`; `set_click_through`: `setIgnoresMouseEvents_(enabled)`,
   return `bool(window.ignoresMouseEvents()) == enabled`. Never raises.
4. `prepare_window`: `setHidesOnDeactivate_(False)`; OR the collection-behaviour bits from §4
   into the existing value; return `True` on success.
5. `prepare_app`: `AppKit.NSApplication.sharedApplication().setActivationPolicy_(
   AppKit.NSApplicationActivationPolicyAccessory)`.
6. `get_idle_seconds`: CG call from §4, return `float`; reject negative or > 2**31/1000 → `None`.
7. `play_ping`: §4.
8. `config_base`: default helper (resolves to `~/Library/Application Support`).
9. Selector branch in `__init__.py`.
10. Tests (`@requires_macos @pytest.mark.macos`), with `tests/_macos.py` as an independent
    pyobjc reader (mirrors `tests/_win32.py`): click-through applied and read back independently;
    idempotent toggles; `prepare_window` sets the collection bits; idle is a plausible float from
    a worker thread; invalid handle returns `False`.
11. Tray note: macOS never emits `DoubleClick`; the tray menu's "Show pet" and "Click-through"
    entries are the escape hatch. Add a comment in `tray.py`; no code change.

#### WP6: macOS calibration and packaging
1. On each Mac: `pixi run -e pets pets --debug` idle for 15 min, then under load
   (`yes > /dev/null` × cores, 2 min). Record RAM %, swap %, idle readings in
   `docs/PHASE1-LOG.md` (new "macOS" section).
2. If idle RAM ≥ 80 % or idle swap ≥ 22 % (which would trigger `running-playful-jump` or
   `blocked-grumpy` at rest): add `config.PLATFORM_BAND_OVERRIDES: dict[str, dict[str, Band]]`
   keyed by backend name; `StateMachine.__init__` takes an optional bands mapping that `main.py`
   builds from `platform.backend_name()`. Add tests pinning the macOS values. Otherwise change nothing.
3. `packaging/build_app_macos.py` (reuse `version()`, `ATLAS`, `EXCLUDED` by importing from
   `build_exe.py`): Nuitka `--standalone --mode=app --macos-app-mode=ui-element
   --macos-app-name=DeskPets --macos-app-version=<ver> --macos-app-icon=packaging/DeskPets.icns
   --enable-plugin=pyqt6 --include-package=src` + atlas data files + exclusions. Output
   `dist/DeskPets.app`; then `codesign --force --deep -s - dist/DeskPets.app` and
   `ditto -c -k --keepParent dist/DeskPets.app dist/DeskPets-<ver>-macos-<arch>.zip`.
   Requires Xcode Command Line Tools (free).
4. `packaging/DeskPets.icns`: generate on a Mac with `iconutil` from 16-1024 px PNGs rendered
   from the existing icon source; commit the `.icns` and the generator command in a comment.
5. pixi task under `[feature.build.target.osx.tasks]`: `build-app = "python packaging/build_app_macos.py"`.
6. Verify the frozen app: `dist/DeskPets.app/Contents/MacOS/DeskPets --validate` passes
   (confirms `config.app_root()` finds `assets/` in the bundle; fix `app_root` via the seam if not).
7. Install docs (docs site + README): from-source path (install pixi, clone, `pixi install`,
   `pixi run -e pets pets`) and the unsigned-app path: unzip, move to Applications, then
   `xattr -dr com.apple.quarantine /Applications/DeskPets.app` **or** System Settings →
   Privacy & Security → "Open Anyway". Autostart: System Settings → General → Login Items.

### Group C: Linux (branch `feat/linux-backend`)

#### WP7: `LinuxBackend`
1. `src/core/platform/linux.py`, `click_through_strategy = "qt-flag"`.
2. `supports_click_through()`: `True` if `DISPLAY` or `WAYLAND_DISPLAY` is set; else reason
   "no graphical session".
3. `preferred_qt_platform()`: §4 rule.
4. Idle provider chosen once, lazily, on first call (thread-local state):
   - `XDG_SESSION_TYPE == "x11"` (or no Wayland): ctypes `libX11.so.6` + `libXss.so.1`,
     `XOpenDisplay` per thread (store in `threading.local`), `XScreenSaverAllocInfo` once,
     `XScreenSaverQueryInfo(display, DefaultRootWindow, info)` → `info.idle / 1000`. Full
     `argtypes`/`restype` on every function (see `windows.py` for the rationale).
   - Wayland: `PyQt6.QtDBus.QDBusInterface` on the session bus: GNOME Mutter IdleMonitor first,
     then `org.freedesktop.ScreenSaver`. Build the interface per thread. If `PyQt6.QtDBus` is not
     importable from the conda build, add `jeepney` under `[feature.*.target.linux.dependencies]`
     and use it instead.
   - Nothing works → `None` with one log line (sleep rows stay unreachable, documented).
5. `play_ping`: §4. `config_base`: default helper.
6. Selector branch.
7. Tests (`@requires_linux @pytest.mark.linux`): backend name; strategy; idle under Xvfb is a
   float or `None` (never raises, from a worker thread); `preferred_qt_platform` with
   monkeypatched env for all four env combinations (this one is portable: run it everywhere by
   instantiating the class only if import succeeds, else skip).

#### WP8: Linux verification and packaging
1. Manual checklist (§7) on an X11 session and a Wayland session (GNOME and, if available, KDE).
   If the pet shows in the taskbar under X11, add `Qt.WindowType.X11BypassWindowManagerHint`
   only via `set_flag_override` from `prepare_window`-adjacent code in `PetWindow`, gated on
   a new backend attribute; record the outcome either way.
2. Record compositor requirement (translucency needs a compositing WM) and tray requirement
   (GNOME needs the AppIndicator extension) in docs and `CLAUDE.md` known gaps.
3. Check CPU temperature readings against `BAND_TEMP` (80/75); same override mechanism as WP6.2 if needed.
4. `packaging/build_linux.py`: Nuitka `--standalone` → `dist/deskpets.dist/`, add
   `packaging/deskpets.desktop` and a 256 px PNG icon, tar as `DeskPets-<ver>-linux-x86_64.tar.gz`.
   Task under `[feature.build.target.linux.tasks]`.
5. Install docs: from source via pixi; tarball + `~/.local/share/applications` desktop entry;
   autostart via `~/.config/autostart/deskpets.desktop`.

### Group D: release (branch `release/0.2.0`)
1. Bump version in `src/__init__.py` and `pixi.toml` to `0.2.0` (test keeps them equal).
2. Build each artifact on its native machine (no cross-compiling): Windows installer, macOS
   arm64 zip, macOS x86_64 zip, Linux tarball. Hash every uploaded file into `SHA256SUMS.txt`.
3. Tag `v0.2.0` on `main`, create the GitHub release with all assets and the per-OS install notes.
4. Final `CLAUDE.md` pass: current state, tech stack, environment table, commands (`build-app`,
   `build-linux`), packaging section per OS, registry of known gaps (Wayland native, GNOME tray,
   no notarization, macOS has no temperature source), next goals (Phase 2).

## 7. Verification

Automated, every PR: CI matrix green on four runners; Windows full suite locally (239 passed,
1 skipped, plus new tests); `--validate` PASS.

Manual checklist, run on Windows (regression), each Mac, Linux X11 and Linux Wayland:

- [x] `pixi run -e pets pets --demo` plays every row; background transparent; no Dock/taskbar entry.
- [x] Drag works only on opaque pixels; click pins the card and greets.
- [x] Position persists across restart; settings file is in the OS-correct directory.
- [x] Hover card shows after 250 ms, anchors below, flips above at screen edges.
- [x] Tray menu: every item works; Poke submenu greys missing rows.
- [x] Click-through ON: clicks reach the app underneath (test on a text editor); tray turns it OFF.
- [?] Always-on-top toggle off/on keeps click-through state.
- [x] macOS: pet stays visible when switching apps, Spaces, and over a full-screen app.
- [x] Hands off for 60 s → `waiting-dozy`; typing for a few seconds → `working-together`.
- [x] Pomodoro finish plays the ping and holds `ready-pleased`.
- [x] At rest the pet idles in `idle-attentive` (no false jump/grumpy).
- [x] Frozen artifact: `--validate` passes from the built app; app launches from the OS launcher.

## 8. Known risks and fallbacks

| Risk | Fallback |
| --- | --- |
| A runtime package has no `osx-64` build for Python 3.14 | Declare Intel macOS unsupported in docs; keep arm64 |
| pyobjc not on conda-forge for 3.14 | `pypi-dependencies` under the osx target |
| `WindowTransparentForInput` does not pass clicks through on some X11 WM | Native XFixes empty input shape via ctypes in `linux.py`, switch strategy to `"native"` |
| Window recreation on flag change makes the Linux pet flicker | Accept; it only happens on toggle |
| Wayland idle DBus not offered by the compositor | `None`; sleep rows unavailable; documented |
| Gatekeeper blocks the unsigned app | Documented `xattr` / "Open Anyway"; from-source path unaffected |
| GitHub Intel macOS runner label retired | Use the current Intel label, or test Intel manually and drop it from CI |

## 9. Critical files

- `pixi.toml`, `pixi.lock`, `pytest.ini`, `.github/workflows/tests.yml` (new)
- `src/core/platform/base.py`, `__init__.py`, `macos.py` (new), `linux.py` (new)
- `src/config.py`, `src/main.py`, `src/ui/pet_window.py`, `src/ui/stats_card.py`, `src/ui/tray.py` (comment only)
- `tests/_env.py`, `tests/_macos.py` (new), `tests/test_platform.py`, `tests/test_pet_window.py`,
  `tests/test_packaging.py`, `tests/test_seam_boundary.py` (new), `tests/README.md`
- `packaging/build_app_macos.py`, `packaging/build_linux.py`, `packaging/DeskPets.icns`,
  `packaging/deskpets.desktop` (all new)
- `CLAUDE.md`, `docs/CROSS-PLATFORM-PLAN.md` (new), `docs/PHASE1-LOG.md`, docs site install pages
