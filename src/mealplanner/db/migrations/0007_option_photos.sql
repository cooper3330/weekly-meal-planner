CREATE TABLE option_photos (
    slate_option_id INTEGER PRIMARY KEY REFERENCES slate_options(id),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    file_name       TEXT    NOT NULL,
    width           INTEGER NOT NULL CHECK (width BETWEEN 1 AND 800),
    height          INTEGER NOT NULL CHECK (height >= 1),
    source_url      TEXT    NOT NULL,
    fetched_at      TEXT    NOT NULL
);
