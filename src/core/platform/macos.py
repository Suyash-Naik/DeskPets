"""macOS implementation of the platform seam, via pyobjc (Cocoa + Quartz).

**Importing this module is the availability probe.** ``objc``, ``AppKit`` and ``Quartz`` are
imported at module level; if pyobjc is missing or broken the import raises and ``__init__.py``
falls back to ``NullBackend`` with the reason attached -- once, at startup.

What it does, per hook:

``set_click_through``
    ``NSWindow.setIgnoresMouseEvents_`` on the window that owns Qt's ``NSView``, verified by
    reading ``ignoresMouseEvents()`` back. Qt's Cocoa plugin rewrites this property from
    ``Qt::WindowTransparentForInput`` on every ``setWindowFlags``, which is exactly why
    ``PetWindow._apply_native_state`` re-applies it after each flag change.

``get_idle_seconds``
    ``CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState,
    kCGAnyInputEventType)``: the same "how long since any input" question a screensaver asks.
    Needs **no** Accessibility or Input Monitoring permission, sees no event contents, and is
    safe from any thread (the telemetry worker calls it).

``prepare_app``
    Accessory activation policy: no Dock icon and no menu bar of our own, like ``LSUIElement``
    in a bundle. Matters most when running from source, where the process is ``python``.

``prepare_window``
    Keep the overlay visible when another app is active (Qt makes ``Qt.Tool`` windows
    ``NSPanel``s that hide on deactivate) and on every Space, over full-screen apps, and out of
    the Cmd-` window cycle.

``play_ping``
    ``NSSound`` "Glass", falling back to ``NSBeep()``.

Thread affinity: AppKit window calls are **main-thread only**. Qt's GUI thread *is* the main
thread on macOS, and every window hook here checks ``NSThread.isMainThread()`` and refuses
(``False`` plus a log line) rather than touching AppKit from elsewhere. ``get_idle_seconds`` is
any-thread.
"""

from __future__ import annotations

import ctypes
import logging

import AppKit
import objc
import Quartz

from .base import PlatformBackend, WindowHandle

log = logging.getLogger(__name__)


# =============================================================================
# Constants
#
# Spelled out rather than looked up so a pyobjc that renames one cannot change behaviour
# silently. Values are from <AppKit/NSWindow.h> and <CoreGraphics/CGEventTypes.h>.
# =============================================================================

NSWindowCollectionBehaviorCanJoinAllSpaces = 1 << 0
NSWindowCollectionBehaviorMoveToActiveSpace = 1 << 1
NSWindowCollectionBehaviorStationary = 1 << 4
NSWindowCollectionBehaviorIgnoresCycle = 1 << 6
NSWindowCollectionBehaviorFullScreenPrimary = 1 << 7
NSWindowCollectionBehaviorFullScreenAuxiliary = 1 << 8

#: Bits ``prepare_window`` sets: on every Space, not moved by Exposé, never in the Cmd-`
#: cycle, allowed over a full-screen app.
OVERLAY_COLLECTION_BITS = (NSWindowCollectionBehaviorCanJoinAllSpaces
                           | NSWindowCollectionBehaviorStationary
                           | NSWindowCollectionBehaviorIgnoresCycle
                           | NSWindowCollectionBehaviorFullScreenAuxiliary)

#: Bits that contradict the ones above and must be cleared (AppKit raises on
#: CanJoinAllSpaces | MoveToActiveSpace, and Primary/Auxiliary are mutually exclusive).
CONFLICTING_COLLECTION_BITS = (NSWindowCollectionBehaviorMoveToActiveSpace
                               | NSWindowCollectionBehaviorFullScreenPrimary)

kCGEventSourceStateCombinedSessionState = 0
kCGAnyInputEventType = 0xFFFF_FFFF  # ~0 as a CGEventType (uint32)

NSApplicationActivationPolicyAccessory = 1

#: The notification sound. A stock system sound, present on every macOS since 10.0.
PING_SOUND = "Glass"

#: Idle readings above this are treated as an artefact (matches the Windows backend's limit).
_IDLE_SANITY_LIMIT_S: float = (1 << 31) / 1000.0


def collection_behavior_for_overlay(current: int) -> int:
    """``current`` with the overlay bits set and the conflicting ones cleared. Pure."""
    return (int(current) | OVERLAY_COLLECTION_BITS) & ~CONFLICTING_COLLECTION_BITS


# =============================================================================
# Thin wrappers
# =============================================================================


def _on_main_thread() -> bool:
    """Whether AppKit may be touched from here. Any thread."""
    return bool(AppKit.NSThread.isMainThread())


def _nswindow(handle: WindowHandle):  # noqa: ANN202 - returns an NSWindow proxy or None
    """The ``NSWindow`` that owns Qt's ``NSView`` ``handle``, or ``None``. Main thread only.

    ``int(QWidget.winId())`` on macOS is an ``NSView*``. pyobjc wraps a raw pointer without
    any way to validate it, so ``handle`` **must** come straight from a live ``winId()`` --
    which is the only way the seam ever obtains one. ``0`` is rejected; ``window()`` is ``nil``
    until the view has been put in a window, and ``_apply_native_state`` runs again on show.
    """
    if not handle:
        return None
    view = objc.objc_object(c_void_p=ctypes.c_void_p(int(handle)))
    window = view.window()
    return window if window is not None else None


def _idle_seconds() -> float | None:
    """Seconds since the last global input of any kind, or ``None``. Any thread."""
    seconds = float(Quartz.CGEventSourceSecondsSinceLastEventType(
        kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType))
    if not 0.0 <= seconds <= _IDLE_SANITY_LIMIT_S:
        # Never 0.0 on failure: zero reads as "the user just typed" and would hold the state
        # machine out of the sleep rows forever.
        log.debug("implausible idle time %r; reporting unknown", seconds)
        return None
    return seconds


# =============================================================================
# Backend
# =============================================================================


class MacOSBackend(PlatformBackend):
    """``ignoresMouseEvents`` click-through, Quartz idle time, Spaces-aware overlay windows.

    Stateless: every call re-resolves the ``NSWindow`` from the handle, because Qt replaces
    the native window whenever it recreates it.
    """

    name = "macos"
    click_through_strategy = "native"

    def supports_click_through(self) -> bool:
        """True -- reaching this class means AppKit imported. Any thread."""
        return True

    def set_click_through(self, handle: WindowHandle, enabled: bool) -> bool:
        """Set ``ignoresMouseEvents`` on the pet's ``NSWindow`` and verify by read-back.

        ``False`` when there is no window yet, when called off the main thread, or when the
        read-back disagrees. Never raises.
        """
        try:
            if not _on_main_thread():
                log.warning("click-through: AppKit call refused off the main thread")
                return False
            window = _nswindow(handle)
            if window is None:
                log.debug("click-through: no NSWindow for handle %#x yet", int(handle or 0))
                return False
            if bool(window.ignoresMouseEvents()) != bool(enabled):
                window.setIgnoresMouseEvents_(bool(enabled))
            applied = bool(window.ignoresMouseEvents()) == bool(enabled)
            if not applied:
                log.error("click-through read-back mismatch: wanted %s", enabled)
            else:
                log.debug("click-through %s", "on" if enabled else "off")
            return applied
        except Exception:  # noqa: BLE001 -- the seam's contract is "never raises"
            log.exception("unexpected failure setting click-through (handle=%r)", handle)
            return False

    def prepare_app(self) -> None:
        """Accessory activation policy: no Dock icon, no app menu bar. Main thread. Never raises."""
        try:
            app = AppKit.NSApplication.sharedApplication()
            if not app.setActivationPolicy_(NSApplicationActivationPolicyAccessory):
                log.warning("macOS refused the accessory activation policy; "
                            "the app will show a Dock icon")
        except Exception:  # noqa: BLE001
            log.exception("could not set the activation policy")

    def prepare_window(self, handle: WindowHandle) -> bool:
        """Keep the overlay visible across app switches, Spaces and full-screen apps.

        Idempotent; called after every (re)creation of the native window. Main thread only.
        Never raises.
        """
        try:
            if not _on_main_thread():
                log.warning("prepare_window: AppKit call refused off the main thread")
                return False
            window = _nswindow(handle)
            if window is None:
                return False
            window.setHidesOnDeactivate_(False)
            current = int(window.collectionBehavior())
            wanted = collection_behavior_for_overlay(current)
            if wanted != current:
                window.setCollectionBehavior_(wanted)
            observed = int(window.collectionBehavior())
            ok = (observed & OVERLAY_COLLECTION_BITS) == OVERLAY_COLLECTION_BITS \
                and not bool(window.hidesOnDeactivate())
            if not ok:
                log.warning("prepare_window read-back mismatch: collectionBehavior=%#x", observed)
            return ok
        except Exception:  # noqa: BLE001
            log.exception("prepare_window failed (handle=%r)", handle)
            return False

    def get_idle_seconds(self) -> float | None:
        """Seconds since the last global input, or ``None``. Any thread. Never raises."""
        try:
            return _idle_seconds()
        except Exception:  # noqa: BLE001
            log.exception("unexpected failure reading idle time")
            return None

    def play_ping(self) -> bool:
        """Play the "Glass" system sound (asynchronous), else ``NSBeep``. Never raises."""
        try:
            sound = AppKit.NSSound.soundNamed_(PING_SOUND)
            if sound is not None and sound.play():
                return True
            AppKit.NSBeep()
            return True
        except Exception:  # noqa: BLE001
            log.exception("could not play the notification sound")
            return False
