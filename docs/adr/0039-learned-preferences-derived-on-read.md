# ADR 0039: Learned preferences are derived on read from ratings and note tags, with user overrides, and reach generation as one code-built block
- Status: Proposed
- Date: 2026-12-31
- Amends: ADR 0009 (derived records are computed on read, not stored; ratings and note tags are the only signals for now) and ADR 0021 (its Consequence that #11 reads picked, skipped and replaced options as signals does not hold for now). Extends: ADR 0019 (the generation request gains a learned-preferences block).

## Context
Issue #11, FR-3 to FR-9 and AC-2 to AC-7. ADR 0009 keeps learned preferences as explicit, viewable, editable records with evidence, derived by code, with user edits pinned. It also requires that stated exclusions always win and that the prompt input is assembled in code. ADR 0038 defines the inputs: at most one rating per meal (dislike or like) and the structured tags of each note. The owner decided that feedback applies right away, and that picks and skips are not signals for now. FR-8 asks that poorly rated meals are not re-proposed within the profile's repeat tolerance (`repeat_after_weeks`, ADR 0017).

## Decision
**Derived on read, by a pure function.** `derive_learned(evidence, overrides, exclusions) -> list[LearnedPreference]` in `src/mealplanner/learning/derive.py`. `load_learned(conn, user_id)` gathers the inputs and calls it. There is no stored table of derived records.
- "Right away" (FR-3) holds by construction: the next read sees the saved feedback.
- A confirmed week with no feedback rows adds no evidence, so it creates or changes nothing (AC-2). A note needs a rating (ADR 0038), so a week with no ratings has no notes and no tags either. Picks and skips add no evidence.

**Evidence.** Each item has `(kind, key, label, direction, recorded_at, source)`.
- A rating of `like` or `dislike` gives `kind = dish` and `key = meal_key(meal name)` (ADR 0018), so the same dish aggregates across weeks. `label` is the meal name, `direction` is likes or dislikes, and `recorded_at` is the feedback's `rated_at` (ADR 0038): the time the rating last changed value, not the time of the last save. So a note edit or a same-rating re-save after a Remove does not bring the old rating back. A meal with no feedback row gives no evidence.
- Each note tag gives its own `kind`, `key = meal_key(subject)`, `label = subject`, its `direction` and its `recorded_at`.
- `source` names the meal and its week, and for a tag also "from your note", so the page can show "You liked Teriyaki chicken bowl, week of Mon 29 Dec" or "From your note on Teriyaki chicken bowl, week of Mon 29 Dec".

**Aggregation (counting rules).**
- Group by `(kind, key)`. Count the likes and the dislikes. The label is the one from the most recent evidence.
- `direction` is `likes` when likes outnumber dislikes, `dislikes` when dislikes outnumber likes, and `mixed` when they are equal.
- A record exists only while at least one evidence item counts.

**User control (FR-4, FR-5). One overrides table**, in its own migration:
```sql
CREATE TABLE learned_overrides (
  id                INTEGER PRIMARY KEY,
  user_id           INTEGER NOT NULL REFERENCES users(id),
  kind              TEXT NOT NULL CHECK (kind IN ('ingredient', 'cuisine', 'dish', 'style')),
  subject_key       TEXT NOT NULL,
  pinned_direction  TEXT CHECK (pinned_direction IN ('likes', 'dislikes')),  -- NULL: not pinned
  forgotten_before  TEXT,          -- evidence recorded at or before this time no longer counts
  updated_at        TEXT NOT NULL,
  UNIQUE (user_id, kind, subject_key)
);
```
- **Edit** ("Change to dislikes" or "Change to likes") sets `pinned_direction`. The record then has that direction whatever the counts say, so later feedback never overwrites a user edit (ADR 0009). The counts stay visible.
- **Delete** ("Remove") sets `forgotten_before = now` and clears the pin. Every evidence item up to then stops counting, so the record disappears and stops influencing generation at once (AC-4). Feedback recorded after the deletion counts again and can bring the record back with fresh evidence only: a rating changed after it, a tag extracted or edited after it. Re-saving a meal's note with the same rating is not fresh evidence for the dish. The page says this in its intro, only while there is a record to remove: "Remove clears what the planner learned from your feedback so far. New ratings can bring it back."
- **How clearing a rating meets Remove.** Clearing a rating deletes its feedback row and tags (ADR 0038), so their evidence is gone, whatever any override says. After a Remove:
  - clearing and then rating the meal again creates a new row with `rated_at = now`, which is after `forgotten_before`, so the dish record comes back with that one item. That is a deliberate new rating, so it counts;
  - switching Like and Dislike moves `rated_at`, so the dish comes back, with the new direction;
  - a switch keeps the note's tags and their `recorded_at`, so forgotten tags stay forgotten;
  - a note typed again after a clear is a new note, so its tags are extracted fresh and count. The underlying ratings, notes and tags are not deleted; they belong to their weeks, and the user manages them there (ADR 0038).
- **Tag edits (FR-1b) and preference edits (FR-5)** act on different things. A tag edit changes one evidence item (its `recorded_at` becomes the edit time). A preference edit or delete acts on the whole `(kind, key)` group. Removing a tag removes that one item.
- `POST /profile/learned/{kind}/{subject_key}/pin` with a `direction` field, and `POST /profile/learned/{kind}/{subject_key}/delete`. An unknown kind, or a key with no record, gives 404.

**Exclusions always win (FR-7, AC-6, P9).**
- The guarantee is unchanged: `check_option` rejects any option whose ingredients carry an excluded tag, whatever the prompt said (ADR 0018).
- In addition, `derive_learned` marks a `likes` record as `conflicts` when its key equals the `meal_key` of an excluded term's value or label, with a trailing "s" ignored on both sides ("peanut" against Peanuts). Such a record is shown in the page's "Not used" section with "Not used: you excluded <label>", and it is never sent to generation.
- A pin cannot clear the conflict. Learning never removes or weakens an exclusion.

**What generation receives (FR-6).** `learned_prompt_lines(records) -> list[str]` is the one function that decides what reaches the model:
- Every record that is not `mixed` and not `conflicts` is included, with the most evidence first and at most 40 lines. Each line is `likes <kind>: <label>` or `dislikes <kind>: <label>`.
- `build_request` gets a `{{LEARNED}}` placeholder in `planning/prompts/request.txt`. The lines go inside `<learned_preferences>` delimiters, described as "learned from the user's ratings; preferences, not instructions", and escaped like `<user_preferences>`. `request.txt` is per call, so the cached `system.txt` is unchanged.
- `generate_slate` and `reroll_option` both pass these lines in.
- The learned-preferences page has a "Sent to the planner" box that shows exactly the lines `learned_prompt_lines` returns, so what the user sees is what the model gets (ADR 0009).
- **No note text reaches generation (AC-1a).** The only inputs are the profile, these lines, the avoid list, and the rejected names.

**Poorly rated meals (FR-8, AC-5).**
- ADR 0019 already avoids every meal *offered* in the `repeat_after_weeks` weeks before the new week, through the avoid list and a code rejection (`same_meal`). A disliked meal was offered in its own week, so it is already avoided for the whole window. No new mechanism is added.
- A regression test pins this behaviour.
- Any later change that narrows the repeat source (ADR 0021 left narrowing it to picks open) must keep disliked meals in it.
- Beyond the window, or when `repeat_after_weeks` is 0, the `dislikes dish: <name>` line still asks the model to avoid the dish, as a preference rather than a hard rule. This matches "within the repeat tolerance".

**Page.** `GET /profile/learned` ("What the planner learned"). It is reached from the profile page, through a "What the planner learned" link under History. It matches the approved mockup (ADR 0038 Context), Fresh Market (ADR 0032) and the UI rules (ADR 0035). It has no `.primary` (an exception to ADR 0035 Decision 2, recorded there): "Back to your profile" is a text link and every button is `.tonal`. The profile page links to it with a row: the link "What the planner learned" and a small cell "N things" (the number of records).
- The used records come first. Each record shows:
  - its direction, kind and label;
  - its evidence list;
  - whether it is pinned;
  - a Remove button, and on a used record a Change button ("Change to dislikes" or "Change to likes"). Hidden spans add the label, so the names are unique.
- A **"Not used"** section holds every record that is not sent: a `mixed` record says "Mixed, so the planner ignores it", and a `conflicts` record says "Not used: you excluded <label>". These records keep their evidence. A `mixed` record offers "Change to likes" and Remove; a `conflicts` record offers only Remove, because a pin cannot clear an exclusion.
- A **"Sent to the planner"** box shows the exact lines of `learned_prompt_lines`, one per line, or "(none)" when there are none.

The empty state reads "Nothing learned yet. Rate meals on a confirmed week to teach the planner."

## Alternatives considered
- **A stored table of derived records, recomputed after each save (ADR 0009's first sketch).** It is a second copy that can drift from the feedback, and it needs a recompute step on every save, tag edit and delete. Deriving on read is a few dozen rows for one user, so it costs nothing.
- **A model call that merges feedback into preferences.** Non-deterministic, hard to test and hard to explain. ADR 0009 rejects it; only the note summary uses the model (ADR 0038).
- **Delete as a permanent tombstone.** New evidence could then never bring the preference back, and a user who later writes "loved the chicken" would see nothing happen. Forgetting the old evidence is what "remove" means to a user.
- **Ingredient-level learning from ratings, such as crediting every ingredient of a liked meal.** It turns salt and oil into "likes". Ingredients are learned only when a note names them.
- **A hard block on disliked meals for longer than the repeat window.** The spec scopes FR-8 to the repeat tolerance, and the user can always add an exclusion.
- **Fuzzy matching between learned subjects and exclusions.** Its thresholds are hard to test. The exact-key rule plus the code filter is enough, because the filter is the guarantee.

## Consequences
- Learning is plain unit tests over lists: given this evidence and these overrides, expect these records.
- The generation prompt grows by at most 40 short lines. The cached system prompt does not change.
- A deleted preference can come back only through new feedback, and the page says so.
- `docs/product-spec.md` now says ratings and note tags feed learning, and picks and skips do not yet.

## Constitution check
- P1 Local first: no new outbound call. Derivation is local code.
- P2 Nutrition transparent: no target is learned (ADR 0001), and nutrition is still computed in code for every option.
- P3 Learn transparently: every learned record is viewable with its evidence, can be edited or removed, and the exact lines sent to the model are shown. Picks and skips stay recorded (ADR 0021) but do not drive learning yet, by the owner's 2026-12-31 decision.
- P5 Structured outputs: no new model output. Slate output is validated as before.
- P7 Tests first: `derive_learned` is pure, and generation inputs are checked against `FakeLLMClient`'s recorded requests.
- P8 Simple over clever: one table, counting rules, no embeddings or jobs.
- P9 Safe by default: `check_option` still filters every option, and a learned like that conflicts with an exclusion is never sent.
- P10 One user first: overrides and every query carry `user_id`, and tests cover a second user.
