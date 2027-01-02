CREATE TABLE learned_overrides (
    id                INTEGER PRIMARY KEY,
    user_id           INTEGER NOT NULL REFERENCES users(id),
    kind              TEXT    NOT NULL CHECK (kind IN ('ingredient', 'cuisine', 'dish', 'style')),
    subject_key       TEXT    NOT NULL,
    pinned_direction  TEXT    CHECK (pinned_direction IN ('likes', 'dislikes')),
    forgotten_before  TEXT,
    updated_at        TEXT    NOT NULL,
    UNIQUE (user_id, kind, subject_key)
);
