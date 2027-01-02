# ADR 0035: UI rules parts 3 to 5 as tokens, shared components and tests (cool ground, one primary, fewer borders, one width, nested corners, columns, one formatter, plain words, errors beside their source)
- Status: Proposed
- Date: 2026-12-29
- Amends: ADR 0032 (Decisions 1, 2, 3, 5 and 7, see Decision 12 below; Decision 3's icon set and tile tints). Its tests are extended, not replaced.
- Amended by: ADR 0038 (Decision 16's icon set gains `like` and `dislike`, making nine; Decision 3's outline allow-list gains the chosen rating button's ring)
- Builds on: ADR 0005 (server-rendered, one stylesheet, works without JavaScript), ADR 0032 (tokens, one skeleton, the UI-rule tests), ADR 0034 (`expect_status` for flows that show an error)

## Context
Issue #234 is now the one epic for the UI redesign. On 2026-12-29 the owner merged the rules from parts 3, 4 and 5 of "How to unslop your UI" into it (stories 13 to 27, AC-28 to AC-45, formerly #253 and #255). They are restyle, copy and formatting only: no new data, no new routes, no change to how nutrition is computed. Part of the redesign is already merged (#237 to #239, #241, #243), so several rules change merged code; the rest land in tasks not yet started.

ADR 0032 settled the design system for parts 1 and 2. Some of its wording now conflicts with the spec:
- Decision 1 asks for a secondary "outline" button and allows "1px borders"; AC-37 says buttons, cards and the pick bar have no border.
- Decision 5 asks for one comma-separated meta line ("30 min, quick, high protein"); AC-29 bans comma-joined values.
- Decision 7 words the failed save "Not saved: <item>"; AC-42 replaces that wording.
- Decision 3 names an icon set (check, plus, home, basket, book, person, clock) that AC-35 replaces with the spec's set, and its plate-tile tints are colours outside green, lime, red and neutral; AC-44 allows them only as the Decisions exception.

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
3. **Fewer borders (AC-37, story 15).** Cards, the pick bar, the tab bar and every button have no border. Separation is by space, or by one divider between rows. The picked ring is the one ring on any container. Each border in today's `app.css` goes as follows:

   | Today (`app.css`) | Becomes |
   |---|---|
   | `.card, .option, .summary` `border: 1px solid var(--line)` | no border |
   | `.button, button` and the secondary list `border: 1px solid var(--green)` | no border; the `.tonal` fill of Decision 2 |
   | `.tabbar`, `.pickbar` `border-top` | no border; the `--card` bar on the `--ground` page is the edge |
   | `.item` `border-bottom`, `.recipe-item` `border-bottom` | the divider `border-top: 1px solid var(--line)` on `.item + .item` and `.recipe-item + .recipe-item` |
   | `.option.picked` `border: 2px solid var(--green)` | the picked ring, `outline: 2px solid var(--green)` |
   | `.option.unavailable` `border-style: dashed` (a picked meal that no longer fits) | the picked ring drawn dashed, `outline-style: dashed`; the hint text beside the confirm button stays the words |
   | `.error-summary` `border: 2px solid var(--danger)` | no border; the summary is marked by its `--danger` text and its heading, and it takes focus on load as today |
   | `@media print` `.item { border-color: #000 }` | `@media print` `.item + .item { border-top-color: #000 }` |
   | `@media print` `.aisle.card`, `.recipe-item` `border: 0` | goes (nothing left to remove) |
   | `input, select, textarea` `border: 1px solid var(--line)` | kept |
   | `.check` (the grocery check box) `border: 2px solid var(--green)` | kept |

   The fields and the grocery check box keep their line because WCAG 1.4.11 needs a 3:1 boundary to show where the control is, and a white box on a white card has none. The check box is a `<button role="checkbox" aria-checked>`: a check box, not an action button. Decision 2's table already says "the check boxes are not buttons". The failed-save row outline of ADR 0032 Decision 7 goes (Decision 12): the sign in words is the cue.

   - `test_stylesheet.py` gains `test_borders_only_on_allowed_selectors`. Any `border`, `border-*` or `outline` declaration other than `none` or `0` must be on a selector in the allow-list. `border-radius` is not a line and is left out of this test: Decision 5's `test_radii_are_tokens` checks it, on every selector. The same goes for `outline-offset`, which only moves an allowed outline:
     - the dividers `.row + .row`, `.item + .item` and `.recipe-item + .recipe-item` (`border-top: 1px solid var(--line)`, and `border-top-color: #000` inside `@media print`);
     - `input`, `select` and `textarea` (`1px solid var(--line)`);
     - `.check` (`2px solid var(--green)`);
     - the picked ring `.option.picked` and `.option.unavailable` (outline only);
     - the shared focus rule, any selector that ends in `:focus-visible` (outline only);
     - the chosen rating button, `button[aria-pressed="true"]` in the meal feedback form (`outline: 2px solid var(--green)`, outline only). Added by ADR 0038.

     A unit test feeds the checker a `.card { border: 1px solid red }` and a `button { outline: 1px solid }` and expects both to fail, and a `.card { border-radius: var(--radius-outer) }` and expects it to pass.
   - The existing `test_error_summary_full_outline` (#243) asserts `border: 2px solid var(--danger)`. Its border assertion becomes `rule_for(".error-summary", "border") is None`; its contrast and colour assertions stay. AC-37 is approved and says only the picked ring remains, so this follows the spec (P7, as with the copy in Decision 9).
   - `test_ui_rules.py` gains `test_no_bordered_container_holds_bordered_children`. A "bordered container" is an element drawn with a line on all four sides: `.option.picked` and `.option.unavailable` (the ring), `input`, `select`, `textarea` and `.check`. Only elements that draw a line count, on both sides of the check: an `input type="hidden"` draws nothing, so it is neither a container nor a bordered descendant. The one-sided dividers (`.row + .row`, `.item + .item`, `.recipe-item + .recipe-item`) are not containers: a line between two rows encloses nothing. The `:focus-visible` outline is not a container either, because it shows only while one control has focus. The test walks every rendered page and fails when a bordered container has a descendant that matches any allow-listed selector, a divider included. Edge cases, as unit tests on small HTML fragments:
     - a grocery list with two rows, `li.item` then `li.item` each holding `button.check`, passes (the second row matches `.item + .item` but is a divider, not a container);
     - a field inside a card passes, because the card has no border;
     - a `.option.picked` holding a form with an `input type="hidden"` and a button passes;
     - a `.option.picked` holding an `input`, and a `.option.picked` holding two `.row` divider rows, both fail.
4. **One width, one edge, one title block (AC-38, story 16).**
   - Tokens `--page-width: 40rem` and `--inset: 16px` (`--space-4`). `main`, the pick bar's inner box and the tab bar's inner box all use `max-width: var(--page-width)`, `margin-inline: auto` and `padding-inline: var(--inset)`. No other element sets its own horizontal padding at page level. The `@media (min-width: 600px)` rule that widens `main`'s padding to `--space-6` goes, because there is one inset at every width.
   - One macro, `title_block(title, sub=None)` in `templates/_title.html`: an `h1` and an optional one-line `p.sub`. Every page starts its `main` with it, and nothing comes before it: the home photo goes below it (AC-32).
   - `test_ui_rules.py` gains `test_every_page_starts_with_title_block`.
   - `test_ui_rules.py` gains `test_home_has_one_image_below_title` (AC-32). Here an "image" is an `<img>` or the plate tile `svg.plate`. The `svg.icon` glyphs are not images, so the tab-bar icons do not count. On every `/` state in the `site` fixture:
     - `main` holds exactly one image: a picked meal's photo, else that meal's plate tile, else (no picks yet) the generic plate tile `.tile-0`;
     - the image comes after the title block's `h1` in document order;
     - each pick is a `.row` link holding text only, with no `<img>` and no `svg.plate` inside it.

     Edge cases: a week with picks but no stored photo shows the tile, and two picks with photos still show one image.
   - A new browser test, `tests/e2e/test_page_frame.py`, opens every feature-map page at 360 and at 1024 px and asserts that the left edge of the `h1`, of each `.card`, of the pick bar's content, of the tab bar's content and of each form field is the same (within 1 px), and that the content width is the same on every page.
5. **Nested corners (AC-39, story 17).** Radius tokens only, and `--radius` (12 px today) goes:
   - `--radius-outer: 16px` for cards, the pick bar and the tab bar.
   - The card padding is `--space-3` (12 px).
   - `--radius-inner: 4px` for anything inside a card: buttons, strip cells, the check box (today `border-radius: var(--space-2)`), fields and `.card-media` (the photo or plate tile, today `var(--radius)`). The media box stays inside the card's padding, so its corners nest like any other inner element and need no negative margin.
   - A button or field outside a card (the pick bar's button, a page-level form) also uses `--radius-inner`, so there is one button shape.

   `test_stylesheet.py` gains `test_radii_are_tokens` (every `border-radius` is `0` or a `var(--radius-*)`, no `999px` or `50%` on a button) and `test_inner_radius_is_outer_minus_gap` (computes `--radius-outer` minus the card padding and compares it with `--radius-inner`).
6. **Spacing groups (AC-34, story 24).** One scale: `--space-1`, `--space-2`, `--space-3`, `--space-4` and `--space-6` (4, 8, 12, 16 and 24 px, as today; there is no `--space-5`), plus a new `--space-8` (32 px) for the gap between page sections. Inside a group (a card's lines, a field's label and input, a strip) the gap is `--space-1` or `--space-2`. Between groups (cards, sections, fields) it is `--space-4` or more.
   - `test_stylesheet.py` gains `test_spacing_is_tokens`. Every `margin*`, `padding*`, `gap`, `row-gap`, `column-gap` and `scroll-margin*` value must be one of these, in each position of a shorthand:
     - `0` or `auto`;
     - a `var(--space-*)` or `var(--inset)`;
     - a `calc()` that only adds those and the size tokens `--tabbar-h`, `--pickbar-h` and `--tap`. This covers the reserved bottom paddings AC-5 depends on: `calc(var(--tabbar-h) + var(--space-6))` and `calc(var(--tabbar-h) + var(--pickbar-h) + var(--space-6))`.
   - The one named exception is `.visually-hidden { margin: -1px }`. It is the standard hiding pattern, not layout space, and the test allows that value on that selector only.
   - The merged literals that are not tokens are replaced:

     | Today (`app.css`) | Becomes |
     |---|---|
     | `.item p, .needs` and `.item-name` `margin: 0.15rem 0` | `margin: var(--space-1) 0` |
     | `.item > …` `margin-left: 56px` (box plus gap) | a new size token `--tap: 44px` (the check box's width) and `margin-left: calc(var(--tap) + var(--space-3))` |
     | `.ingredients` `padding-left: 1.25rem`, `.recipe .steps, .recipe .ingredients` `padding-left: 1.5rem` | `padding-left: var(--space-6)` (one list indent) |
     | `main` at 600 px `padding: var(--space-6)` | goes (Decision 4) |

   - A unit test feeds the checker `margin: 3px`, `padding: 0.5rem` and `calc(var(--space-2) + 1px)` and expects each to fail.
   - `test_stylesheet.py` also gains `test_group_gap_smaller_than_between`. The gap token used by `.card > * + *`, `.field` and `.strip` must be smaller than the one used by `.card + .card`, `section + section` and `.field + .field`.
7. **Columns, not separators (AC-29, AC-30, story 18; Part 5 rule 4 tightens rule 18).**
   - Values sit in their own elements in a grid: the option card's meta is a `<dl class="meta">` with cook time and each tag in its own cell; the home pick row has the name left and the meal type and Calories in their own right-aligned cells; the grocery row has the name left and the amount right-aligned; the recipe meta (Serves, prep, cook, total) is a four-cell grid like the nutrition strip.
   - The pick bar is two rows at every width: row 1 is the title ("N meals picked") and "Review picks" side by side; row 2 is the four totals as four equal columns, label under value, like the card strip. `--pickbar-h` grows to fit, and the last-card test (AC-5) re-measures it.
   - `test_ui_rules.py` gains `test_no_separator_characters`. It scans the literal text of every template (with `{{ }}`, `{% %}` and `{# #}` removed, and every tag's attributes removed apart from `aria-label`, `alt`, `title` and `placeholder`, so an `href="/plan/limits"` is not read as a slash between words) and the text nodes of every rendered page for `·`, `•`, `|`, a slash between words (` / `, or a letter `/` letter), and ", " inside any `.meta`, `.strip`, `.totals`, `.row` value cell or the pick bar. A slash between digits (an amount like `1/2`) is part of a number, not a separator, and is allowed; model-written prose (descriptions and steps) is not scanned, because it is not a list of values.
8. **One formatter (AC-40, story 19).** `src/mealplanner/web/format.py` holds the only display formatting, registered as Jinja filters:
   - `calories(x)`: a whole number (`412`); `grams(x)`: one decimal (`31.0`); `minutes(n)`: `25 min`; `day(d)`: `Mon 5 Jan`; `week(d)`: `Week of Mon 5 Jan`; `amount(q, unit)`: the quantity with one of the unit spellings in a fixed table (an unknown unit raises in tests): `g`, `kg`, `ml`, `l`, `tsp`, `tbsp`, `cup`, `oz`, `lb`, `each`, `min`. The first version of this ADR listed only `g`, `ml`, `tbsp`, `tsp` and `min`; the grocery list and recipes also carry kilograms, litres, cups, ounces, pounds and counted items, and a closed table that left them out would make the formatter raise on real data. A quantity shows at most two decimals with trailing zeros dropped (`2`, `1.5`, `0.33`) and never `0` for a positive amount, so a quarter cup is `0.25 cup` and the shown value is the computed one (the first version said one decimal, which turned `0.25` into `0.3`). `saved_at(t)`: `Mon 5 Jan, 08:30`, the profile history's saved time; it keeps the time of day so two saves on one day stay apart and the newest-first order stays visible. Amended in #278 (task #267).
   - It formats values that code already computed (`display_nutrition`, `view.summary`, the grocery quantities). It never rounds a value used in a sum, so P2 holds: the sums are still made from unrounded numbers, and the formatter rounds only the shown result.
   - Numbers get `font-variant-numeric: tabular-nums` and, in lists, `text-align: right`. **Amended (owner decision, #315):** the four-column strips (the nutrition strip on the card, pick bar, summaries and recipe, and the recipe's Serves, Prep, Cook and Total cells) centre each value and its label in the column instead; this is a deliberate exception to rules 1.4, 4.4 and 3.10. Grocery amounts, the pick row's Calories cell and every other list stay right-aligned.
   - `test_ui_rules.py` gains `test_templates_format_only_through_filters`. It fails when a template contains `round`, `format(`, `strftime`, `|int`, `|float`, `"%` or `'%`, or prints a `data-nutrient`, a date or an amount without one of the filters above. Unit tests in `tests/web/test_format.py` (beside the other web tests) pin each filter's output, including 0, negative zero, .05 rounding, a 1-digit day and a unit outside the table.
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

   Class hooks and attribute values that tests and scripts rely on (`button.unpick`, `.regenerate`, `.set-limits`, `data-nutrient="kcal"`) are kept, so the words test reads **the words a user sees, never class names or other attribute values**. `test_ui_rules.py` gains `test_no_banned_words`, which scans three sources:
   - every template's own text: the file with `{{ }}`, `{% %}` and `{# #}` removed and every tag's attributes removed, apart from the attributes a user sees or hears (`aria-label`, `alt`, `title`, `placeholder`). This is the same stripping as Decision 7's scan, and it is a test over the templates, as AC-41 says;
   - every error string in `web/messages.py`;
   - the rendered text and accessible names of every page in the `site` fixture, which also catches words that come from Python view code.

   None of them may contain "kcal", "Generate", "Regenerate", "Unpick", "Set limits", the AI words ("seamlessly", "effortless", "unlock", "supercharge", "elevate", "cutting-edge", "game-changing"), the greetings ("Welcome", "Hello", "Good morning"), "Something went wrong", "Error" and "Invalid" (whole words, case-insensitive). Tests and flows that pin the old words are updated to the spec's words in the task that changes them. That follows the approved spec; it is not a weakened test.
10. **Errors say what failed and what to do, beside the source (AC-42, story 21).**
    - One module, `src/mealplanner/web/messages.py`, holds every user-facing error as `Problem(text, fix)`, rendered by one macro `problem(p)` in `templates/_problem.html` as one sentence pair ("Couldn't find meals. Check the bridge is running, then try again."). The macro is placed next to the control that failed: the profile field, the generate form, the card being replaced, the recipe being made, the grocery row.
    - The error summary at the top of a form (ADR 0032, #243) stays and repeats the field problems as links to the fields; it is not a second wording.
    - A failed grocery save after the retries of ADR 0032 Decision 7 (a `5xx` or a dropped connection) shows exactly AC-42's "Not saved. Check your connection, then tap to try again." on the row. The sign is the retry button (Decision 12).
    - When the reply is `403`, `409` or `422`, the save is not retried and the problem is not the connection, so "check your connection, then tap to try again" would be a wrong fix. The row instead shows the text "Not saved. This week's list changed." followed by a link, `<a href="/grocery#item-<id>">Reload the page<span class="visually-hidden"> for <item></span></a>`. The link really reloads the page, at that row. In this case there is no retry button, because a retry would fail the same way. The label names what the control does (AC-14), and the hidden item name keeps each failed row's link name unique.
    - `tests/e2e/test_grocery_background.py` (#249) pins both. For a `409` (and a `403` and a `422`), the row holds the link "Reload the page for <item>" and no `button.retry`, and following the link loads `/grocery` with the row in its stored state. For a `500` three times, the row holds one `button.retry` named "Not saved. Check your connection, then tap to try again. <item>".
    - `test_ui_rules.py` gains `test_every_problem_has_a_fix` (every `Problem` has both parts, each a sentence, the fix starting with a verb from a short list) and `test_errors_render_through_the_macro` (every template that shows an error uses `problem()`, and no template writes error text of its own). Flows that show an error state use ADR 0034's `expect_status` on the step that provokes it.
11. **Controls next to what they change, and view state in the URL (AC-31, AC-33, stories 22 and 23).**
    - The single limits form goes. Each of the Lunches and Dinners section headers holds a small form `POST /plan/limits` (the existing route) with that section's number field and a tonal "Change limit" button, plus a hidden field carrying the other section's current limit, so the route is unchanged. The accessible names are "Change limit for lunches" and "Change limit for dinners" (hidden span), so they stay unique.
    - `test_ui_rules.py` gains `test_change_limit_in_each_section_header` (AC-31). On every `/plan` state in the `site` fixture that shows the limits today:
      - `section#lunches` and `section#dinners` each have a header (the element holding the section's `h2`) with exactly one `form[action="/plan/limits"]`;
      - that form has one number field for its own section and one button, named "Change limit for lunches" or "Change limit for dinners";
      - the page has exactly two forms posting `/plan/limits`, and no form posting it outside a section header.

      An edge case keeps the other section's hidden value: a `TestClient` post from the dinners form changes only the dinner limit.
    - **The Lunches/Dinners switch is a jump, not a view.** Both sections stay on the one page, as today and as "no change to what data is shown" asks. The switch links to `#lunches` and `#dinners`, so the choice is in the URL; reload and Back keep it. Nothing on any page filters or hides content by page state. `test_ui_rules.py` gains `test_view_state_lives_in_the_url`: no control toggles visibility (no `hidden` toggled by script, no `aria-expanded` outside native `<details>`, no `role="tab"`), and every switch link's `href` is a fragment or a query. If a later feature adds a real filter, it uses a query parameter (`?meal=dinner`) and this test keeps it there.
    - This is an interpretation of AC-33, declared in the Constitution check. The AC says a view or filter keeps its state in the URL **query**. The switch here selects no view and filters nothing: it scrolls to a section that is always on the page. So the switch is not the "control selecting a view or filter" AC-33 governs, and a fragment is the URL part that names a place on a page. Any real view or filter must use the query, and the test enforces that for links that carry a `meal` or `view` parameter.
12. **Amendments to ADR 0032.**
    - Decision 1: "a primary (filled) and a secondary (outline) variant" becomes the three variants of Decision 2 here; "Flat fills and 1px borders only" becomes "flat fills; borders only as Decision 3 here allows". The radius and width tokens of Decisions 4 and 5 here are added.
    - **Amended by ADR 0038 (#298).** Decision 2 (one primary per page) has one exception: the submit buttons of a note on `/weeks/{week_start}` ("Save note", "Summarize again", "Save key point") are `.primary`, so that page can hold several; nothing else on it is primary. Decision 14 (lime) gains a third state: the chosen Like or Dislike button. Decision 3's ring on that button is drawn inside it.
    - **Amended by ADR 0039 (#299).** Decision 2 (one primary per page) has a second exception: `/profile/learned` has no primary. Its only way out, "Back to your profile", is a text link (`.text`), and every record button is `.tonal`, as the owner asked in the UI review of #303 (rule 3.6). `test_one_primary_per_page` maps both states of that page to `None` and checks that it has zero primaries.
    - Decision 2: every existing check stays. `test_no_one_sided_borders` keeps its rule; the checks above are added beside it, and `test_no_repeated_caption` widens from `PROFILE_PAGES` to every page (Decision 13).
    - Decision 5: the meta line "30 min, quick, high protein" becomes the columns of Decision 7 here. "Written for N servings" moves out of each card's `<details>` into the one line above the cards (Decision 13).
    - Decision 3: the icon set "check, plus, home, basket, book, person, clock" becomes the seven icons of Decision 16 here. The plate-tile tints `--tile-0` to `--tile-5` are the one colour exception AC-44 allows (owner's decision of 2026-12-29). They are used only by `.tile-N`. The generic plate drawing and its `option_id % 6` class stay.
    - Decision 7:
      - The sign's text "Not saved: <item>" becomes Decision 10's wording.
      - After a connection failure, the retry control is the sign itself: one `<button type="button" class="retry">` whose visible text is the sentence and whose hidden span adds the item name, so each failed row's button name is unique ("Not saved. Check your connection, then tap to try again. Rice").
      - After a `403`, `409` or `422`, the sign is the sentence plus the "Reload the page" link of Decision 10, with no retry button.
      - The check button's `aria-describedby` points at the sentence.
      - The row's `--danger` outline goes. AC-37 leaves the picked ring as the only ring, and the sign in words is the cue (AC-3's "more than colour" holds through the words).
      - Everything else in Decision 7 stands.
13. **No repeated captions (rule 2).** Text said on every card moves to one line above the cards: "Numbers are per serving. Recipes are written for N servings. Show recipe can take a moment." The per-card "Written for N servings" and "May take a moment" go. **Amended (owner decision, #315):** "Numbers are per serving" leaves that line and each card says "Per serving" over its macros instead (a label on the data, like "Calories", not a caption), and the pick bar says "One serving of each" under its count; the Ingredients line gains the `chevron` icon as a disclosure arrow on a plain text toggle (chevrons stay for rows and toggles only, never in a button), down when closed and up when open. "Per serving" and "One serving of each" share one muted small caption style. The open ingredient list on a card has no bullets. `test_no_repeated_caption` covers every page in the `site` fixture. `docs/mobile-checklist.md` flows 4 and 9 change with it.
14. **Colour means something, and rows answer the pointer (AC-43, AC-44, story 26).** Only the green, lime, red and neutral tokens (and the tile tints) appear as colour values. `test_stylesheet.py` gains `test_colour_tokens_are_the_palette` (every `:root` colour token is in a fixed list). Link rows (`a.row`, `.item`) get a `--tint` background on `:hover` inside `@media (hover: hover)` and on `:focus-visible` everywhere; `test_stylesheet.py` gains `test_hover_only_inside_hover_media`.
15. **Guards for rules already kept (AC-45, story 27).** `test_ui_rules.py` gains `test_no_toast_or_popup` (no `role="alert"` outside error summaries, no element whose class or id holds toast, snackbar, flash or "saved"), `test_no_arrow_in_buttons` (no `←→↑↓`, `&rarr;`, `»` or chevron icon inside a button or button-styled link), `test_no_pattern_background` (no `background-image` declaration other than `none`; no `background` shorthand holding `url(`, `image-set(`, `gradient(` or `repeating-`; and `url(` anywhere in the stylesheet only as the `src` of an `@font-face` rule with a `/static/fonts/` path, which is ADR 0036's font. A unit test feeds the checker `body { background: url(/x.png) }` and `.a { background-image: url(/x.svg) }`, which fail, and ADR 0036's two `@font-face` rules, which pass), `test_no_animation_or_transition` (already in `test_no_shadow_gradient_animation`; extended to `@keyframes`, `animation-*`, `transition-*` and `scroll-behavior: smooth`), `test_ol_only_for_recipe_steps` and `test_no_sparkle_icon` (no icon macro or SVG id named sparkle, star or magic). The greeting and AI-word guards are Decision 9's test.
16. **Icons (AC-35, story 25).** `_icons.html` holds one set of exactly seven macros, the spec's: `home_plate`, `basket`, `pot`, `sprout`, `tick`, `add` and `chevron`. (Amended by ADR 0038: the set is nine, adding `like` and `dislike` for meal ratings, and the tests below list the nine; `test_icon_set_is_the_seven` becomes `test_icon_set_is_the_nine`.)
    - Each is drawn as solid shapes on one 24 px grid and renders as `<svg class="icon" data-icon="<name>" viewBox="0 0 24 24" aria-hidden="true" focusable="false">`, filled with `currentColor`, with no stroke. `.icon` in `app.css` becomes `fill: currentColor; stroke: none`.
    - Today's `check`, `plus`, `home`, `book`, `person` and `clock` go. `basket` is redrawn. Pick uses `add`, Picked and the grocery check box use `tick`, and cook time is a labelled column (Decision 7), so it needs no clock.
    - The tab bar uses `home_plate` (This week), `basket` (Groceries), `pot` (Recipes) and `sprout` (Profile). A chevron ends a link row or marks a plain text disclosure toggle (Decision 13), and never sits in a button (Decision 15).
    - Tests:
      - `test_ui_rules.py` gains `test_icon_set_is_the_seven`: `_icons.html` defines exactly those seven macros, and each renders one `svg.icon` with its own `data-icon`, the attributes above, and no `stroke` attribute other than `none`.
      - `test_ui_rules.py` gains `test_every_svg_is_from_the_set`: on every page in the `site` fixture, every `<svg>` is either an `svg.icon` with `aria-hidden="true"` and a `data-icon` among the seven, or the plate tile `svg.plate`.
      - `test_ui_rules.py` gains `test_tab_icons_are_the_set`: each tab link holds exactly one icon, with `data-icon` home_plate, basket, pot and sprout in that order.
      - `test_stylesheet.py` gains `test_icons_are_solid`: `.icon` has `fill: currentColor` and `stroke: none`.
    - The font is ADR 0036.

## Alternatives considered
- **A follow-up issue per rule.** The owner asked for one block; rules that change merged code each become a task, and rules for unstarted pages are folded into those tasks.
- **Making the Lunches/Dinners switch a `?meal=` view that shows one section.** It matches the spec's example, but it changes what the page shows, every pick, reroll and limit redirect would have to carry the view, and several flows and the last-card test would change. Both sections on one page with fragment links meet AC-33 (the choice is in the URL, reload and Back keep it) with no new state.
- **A "Not saved" sign plus a separate "Try again" button** (ADR 0032 as written). AC-42's sentence says "tap to try again", so the sign is the button.
- **Scanning raw template source for banned words.** It would fail on class hooks such as `button.unpick` and `data-nutrient="kcal"`, which ADR 0032 keeps on purpose. Stripping the attributes first (Decision 9) keeps the test over templates without that problem.
- **One "Not saved" button for every failure, which reloads after a `409`.** A button whose label says "try again" but reloads does not name its action (AC-14).
- **Keeping the error summary's red border, or turning it into an outline.** AC-37 leaves the picked ring as the only ring. The summary's red text and heading say what it is.
- **Removing the grocery check box's border too.** A white box on a white card would have no visible boundary, which fails WCAG 1.4.11. A tinted fill would not reach 3:1 against the card.
- **Negative margins so the photo runs edge to edge in the card.** That needs a spacing value off the scale. Keeping the photo inside the padding with the inner radius is simpler and is the nesting AC-39 asks for.
- **Keeping the outline secondary button.** AC-37 bans button borders; a tonal fill keeps a 3:1 boundary through the fill instead.
- **A per-page script to keep one section open.** Fails with JavaScript off and hides state from the URL.

## Consequences
- Merged pages change again: the ground, the buttons, borders, radii, the pick bar layout, the meta lines and the copy. Each change is a task with its own flows; several flows and web tests change their expected words ("Find meals", "Remove pick", "Calories"). That follows the spec and is recorded in each task.
- `test_stylesheet.py` and `test_ui_rules.py` grow by the checks above. No check is removed. One existing assertion changes because the approved spec changes it: `test_error_summary_full_outline` asserts no border instead of a 2 px red one (Decision 3).
- The failed grocery row loses ADR 0032's red outline; the sign in words stays.
- The photo and plate tile sit inside the card's padding, so cards show a 12 px margin of white around them.
- `--pickbar-h` grows (two rows), so the bottom padding of `/plan` grows with it.
- A model-written description could still contain a slash or a bullet; that is prose and is not scanned.
- The tile tints stay an exception until the owner revisits the plate fallback.

## Constitution check
- P2: the formatter only formats values computed in code; sums are made before rounding, and the shown numbers still equal the computed ones (AC-2, AC-4).
- P4: no new route and nothing generated earlier; "Change limit" posts the existing limits route.
- P6: AC-28 to AC-45 are met as worded except for the points below. Each is declared here so the owner can overrule it.
  - **AC-33 (interpretation).** The Lunches/Dinners switch uses URL fragments, not the query, because it is a jump within one page, not a view or filter (Decision 11). Any real view or filter uses the query, and the test holds it there.
  - **AC-42 (refinement).** AC-42's sentence is used exactly for the failure it describes: a connection or server failure, with a retry. After a `403`, `409` or `422` a retry cannot help, so the row says "Not saved. This week's list changed." with a real "Reload the page" link and no retry button (Decision 10). The label names what the control does (AC-14).
  - **AC-37 (interpretation).** "Buttons have no border" is read as action buttons. Form fields and the grocery check box (a `role="checkbox"` control) keep the boundary WCAG 1.4.11 needs (Decision 3). The picked ring, with its dashed variant for a pick that no longer fits, is the one ring on a container.
  - AC-41 is met as worded: the test scans the templates' own text and the error strings, plus the rendered pages (Decision 9).
- P7: every rule is a test in `make check` or `make e2e`, and existing tests are extended. The test changes are these, and each follows the approved spec:
  - pinned copy changes only where the spec changes it (Decision 9);
  - `test_error_summary_full_outline` swaps its border assertion for "no border", as AC-37 says (Decision 3);
  - the planned, not yet written, failed-row outline of ADR 0032 Decision 7 is dropped (Decision 12).

  ADR 0032's zero-layout-shift test is not changed; ADR 0036 loads the font so that it holds.
- P8: no new dependency and no build step.
- P1, P5, P9, P10: not touched.
