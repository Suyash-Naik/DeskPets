"""The platform seam, enforced: OS-specific code lives in `src/core/platform/` and nowhere else.

`CLAUDE.md` and docs/CROSS-PLATFORM-PLAN.md (section 2.3) state the rule; until this file it
was only a rule. With three OS backends it has to be a test: one stray `sys.platform` branch in
a widget is how a port turns into three diverging apps.

Walks the AST rather than grepping, so prose that *mentions* `ctypes` or `sys.platform` in a
docstring (several modules explain why they avoid them) is not flagged.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
PLATFORM_PKG = SRC / "core" / "platform"
TELEMETRY = SRC / "core" / "telemetry.py"

#: Top-level modules only a platform backend may import.
OS_MODULES: frozenset[str] = frozenset({
    "ctypes", "_ctypes", "winsound", "winreg", "msvcrt", "_winapi",
    "objc", "AppKit", "Foundation", "Quartz", "CoreFoundation",
    "platform",  # the stdlib module; `from src.core import platform` is the seam and is fine
})

#: ``module.attribute`` reads that are OS branching in disguise.
OS_ATTRIBUTES: frozenset[tuple[str, str]] = frozenset({("sys", "platform"), ("os", "name")})


def _src_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _offences(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    rel = path.relative_to(REPO_ROOT).as_posix()
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in OS_MODULES:
                    found.append(f"{rel}:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] in OS_MODULES:
                found.append(f"{rel}:{node.lineno} from {node.module} import ...")
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
              and (node.value.id, node.attr) in OS_ATTRIBUTES):
            found.append(f"{rel}:{node.lineno} {node.value.id}.{node.attr}")
    return found


def test_os_specific_code_stays_inside_the_platform_package() -> None:
    offenders = [hit for path in _src_files()
                 if PLATFORM_PKG not in path.parents
                 for hit in _offences(path)]
    assert not offenders, (
        "OS-specific code outside src/core/platform/ -- add a seam hook instead:\n  "
        + "\n  ".join(offenders))


def test_the_scan_actually_sees_the_platform_package() -> None:
    """Guards the guard: if the walk silently found nothing, the test above proves nothing."""
    hits = [hit for path in PLATFORM_PKG.rglob("*.py") for hit in _offences(path)]
    assert any("sys.platform" in hit for hit in hits), hits
    assert any("ctypes" in hit for hit in hits), hits


def test_only_telemetry_calls_psutil() -> None:
    """psutil is the worker thread's business; a widget sampling it would block the GUI."""
    offenders: list[str] = []
    for path in _src_files():
        if path == TELEMETRY:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            if any(n.split(".")[0] == "psutil" for n in names):
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{node.lineno}")
    assert not offenders, offenders
