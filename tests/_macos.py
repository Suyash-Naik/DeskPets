"""An **independent** pyobjc read-back of an ``NSWindow``'s state.

The macOS counterpart of ``tests/_win32.py``: a second, separate path to the same properties
``src/core/platform/macos.py`` writes, so a test never asks the module under test what the
module under test did. Constants come from pyobjc's own AppKit metadata here, *not* from the
backend's spelled-out values -- that way the two also cross-check each other.

Importable on every OS; the functions raise off macOS, where the tests using them are skipped.
"""

from __future__ import annotations

import ctypes
import sys

if sys.platform == "darwin":
    import AppKit
    import objc
else:  # pragma: no cover - the tests that use this are skipped off macOS
    AppKit = None
    objc = None


def window_for(handle: int):  # noqa: ANN201 - NSWindow proxy
    """The ``NSWindow`` owning the ``NSView*`` ``handle``. Main thread; macOS only."""
    if objc is None:  # pragma: no cover
        raise RuntimeError("window_for() is macOS-only")
    view = objc.objc_object(c_void_p=ctypes.c_void_p(handle))
    window = view.window()
    if window is None:
        raise AssertionError(f"NSView {handle:#x} is not in a window yet")
    return window


def ignores_mouse_events(handle: int) -> bool:
    """``NSWindow.ignoresMouseEvents`` for the window that owns ``handle``."""
    return bool(window_for(handle).ignoresMouseEvents())


def collection_behavior(handle: int) -> int:
    """``NSWindow.collectionBehavior`` as an int."""
    return int(window_for(handle).collectionBehavior())


def hides_on_deactivate(handle: int) -> bool:
    """``NSWindow.hidesOnDeactivate``."""
    return bool(window_for(handle).hidesOnDeactivate())


def overlay_bits() -> int:
    """The collection bits the overlay must carry, spelled via pyobjc's AppKit metadata."""
    if AppKit is None:  # pragma: no cover
        raise RuntimeError("overlay_bits() is macOS-only")
    return (AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorStationary
            | AppKit.NSWindowCollectionBehaviorIgnoresCycle
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
