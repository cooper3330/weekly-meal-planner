"""No image file is committed anywhere (ADR 0033, AC-19): test and demo images are drawn in code."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def test_no_image_files_in_repo() -> None:
    found = [
        str(p.relative_to(ROOT))
        for folder in ("src", "tests")
        for p in (ROOT / folder).rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    ]
    assert found == []


def test_gitignore_keeps_the_data_dir_out() -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/" in [line.strip() for line in lines]
