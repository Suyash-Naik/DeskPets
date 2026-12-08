"""Render the app icons for macOS and Linux from one atlas frame.

Run with ``pixi run make-icons`` (default environment: it needs Pillow, which the runtime never
has). Writes ``packaging/DeskPets.icns`` (16-1024 px, for the macOS ``.app``) and
``packaging/deskpets.png`` (256 px, for the Linux ``.desktop`` entry). Both are committed, so the
build scripts never need Pillow. The Windows ``DeskPets.ico`` is left alone.

The art is pixel art, so every size is a nearest-neighbour resample of the trimmed frame placed on
a transparent square: no smoothing, no new colours.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ATLAS_JSON = ROOT / "assets" / "layla-and-chico-pet-spritesheet.json"
ICON_STATE = "ready-pleased"  # both cats, waving
ICON_FRAME = 0
MARGIN = 0.06  # fraction of the square left empty on each side
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)
LINUX_SIZE = 256


def source_frame() -> Image.Image:
    atlas = json.loads(ATLAS_JSON.read_text(encoding="utf-8"))
    row = next(r for r in atlas["rows"] if r["name"] == ICON_STATE)
    f = row["frame_data"][ICON_FRAME]
    sheet = Image.open(ATLAS_JSON.parent / atlas["image"]).convert("RGBA")
    frame = sheet.crop((f["x"], f["y"], f["x"] + f["width"], f["y"] + f["height"]))
    bbox = frame.getchannel("A").getbbox()
    if bbox is None:
        raise SystemExit(f"{ICON_STATE} frame {ICON_FRAME} is fully transparent")
    return frame.crop(bbox)


def square(art: Image.Image, size: int) -> Image.Image:
    inner = max(1, round(size * (1 - 2 * MARGIN)))
    scale = inner / max(art.size)
    w, h = max(1, round(art.width * scale)), max(1, round(art.height * scale))
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(art.resize((w, h), Image.Resampling.NEAREST), ((size - w) // 2, (size - h) // 2))
    return canvas


def main() -> int:
    art = source_frame()
    largest = square(art, max(ICNS_SIZES))
    icns = ROOT / "packaging" / "DeskPets.icns"
    largest.save(icns, format="ICNS",
                 append_images=[square(art, s) for s in ICNS_SIZES if s != max(ICNS_SIZES)])
    png = ROOT / "packaging" / "deskpets.png"
    square(art, LINUX_SIZE).save(png, format="PNG")

    # Round-trip: read both back with the real parser before calling it done.
    with Image.open(icns) as check:
        sizes = sorted(s[0] * s[2] for s in check.info["sizes"])
        if max(sizes) != max(ICNS_SIZES):
            raise SystemExit(f"{icns.name}: largest size {max(sizes)}, expected {max(ICNS_SIZES)}")
    with Image.open(png) as check:
        if check.size != (LINUX_SIZE, LINUX_SIZE) or check.mode != "RGBA":
            raise SystemExit(f"{png.name}: {check.size} {check.mode}")
    print(f"wrote {icns.relative_to(ROOT)} ({', '.join(map(str, sizes))} px) "
          f"and {png.relative_to(ROOT)} ({LINUX_SIZE} px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
