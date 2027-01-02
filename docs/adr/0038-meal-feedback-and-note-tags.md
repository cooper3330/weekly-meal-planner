# ADR 0038: Meals are rated on a page per confirmed week, and one model call per saved note extracts short structured tags
- Status: Proposed
- Date: 2026-12-31
- Amends: ADR 0009 (a model call summarizes a note into tags; everything else about learning stays deterministic code, ADR 0039) and ADR 0035 (Decision 16's icon set gains `like` and `dislike`; Decision 3's outline allow-list gains the chosen rating button's ring)

## Context
Issue #11, FR-1, FR-1a, FR-1b, FR-2 and FR-9, AC-1, AC-1a, AC-1b and AC-7. The owner decided on 2026-12-31:
- a 2-tier rating (dislike or like) with an optional free-text note. This changed on 2027-01-01 from the 3 tiers decided on 2026-12-31 (dislike, indifferent, like): rating is optional, so no rating already means no opinion and a middle tier adds nothing;
- rating happens on the confirmed week's page, any time after confirming;
- one model call per saved note extracts its key points as tags, and the tags, not the note, feed generation;
- picks and skips are not learning signals for now.

On 2027-01-01 the owner approved the mockups (https://claude.ai/artifact/7vqpWZcbF91vcKgcHh7wo4, screens 1 to 5) and decided:
- Like and Dislike are two buttons, each with an icon and its word. One tap saves the rating, and tapping the chosen button again clears it. No radios.
- The note box appears only once a meal is rated. **A note cannot exist without a rating.** Clearing the rating also clears the note and its key points, silently and with no confirmation. Switching between Like and Dislike keeps the note and its key points.
- A rating tap also saves the text that is in the note box at that moment.
- The page calls tags "key points". Each has Edit and Remove.

ADR 0009 says learned records are derived by deterministic code, not the model. Summarizing a note is a deliberate exception that needs this amendment.

The week being cooked has no page today. `week_start_for` returns the Monday on or after today, so from Tuesday on, `/plan` and the home page show the *next* week (ADR 0019). "After a week, rate each cooked meal" therefore needs a page addressed by its week.

## Decision
**Pages (ADR 0005: server-rendered, every action a form POST with a 303 redirect, no JavaScript needed).**
Every screen matches the approved mockup, the Fresh Market design system (ADR 0032) and the UI rules (ADR 0035).
- `GET /weeks` ("Your weeks"): every week of this user that is confirmed now (its latest confirmation has `reopened_at IS NULL`, ADR 0021), newest first. Each row links to its week page and shows two counts in their own cells (ADR 0035 Decision 7): the number of meals and the number rated.
- **Entry points.**
  - Home has a "Your weeks" link. When there are weeks to rate, it shows the count in its own element ("1 week to rate"). A week is **to rate** when it is confirmed, it has started (`week_start` on or before today, by the injected clock), it started no more than 14 days ago, and none of its meals is rated. The 14-day bound keeps the count to the week being cooked and the one just finished. Unrated older weeks are normal (most meals get no feedback) and do not nag. With no weeks to rate, the link shows no count.
  - The confirmed `/plan` page links to its own week page ("Rate these meals").
- `GET /weeks/{week_start}` ("Week of <date>"): the week's planned meals, taken from `get_confirmed_plan`'s `meals` and `unavailable`. This includes a meal that no longer fits the profile: it can still be rated, because it may already have been cooked. Each meal has one form (`POST /weeks/{week_start}/meals/{option_id}/feedback`) with no JavaScript. Every submit button in it is named `rating`, and the server renders each button's value:
  - **Like** and **Dislike**: two `.tonal` buttons, each with its icon (`like` or `dislike`, below) and its word. A visually hidden span adds the meal name, so the accessible names are unique ("Like Teriyaki chicken bowl").
    - An unchosen button sends its own value (`like` or `dislike`).
    - The chosen button sends `none`, so tapping it again clears the rating. It carries `aria-pressed="true"` (the other has `aria-pressed="false"`), and it shows the `tick` icon, a lime (`--lime`) fill with `--green` text, and a 2 px `--green` ring drawn inside the button (`outline-offset: -2px`), so it never pokes past the card's content edge. That is more than colour alone. The unchosen button stays tonal with no ring. Dislike is never red: `--danger` means an error (ADR 0035 Decision 14).
    - The value comes from the rendered page, not from comparing with the stored row. A double tap on Like therefore sends `like` twice and stays liked.
  - **Only when the meal is rated** (a row exists):
    - the labelled "Note" box (at most 500 characters), holding the saved note;
    - a `.tonal` "Save note" button (hidden span: the meal name), which sends the current rating;
    - the note's key points ("Editing tags" below).

    An unrated meal shows only the two buttons.
  - The form has no text input, only the textarea, so Enter never submits it.
  - **Amended (owner UI review, #303).** `/weeks` has exactly one `.primary` (ADR 0035 Decision 2): "Back to this week's plan". On `/weeks/{week_start}` "All weeks" is a `.text` link, and the only `.primary` buttons are the **submits** of a note: "Save note", "Summarize again" and "Save key point". They are filled dark green, auto width and right-aligned under what they send, so they read as submits and differ from the Like and Dislike toggles (`.tonal`). Because each open note has its own submit, a week page can have several `.primary`; this is the one exception to "one per page". `test_the_only_primaries_on_a_week_page_are_submits` holds it. "Cancel" is a `.text` link.
- **Icons.** `_icons.html` gains two solid 24 px glyphs, `like` and `dislike` (a thumb up and a thumb down), drawn like the other seven. The set becomes nine. This amends ADR 0035 Decision 16, and its `test_icon_set_is_the_seven` and `test_every_svg_is_from_the_set` list the nine.
- **The ring.** The chosen button's `outline: 2px solid var(--green)` joins the outline allow-list of ADR 0035 Decision 3 (`test_borders_only_on_allowed_selectors`), as a selector on `button[aria-pressed="true"]` inside the feedback form. It is the one ring on a button. A button draws no line on its children, so `test_no_bordered_container_holds_bordered_children` is unaffected.
- A `week_start` that is not an ISO Monday, or a week with no current confirmation (never confirmed, or reopened), gives 404. No feedback can be saved for it.
- Feedback can be given only on a meal **picked in the week's current confirmation**. Any other option id, including another user's, gives 404.

**Storage.** One migration, using the next free number at implementation time. Every row carries `user_id` (ADR 0006, FR-9).
```sql
CREATE TABLE meal_feedback (
  id              INTEGER PRIMARY KEY AUTOINCREMENT, -- never reused, so the transaction 2 guard can trust it
  user_id         INTEGER NOT NULL REFERENCES users(id),
  slate_option_id INTEGER NOT NULL REFERENCES slate_options(id),
  rating          TEXT NOT NULL CHECK (rating IN ('dislike', 'like')),  -- a row exists only for a rated meal
  note            TEXT NOT NULL DEFAULT '',          -- trimmed, '\n' line endings, at most 500 characters
  note_status     TEXT NOT NULL CHECK (note_status IN ('no_note', 'summarized', 'not_summarized')),
  rated_at        TEXT NOT NULL,                     -- when the rating was set or last changed value
  updated_at      TEXT NOT NULL,                     -- UTC ISO 8601, injected clock
  UNIQUE (user_id, slate_option_id)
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
- **One row per rated meal.** A row exists only while the meal is rated, and its note can exist only on that row, so a note never exists without a rating (AC-1). Saving again overwrites the rating and the note.
- Most meals have no row. That is the normal case: no rating means no opinion, and there is no middle tier.

**Saving feedback** (`save_feedback(conn, llm, user_id, week_start, option_id, rating, note, *, now)` in `src/mealplanner/learning/feedback.py`). The route passes `rating` as `like`, `dislike` or `none`, and `note` as the submitted text, or `None` when the form had no note box (the meal was unrated on the rendered page).
1. **Validation.** The rating must be one of the three values. For `like` or `dislike`, a submitted note is validated: trimmed, line endings normalized, at most 500 characters. A bad value re-renders the page with the message beside that meal's form (400) and saves nothing. For `none` the note is ignored and never validated.
2. **`rating = none` (clear).** One transaction deletes the meal's tags and then its row, so the note and its key points go with the rating. No model call is made. With no stored row (a stale page, or a second tap), nothing is written and the route still redirects with a 303.
3. **`rating = like` or `dislike`. Transaction 1** writes the rating and the note.
   - A new row gets `rated_at = now`. On an existing row, `rated_at` is set to `now` only when the rating's value changes (a switch between Like and Dislike). A save with the same rating ("Save note", or a double tap) leaves it unchanged. The rating's evidence time is therefore `rated_at`, not `updated_at` (ADR 0039), so editing a note never makes an old rating count again after the user removed a learned preference.
   - `note = None` (no note box was rendered) keeps the stored note as it is, or `''` for a new row.
   - When the note is empty, `note_status` is `no_note` and any old tags are deleted.
   - When the note is **unchanged** from the stored one, the status and the tags are kept (including the user's tag edits), and no model call is made. So a switch between Like and Dislike with an unchanged note keeps the note and its key points and never calls the model.
   - When the note is **new or changed**, the old tags are deleted and `note_status` is `not_summarized`. This includes a rating tap with edited text in the box: the tap saves that text (owner's decision, so a switch never loses typed text), and it is then summarized.
4. Only then, for a new or changed note, **one** `llm.generate` call (below) runs.
   - On success, **transaction 2** inserts the tags and sets `summarized`. Zero tags is a valid result: the note had no taste point.
   - On `LLMOutputError`, `LLMUnavailableError` or `LLMConfigError`, nothing more is written. The rating and the note stay saved, no tags exist, and the page says "This note was not summarized" with a "Summarize again" button (`POST /weeks/{week_start}/meals/{option_id}/summarize`, which repeats step 4 for the stored note, and gives 404 when the meal has no row). This is AC-1b.
- Transaction 2 runs only if the same feedback row (by `id`) still exists and its stored note still equals the note that was summarized. A late answer can therefore never attach tags to a different note, or to a new row made by clearing and re-rating with the same text. `meal_feedback.id` is `AUTOINCREMENT` for this reason: a plain `INTEGER PRIMARY KEY` gives a new row the largest id plus one, so deleting the newest row and rating again would reuse its id and fool the guard.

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
  - `request.txt` holds the meal name, the rating (always Like or Dislike, since a note needs a rating), and the note inside `<user_note>` delimiters. Any `<user_note` or `</user_note` inside the note is escaped first, as ADR 0019 does for `<user_preferences>`.
  - `max_tokens` is 600.
- The note text is never logged. A failure logs the error type only, as the plan page does (ADR 0019).
- The model has no tools. Tags are data. Nothing in this call can change exclusions (P9), and allergies and exclusions are enforced by `check_option` whatever the tags say (ADR 0039).

**Editing tags (FR-1b).** The page calls tags "key points". They are listed under the note, each with the subject in bold, "Likes" or "Dislikes" and the kind in cells beneath it (following the approved mockup), and an "Edit" link and a "Remove" button in one right-aligned column (hidden spans add the subject, so the names are unique).
- **Edit** is a link to the same page, `GET /weeks/{week_start}?edit=<tag_id>#tag-<tag_id>`. That render shows the one key point as a small form (the fields "Like or dislike", "Type" and "What you like or dislike", and a `.primary` "Save key point" button) posting to `POST /feedback/tags/{tag_id}`, and a "Cancel" link back to the plain page. The choice lives in the URL query (ADR 0035 Decision 11), so no script is needed. An `edit` id that is not one of this user's tags on this week gives 404.
- **Remove** posts to `POST /feedback/tags/{tag_id}/delete`.
- Tags are scoped to `user_id`, and any other id gives 404. Both POSTs redirect with a 303 to the plain week page at the meal's anchor. An invalid edit re-renders the edit form with the message beside it (400).
- An edit sets `edited = 1` and `recorded_at = now`. The original note is kept and shown above its key points. If the note itself is later changed, its tags are re-extracted and the edits are replaced. The page no longer says so (owner UI review, #303: the intro is "Rate what you cooked. Rating and note are optional.").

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
- **Radios plus a Save button and a separate "Clear rating" button.** This was the design for part of 2027-01-01. A checked radio cannot be unchecked without JavaScript, so it needed a third control to get back to "no rating", and it allowed a note with no rating. The approved mockup replaced it the same day with two toggle buttons, which save in one tap and clear by tapping again.
- **The route toggles by comparing the tap with the stored rating.** A double tap or a resubmitted form would then undo the rating. The rendered button carries the value to send, so the same request always has the same result.
- **Keep the note when the rating is cleared.** The owner decided that a note cannot exist without a rating (AC-1), so clearing removes both.
- **A confirmation step before clearing a rated meal with a note.** It would need a second page or a script. The owner chose a silent clear (see Consequences).
- **Keyword extraction in code with no model.** It cannot turn "really liked the teriyaki chicken in a larger meal" into likes teriyaki and likes chicken without a taste vocabulary that we would have to maintain.

## Consequences
- Saving a new note can take a few seconds, the length of one CLI run (up to 3 attempts, ADR 0022). A rating alone is instant.
- A note's tags can be fixed by the user without the model, and an unchanged re-save never discards those fixes.
- A failed summary is visible and can be retried. Until then the note contributes nothing to learning, but its rating does.
- **Known trade-off, by the owner's choice (2027-01-01): clearing is silent.** Tapping the chosen Like or Dislike again deletes the rating, the saved note and its key points, including any key points the user edited, with no confirmation and no undo. Kyle chose this for a one-tap page. It is recorded here as a decision, not a gap to fix. To get the note back, the user rates again and retypes it.
- A rating tap saves whatever text is in the note box, so switching Like and Dislike never loses typed text. If that text differs from the saved note, the tap also replaces the note's key points with a fresh summary, just as "Save note" would.
- **Lime means picked, current or chosen.** The chosen rating button is the third lime state, so `test_lime_is_for_picked_and_current_only` lists `.feedback button[aria-pressed="true"]` as an allowed selector (ADR 0035 Decision 14, amended). The test is otherwise as strict as before. Rule 4.6 (plain words) drives the copy: the not-summarized message says "Check that Claude is reachable", and the edit form's labels are plain.
- Adding the `like` and `dislike` icons and the chosen-button ring changes the ADR 0035 tests that list the icon set and the outline allow-list. This follows the approved mockup. No check is removed.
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
