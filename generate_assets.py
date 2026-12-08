#!/usr/bin/env python3
"""Generate responsive web previews for the portfolio images.

Scans portfolio/<category>/ and writes 800px and 1600px WebP previews plus a
1600px JPEG fallback into assets/<category>/. Images narrower than a target
width are never upscaled.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

SOURCE_DIR = Path("portfolio")
OUTPUT_DIR = Path("assets")
WIDTHS = (800, 1600)
JPEG_QUALITY = 82
WEBP_QUALITY = 80
WEBP_METHOD = 6
SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png"}


def prepare_image(path: Path) -> Image.Image:
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)

    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        return background

    return image.convert("RGB")


def output_paths(relative: Path, stem: str) -> dict[int, dict[str, Path]]:
    category_dir = OUTPUT_DIR / relative
    paths: dict[int, dict[str, Path]] = {}
    for width in WIDTHS:
        paths[width] = {
            "webp": category_dir / f"{stem}-{width}.webp",
        }
    paths[max(WIDTHS)]["jpg"] = category_dir / f"{stem}-{max(WIDTHS)}.jpg"
    return paths


def is_current(source: Path, outputs: list[Path]) -> bool:
    if not all(path.exists() for path in outputs):
        return False
    source_mtime = source.stat().st_mtime
    return all(path.stat().st_mtime >= source_mtime for path in outputs)


def resize_to_width(image: Image.Image, width: int) -> Image.Image:
    target_width = min(width, image.width)
    if target_width == image.width:
        return image.copy()
    target_height = round(image.height * target_width / image.width)
    return image.resize((target_width, target_height), Image.Resampling.LANCZOS)


def manifest_entry(source: Path, relative: Path, size: tuple[int, int]) -> dict:
    stem = source.stem
    paths = output_paths(relative, stem)
    source_width, source_height = size
    largest = max(WIDTHS)
    return {
        "name": stem,
        "original": {"width": source_width, "height": source_height},
        "variants": {
            str(width): {
                "webp": paths[width]["webp"].as_posix(),
                "width": min(width, source_width),
                "height": round(source_height * min(width, source_width) / source_width),
            }
            for width in WIDTHS
        },
        "fallback": paths[largest]["jpg"].as_posix(),
    }


def generate(source: Path, relative: Path, force: bool) -> tuple[dict, bool]:
    stem = source.stem
    paths = output_paths(relative, stem)
    all_outputs = [path for variant in paths.values() for path in variant.values()]

    if not force and is_current(source, all_outputs):
        with Image.open(source) as opened:
            size = ImageOps.exif_transpose(opened).size
        return manifest_entry(source, relative, size), False

    image = prepare_image(source)

    for width, variant in paths.items():
        resized = resize_to_width(image, width)
        variant["webp"].parent.mkdir(parents=True, exist_ok=True)
        resized.save(
            variant["webp"],
            "WEBP",
            quality=WEBP_QUALITY,
            method=WEBP_METHOD,
        )
        if "jpg" in variant:
            resized.save(
                variant["jpg"],
                "JPEG",
                quality=JPEG_QUALITY,
                optimize=True,
                progressive=True,
            )

    return manifest_entry(source, relative, image.size), True


def build_manifest() -> list[dict]:
    categories = []
    for category_dir in sorted(path for path in SOURCE_DIR.iterdir() if path.is_dir()):
        images = []
        for source in sorted(
            path
            for path in category_dir.iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
        ):
            images.append(source)
        if images:
            categories.append({"name": category_dir.name, "sources": images})
    return categories


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate previews even when they are newer than the source.",
    )
    args = parser.parse_args()

    if not SOURCE_DIR.is_dir():
        print(f"Source directory not found: {SOURCE_DIR}", file=sys.stderr)
        return 1

    categories = build_manifest()
    if not categories:
        print(f"No images found in {SOURCE_DIR}", file=sys.stderr)
        return 1

    manifest = []
    created = 0
    skipped = 0

    for category in categories:
        relative = Path(category["name"])
        entries = []
        for source in category["sources"]:
            entry, was_created = generate(source, relative, args.force)
            if was_created:
                created += 1
            else:
                skipped += 1
            entries.append(entry)
        manifest.append({"name": category["name"], "images": entries})

    manifest_path = OUTPUT_DIR / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(f"Generated {created} image set(s), skipped {skipped} up-to-date set(s).")
    print(f"Manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
