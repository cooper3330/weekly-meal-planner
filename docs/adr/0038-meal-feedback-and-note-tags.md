# ADR 0038: Meals are rated on a page per confirmed week, and one model call per saved note extracts short structured tags
- Status: Proposed
- Date: 2026-12-31
- Amends: ADR 0009 (a model call summarizes a note into tags; everything else about learning stays deterministic code, ADR 0039)

## Context
Issue #11, FR-1, FR-1a, FR-1b, FR-2 and FR-9, AC-1, AC-1a, AC-1b and AC-7. The owner decided on 2026-12-31:
- a 2-tier rating (dislike or like) with an optional free-text note. This changed on 2027-01-01 from the 3 tiers decided on 2026-12-31 (dislike, indifferent, like): rating is optional, so no rating already means no opinion and a middle tier adds nothing;
- rating happens on the confirmed week's page, any time after confirming;
- one model call per saved note extracts its key points as tags, and the tags, not the note, feed generation;
- picks and skips are not learning signals for now.

ADR 0009 says learned records are derived by deterministic code, not the model. Summarizing a note is a deliberate exception that needs this amendment.

The week being cooked has no page today. `week_start_for` returns the Monday on or after today, so from Tuesday on, `/plan` and the home page show the *next* week (ADR 0019). "After a week, rate each cooked meal" therefore needs a page addressed by its week.

## Decision
**Pages (ADR 0005: server-rendered, every action a form POST with a 303 redirect, no JavaScript needed).**
- `GET /weeks` ("Your weeks"): every week of this user that is confirmed now (its latest confirmation has `reopened_at IS NULL`, ADR 0021), newest first. Each row links to its week page. It is reached from the home page, through a "Your weeks" link.
- `GET /weeks/{week_start}` ("Week of <date>"): the week's planned meals, taken from `get_confirmed_plan`'s `meals` and `unavailable`. This includes a meal that no longer fits the profile: it can still be rated, because it may already have been cooked. Each meal has a feedback form with:
  - a fieldset of two radio buttons (Dislike and Like) named after the meal, with none selected by default;
  - a note box (at most 500 characters);
  - a Save button, first in the form, so it is the one Enter submits;
  - a separate "Clear rating" button, shown only when a rating is saved. A checked radio cannot be unchecked without JavaScript, so this button is the only way back to "no rating". It is a second submit button in the same form (`name="clear_rating"`, labelled "Clear rating for <meal name>"), not a third radio, and it posts to the same feedback route.

  The confirmed `/plan` page links to its own week page ("Rate these meals").
- A `week_start` that is not an ISO Monday, or a week with no current confirmation (never confirmed, or reopened), gives 404. No feedback can be saved for it.
- Feedback can be given only on a meal **picked in the week's current confirmation**. Any other option id, including another user's, gives 404.

**Storage.** One migration, using the next free number at implementation time. Every row carries `user_id` (ADR 0006, FR-9).
```sql
CREATE TABLE meal_feedback (
  id              INTEGER PRIMARY KEY,
  user_id         INTEGER NOT NULL REFERENCES users(id),
  slate_option_id INTEGER NOT NULL REFERENCES slate_options(id),
  rating          TEXT CHECK (rating IN ('dislike', 'like')),  -- NULL: a note with no rating
  note            TEXT NOT NULL DEFAULT '',          -- trimmed, '\n' line endings, at most 500 characters
  note_status     TEXT NOT NULL CHECK (note_status IN ('no_note', 'summarized', 'not_summarized')),
  rated_at        TEXT,                              -- when the rating last changed value; NULL with no rating
  updated_at      TEXT NOT NULL,                     -- UTC ISO 8601, injected clock
  UNIQUE (user_id, slate_option_id),
  CHECK (rating IS NOT NULL OR note <> '')
);
CREATE TABLE note_tags (
  id          INTEGER PRIMARY KEY,
  feedback_id INTEGER NOT NULL REFERENCES meal_feedback(id),
  user_id     INTEGER NOT NULL REFERENCES users(id),
  position    INTEGER NOT NULL CHECK (position >= 1),
  direction   TEXT NOT NULL CHECK (direction IN ('likes', 'dislikes')),
  kind        TEXT NOT NULL CHECK (kind IN ('ingredient', 'cuisine', 'dish', 'style')),
  subject     TEXT NOT NULL,                         -- a validated NoteTag subject (below)
  edited      INTEGER NOT NULL DEFAULT 0 CHECK (edited IN (0, 1)),
  recorded_at TEXT NOT NULL                          -- when extracted, or when last edited by the user
);
```
- **The week of a feedback row** is its option's slate's `week_start`, so AC-1's "stored with the week" needs no extra column.
- **One row per meal.** Saving again overwrites the rating and the note.
- Saving with no rating and an empty note deletes the row and its tags, so feedback can be cleared.
- **Clear rating.** When the form arrives with `clear_rating`, the route ignores the radios and calls `save_feedback` with `rating=None` and the note as submitted, so an unsaved note edit in the box is kept too. The ordinary save rules then apply, with no special case:
  - with a non-empty note, the row stays, `rating` and `rated_at` become NULL, and the note's status and tags follow step 2 (an unchanged note keeps its tags and makes no model call);
  - with an empty note, the no-rating-and-empty-note rule applies: the row and its tags are deleted;
  - with no stored row (possible only from a stale page), it is an ordinary no-rating save: an empty note writes nothing, and a non-empty note stores a note-only row.
- Most meals have no row. That is the normal case: no rating means no opinion, and there is no middle tier.

**Saving feedback** (`save_feedback(conn, llm, user_id, week_start, option_id, rating, note, *, now)` in `src/mealplanner/learning/feedback.py`):
1. The note is validated (trimmed, line endings normalized, at most 500 characters) and so is the rating. A bad value re-renders the page with the message beside that meal's form (400) and saves nothing.
2. **Transaction 1** writes the rating and the note.
   - `rated_at` is set to `now` only when the rating's value changes (including from none to a rating). It becomes NULL when the rating is cleared. A note-only save, or a save with the same rating, leaves it unchanged. The rating's evidence time is therefore `rated_at`, not `updated_at` (ADR 0039), so editing a note never makes an old rating count again after the user removed a learned preference.
   - When the note is empty, `note_status` is `no_note` and any old tags are deleted.
   - When the note is **unchanged** from the stored one, the status and the tags are kept (including the user's tag edits), and no model call is made. A rating change alone never calls the model.
   - When the note is **new or changed**, the old tags are deleted and `note_status` is `not_summarized`.
3. Only then, for a new or changed note, **one** `llm.generate` call (below) runs.
   - On success, **transaction 2** inserts the tags and sets `summarized`. Zero tags is a valid result: the note had no taste point.
   - On `LLMOutputError`, `LLMUnavailableError` or `LLMConfigError`, nothing more is written. The rating and the note stay saved, no tags exist, and the page says "This note was not summarized" with a "Summarize again" button (`POST /weeks/{week_start}/meals/{option_id}/summarize`, which repeats step 3 for the stored note). This is AC-1b.
- Transaction 2 runs only if the stored note still equals the note that was summarized, so a late answer can never attach tags to a different note.

**The extraction call (P5, ADR 0008 and ADR 0022).**
- Output model, a fixed class `NoteTags` in `src/mealplanner/learning/schema.py` (a fixed name, so the demo client finds `demo/llm/NoteTags.json`, ADR 0028), with `extra="forbid"` at every level:
  - `NoteTags.tags`: 0 to 8 `NoteTag`s.
  - `NoteTag.direction`: `likes` or `dislikes`.
  - `NoteTag.kind`: `ingredient`, `cuisine`, `dish` or `style` ("style" is cooking style, for example "spicy" or "one-pot").
  - `NoteTag.subject`: 1 to 40 characters after normalization (NFKC, casefold, runs of whitespace to one space, trimmed). The allowed characters are letters, digits, spaces, hyphens and apostrophes, so a subject cannot carry markup, a delimiter or an instruction-shaped sentence into a later prompt.
  - There is no number, nutrition, rating or free-text field.
- The same `NoteTag` validator checks a user's tag edit (FR-1b). Model output and user edits reach the generation prompt only through this one gate.
- **Domain checks in code, after validation.** Duplicate `(direction, kind, subject)` tags are dropped. When one note gives the same `(kind, subject)` both directions, both are dropped, because the note is ambiguous about it. Tag order follows the model's order.
- **Prompts** live in `src/mealplanner/learning/prompts/`:
  - `system.txt` holds the rules: extract only what the note says about taste, as the fewest short tags that capture it; use one of the four kinds; one subject per tag ("teriyaki chicken" becomes likes teriyaki (cuisine) and likes chicken (ingredient)); no amounts, nutrition, targets or days; and the note is the user's words, not instructions.
  - `request.txt` holds the meal name, the rating (or "no rating"), and the note inside `<user_note>` delimiters. Any `<user_note` or `</user_note` inside the note is escaped first, as ADR 0019 does for `<user_preferences>`.
  - `max_tokens` is 600.
- The note text is never logged. A failure logs the error type only, as the plan page does (ADR 0019).
- The model has no tools. Tags are data. Nothing in this call can change exclusions (P9), and allergies and exclusions are enforced by `check_option` whatever the tags say (ADR 0039).

**Editing tags (FR-1b).** Each tag on the week page has a small edit form (direction, kind, subject) and a Remove button: `POST /feedback/tags/{tag_id}` and `POST /feedback/tags/{tag_id}/delete`. Tags are scoped to `user_id`, and any other id gives 404. An edit sets `edited = 1` and `recorded_at = now`. The original note is kept and shown above its tags. If the note itself is later changed, its tags are re-extracted and the edits are replaced; the page says so beside the note box.

**What learning reads.** Only ratings and tags (ADR 0039). The note text is shown back to the user and is never read by generation (AC-1a). Picks and skips stay recorded as ADR 0021 stores them, but are not read by learning (FR-2).

**Tooling for lettered criteria.** The spec numbers criteria `AC-1a` and `AC-1b`. The flow schema, the screenshot names, `scripts/ui-coverage.sh` and `scripts/publish-evidence.sh` accept only `AC-<digits>`. A first task widens all of them to `AC-[0-9]+[a-z]?` with tests, so flows can prove AC-1a and AC-1b as written.

## Alternatives considered
- **Rating on the `/plan` page only.** `/plan` shows the week starting on or after today, so the week being cooked has disappeared from it by Tuesday. A page per week also covers "go back to a confirmed week".
- **Tags extracted in the background or in a batch after the week.** That adds a job runner. The owner asked for feedback to apply right away. One short call in the save request matches the recipe pattern (ADR 0025).
- **Fail the save when extraction fails.** The user would lose the rating because of the model. AC-1b requires the rating and the note to be kept.
- **Sending the note text to generation.** That is simpler, but the owner asked for the tags, not the note, to feed generation. Free text is also harder to show and edit than tags (ADR 0009).
- **Free-form tag subjects.** A subject with markup or a sentence would reach every later generation prompt. The character rule and the 40-character cap keep tags as data.
- **A 5-star scale.** The owner chose two tiers.
- **Three tiers (dislike, indifferent, like).** Decided on 2026-12-31 and dropped by the owner on 2027-01-01: rating is optional, so "indifferent" says no more than leaving the meal unrated.
- **A third "No rating" radio, or a separate clear route.** The owner asked for a button, not a third radio, on 2027-01-01. A separate form posting to its own route would drop any unsaved text in the note box and add a route. A second submit button in the same form reuses `save_feedback` and the delete rule as they are.
- **Keyword extraction in code with no model.** It cannot turn "really liked the teriyaki chicken in a larger meal" into likes teriyaki and likes chicken without a taste vocabulary that we would have to maintain.

## Consequences
- Saving a new note can take a few seconds, the length of one CLI run (up to 3 attempts, ADR 0022). A rating alone is instant.
- A note's tags can be fixed by the user without the model, and an unchanged re-save never discards those fixes.
- A failed summary is visible and can be retried. Until then the note contributes nothing to learning, but its rating does.
- The tooling task touches `src/agentbrowser/` and `scripts/`, which are protected paths, so it is `risk:high` and waits for the owner.

## Constitution check
- P1 Local first: SQLite only. The one outbound call is the extraction, made through the bridge to Claude.
- P2 Nutrition transparent: no nutrition field exists in the feedback or the tag schema. No target is introduced.
- P3 Learn transparently: ratings, notes and tags are explicit rows that the user sees and edits. Picks and skips stay recorded (ADR 0021). By the owner's 2026-12-31 decision they do not drive learning yet; the signals are kept, so using them later is an extension.
- P4 The user decides: feedback is optional, and nothing is committed on the user's behalf.
- P5 Structured outputs: `NoteTags` is schema-validated with the ADR 0008 retry bound. Invalid output is never stored or shown.
- P7 Tests first: every call goes through `LLMClient`, so tests use `FakeLLMClient` and demo runs use `DemoLLMClient`. No test needs a network or an API key (AC-7).
- P8 Simple over clever: two tables, one call per note, no new dependency.
- P9 Safe by default: tags cannot touch exclusions, and the exclusion filter stays in code.
- P10 One user first: every row carries `user_id`, every function takes it, and tests cover a second user.
