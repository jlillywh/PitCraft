"""Stage V63b: README visual media presence, header validity, and lightweight size-budget gate."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MEDIA_DIR = ROOT / "docs" / "media"

EXPECTED_STILLS = [
    "hero-3d-mine.webp",
    "blueprint-mentor.webp",
    "subsurface-3d.webp",
    "water-balance.webp",
    "valley-dem.webp",
]


def test_v63b_readme_media_links_exist_and_stay_compact():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r"docs/media/[A-Za-z0-9._-]+", readme)))
    assert refs, "README.md must link visual media under docs/media/"

    for still in EXPECTED_STILLS:
        assert f"docs/media/{still}" in refs, f"Missing expected README screenshot: {still}"
    assert "docs/media/pitcraft-tour.gif" in refs, "Missing inline tour GIF in README.md"
    assert "docs/media/pitcraft-demo.mp4" in refs, "Missing linked MP4 screen capture in README.md"

    total_bytes = 0
    for rel in refs:
        p = ROOT / rel
        assert p.is_file(), f"README references missing media file: {rel}"
        raw = p.read_bytes()
        sz = len(raw)
        assert sz > 5_000, f"Media file suspiciously tiny ({sz} B): {rel}"
        total_bytes += sz

        if p.suffix == ".webp":
            assert raw[:4] == b"RIFF" and raw[8:12] == b"WEBP", f"Invalid WebP header: {rel}"
            assert sz <= 250 * 1024, f"WebP screenshot exceeds 250 KB budget ({sz} B): {rel}"
        elif p.suffix == ".gif":
            assert raw[:6] in (b"GIF89a", b"GIF87a"), f"Invalid GIF header: {rel}"
            assert sz <= 3 * 1024 * 1024, f"Tour GIF exceeds 3 MB budget ({sz} B): {rel}"
        elif p.suffix == ".mp4":
            assert raw[4:8] == b"ftyp", f"Invalid MP4 header: {rel}"
            assert sz <= 2 * 1024 * 1024, f"Demo MP4 exceeds 2 MB budget ({sz} B): {rel}"

    assert total_bytes <= 6 * 1024 * 1024, f"Total docs/media/ exceeds 6 MB budget ({total_bytes} B)"
    assert (ROOT / "scripts" / "capture_readme_media.mjs").is_file()
