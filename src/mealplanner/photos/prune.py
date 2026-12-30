"""Delete the photos of options that were not picked once their week is over (ADR 0033, #246).

Only the photo goes: the file and its ``option_photos`` row. The option stays in ``slate_options``
as history. An option replaced by a reroll counts as not picked. Picked options keep their photo,
so past weeks' meals still have theirs. A week is over once it has ended: the Monday-to-Sunday
week that starts on ``week_start`` ends on ``week_start + 6 days``, so it is over from
``week_start + 7 days``. The current and the upcoming week are never touched.
"""

import logging
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from mealplanner.photos.store import photo_path

log = logging.getLogger(__name__)

_UNPICKED_IN_FINISHED_WEEKS = (
    "SELECT p.slate_option_id FROM option_photos p "
    "JOIN slate_options o ON o.id = p.slate_option_id "
    "JOIN slates s ON s.id = o.slate_id "
    "WHERE p.user_id = ? AND s.week_start <= ? "
    "AND NOT EXISTS (SELECT 1 FROM selection_picks k "
    "WHERE k.slate_option_id = p.slate_option_id AND k.user_id = p.user_id)"
)


def prune_unpicked_photos(
    conn: sqlite3.Connection, data_dir: Path, user_id: int, *, today: date
) -> int:
    """Delete this user's unpicked photos of finished weeks; return how many were deleted.

    The file is deleted first, then the row, so a row never points at a file that was removed
    half-way. A file that cannot be deleted keeps its row and is tried again the next time. A
    missing file still loses its row. This never raises: pruning must not stop a plan page or a
    generation, so a database error is logged and ends the run.
    """
    cutoff = (today - timedelta(days=7)).isoformat()
    try:
        ids = [
            int(r["slate_option_id"])
            for r in conn.execute(_UNPICKED_IN_FINISHED_WEEKS, (user_id, cutoff)).fetchall()
        ]
    except sqlite3.Error as e:
        log.warning("photo prune: could not list photos (%s)", type(e).__name__)
        return 0
    deleted = 0
    failed = 0
    for option_id in ids:
        try:
            photo_path(data_dir, user_id, option_id).unlink(missing_ok=True)
            with conn:
                conn.execute(
                    "DELETE FROM option_photos WHERE slate_option_id = ? AND user_id = ?",
                    (option_id, user_id),
                )
        except (OSError, sqlite3.Error):
            failed += 1
            continue
        deleted += 1
    if failed:
        log.warning("photo prune: %d photos could not be deleted, will retry", failed)
    return deleted
