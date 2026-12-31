"""Stored dish photos: a JPEG under the data directory and a row that points at it (ADR 0033).

The file is written to a temporary name and renamed into place, and the row is inserted after
the rename, so a row always has a whole file.
"""

import os
import sqlite3
import tempfile
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mealplanner.photos.image import PreparedPhoto


@dataclass(frozen=True)
class StoredPhoto:
    slate_option_id: int
    user_id: int
    file_name: str
    width: int
    height: int
    source_url: str
    fetched_at: str


def photo_path(data_dir: Path, user_id: int, option_id: int) -> Path:
    return data_dir / "photos" / str(user_id) / f"{option_id}.jpg"


def save_photo(
    conn: sqlite3.Connection,
    data_dir: Path,
    user_id: int,
    option_id: int,
    photo: PreparedPhoto,
    source_url: str,
    *,
    now: datetime,
) -> None:
    """Write the file, then insert the row. If the file cannot be written, no row is added."""
    target = photo_path(data_dir, user_id, option_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{option_id}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(photo.jpeg)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    stamp = now.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    with conn:
        conn.execute(
            "INSERT INTO option_photos "
            "(slate_option_id, user_id, file_name, width, height, source_url, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (option_id, user_id, target.name, photo.width, photo.height, source_url, stamp),
        )


def get_photo(conn: sqlite3.Connection, user_id: int, option_id: int) -> StoredPhoto | None:
    row = conn.execute(
        "SELECT slate_option_id, user_id, file_name, width, height, source_url, fetched_at "
        "FROM option_photos WHERE slate_option_id = ? AND user_id = ?",
        (option_id, user_id),
    ).fetchone()
    if row is None:
        return None
    return StoredPhoto(
        slate_option_id=row["slate_option_id"],
        user_id=row["user_id"],
        file_name=row["file_name"],
        width=row["width"],
        height=row["height"],
        source_url=row["source_url"],
        fetched_at=row["fetched_at"],
    )


def photo_ids(conn: sqlite3.Connection, user_id: int, option_ids: Collection[int]) -> set[int]:
    """The ids among ``option_ids`` that have a photo for this user, in one query."""
    ids = list(option_ids)
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT slate_option_id FROM option_photos WHERE user_id = ? "
        f"AND slate_option_id IN ({marks})",
        (user_id, *ids),
    ).fetchall()
    return {int(r["slate_option_id"]) for r in rows}


def photo_sizes(
    conn: sqlite3.Connection, user_id: int, option_ids: Collection[int]
) -> dict[int, tuple[int, int]]:
    """``{option id: (width, height)}`` for the ids among ``option_ids`` that have a photo."""
    ids = list(option_ids)
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT slate_option_id, width, height FROM option_photos WHERE user_id = ? "
        f"AND slate_option_id IN ({marks})",
        (user_id, *ids),
    ).fetchall()
    return {int(r["slate_option_id"]): (int(r["width"]), int(r["height"])) for r in rows}
