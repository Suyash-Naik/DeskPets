# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project

**LC-pet-stat** — a lightweight, frameless, always-on-top desktop companion in Python. Ships on
Windows today; the macOS and Linux ports are in progress (`docs/CROSS-PLATFORM-PLAN.md`).
Two cat pets, **Layla** and **Chico**, sit on the desktop and react to live system load
(CPU / RAM / swap / GPU / temperature / user idle time) through state-driven sprite animations.
Hovering them shows a semi-transparent stats card.

Spec history: `docs/BuildPlan.md` (original sketch, now superseded in places),
`docs/PHASE1-CONTRACT.md` (**authoritative interface contract** the modules were built against),
`docs/PHASE1-LOG.md` (what was built, what broke, what was measured), `docs/index.md`
(personal write-up), `tests/README.md` (test suite, regression index),
`docs/CROSS-PLATFORM-PLAN.md` (**the executable plan for the macOS/Linux port**: work packages
WP0–WP8, design decisions, acceptance checklist).

## Current state — Phase 1 implemented, cross-platform port in progress, Phase 2 not started

**Phase 1 is built and runnable.** `src/` holds ~6,800 lines; `tests/` holds ~4,800 lines.
Art production and atlas packing are finished: the atlas is in `assets/`.

**v0.1.1 is released** as a Windows installer (`DeskPets-Setup-0.1.1.exe`, unsigned) on GitHub
Releases, with a docs site at suyashnaik.com/DeskPets. See *Packaging and release* and *Next goals*.

**Cross-platform port: groundwork merged (Group A), macOS backend code written (WP5), not yet
verified on a Mac.** The lockfile solves for `win-64`, `osx-arm64`, `osx-64` and `linux-64`; the
platform seam has the hooks the backends need (see *Platform seam*); a CI matrix runs the fast
suite on all four (green on all four after Group A). `src/core/platform/macos.py` exists and is
selected on `darwin`; its logic is tested on every OS against fake pyobjc modules, and its real
tests run on CI's macOS runners. It is **not built** in the plan §7 sense until the manual
checklist passes on the Apple Silicon and Intel Macs. Linux still runs on `NullBackend` (no
click-through, no idle-driven sleep rows) until WP7.

First Mac run (2026-12-03, `--debug` log) found three bugs, now fixed: disk usage read the
hard-coded `C:/` (now `config.DISK_USAGE_PATH`, the home directory's volume); the pets sat in
`blocked-grumpy` at rest because macOS swap percent is high on an idle machine (the swap gate now
takes `platform.memory_pressure_percent()` when the backend has one: macOS maps
`kern.memorystatus_vm_pressure_level` 1/2/4 → 0/50/100); and the card asked Qt for a missing
Windows font, costing ~260 ms of alias lookup (`_overlay.ui_font_families()` filters to installed
families).

Verified on Windows, 2026-12-03 (after WP5 code and the first-Mac-run fixes):

| Check | Result |
| --- | --- |
| `pixi run -e pets python -m src.main --validate` | `PASS (0 block, 0 warn)` — 1920×2080, 82 frames in 10 animations |
| `pixi run -e dev test` (full, 64 s) | **300 passed, 10 skipped** (9 real-macOS tests; 1 tray test that needs an atlas missing a row) |

Config constants that were tuned after the spec table, and are pinned at their current values in
the tests: `IDLE_DOZY_S = 60` (was 5 min), `CPU_MODERATE_MIN = 1.0` (not read anywhere in `src/`;
the moderate gate is `BAND_CPU_MODERATE = (20, 14)`) and `RAM_HIGH = 55` (only turns the **card's
RAM meter** red; the real RAM state gate is `BAND_RAM_HIGH = (85, 80)`, asserted separately).

The repo **is** `git init`-ed (`main`). The `--demo` flag is committed.

## Tech stack

| Concern | Choice |
| --- | --- |
| Language | Python 3.14 (`>=3.14.7,<3.15`, pinned in `pixi.toml`) |
| GUI | PyQt6 `>=6.8.1,<7` — frameless, `WA_TranslucentBackground`, always-on-top, `Qt.Tool`, click-through via the platform seam |
| Metrics | `psutil >=7.0.0` (CPU/RAM/swap/disk/battery), `nvidia-ml-py >=13.610.43` (NVIDIA GPU load/VRAM/temp) |
| Platform APIs | Confined to `src/core/platform/`. **Built:** Windows `ctypes` (`GetLastInputInfo`, ex-style get/set). **Written, awaiting Mac verification:** macOS `pyobjc-framework-cocoa`/`-quartz` (`macos.py`). **Planned:** Linux Qt `WindowTransparentForInput` + X11/DBus idle (WP7) |
| Sprites | Atlas PNG decoded and sliced with Qt's own `QImage` — **Pillow is not a runtime dependency** |
| Frame QA | `tools/frame_qa.py` (checks) + `tools/frame_qa.ipynb` (napari review) |
| Tests | pytest `>=9.1.1`, `pytest.ini`, markers `slow` / `windows` / `macos` / `linux` |
| CI | `.github/workflows/tests.yml`: fast suite + `--validate` on Windows, macOS arm64, macOS x86_64 (`macos-15-intel`), Linux (Xvfb) |
| Env | pixi + `pixi.toml`, platforms `win-64`, `osx-arm64`, `osx-64`, `linux-64` |

Distribution decision for macOS: **no Apple Developer account, no notarization.** macOS users run
from source via pixi or use an ad-hoc-signed, unnotarized `.app` (plan WP6).

## Environment

| OS | Status |
| --- | --- |
| Windows 10/11 x64 | **Supported**, released (v0.1.1) |
| macOS arm64 / x86_64 | Envs install and CI runs the tests; backend written (WP5), hardware checklist and packaging pending (WP6) |
| Linux x86_64 (X11, Wayland via XWayland) | Envs install and CI runs the tests; backend **not built** (WP7–WP8) |

Environment manager is [pixi](https://pixi.sh) via `pixi.toml` — not venv, bare pip, conda, or
`pyproject.toml`. `pixi.lock` is committed and solves for all four platforms (`pixi lock` from any
OS re-solves them all; CI uses `locked: true`, so a stale lock fails the build).

Four environments, split on purpose (`no-default-feature = true` on `pets`, `dev` and `build` is
load-bearing — without it pixi folds napari/Jupyter/Pillow into them):

| Environment | Holds | Purpose |
| --- | --- | --- |
| `pets` | python, pyqt6, psutil, nvidia-ml-py | lean runtime (no numpy: it was only used for content bounds, removed to shrink the installer) |
| `dev` | the `pets` pins **mirrored** + pytest | test suite; `test_packaging.py` fails if the pins drift |
| `build` | the `pets` pins + nuitka | freezes the app and builds the installer (`build-exe`, `build-installer`) |
| default | napari, jupyterlab, ipywidgets, pillow, numpy, pyqt6 | art pipeline; the app never touches it |

`pets`, `dev` and `build` share one `solve-group`, so tests run against the versions the app ships.
OS-only runtime deps go in target tables (`[feature.pets.target.osx.dependencies]`: pyobjc) and
are **mirrored** into `dev` and `build` like the flat pins; `test_packaging.py` checks the target
tables too and that pyobjc is never declared outside an `osx` target.

Commands:

```powershell
pixi install                                   # materialize envs from pixi.lock
pixi run -e pets pets                          # launch the pets
pixi run -e pets pets --validate               # atlas check, no GUI, exit 1 on failure
pixi run -e pets pets --debug                  # verbose logging
pixi run -e pets pets --demo [SECONDS]         # cycle every available animation (default 4 s each)
pixi run -e pets python -m src.core.sprite_loader -v   # per-frame atlas report
pixi run -e dev test                           # full suite (~60 s)
pixi run -e dev test -m "not slow"             # fast subset (~6 s) — use while editing
pixi run -e dev test -m "not windows"          # skip tests needing a real HWND (also: macos, linux)
pixi lock                                      # re-solve all four platforms after editing pixi.toml
pixi run -e build build-exe                    # Nuitka freeze -> dist/deskpets.dist/ (needs MSVC build tools)
pixi run -e build build-installer              # freeze + Inno Setup -> dist/DeskPets-Setup-<version>.exe
pixi run -e build build-app                    # macOS only: ad-hoc-signed dist/DeskPets.app + zip per chip (needs Xcode CLT)
pixi run make-icons                            # re-render packaging/DeskPets.icns + deskpets.png from the atlas (Pillow)
pixi run check                                 # frame QA over every art sequence (exit 1 = blocked)
pixi run check <Sequence> [--json] [-v]
pixi run qa                                    # frame QA notebook in JupyterLab
```

**Do not run project code through bare `python` or `pip`.** `python` on PATH is a pixi global
env and `pip` targets a separate CPython 3.10; neither is the project env. Always `pixi run`.

`QT_QPA_PLATFORM`: if set by the user it always wins. Otherwise `main.py` asks the backend
(`platform.preferred_qt_platform()`) before creating `QApplication`; the Linux backend will
answer `xcb` on a Wayland session (WP7). Tests on a headless Linux box need `xvfb-run`.

## What is implemented in `src/`

```
src/
  main.py                 PetApp wiring + CLI (--debug, --validate, --demo). No behaviour of its own.
  config.py               every tunable + Settings persistence
  core/
    sprite_loader.py      atlas JSON+PNG -> validated SpriteSheet of QPixmap frames (890 lines)
    animator.py           drift-compensated per-frame QTimer player
    state_machine.py      metrics -> state: ladder, Schmitt bands, dwell, overrides, flourishes
    telemetry.py          worker-thread metrics sampling + 250 ms input sub-sampler
    platform/             OS seam: base.py (ABC + NullBackend + hooks), windows.py (ctypes), macos.py (pyobjc),
                          __init__.py (linux.py: planned, WP7)
  ui/
    _overlay.py           shared frameless/translucent/on-top flag recipe
    pet_window.py         overlay window, alpha-aware drag, click-through, position persistence
    stats_card.py         hover/pinned card, hand-painted shadow, glyph painters (1,212 lines)
    tray.py               QSystemTrayIcon + menu, async install with retry
tests/                    14 modules, see tests/README.md
tools/frame_qa.py         art QA gate
```

### Behaviour as built

- **Atlas loader.** Reads per-frame `x/y/width/height` and `duration_ms` verbatim from JSON —
  never computes `col * frame_width`. Validates schema version (`{1}`), verifies sha256,
  warns/blocks via an `AtlasReport` (same verdict vocabulary as `frame_qa`), computes opaque
  content bounds in pure Python (no numpy), exposes `alpha_at()` for hit-testing, and `require()` as the one
  place that asserts which rows the app needs. `AssetsMissingError` / `AtlasValidationError`
  give one clear failure at startup.
- **Animator.** Honours authored per-frame durations (measured worst error 2.0 ms), compensates
  drift (−0.012 % over 3 loops), drops missed beats instead of machine-gunning after a stall,
  pauses when the window is hidden. Non-looping rows **hold** the last frame and emit
  `sequence_finished`; it never reverts on its own.
- **State machine.** Ten states. Priority ladder, first match wins: `blocked-grumpy`
  (temp or swap) → `running-playful-jump` (CPU or RAM high) → sleep rows (idle ≥ 60 s dozy /
  ≥ 900 s deep sleep, both gated on CPU not moderate) → `working-together` (sustained input)
  → `running-playful-roll` (CPU moderate) → `idle-attentive` (unconditional default).
  `working-together` outranks the moderate roll since 2026-12 (typing in a browser alone holds
  a Mac at ~30 % CPU); heavy load and alarms still outrank it.
  Every numeric gate is a **Schmitt band** (`config.BAND_*`: CPU-high 80/70, RAM-high 85/80,
  CPU-moderate 20/14, swap 30/22, temp 80/75); the two CPU bands see the mean of the last
  `CPU_SMOOTHING_SAMPLES = 4` readings (~6 s), the card and the ready-pleased latch see raw
  readings. Plus `MIN_STATE_DWELL_MS = 4000`; escalations
  (by `PRIORITY`) bypass dwell. Timed **overrides** (poke menu, greeting, flourishes) expire on
  a single-shot timer that re-arms if it fires early. `ready-pleased` fires from a latch:
  CPU ≥ 60 % for ≥ 8 s, then ≤ 20 % for 2 samples. **Idle flourishes** every ~5 min ± 30 s,
  weighted pool roll 6 / stroll 3 / wave 1 — load-mapped rows are deliberately excluded so the
  pet stays readable as a monitor. While in the moderate band, `running-busy-play` plays every
  ~25 s ± 5 s. The idle schedule is **not** reset when the pet briefly leaves idle.
- **Optional rows.** `OPTIONAL_STATES = {working-together}`. `main.py` calls
  `set_available_states(sheet.names())`; four independent filters make an absent row
  unreachable, so a state can ship before its art. `REQUIRED_STATES` is derived.
- **Telemetry.** `TelemetryService` owns a `QThread` + `_TelemetryWorker` driven by a `QTimer`
  (1500 ms default, clamped 500–10,000 ms). Non-blocking `cpu_percent(interval=None)`, primed.
  Emits a frozen `Metrics` (CPU, RAM, swap, disk every 20 ticks, temp, `GpuSample`,
  `BatterySample`, idle seconds). GPU and temperature providers are **lazily probed Protocols**
  with Null fallbacks; a GPU provider is dropped after 3 consecutive errors. A separate 250 ms
  sub-sampler on the same thread emits a latched `input_activity_changed(bool)` (enter at ≥ 75 %
  of a 1 s window, 2.2 s idle grace), measured against `QElapsedTimer`, not nominal ticks.
  `stop()` is `quit()` + `wait()`; measured 2–15 ms, second call a no-op.
- **Input detection is non-invasive by design.** System idle-time queries only:
  `GetLastInputInfo` on Windows, `CGEventSourceSecondsSinceLastEventType` on macOS (no
  permission needed; planned on Linux: XScreenSaver / DBus idle monitors). No keyboard hook, `GetAsyncKeyState` polling, Raw
  Input, macOS event taps, or anything needing an Accessibility/Input Monitoring permission. Do
  not add any.
- **Pet window.** 192×208 (the atlas frame box, read from JSON). Direct `paintEvent` (no
  `QLabel` margins), try/except net around paint. `set_flag_override()` is the **only** way
  to change window flags and re-applies native state after the HWND is recreated
  (`_apply_native_state`: click-through for the `native` strategy, then `platform.prepare_window`).
  Left-drag with click-vs-drag split by `startDragDistance()`; drag starts only on an opaque
  pixel; click pins the card and plays a greeting; drag greets on drop. Position persists per
  screen and is clamped/revalidated on monitor changes. Optional integer render scale.
- **Click-through.** Only enabled when a tray icon exists, so there is always a way back. Who does
  the work is `platform.click_through_strategy()`: `native` (Windows: `WS_EX_TRANSPARENT` with
  OS read-back; macOS: `NSWindow.setIgnoresMouseEvents_` with read-back, main thread only —
  Qt's Cocoa plugin rewrites that property on every `setWindowFlags`, which is why
  `_apply_native_state` re-applies it), `qt-flag` (Linux, planned:
  `PetWindow` sets `Qt.WindowType.WindowTransparentForInput` through `set_flag_override`), or
  `none`. Measured on Qt 6: on a top-level, `WA_TransparentForMouseEvents` makes Qt re-add
  `WindowTransparentForInput` on every `setWindowFlags`, so the `qt-flag` path clears the attribute
  **before** clearing the flag. The `qt-flag` path is simulated on every OS by
  `test_pet_window.py`.
- **Stats card.** CPU and RAM always; GPU, VRAM, temperature, battery, disk rows appear only if
  the hardware provides them (structurally absent GPU omits the row; a failed sample keeps a
  greyed one). Per-state title/subtitle/accent/glyph from `config.STATE_PRESENTATION`
  (data-driven; unknown template keys degrade to an em-dash). Hover with 250 ms show / 700 ms
  hide delays, 120/160 ms fades, anchors below the pet and flips above at screen edges, can be
  pinned. Hand-painted 18-layer shadow in a 29 px transparent margin — use `card_rect()`, not
  `width()`, for the visible card. Surface alpha 242.
- **Tray.** Click-through, Show pet, Show stats card, Always on top (checkable);
  **Poke the pets** submenu (one entry per state, greyed if the atlas lacks the row);
  Reset position; Quit. Double-click is the "give me my pet back" gesture: shows the pet if hidden,
  raises it, and turns click-through off. Single left-click is ignored. Installed asynchronously with a 2 s retry; icon
  built from the idle sprite with a drawn fallback.
- **Settings.** `<config_base>/LC-pet-stat/settings.json`, where `platform.config_base()` is
  `%APPDATA%` on Windows, `~/Library/Application Support` on macOS, `$XDG_CONFIG_HOME` or
  `~/.config` elsewhere (override the whole directory with `$LC_PET_STAT_CONFIG_DIR`). Atomic write with read-back verification, tolerant parse, unknown
  keys ignored, never deletes a bad file. Saved on drag-finish and on quit.
- **Pomodoro.** Play/stop button (stop square while running; clicking cancels, there is no pause) in the stats-card header (left of the state glyph) and a tray
  "Start/Stop Pomodoro" item. `core/pomodoro.py` (`PomodoroTimer`, monotonic deadline, 1 s display
  ticker, not persisted) runs `config.POMODORO_WORK_MS` (45 min); on finish `PetApp` plays
  `platform.play_ping()` (winsound via the Windows backend; QtMultimedia is not in the env) and
  forces `ready-pleased` for `POMODORO_DONE_MS` (5 min) via `trigger_state`. The hold outranks the
  whole ladder, `blocked-grumpy` included. `_install_override` never shortens a live hold of the
  same state, so a click's 1.5 s greeting cannot cut the 5 min short.
- **`--demo`.** Cycles every available state through the poke override, each held for
  `DEMO_HOLD_MS` (4 s) or the given seconds (minimum 500 ms).
- **Platform seam.** No file outside `core/platform/` may import `ctypes`, `winsound`, `winreg`,
  `msvcrt`, `objc`, `AppKit`, `Foundation`, `Quartz`, or the stdlib `platform` module, or read
  `sys.platform` / `os.name`; no file outside `telemetry.py` may import `psutil`. **Enforced** by
  `tests/test_seam_boundary.py` (AST walk). No file in `src/` may hard-code sprite geometry
  (`192`, `208`, `8`, `9`, `74`). `NullBackend` degrades an unported OS with a single warning.
  Package-level API (callers never see a backend object): `supports_click_through`,
  `unsupported_reason`, `native_handle`, `set_click_through`, `set_always_on_top`,
  `get_idle_seconds`, `play_ping`, `memory_pressure_percent` (telemetry worker; `None` = use
  swap percent), plus the port hooks `click_through_strategy`,
  `preferred_qt_platform` (before `QApplication`), `prepare_app` (once, after it),
  `prepare_window` (after every show / flag change / screen change of the pet, and every show of
  the card), `config_base`. Every wrapper never raises; base-class defaults are no-ops, so
  Windows behaviour is unchanged. `default_config_base()` is a pure helper tested for every OS.

### State and trigger summary (as implemented)

| Row | State | Frames | Trigger in code |
| --- | --- | ---: | --- |
| 0 | `idle-attentive` | 8 | default; plus idle flourish host |
| 1 | `running-playful-roll` | 8 | CPU moderate band; also the main idle flourish |
| 2 | `running-playful-jump` | 10 | CPU ≥ 80 (band 80/70) or RAM ≥ 85 (band 85/80) |
| 3 | `waiting-deep-sleep` | 8 | idle ≥ 900 s, CPU not moderate |
| 4 | `waiting-dozy` | 8 | idle ≥ 60 s, CPU not moderate |
| 5 | `blocked-grumpy` | 8 | temp ≥ 80 °C (GPU, via NVML) or swap ≥ 30 % |
| 6 | `needs-input-sad` | 8 | **no automatic trigger** — tray "Poke the pets" only |
| 7 | `running-busy-play` | 8 | one-shot flourish (`loop: false`, holds last frame) |
| 8 | `ready-pleased` | 8 | CPU spike (≥ 60 % for ≥ 8 s) then calm; also click/drag greeting |
| 9 | `working-together` | 8 | sustained keyboard/mouse activity, no heavy load or alarm (outranks the moderate roll) |

## Asset pipeline

`assets/` conventions are unchanged and must be followed. Full process:
`docs/codex-animation-pipeline-guide.md`; check docs: `assets/README.md`. `AGENTS.md` holds the
current atlas contract and QA registry.

```
assets/
  layla-and-chico-pet-spritesheet.png/.json   the only two files the runtime needs
  gen-image/<Sequence>/                       one folder per animation sequence
    00-inputs/ 01-generated-sequence/ 02-extracted-frames/ 03-qa-reference/ 04-integration-notes/
  codex/                                      packing scripts, run-001/002, delivery-001, backups
  gen-gifs/                                   legacy 192×208 GIFs
```

- **Numbered stage folders**; never flatten. **Revisions additive**; never overwrite art.
- Registered frames are **320×320**; identify them by size, **never by filename suffix**.
- Atlas packing: one uniform 0.6 nearest-neighbour scale 320→192, padded (0,8) to 192×208.
  The atlas is **packed outside `src/`** by scripts in `assets/codex/scripts/`.
- Registration contract: x=160 on the largest 4-connected component, baseline y=291 (inclusive),
  one shared scale per sequence; airborne/rolling sequences keep vertical motion.
- `sequence-spec.json` is the source of truth for a sequence. QA GIFs are not production assets.
- Run `pixi run check` after registration and again once the spec exists.

### Sequence registry

Live version: `pixi run check`. Last recorded in `AGENTS.md` (2026-09-14):

| Sequence | Row | Layout | QA |
| --- | --- | --- | --- |
| `Chico-alert` | 0 | aligned-03 | pass |
| `Layla-ball-rolling` | 1 | aligned-03 | pass with warnings (0 block, 8 warn) |
| `Chico-jump` | 2 | normalized-02 | warn — limited lift, anchor-x, malformed trailing escape in spec |
| `Chico-layla-nap` | 3 | aligned-03 | pass |
| `Layla-sleeping` | 4 | normalized-02 | warn — anchor-x, content height |
| `Layla-chico-mad` | 5 | normalized-02 | pass |
| `Chico-sad` | 6 | aligned-03 | warn — baseline |
| `Layla-strolling` | 7 | aligned-03 | warn — edge frames 6–8; atlas uses corrected extraction in `assets/codex/run-002/derived/` |
| `Layla-Chico-Wave` | 8 | aligned-03 | pass |
| `Layla-Chico-Working` | 9 | aligned-03 | pass; visual deviations recorded separately |

## Known gaps (carry forward, do not silently fix)

1. **Tuned-constant trap:** `config.RAM_HIGH` (card colour) and `BAND_RAM_HIGH` (state gate) are different numbers on purpose; the tests assert both.
2. **`Chico-jump` has 0 px of lift.** Every frame's bbox bottom is at exactly y=182 in the atlas;
   the arc was erased by per-frame bottom pinning. A fix needs a per-frame `draw_offset` in the
   atlas JSON applied through `Frame.offset` — not a row-2 special case.
3. **`needs-input-sad` has no trigger.** Reachable only from the tray. Reserved for Phase 2.
4. **CPU temperature has no Windows source.** `psutil.sensors_temperatures()` does not exist
   on Windows. `blocked-grumpy` fires on **GPU** temp (NVML) or swap only. Needs
   LibreHardwareMonitor. Non-NVIDIA GPUs are unsupported.
5. **`SWAP_HIGH = 30` is a guess**, unvalidated under real memory pressure.
6. **Pixel art is stretched 1.5×** on a DPR-1.5 display (non-integer device pixels). The
   `DEVICE_PIXEL_SNAP` path described in the log is **not implemented**.
7. **`ready-pleased` flashes `idle-attentive` for one ~1.5 s sample** before firing.
8. **No global hotkey** as a second click-through escape hatch (`RegisterHotKey`, Phase 2).
9. **`running-busy-play` ends with Layla out of frame** and must stay one-shot; the log wants it
   redrawn to loop in before Phase 2.
10. **Working row:** spec says 1800 ms total, timings sum to 1300 ms; art exceeds the original
    palette cap; frame 5 has a detached 101-px tail fragment.
11. **Idle-attentive depends on RAM not gating it** (box idles ~70 % RAM). An adaptive threshold is
    a Phase 2/3 item.
12. **Not tested:** visual appearance, multi-monitor, real sustained load, long-running
    behaviour, sleep/resume, `working-together` end-to-end latency. Slow-test timing tolerances were derived from
    measurements on one machine.
13. **macOS backend unverified on hardware; Linux backend not built** (plan WP6–WP8). macOS:
    `macos.py` is written and CI-tested; the manual checklist, threshold calibration and the
    `.app` build are pending. The macOS menu bar never sends a double-click, so the tray menu
    ("Show pet", "Click-through") is the escape hatch there.
    Native Wayland is out of scope (no global window positioning); Linux will run through
    XWayland. GNOME needs the AppIndicator extension for a tray, and without a tray click-through
    stays off by design.
14. **Historical scripts** under `assets/codex/scripts/` reference old paths — inspect before
    rerunning; they do not safely rebuild the current atlas.
15. `Segoe UI Variable Text` is not installed on the dev box; the card is judged on `Segoe UI`.

## Packaging and release

- `packaging/`: `build_exe.py` (Nuitka, strict exclusions, atlas JSON+PNG only), `build_installer.py`,
  `DeskPets.iss` (Inno Setup: per-user, Start Menu, uninstaller, opt-in autostart, "launch now"
  unticked), `deskpets.py` (launcher), `DeskPets.ico`, `VM-TESTING.md` (Hyper-V test guide).
- macOS (WP6, written, not yet run on a Mac): `build_app_macos.py` (Nuitka `--mode=app`,
  `--macos-app-mode=ui-element`, ad-hoc signed by Nuitka; runs the built binary with `--validate`,
  `codesign --verify`, `ditto` zip `DeskPets-<ver>-macos-<arch>.zip`). It reuses `ATLAS`/`EXCLUDED` from
  `build_exe.py`. `DeskPets.icns` and `deskpets.png` (Linux, 256 px) are rendered from the `ready-pleased` frame
  by `make_icons.py` and committed. `config.app_root()` falls back to `Contents/Resources` in a bundle.
- **Frozen paths:** use `config.app_root()` / `resource_path()` (exe directory when frozen), never
  the working directory. The version lives in `src/__init__.py` and `pixi.toml` (a test keeps them equal).
- **No numpy at runtime.** Sprite content bounds are pure Python (`sprite_loader._content_rect`).
- Settings stay in `%APPDATA%\LC-pet-stat`; the installer never deletes them.
- The installer is **unsigned** (SmartScreen warns). Builds are not reproducible: hash the exact
  file you upload. Releases are a tag on `main` plus the installer and `SHA256SUMS.txt`.
- Squash-merged branches must not be reused: make a fresh branch from `main` for each PR.
- Details and measurements: `docs/internals/how-it-works.qmd` (Building the app).

## Next goals (in order)

1. **Minor fixes:** code signing (SignPath Foundation, after the first release), a 256 px size in
   `DeskPets.ico`, a tag-triggered release workflow, and feedback from other people's machines.
   A second-instance guard was considered and **deliberately not added**; revisit only if people
   report double pets.
2. **macOS, then Linux port.** Follow `docs/CROSS-PLATFORM-PLAN.md` in order: Group A
   (groundwork, done) → Group B (macOS backend, calibration, unsigned `.app`) → Group C (Linux
   backend, verification, tarball) → Group D (v0.2.0 release). No Apple Developer account:
   macOS ships unnotarized and from source. Do not describe a backend as built until its manual
   checklist (plan §7) has passed on real hardware (Apple Silicon Mac, Intel Mac, Linux desktop).
3. **Phase 2** (below).

## Phase 2 (not implemented)

Exploratory only: a small chat window connecting Layla and Chico to LLMs with carefully scoped
MCP tools (including a personal vault), keeping actions visible and under user control. Nothing
exists in the repo for this yet. Do not describe it as built.

## Defects fixed from the BuildPlan §4 prototype (all done — see `docs/PHASE1-LOG.md`)

`QImage` use-after-free and missing `bytesPerLine` (removed Pillow from runtime) · `SubWindow`
→ `Qt.Tool` · `QLabel` 9 px margins · `while True` telemetry thread · blocking
`cpu_percent(interval=1)` · thresholds 30/75 vs table and no hysteresis · bare-filename asset
paths. Each has a named regression test in `tests/README.md`'s index.

## Generated files — validate before handing them over

If a format has a validator or builder library, use it; do not hand-author serialized output.
Content that parses is not content that conforms. Round-trip everything: write, re-read with the
real parser, assert it matches (`config.save_settings` does this).

- **Notebooks**: `nbformat.v4.new_notebook()` / `new_code_cell()`, finish with
  `nbformat.validate()`. (A hand-written notebook once lacked the cell `id`s nbformat ≥ 4.5 needs.)
- **JSON** (`sequence-spec.json`, atlas): UTF-8, no BOM, no trailing text.
- **Run the artifact before calling it done.** Every substantive defect in this repo — including
  the exit-code-9 `QPoint`/`QPointF` crash and the inverted pause wiring — surfaced from
  execution, not from reading.

## Working conventions

- Run everything through `pixi run`; never `pip install` into global interpreters.
- OS-specific code lives only in `src/core/platform/` (enforced by `test_seam_boundary.py`). If a
  widget needs OS behaviour, add a seam hook with a no-op default instead of branching.
- Every change must keep the four-OS CI matrix green; a test that cannot run on some OS gets a
  `skipif` with a reason (`tests/_env.py`), never a deletion.
- Thresholds, intervals and timings live in `config.py` / the atlas JSON, never inline in widgets.
- Telemetry and I/O stay on the worker thread; **never touch widgets or call psutil across
  threads**. Signals are `snake_case`; modules start with `from __future__ import annotations`;
  public classes/functions docstring which thread may call them; frozen+slots dataclasses.
- Tests inject the clock (`StateMachine.evaluate(m, now)`) and seed the flourish RNG; the user's
  real settings file must never be touched (`$LC_PET_STAT_CONFIG_DIR`).
- Don't regenerate or overwrite art; add a new `revision-NN/`. Back up before any atlas update.
- Run `pixi run check` after extracting frames and before generating a QA sheet or GIF.
- When a sequence lands, update the registry here and in `AGENTS.md`.
