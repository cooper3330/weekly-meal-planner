CREATE TABLE grocery_checks (
    confirmation_id INTEGER NOT NULL REFERENCES selection_confirmations(id),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    ingredient_id   TEXT    NOT NULL,
    checked_at      TEXT    NOT NULL,
    PRIMARY KEY (confirmation_id, ingredient_id)
);
