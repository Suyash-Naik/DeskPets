"""Freeze DeskPets into an ad-hoc-signed ``dist/DeskPets.app`` and zip it. macOS only.

Run on the Mac whose chip you are building for: ``pixi run -e build build-app``. There is no
cross-compiling; an Apple Silicon Mac makes the arm64 zip and an Intel Mac the x86_64 one.
Needs the Xcode Command Line Tools (``xcode-select --install``), which are free.

No Apple Developer account and no notarization (docs/CROSS-PLATFORM-PLAN.md, constraint 1):
Nuitka signs the bundle ad hoc, which arm64 requires, and Gatekeeper still asks the user to allow
the first launch. The bundle runs as a UI element (``LSUIElement``), so there is no Dock icon even
before ``prepare_app`` sets the accessory activation policy.

Steps: Nuitka app build -> ``--validate`` with the frozen binary (proves the atlas was found
inside the bundle) -> ``codesign --verify`` -> ``ditto`` zip -> SHA256 line printed.
"""
from __future__ import annotations

import hashlib
import platform as host
import shutil
import subprocess
import sys
from pathlib import Path

from build_exe import ATLAS, DIST, EXCLUDED, ROOT, version

# pyobjc imports plistlib -> xml.parsers.expat at load time. With `xml` excluded the macOS backend
# fails to import and the app silently degrades to NullBackend (no click-through, no idle time,
# panel hides on app switch). Everything else in EXCLUDED is safe.
MAC_KEEP = ("xml",)
EXCLUDED_MAC = tuple(n for n in EXCLUDED if n not in MAC_KEEP)

APP_NAME = "DeskPets"
BUNDLE_ID = "com.suyashnaik.deskpets"
ICON = ROOT / "packaging" / "DeskPets.icns"
ARCH = {"arm64": "arm64", "x86_64": "x86_64"}.get(host.machine(), host.machine())


def command() -> list[str]:
    ver = version()
    cmd = [
        sys.executable, "-m", "nuitka", "--mode=app", "--assume-yes-for-downloads",
        "--update-check=info",  # the lockfile picks the Nuitka version, not its update check
        "--enable-plugin=pyqt6", "--nofollow-import-to=numpy",
        f"--output-dir={DIST}", f"--output-folder-name={APP_NAME}", f"--output-filename={APP_NAME}",
        f"--macos-app-name={APP_NAME}", f"--macos-signed-app-name={BUNDLE_ID}",
        f"--macos-app-version={ver}", f"--macos-app-icon={ICON}",
        "--macos-app-mode=ui-element", "--macos-app-category-type=public.app-category.utilities",
        "--include-package=src",
    ]
    cmd += [f"--include-data-files={ROOT / 'assets' / name}=assets/{name}" for name in ATLAS]
    cmd += [f"--nofollow-import-to={name}" for name in EXCLUDED_MAC]
    cmd.append(str(ROOT / "packaging" / "deskpets.py"))
    return cmd


def find_bundle() -> Path:
    bundles = sorted(DIST.glob("*.app"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not bundles:
        raise SystemExit(f"no .app bundle found in {DIST}")
    return bundles[0]


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> int:
    if sys.platform != "darwin":
        raise SystemExit("build_app_macos.py builds a macOS .app; run it on a Mac")
    if not ICON.is_file():
        raise SystemExit(f"{ICON.relative_to(ROOT)} is missing; run `pixi run make-icons`")
    for stale in DIST.glob("*.app"):
        shutil.rmtree(stale)

    run(command())
    bundle = find_bundle()
    binary = bundle / "Contents" / "MacOS" / APP_NAME
    if not binary.is_file():
        raise SystemExit(f"{binary} is missing")

    # Atlas found inside the bundle, decoded, PASS -- and the macOS backend actually loaded.
    out = subprocess.run([str(binary), "--validate"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    print(out)
    if "platform backend: macos" not in out:
        raise SystemExit("frozen app did not load the macOS backend (see 'platform backend:' "
                         "line above); a missing stdlib module is the usual cause")
    run(["codesign", "--verify", "--deep", "--strict", str(bundle)])

    archive = DIST / f"{APP_NAME}-{version()}-macos-{ARCH}.zip"
    archive.unlink(missing_ok=True)
    run(["ditto", "-c", "-k", "--keepParent", str(bundle), str(archive)])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(f"\n{bundle.relative_to(ROOT)}\n{digest}  {archive.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
