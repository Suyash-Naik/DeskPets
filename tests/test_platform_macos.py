"""`src/core/platform/macos.py` -- the macOS backend.

Two halves, like `test_platform.py`:

* **Portable logic tests** import the backend against *fake* ``objc`` / ``AppKit`` / ``Quartz``
  modules, so the read-back rules, the main-thread guard, the idle sanity checks and the
  "never raises" contract are checked on every CI runner, Windows and Linux included. They
  prove the logic, not that AppKit behaves as assumed.
* **Real tests** (`macos` marker) run against pyobjc and a real `NSWindow`, reading state back
  through `tests/_macos.py`, and check the backend's spelled-out constants against pyobjc's
  metadata. They are what CI's macOS runners add.
"""

from __future__ import annotations

import importlib
import logging
import sys
import threading
import types
from collections.abc import Callable, Iterator

import pytest

from src.core import platform as seam
from src.core.platform.base import NullBackend

from ._env import requires_macos

_MODULE = "src.core.platform.macos"


# =============================================================================================
# Fakes
# =============================================================================================


class FakeWindow:
    """Just enough `NSWindow` for the backend: three properties with getters and setters."""

    def __init__(self, *, honour_ignores: bool = True, collection: int = 0) -> None:
        self.ignores = False
        self.collection = collection
        self.hides = True
        self.honour_ignores = honour_ignores
        self.set_calls: list[str] = []

    def ignoresMouseEvents(self) -> bool:  # noqa: N802 - mirrors AppKit
        return self.ignores

    def setIgnoresMouseEvents_(self, value: bool) -> None:  # noqa: N802
        self.set_calls.append("ignores")
        if self.honour_ignores:
            self.ignores = bool(value)

    def collectionBehavior(self) -> int:  # noqa: N802
        return self.collection

    def setCollectionBehavior_(self, value: int) -> None:  # noqa: N802
        self.set_calls.append("collection")
        self.collection = int(value)

    def hidesOnDeactivate(self) -> bool:  # noqa: N802
        return self.hides

    def setHidesOnDeactivate_(self, value: bool) -> None:  # noqa: N802
        self.hides = bool(value)


class FakeCocoa:
    """State shared by the three fake modules; one per test."""

    def __init__(self) -> None:
        self.windows: dict[int, FakeWindow | None] = {}
        self.main_thread = True
        self.idle_value: float = 12.5
        self.idle_args: list[tuple[int, int]] = []
        self.policy: list[int] = []
        self.policy_result = True
        self.sound_played: list[str] = []
        self.sound_available = True
        self.beeps = 0
        self.explode = False

    def modules(self) -> dict[str, types.ModuleType]:
        cocoa = self

        objc_mod = types.ModuleType("objc")

        class _View:
            def __init__(self, ptr: int) -> None:
                self._ptr = ptr

            def window(self) -> FakeWindow | None:
                return cocoa.windows.get(self._ptr)

        def objc_object(*, c_void_p: object) -> _View:
            if cocoa.explode:
                raise RuntimeError("objc boom")
            return _View(int(getattr(c_void_p, "value", c_void_p) or 0))

        objc_mod.objc_object = objc_object

        appkit = types.ModuleType("AppKit")

        class NSThread:
            @staticmethod
            def isMainThread() -> bool:  # noqa: N802
                return cocoa.main_thread

        class _App:
            def setActivationPolicy_(self, value: int) -> bool:  # noqa: N802
                if cocoa.explode:
                    raise RuntimeError("policy boom")
                cocoa.policy.append(value)
                return cocoa.policy_result

        class NSApplication:
            @staticmethod
            def sharedApplication() -> _App:  # noqa: N802
                return _App()

        class _Sound:
            def __init__(self, name: str) -> None:
                self.name = name

            def play(self) -> bool:
                cocoa.sound_played.append(self.name)
                return True

        class NSSound:
            @staticmethod
            def soundNamed_(name: str) -> _Sound | None:  # noqa: N802
                if cocoa.explode:
                    raise RuntimeError("sound boom")
                return _Sound(name) if cocoa.sound_available else None

        def ns_beep() -> None:
            cocoa.beeps += 1

        appkit.NSThread = NSThread
        appkit.NSApplication = NSApplication
        appkit.NSSound = NSSound
        appkit.NSBeep = ns_beep

        quartz = types.ModuleType("Quartz")

        def seconds_since(state: int, event_type: int) -> float:
            if cocoa.explode:
                raise RuntimeError("quartz boom")
            cocoa.idle_args.append((state, event_type))
            return cocoa.idle_value

        quartz.CGEventSourceSecondsSinceLastEventType = seconds_since
        return {"objc": objc_mod, "AppKit": appkit, "Quartz": quartz}


@pytest.fixture
def fake() -> Iterator[tuple[FakeCocoa, types.ModuleType]]:
    """`(cocoa, macos_module)`: the backend module imported against fake pyobjc modules.

    Every touched `sys.modules` entry is restored afterwards, so on a real Mac the genuine
    pyobjc modules (and the genuine backend module the seam already imported) come back.
    """
    cocoa = FakeCocoa()
    names = ("objc", "AppKit", "Quartz", _MODULE)
    saved = {name: sys.modules.get(name) for name in names}
    try:
        sys.modules.pop(_MODULE, None)
        sys.modules.update(cocoa.modules())
        module = importlib.import_module(_MODULE)
        yield cocoa, module
    finally:
        for name, original in saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


# =============================================================================================
# Portable logic tests
# =============================================================================================


def test_click_through_is_applied_and_verified(fake) -> None:
    cocoa, mod = fake
    cocoa.windows[0x1000] = window = FakeWindow()
    backend = mod.MacOSBackend()

    assert backend.name == "macos"
    assert backend.click_through_strategy == "native"
    assert backend.supports_click_through() is True
    assert backend.unsupported_reason() == ""

    assert backend.set_click_through(0x1000, True) is True
    assert window.ignores is True
    assert backend.set_click_through(0x1000, False) is True
    assert window.ignores is False


def test_click_through_is_idempotent_without_redundant_writes(fake) -> None:
    cocoa, mod = fake
    cocoa.windows[0x1000] = window = FakeWindow()
    backend = mod.MacOSBackend()

    assert backend.set_click_through(0x1000, True) is True
    assert backend.set_click_through(0x1000, True) is True
    assert window.set_calls.count("ignores") == 1


def test_click_through_reports_a_read_back_mismatch(fake) -> None:
    """The tray reflects reality: a window that ignores the setter must yield False."""
    cocoa, mod = fake
    cocoa.windows[0x1000] = FakeWindow(honour_ignores=False)
    assert mod.MacOSBackend().set_click_through(0x1000, True) is False


@pytest.mark.parametrize("handle", [0, 0x2000])
def test_click_through_without_a_window_is_false(fake, handle: int) -> None:
    """0 is rejected outright; an unmapped view has no window yet (`window()` is nil)."""
    cocoa, mod = fake
    cocoa.windows[0x2000] = None
    assert mod.MacOSBackend().set_click_through(handle, True) is False


def test_window_hooks_refuse_off_the_main_thread(fake) -> None:
    """AppKit is main-thread only; the guard must stop the call before it touches the window."""
    cocoa, mod = fake
    cocoa.windows[0x1000] = window = FakeWindow()
    cocoa.main_thread = False
    backend = mod.MacOSBackend()

    assert backend.set_click_through(0x1000, True) is False
    assert backend.prepare_window(0x1000) is False
    assert window.set_calls == []


def test_window_hooks_never_raise(fake, caplog: pytest.LogCaptureFixture) -> None:
    cocoa, mod = fake
    cocoa.explode = True
    backend = mod.MacOSBackend()
    with caplog.at_level(logging.CRITICAL):
        assert backend.set_click_through(0x1000, True) is False
        assert backend.prepare_window(0x1000) is False
        assert backend.prepare_app() is None
        assert backend.get_idle_seconds() is None
        assert backend.play_ping() is False


def test_prepare_window_sets_the_overlay_bits_and_clears_conflicts(fake) -> None:
    cocoa, mod = fake
    conflicting = mod.NSWindowCollectionBehaviorMoveToActiveSpace \
        | mod.NSWindowCollectionBehaviorFullScreenPrimary
    unrelated = 1 << 2  # Managed: someone else's bit, must survive
    cocoa.windows[0x1000] = window = FakeWindow(collection=conflicting | unrelated)
    backend = mod.MacOSBackend()

    assert backend.prepare_window(0x1000) is True
    assert window.collection & mod.OVERLAY_COLLECTION_BITS == mod.OVERLAY_COLLECTION_BITS
    assert window.collection & conflicting == 0
    assert window.collection & unrelated
    assert window.hides is False

    # Idempotent: the second call writes nothing.
    calls = window.set_calls.count("collection")
    assert backend.prepare_window(0x1000) is True
    assert window.set_calls.count("collection") == calls


def test_collection_behavior_helper_is_pure(fake) -> None:
    _, mod = fake
    assert mod.collection_behavior_for_overlay(0) == mod.OVERLAY_COLLECTION_BITS
    once = mod.collection_behavior_for_overlay(0xFFFF)
    assert mod.collection_behavior_for_overlay(once) == once


def test_prepare_app_asks_for_the_accessory_policy(fake, caplog) -> None:
    cocoa, mod = fake
    backend = mod.MacOSBackend()
    backend.prepare_app()
    assert cocoa.policy == [mod.NSApplicationActivationPolicyAccessory] == [1]

    cocoa.policy_result = False
    with caplog.at_level(logging.WARNING, logger=_MODULE):
        backend.prepare_app()
    assert any("Dock icon" in r.getMessage() for r in caplog.records)


def test_idle_asks_quartz_for_any_input_in_the_combined_session(fake) -> None:
    cocoa, mod = fake
    assert mod.MacOSBackend().get_idle_seconds() == 12.5
    assert cocoa.idle_args == [(0, 0xFFFFFFFF)]


@pytest.mark.parametrize("raw", [-1.0, 1e12, float("nan")])
def test_implausible_idle_is_unknown_not_zero(fake, raw: float) -> None:
    """`None`, never 0.0: zero would read as 'the user just typed' forever."""
    cocoa, mod = fake
    cocoa.idle_value = raw
    assert mod.MacOSBackend().get_idle_seconds() is None


def test_idle_works_from_a_worker_thread(fake) -> None:
    """The telemetry worker is the caller; idle must not depend on the main-thread guard."""
    cocoa, mod = fake
    cocoa.main_thread = False
    out: list[object] = []
    t = threading.Thread(target=lambda: out.append(mod.MacOSBackend().get_idle_seconds()))
    t.start()
    t.join(5.0)
    assert out == [12.5]


def test_ping_plays_glass_and_falls_back_to_beep(fake) -> None:
    cocoa, mod = fake
    backend = mod.MacOSBackend()
    assert backend.play_ping() is True
    assert cocoa.sound_played == ["Glass"]

    cocoa.sound_available = False
    assert backend.play_ping() is True
    assert cocoa.beeps == 1


@pytest.mark.parametrize(("level", "expected"), [(1, 0.0), (2, 50.0), (4, 100.0)])
def test_memory_pressure_maps_the_kernel_level(fake, monkeypatch, level, expected) -> None:
    """Normal stays under the 30 % swap band; warning and critical clear it."""
    from src import config

    _, mod = fake
    monkeypatch.setattr(mod, "_sysctl_int", lambda name: level)
    value = mod.MacOSBackend().memory_pressure_percent()
    assert value == expected
    enter, _ = config.BAND_SWAP_HIGH
    assert (value >= enter) == (level != 1)


@pytest.mark.parametrize("failure", ["unknown-level", "unreadable", "raises"])
def test_memory_pressure_failure_is_none_and_warns_once(fake, monkeypatch, caplog,
                                                        failure: str) -> None:
    """None makes telemetry fall back to swap percent; the fallback must be visible in the log."""
    _, mod = fake

    def read(name: bytes) -> int | None:
        if failure == "raises":
            raise OSError("no libSystem")
        return 3 if failure == "unknown-level" else None

    monkeypatch.setattr(mod, "_sysctl_int", read)
    backend = mod.MacOSBackend()
    with caplog.at_level(logging.WARNING, logger=_MODULE):
        assert [backend.memory_pressure_percent() for _ in range(3)] == [None] * 3
    assert sum("memory pressure" in r.getMessage() for r in caplog.records) == 1


def test_selector_picks_the_macos_backend_on_darwin(fake, monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert seam._select_backend().name == "macos"


def test_selector_degrades_to_null_when_pyobjc_is_missing(monkeypatch, caplog) -> None:
    """A from-source env without pyobjc must still start the pets, minus click-through."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, _MODULE, None)  # makes `from .macos import` raise
    with caplog.at_level(logging.CRITICAL):
        chosen = seam._select_backend()
    assert isinstance(chosen, NullBackend)
    assert "macOS backend failed to load" in chosen.unsupported_reason()


# =============================================================================================
# Real macOS
# =============================================================================================


@pytest.fixture
def probe_window(qapp: object, qt_cleanup: Callable[[object], object]):
    """A shown plain `QWidget` with a real `NSWindow` behind it."""
    from PyQt6.QtWidgets import QApplication, QWidget

    widget = QWidget()
    widget.setWindowTitle("lc-pet-stat macOS probe")
    widget.resize(200, 120)
    qt_cleanup(widget)
    widget.show()
    QApplication.processEvents()
    assert int(widget.winId()) != 0
    return widget


@requires_macos
@pytest.mark.macos
def test_the_macos_backend_is_selected_on_macos() -> None:
    assert seam.backend_name() == "macos", seam.unsupported_reason()
    assert seam.click_through_strategy() == "native"
    assert seam.supports_click_through() is True


@requires_macos
@pytest.mark.macos
def test_spelled_out_constants_match_pyobjc() -> None:
    import AppKit
    import Quartz

    from src.core.platform import macos

    assert macos.OVERLAY_COLLECTION_BITS == (
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorIgnoresCycle
        | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    assert macos.NSWindowCollectionBehaviorMoveToActiveSpace \
        == AppKit.NSWindowCollectionBehaviorMoveToActiveSpace
    assert macos.NSWindowCollectionBehaviorFullScreenPrimary \
        == AppKit.NSWindowCollectionBehaviorFullScreenPrimary
    assert macos.NSApplicationActivationPolicyAccessory \
        == AppKit.NSApplicationActivationPolicyAccessory
    assert macos.kCGEventSourceStateCombinedSessionState \
        == Quartz.kCGEventSourceStateCombinedSessionState
    assert macos.kCGAnyInputEventType == Quartz.kCGAnyInputEventType & 0xFFFFFFFF


@requires_macos
@pytest.mark.macos
def test_click_through_is_applied_and_verified_by_an_independent_read(probe_window) -> None:
    from . import _macos

    handle = int(probe_window.winId())
    assert seam.set_click_through(probe_window, True) is True
    assert _macos.ignores_mouse_events(handle) is True
    assert seam.set_click_through(probe_window, True) is True  # idempotent
    assert seam.set_click_through(probe_window, False) is True
    assert _macos.ignores_mouse_events(handle) is False


@requires_macos
@pytest.mark.macos
def test_click_through_with_a_zero_handle_is_false() -> None:
    assert seam.backend().set_click_through(0, True) is False


@requires_macos
@pytest.mark.macos
def test_prepare_window_is_verified_by_an_independent_read(probe_window) -> None:
    from . import _macos

    handle = int(probe_window.winId())
    assert seam.prepare_window(probe_window) is True
    bits = _macos.overlay_bits()
    assert _macos.collection_behavior(handle) & bits == bits
    assert _macos.hides_on_deactivate(handle) is False


@requires_macos
@pytest.mark.macos
def test_click_through_refuses_off_the_main_thread(probe_window) -> None:
    from . import _macos

    handle = int(probe_window.winId())
    out: list[bool] = []
    t = threading.Thread(target=lambda: out.append(seam.backend().set_click_through(handle, True)))
    t.start()
    t.join(5.0)
    assert out == [False]
    assert _macos.ignores_mouse_events(handle) is False


@requires_macos
@pytest.mark.macos
def test_idle_seconds_is_a_plausible_float_from_a_worker_thread() -> None:
    out: list[object] = []
    t = threading.Thread(target=lambda: out.append(seam.get_idle_seconds()))
    t.start()
    t.join(5.0)
    assert len(out) == 1 and isinstance(out[0], float), out
    assert 0.0 <= out[0] < 1e6


@requires_macos
@pytest.mark.macos
def test_memory_pressure_is_read_from_the_kernel() -> None:
    """The sysctl is real on every supported macOS; an idle CI runner should not be critical."""
    assert seam.memory_pressure_percent() in (0.0, 50.0)


@requires_macos
@pytest.mark.macos
def test_ping_does_not_raise() -> None:
    assert isinstance(seam.play_ping(), bool)
