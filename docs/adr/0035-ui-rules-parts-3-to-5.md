# ADR 0035: UI rules parts 3 to 5 as tokens, shared components and tests (cool ground, one primary, fewer borders, one width, nested corners, columns, one formatter, plain words, errors beside their source)
- Status: Proposed
- Date: 2026-12-29
- Amends: ADR 0032 (Decisions 1, 2, 5 and 7, see Decision 12 below). Its tests are extended, not replaced.
- Builds on: ADR 0005 (server-rendered, one stylesheet, works without JavaScript), ADR 0032 (tokens, one skeleton, the UI-rule tests), ADR 0034 (`expect_status` for flows that show an error)

## Context
Issue #234 is now the one epic for the UI redesign. On 2026-12-29 the owner merged the rules from parts 3, 4 and 5 of "How to unslop your UI" into it (stories 13 to 27, AC-28 to AC-45, formerly #253 and #255). They are restyle, copy and formatting only: no new data, no new routes, no change to how nutrition is computed. Part of the redesign is already merged (#237 to #239, #241, #243), so several rules change merged code; the rest land in tasks not yet started.

ADR 0032 settled the design system for parts 1 and 2. Some of its wording now conflicts with the spec:
- Decision 1 asks for a secondary "outline" button and allows "1px borders"; AC-37 says buttons, cards and the pick bar have no border.
- Decision 5 asks for one comma-separated meta line ("30 min, quick, high protein"); AC-29 bans comma-joined values.
- Decision 7 words the failed save "Not saved: <item>"; AC-42 replaces that wording.
- The plate-tile tints are colours outside green, lime, red and neutral; AC-44 allows them only as the Decisions exception.

The spec leaves the exact copy list, the error wording beyond AC-42, the radius values and whether the Lunches/Dinners switch is a "view" (AC-33) to the plan.

## Decision
1. **Cool ground (AC-28, story 13).** `--ground` becomes `#eef3f0`, the spec's value (hue about 144 degrees, lightness about 94 percent). `test_stylesheet.py` gains `test_ground_is_not_beige`: it parses `--ground`, converts it to HSL and fails when lightness is above 85 percent and hue is between 25 and 60 degrees. The contrast table is re-run on the new value; any pair that fails gets a darker text token, not an exemption.
2. **One primary per screen (AC-36, story 14).** `.button` has three variants and no others:
   - `.primary`: filled `--green` with `--card` text. Exactly one per rendered page state.
   - `.tonal`: a light green fill (`--tint`, a new neutral-green token) with `--green` text and no border. Pick, Picked, Replace, Show recipe, Cancel, Reopen and the like.
   - `.text`: no fill, underlined `--green` text. In-page links and the Lunches/Dinners switch (an underlined tab, the current one bold and with a 2 px underline).
   - Picked differs from Pick by more than colour, as AC-3 already requires: the check icon, the word "Picked" and the picked ring on the card.
   - `test_ui_rules.py` gains `test_one_primary_per_page`. It holds a map from every page state in the `site` fixture to the accessible name of its one primary control, and fails when a page has none, two, or a different one. The proposed map (the task may adjust a name if the page's flow needs it, and says so):

     | Page state | Primary |
     |---|---|
     | `/` (any state) | Choose this week's meals |
     | `/plan`, no profile | Set up your profile |
     | `/plan`, no slate | Find meals |
     | `/plan`, open slate | Review picks |
     | `/plan`, confirmed | Grocery list |
     | `/grocery`, ready | Back to this week's plan (the check boxes are not buttons; printing stays the browser's own, since a print button would need a script) |
     | `/grocery`, no profile, open week or no meals | the existing "Go to your profile" or "Go to this week's plan" |
     | `/recipes`, recipes missing | Get recipes |
     | `/recipes`, all present | Back to this week's plan |
     | `/recipes/{id}` | All recipes |
     | `/plan/options/{id}/recipe` (preview) | Show recipe when no preview is stored, otherwise Back to this week's options |
     | `/profile` | Edit (or Create your profile) |
     | `/profile/edit` | the form's save button |
     | `/profile/history`, `/profile/history/{n}` | Back to your profile |

     A page state not in this table fails the test until it is added, so a new page has to choose its primary.
3. **Fewer borders (AC-37, story 15).** Cards, the pick bar, the tab bar and every button have no border. Separation is by space, or by one divider between rows: `border-top: 1px solid var(--line)` on `.row + .row` and `.item + .item` only. Two things keep a line, because they are not containers:
   - form fields (`input`, `select`, `textarea`) keep their 1 px `--line` outline, which WCAG 1.4.11 needs to show where a field is;
   - the picked ring, `outline: 2px solid var(--green)` on `.card.is-picked`, and the failed-save outline from ADR 0032 Decision 7 (an `outline`, not a border).

   `test_stylesheet.py` gains `test_borders_only_on_allowed_selectors` (any `border` or `border-*` declaration other than `none`/`0` must be on a selector in a short allow-list: the row dividers and the form fields). `test_ui_rules.py` gains `test_no_bordered_container_holds_bordered_children`, which walks every rendered page and fails when an element matching a bordered selector contains another.
4. **One width, one edge, one title block (AC-38, story 16).**
   - Tokens `--page-width: 40rem` and `--inset: 16px` (`--space-4`). `main`, the pick bar's inner box and the tab bar's inner box all use `max-width: var(--page-width)`, `margin-inline: auto` and `padding-inline: var(--inset)`. No other element sets its own horizontal padding at page level.
   - One macro, `title_block(title, sub=None)` in `templates/_title.html`: an `h1` and an optional one-line `p.sub`. Every page starts its `main` with it, and nothing comes before it: the home photo goes below it (AC-32).
   - `test_ui_rules.py` gains `test_every_page_starts_with_title_block`. A new browser test, `tests/e2e/test_page_frame.py`, opens every feature-map page at 360 and at 1024 px and asserts that the left edge of the `h1`, of each `.card`, of the pick bar's content, of the tab bar's content and of each form field is the same (within 1 px), and that the content width is the same on every page.
5. **Nested corners (AC-39, story 17).** Radius tokens only: `--radius-outer: 16px` for cards, the pick bar and the tab bar; the card padding is `--space-3` (12 px); `--radius-inner: 4px` for anything inside a card (buttons, strip cells, the check box, fields). Photos and the plate tile run edge to edge at the card's top and are clipped by the card's `overflow: hidden`, so they need no radius of their own. `test_stylesheet.py` gains `test_radii_are_tokens` (every `border-radius` is `0` or a `var(--radius-*)`, no `999px` or `50%` on a button) and `test_inner_radius_is_outer_minus_gap` (computes `--radius-outer` minus the card padding and compares it with `--radius-inner`).
6. **Spacing groups (AC-34, story 24).** One scale, `--space-1` to `--space-6` (4, 8, 12, 16, 24 px), plus `--space-8` (32 px) for the gap between page sections. Inside a group (a card's lines, a field's label and input, a strip) the gap is `--space-1` or `--space-2`; between groups (cards, sections, fields) it is `--space-4` or more. `test_stylesheet.py` gains `test_spacing_is_tokens` (every `margin`, `padding` and `gap` value is `0`, `auto` or a `var(--space-*)`/`var(--inset)`) and `test_group_gap_smaller_than_between` (the gap token used by `.card > * + *`, `.field` and `.strip` is smaller than the one used by `.card + .card`, `section + section` and `.field + .field`).
7. **Columns, not separators (AC-29, AC-30, story 18; Part 5 rule 4 tightens rule 18).**
   - Values sit in their own elements in a grid: the option card's meta is a `<dl class="meta">` with cook time and each tag in its own cell; the home pick row has the name left and the meal type and Calories in their own right-aligned cells; the grocery row has the name left and the amount right-aligned; the recipe meta (Serves, prep, cook, total) is a four-cell grid like the nutrition strip.
   - The pick bar is two rows at every width: row 1 is the title ("N meals picked") and "Review picks" side by side; row 2 is the four totals as four equal columns, label under value, like the card strip. `--pickbar-h` grows to fit, and the last-card test (AC-5) re-measures it.
   - `test_ui_rules.py` gains `test_no_separator_characters`. It scans the literal text of every template (with `{{ }}` and `{% %}` removed) and the text nodes of every rendered page for `·`, `•`, `|`, a slash between words (` / `, or a letter `/` letter), and ", " inside any `.meta`, `.strip`, `.totals`, `.row` value cell or the pick bar. A slash between digits (an amount like `1/2`) is part of a number, not a separator, and is allowed; model-written prose (descriptions and steps) is not scanned, because it is not a list of values.
8. **One formatter (AC-40, story 19).** `src/mealplanner/web/format.py` holds the only display formatting, registered as Jinja filters:
   - `calories(x)`: a whole number (`412`); `grams(x)`: one decimal (`31.0`); `minutes(n)`: `25 min`; `day(d)`: `Mon 5 Jan`; `week(d)`: `Week of Mon 5 Jan`; `amount(q, unit)`: the quantity with one of the unit spellings `g`, `ml`, `tbsp`, `tsp`, `min` (a fixed table; an unknown unit raises in tests).
   - It formats values that code already computed (`display_nutrition`, `view.summary`, the grocery quantities). It never rounds a value used in a sum, so P2 holds: the sums are still made from unrounded numbers, and the formatter rounds only the shown result.
   - Numbers get `font-variant-numeric: tabular-nums` and, in lists and strips, `text-align: right`.
   - `test_ui_rules.py` gains `test_templates_format_only_through_filters`. It fails when a template contains `round`, `format(`, `strftime`, `|int`, `|float`, `"%` or `'%`, or prints a `data-nutrient`, a date or an amount without one of the filters above. Unit tests in `tests/unit/web/test_format.py` pin each filter's output, including 0, negative zero, .05 rounding, a 1-digit day and a unit outside the table.
9. **Plain words (AC-41, story 20).** The copy list:

   | Today | Becomes |
   |---|---|
   | Generate options | Find meals |
   | Set limits (one form) | Change limit (one per section header, Decision 11) |
   | Unpick (and "Unpick it to confirm", "Unpick one to change") | Remove pick (and "Remove it to confirm", "Remove one to change") |
   | Regenerate (one recipe) | Make a new recipe |
   | Get recipes | Get recipes (kept: it names the action) |
   | Why options were rejected | Why some meals were left out |
   | Repeat after weeks | Don't repeat for (weeks) |
   | kcal (visible text) | Calories |

   Class hooks and attribute values that tests and scripts rely on (`button.unpick`, `.regenerate`, `.set-limits`, `data-nutrient="kcal"`) are kept, so the words test scans **visible text and accessible names only**, never attribute values. `test_ui_rules.py` gains `test_no_banned_words`: the rendered text and accessible names of every page, and every error string in `web/messages.py`, contain none of "kcal", "Generate", "Regenerate", "Unpick", "Set limits", the AI words ("seamlessly", "effortless", "unlock", "supercharge", "elevate", "cutting-edge", "game-changing"), the greetings ("Welcome", "Hello", "Good morning"), "Something went wrong", "Error" and "Invalid" (whole words, case-insensitive). Tests and flows that pin the old words are updated to the spec's words in the task that changes them. That follows the approved spec; it is not a weakened test.
10. **Errors say what failed and what to do, beside the source (AC-42, story 21).**
    - One module, `src/mealplanner/web/messages.py`, holds every user-facing error as `Problem(text, fix)`, rendered by one macro `problem(p)` in `templates/_problem.html` as one sentence pair ("Couldn't find meals. Check the bridge is running, then try again."). The macro is placed next to the control that failed: the profile field, the generate form, the card being replaced, the recipe being made, the grocery row.
    - The error summary at the top of a form (ADR 0032, #243) stays and repeats the field problems as links to the fields; it is not a second wording.
    - A failed grocery save shows exactly AC-42's "Not saved. Check your connection, then tap to try again." on the row, after the retries of ADR 0032 Decision 7. When the reply is `403`, `409` or `422` (not retried, and not a connection problem), the row says "Not saved. This week's list changed. Reload the page." instead, because "check your connection" would be a wrong fix.
    - `test_ui_rules.py` gains `test_every_problem_has_a_fix` (every `Problem` has both parts, each a sentence, the fix starting with a verb from a short list) and `test_errors_render_through_the_macro` (every template that shows an error uses `problem()`, and no template writes error text of its own). Flows that show an error state use ADR 0034's `expect_status` on the step that provokes it.
11. **Controls next to what they change, and view state in the URL (AC-31, AC-33, stories 22 and 23).**
    - The single limits form goes. Each of the Lunches and Dinners section headers holds a small form `POST /plan/limits` (the existing route) with that section's number field and a tonal "Change limit" button, plus a hidden field carrying the other section's current limit, so the route is unchanged. The accessible names are "Change limit for lunches" and "Change limit for dinners" (hidden span), so they stay unique.
    - **The Lunches/Dinners switch is a jump, not a view.** Both sections stay on the one page, as today and as "no change to what data is shown" asks. The switch links to `#lunches` and `#dinners`, so the choice is in the URL; reload and Back keep it. Nothing on any page filters or hides content by page state. `test_ui_rules.py` gains `test_view_state_lives_in_the_url`: no control toggles visibility (no `hidden` toggled by script, no `aria-expanded` outside native `<details>`, no `role="tab"`), and every switch link's `href` is a fragment or a query. If a later feature adds a real filter, it uses a query parameter (`?meal=dinner`) and this test keeps it there.
12. **Amendments to ADR 0032.**
    - Decision 1: "a primary (filled) and a secondary (outline) variant" becomes the three variants of Decision 2 here; "Flat fills and 1px borders only" becomes "flat fills; borders only as Decision 3 here allows". The radius and width tokens of Decisions 4 and 5 here are added.
    - Decision 2: every existing check stays. `test_no_one_sided_borders` keeps its rule; the checks above are added beside it, and `test_no_repeated_caption` widens from `PROFILE_PAGES` to every page (Decision 13).
    - Decision 5: the meta line "30 min, quick, high protein" becomes the columns of Decision 7 here. "Written for N servings" moves out of each card's `<details>` into the one line above the cards (Decision 13).
    - Decision 7: the sign's text "Not saved: <item>" becomes Decision 10's wording. The retry control is the sign itself: one `<button type="button" class="retry">` whose visible text is the sentence and whose hidden span adds the item name, so each failed row's button name is unique ("Not saved. Check your connection, then tap to try again. Rice"). The check button's `aria-describedby` points at the sentence. Everything else in Decision 7 stands.
    - Decision 3: the plate-tile tints `--tile-0` to `--tile-5` are the one colour exception AC-44 allows (owner's decision of 2026-12-29). They are used only by `.tile-N`.
13. **No repeated captions (rule 2).** Text said on every card moves to one line above the cards: "Numbers are per serving. Recipes are written for N servings. Show recipe can take a moment." The per-card "Written for N servings" and "May take a moment" go. `test_no_repeated_caption` covers every page in the `site` fixture. `docs/mobile-checklist.md` flows 4 and 9 change with it.
14. **Colour means something, and rows answer the pointer (AC-43, AC-44, story 26).** Only the green, lime, red and neutral tokens (and the tile tints) appear as colour values. `test_stylesheet.py` gains `test_colour_tokens_are_the_palette` (every `:root` colour token is in a fixed list). Link rows (`a.row`, `.item`) get a `--tint` background on `:hover` inside `@media (hover: hover)` and on `:focus-visible` everywhere; `test_stylesheet.py` gains `test_hover_only_inside_hover_media`.
15. **Guards for rules already kept (AC-45, story 27).** `test_ui_rules.py` gains `test_no_toast_or_popup` (no `role="alert"` outside error summaries, no element whose class or id holds toast, snackbar, flash or "saved"), `test_no_arrow_in_buttons` (no `←→↑↓`, `&rarr;`, `»` or chevron icon inside a button or button-styled link), `test_no_pattern_background` (no `background-image` or `url(` in the stylesheet apart from none), `test_no_animation_or_transition` (already in `test_no_shadow_gradient_animation`; extended to `@keyframes`, `animation-*`, `transition-*` and `scroll-behavior: smooth`), `test_ol_only_for_recipe_steps` and `test_no_sparkle_icon` (no icon macro or SVG id named sparkle, star or magic). The greeting and AI-word guards are Decision 9's test.
16. **Icons (AC-35, story 25).** `_icons.html` keeps its macros and gains the spec's set: home plate, basket, pot, sprout, tick, add and chevron, drawn as solid shapes on one 24 px grid, `aria-hidden="true"`. The tab bar uses home plate (This week), basket (Groceries), pot (Recipes) and sprout (Profile). The font is ADR 0036.

## Alternatives considered
- **A follow-up issue per rule.** The owner asked for one block; rules that change merged code each become a task, and rules for unstarted pages are folded into those tasks.
- **Making the Lunches/Dinners switch a `?meal=` view that shows one section.** It matches the spec's example, but it changes what the page shows, every pick, reroll and limit redirect would have to carry the view, and several flows and the last-card test would change. Both sections on one page with fragment links meet AC-33 (the choice is in the URL, reload and Back keep it) with no new state.
- **A "Not saved" sign plus a separate "Try again" button** (ADR 0032 as written). AC-42's sentence says "tap to try again", so the sign is the button.
- **Scanning template source for banned words.** It would fail on class hooks such as `button.unpick` and `data-nutrient="kcal"`, which ADR 0032 keeps on purpose.
- **Keeping the outline secondary button.** AC-37 bans button borders; a tonal fill keeps a 3:1 boundary through the fill instead.
- **A per-page script to keep one section open.** Fails with JavaScript off and hides state from the URL.

## Consequences
- Merged pages change again: the ground, the buttons, borders, radii, the pick bar layout, the meta lines and the copy. Each change is a task with its own flows; several flows and web tests change their expected words ("Find meals", "Remove pick", "Calories"). That follows the spec and is recorded in each task.
- `test_stylesheet.py` and `test_ui_rules.py` grow by the checks above. No check is removed.
- `--pickbar-h` grows (two rows), so the bottom padding of `/plan` grows with it.
- A model-written description could still contain a slash or a bullet; that is prose and is not scanned.
- The tile tints stay an exception until the owner revisits the plate fallback.

## Constitution check
- P2: the formatter only formats values computed in code; sums are made before rounding, and the shown numbers still equal the computed ones (AC-2, AC-4).
- P4: no new route and nothing generated earlier; "Change limit" posts the existing limits route.
- P6: AC-29 to AC-45 are met as worded. The one refinement (the `409` sign wording) adds a correct fix where AC-42's sentence would be wrong; AC-42's sentence is used exactly for the failure it describes.
- P7: every rule is a test in `make check` or `make e2e`; existing tests are extended, and pinned copy changes only where the approved spec changes it.
- P8: no new dependency and no build step.
- P1, P5, P9, P10: not touched.
