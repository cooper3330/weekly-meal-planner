CREATE TABLE meal_feedback (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    slate_option_id INTEGER NOT NULL REFERENCES slate_options(id),
    rating          TEXT    NOT NULL CHECK (rating IN ('dislike', 'like')),
    note            TEXT    NOT NULL DEFAULT '',
    note_status     TEXT    NOT NULL CHECK (note_status IN ('no_note', 'summarized', 'not_summarized')),
    rated_at        TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL,
    UNIQUE (user_id, slate_option_id)
);

CREATE TABLE note_tags (
    id          INTEGER PRIMARY KEY,
    feedback_id INTEGER NOT NULL REFERENCES meal_feedback(id),
    user_id     INTEGER NOT NULL REFERENCES users(id),
    position    INTEGER NOT NULL CHECK (position >= 1),
    direction   TEXT    NOT NULL CHECK (direction IN ('likes', 'dislikes')),
    kind        TEXT    NOT NULL CHECK (kind IN ('ingredient', 'cuisine', 'dish', 'style')),
    subject     TEXT    NOT NULL,
    edited      INTEGER NOT NULL DEFAULT 0 CHECK (edited IN (0, 1)),
    recorded_at TEXT    NOT NULL
);
