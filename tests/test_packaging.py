"""`pixi.toml` -- the environment contract.

Not a source module, which is why it gets its own file rather than hiding inside one. It is
here because the project makes two claims about its environments that are invisible at runtime
and easy to break by accident, and one of them **was already broken** when this suite was
written:

* **The `pets` runtime environment is lean.** Contract 2.7 and `PHASE1-LOG.md` both state that
  Pillow is not a runtime dependency -- that is the argument for the whole `QImage`-only
  loading path. Pixi, however, folds the *default* feature (`[dependencies]`: napari,
  JupyterLab, Pillow) into every environment unless `no-default-feature = true` is set. It was
  not, so `pets` resolved to 277 packages and shipped Pillow. The declaration said one thing
  and the solved environment did another, with no symptom anywhere.

* **`pixi run pets` and `pixi run test` each resolve to exactly one environment.** A pixi
  feature carries its *tasks* as well as its dependencies, so composing `dev` out of
  `["pets", "dev"]` -- the obvious way to give the test environment PyQt6 -- silently makes
  bare `pixi run pets` ambiguous and the app un-launchable without `-e`.

Both are one-line mistakes with no local symptom, which is the definition of something worth a
test.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def manifest() -> dict:
    return tomllib.loads((REPO_ROOT / "pixi.toml").read_text(encoding="utf-8"))


def test_regression_runtime_environments_exclude_the_art_qa_stack(manifest: dict) -> None:
    """`no-default-feature = true` on every environment `src/` runs in.

    Without it the default feature's napari + JupyterLab + Pillow are merged into `pets` and
    `dev`, and contract 2.7's "Pillow is not a runtime dependency" becomes false while still
    reading as true everywhere it is written down.
    """
    for name in ("pets", "dev"):
        env = manifest["environments"][name]
        assert env.get("no-default-feature") is True, (
            f"environment {name!r} inherits the default feature, so it contains napari, "
            "JupyterLab and Pillow")


def test_pillow_is_not_declared_in_any_runtime_feature(manifest: dict) -> None:
    """Contract 2.7, at the declaration level. The default feature may keep it; nothing else."""
    for feature in ("pets", "dev"):
        deps = {k.lower() for k in manifest["feature"][feature]["dependencies"]}
        assert "pillow" not in deps, f"Pillow is declared in feature {feature!r}"
    assert "pillow" in {k.lower() for k in manifest["dependencies"]}, (
        "Pillow should stay in the default feature -- tools/frame_qa.py uses it")


def test_dev_feature_mirrors_the_runtime_dependencies(manifest: dict) -> None:
    """The test environment must contain everything the app needs, at the same pins.

    `dev` mirrors `[feature.pets.dependencies]` instead of composing the `pets` feature (see
    the next test for why), so the two lists can drift. This is the guard that stops that:
    every runtime pin must appear in `dev`, spelled identically.
    """
    runtime = manifest["feature"]["pets"]["dependencies"]
    dev = manifest["feature"]["dev"]["dependencies"]
    missing = {name: spec for name, spec in runtime.items() if name not in dev}
    assert not missing, f"dev is missing runtime dependencies: {missing}"
    differing = {name: (spec, dev[name]) for name, spec in runtime.items()
                 if dev[name] != spec}
    assert not differing, f"dev pins differ from the runtime pins: {differing}"
    assert "pytest" in dev, "the dev feature exists to add pytest"
    assert "pytest" not in runtime, "pytest must not reach the runtime environment"


def test_every_task_resolves_to_exactly_one_environment(manifest: dict) -> None:
    """`pixi run pets` and `pixi run test` must not need `-e`.

    PHASE1-LOG.md records `pixi run pets` resolving unambiguously as a deliberate property.
    A task defined in a feature that two environments both include breaks it, and the error
    only shows up when someone actually types the command.
    """
    features: dict[str, set[str]] = {"default": set(manifest.get("tasks", {}))}
    for name, body in manifest.get("feature", {}).items():
        features[name] = set(body.get("tasks", {}))

    owners: dict[str, list[str]] = {}
    for env_name, env in manifest["environments"].items():
        included = list(env["features"])
        if not env.get("no-default-feature"):
            included.append("default")
        for feature in included:
            for task in features.get(feature, set()):
                owners.setdefault(task, []).append(env_name)

    ambiguous = {task: envs for task, envs in owners.items() if len(envs) > 1}
    assert not ambiguous, f"tasks reachable from more than one environment: {ambiguous}"
    assert set(owners) >= {"pets", "test"}, owners


def test_the_solve_group_is_shared(manifest: dict) -> None:
    """`pets` and `dev` resolve together, so the suite tests the versions the app ships."""
    groups = {name: manifest["environments"][name].get("solve-group")
              for name in ("pets", "dev")}
    assert groups["pets"] is not None
    assert groups["pets"] == groups["dev"], groups


#: Every OS the app targets (docs/CROSS-PLATFORM-PLAN.md). Intel macOS is listed separately
#: from Apple Silicon because conda-forge builds them separately and either can fall behind.
TARGET_PLATFORMS: list[str] = ["win-64", "osx-arm64", "osx-64", "linux-64"]


def test_platforms_cover_every_target(manifest: dict) -> None:
    """The lockfile must solve for every OS the app ships on, or `pixi install` fails there.

    Changing this list is a scope decision: the CI matrix in `.github/workflows/tests.yml` and
    the platform notes in tests/README.md and CLAUDE.md change with it.
    """
    assert manifest["workspace"]["platforms"] == TARGET_PLATFORMS


def _target_tables(feature: dict) -> dict[str, dict[str, str]]:
    """``{selector: dependencies}`` for every ``[feature.X.target.<selector>.dependencies]``."""
    return {selector: dict(body.get("dependencies", {}))
            for selector, body in feature.get("target", {}).items()
            if body.get("dependencies")}


def test_runtime_target_dependencies_are_mirrored(manifest: dict) -> None:
    """OS-specific runtime pins (today: pyobjc on macOS) must be identical in pets, dev, build.

    The flat-table mirror test above cannot see target tables. Without this, the macOS test
    environment could drift from the one the app ships with, or the frozen build could miss a
    binding the seam needs and silently fall back to `NullBackend`.
    """
    runtime = _target_tables(manifest["feature"]["pets"])
    for name in ("dev", "build"):
        mirrored = _target_tables(manifest["feature"][name])
        for selector, deps in runtime.items():
            other = mirrored.get(selector, {})
            missing = {k: v for k, v in deps.items() if k not in other}
            assert not missing, f"{name} target.{selector} is missing {missing}"
            differing = {k: (v, other[k]) for k, v in deps.items() if other[k] != v}
            assert not differing, f"{name} target.{selector} pins differ: {differing}"


def test_pyobjc_is_only_declared_for_macos(manifest: dict) -> None:
    """pyobjc has no builds outside macOS; declaring it anywhere else breaks the other solves."""
    def offenders(deps: dict, where: str) -> list[str]:
        return [f"{where}: {k}" for k in deps if k.lower().startswith("pyobjc")]

    found = offenders(manifest.get("dependencies", {}), "default")
    for name, feature in manifest["feature"].items():
        found += offenders(feature.get("dependencies", {}), f"feature.{name}")
        for selector, body in feature.get("target", {}).items():
            if selector not in ("osx", "osx-64", "osx-arm64"):
                found += offenders(body.get("dependencies", {}),
                                   f"feature.{name}.target.{selector}")
    assert not found, found
    assert any(k.startswith("pyobjc")
               for k in _target_tables(manifest["feature"]["pets"]).get("osx", {})), (
        "the macOS platform backend needs pyobjc in [feature.pets.target.osx.dependencies]")


def test_version_is_the_same_in_the_manifest_and_the_package(manifest: dict) -> None:
    """`pixi.toml` and `src/__init__.py` both carry the version; the build reads the latter."""
    text = (REPO_ROOT / "src" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    assert match, "src/__init__.py has no __version__"
    assert manifest["workspace"]["version"] == match.group(1)


# --- macOS app bundle (WP6) ---------------------------------------------------------------------

def _load_packaging_module(name: str):
    import importlib
    import sys

    packaging_dir = str(REPO_ROOT / "packaging")
    sys.path.insert(0, packaging_dir)
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(packaging_dir)


def test_macos_build_task_is_declared_only_for_macos(manifest: dict) -> None:
    build = manifest["feature"]["build"]
    assert "build-app" not in build.get("tasks", {}), "build-app must not be offered off macOS"
    task = build["target"]["osx"]["tasks"]["build-app"]
    assert "packaging/build_app_macos.py" in task["cmd"]


def test_macos_bundle_ships_the_atlas_and_no_dock_icon() -> None:
    """Same atlas and exclusions as the Windows exe; a UI element, so no Dock icon."""
    mac = _load_packaging_module("build_app_macos")
    cmd = mac.command()
    assert "--mode=app" in cmd
    assert "--macos-app-mode=ui-element" in cmd
    for name in mac.ATLAS:
        assert any(a.startswith("--include-data-files=") and a.endswith(f"=assets/{name}")
                   for a in cmd), name
    for name in mac.EXCLUDED_MAC:
        assert f"--nofollow-import-to={name}" in cmd
    # pyobjc needs xml (plistlib); excluding it silently disables the whole macOS backend.
    assert "--nofollow-import-to=xml" not in cmd
    assert f"--macos-app-icon={mac.ICON}" in cmd
    assert not any(a.startswith("--windows-") for a in cmd)


def test_committed_icons_are_valid() -> None:
    """`pixi run make-icons` output is committed so the build never needs Pillow."""
    icns = (REPO_ROOT / "packaging" / "DeskPets.icns").read_bytes()
    assert icns[:4] == b"icns"
    assert int.from_bytes(icns[4:8], "big") == len(icns), "ICNS header length disagrees with file"
    assert b"ic10" in icns, "no 1024 px (ic10) image in the .icns"

    png = (REPO_ROOT / "packaging" / "deskpets.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    assert (width, height) == (256, 256)
