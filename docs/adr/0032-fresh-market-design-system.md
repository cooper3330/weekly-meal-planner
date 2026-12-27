# ADR 0032: One design system in the one stylesheet (Fresh Market), a bottom tab bar on every page, saved grocery check-offs, and JavaScript only for loading placeholders
- Status: Proposed
- Date: 2026-12-27
- Amends: ADR 0024 and ADR 0026 (one sentence each: `/plan` may carry the tab bar's Groceries and Recipes links while the week is open, see Decision 6). ADR 0024 also gets a second change: the list itself stays derived and unstored, but the user's check-offs are stored, see Decision 7.
- Builds on: ADR 0005 (server-rendered, one hand-written stylesheet, no build step, no external assets, works without JavaScript, and "small, page-specific vanilla JS is allowed only as progressive enhancement"), ADR 0012 (Content-Security-Policy `default-src 'self'`)

## Context
Issue #234 restyles every server-rendered page in the Fresh Market direction the owner chose. It adds a bottom tab bar, meal cards with a four-column nutrition strip, a sticky pick bar, a data-driven home page and grocery rows that can be checked off. It also adopts 19 UI rules ("How to unslop your UI"). The spec allows no change to what data is shown or how it is computed, with two exceptions, both stored per user: recipe photos (ADR 0033) and saved grocery check-offs (story 8, AC-22). Everything must keep working with JavaScript off, at 360 x 640, with 44 px tap targets, 16 px body text and WCAG AA contrast.

Some things the spec leaves to the plan, or that touch Accepted ADRs:
- How the rules are enforced, so a later change cannot quietly break them (AC-8, AC-11, AC-14).
- The tab bar puts links to `/grocery` and `/recipes` on `/plan` while the week is open. ADR 0024 and ADR 0026 say `/plan` shows no such link then, and three web tests enforce that.
- The spec's open question on plate tiles: one generic drawing recoloured per meal, or a dish shape chosen by the model.
- How grocery check-offs are saved. AC-22 says they survive a reload and show on another device, a new confirmed week starts with nothing checked, each tick is saved as it is made even with JavaScript off, and they are stored under the user. ADR 0024 says the grocery page writes nothing.
- How to meet AC-12 ("while a slate loads or an option is rerolled, then placeholders of the final size hold the space and nothing below moves") and rule 7 ("generating shows placeholders of the final size") when every flow must also work without JavaScript (AC-9).

## Decision
1. **Tokens and one skeleton (rules 10, 11, 17).** `src/mealplanner/web/static/app.css` stays the only stylesheet. It opens with a `:root` block of custom properties, which are the only place a colour or font size is written:
   - Colours: `--green` `#12402B`, `--lime` `#C6F36B`, the off-white `--ground`, `--card` (white), `--ink`, `--muted`, `--line` and `--danger`. The task picks the exact neutral values; the contrast test (Decision 2) decides whether they pass.
   - Font sizes: `--fs-small` 13px, `--fs-body` 16px, `--fs-title` 20px, `--fs-display` 32px. Weights are 400 and 700 only.
   - Spacing steps, and the two reserved bar heights `--tabbar-h` and `--pickbar-h`.
   - One page frame in `base.html` (title, content, tab bar), one `.card`, one `.row`, and one `.button` with a primary (filled) and a secondary (outline) variant. Every page and every placeholder reuses them.
   - Existing class hooks that tests and templates rely on (`button.confirm`, `button.pick`, `.aisle`, `.item`, `data-nutrient`, `data-summary` and the others) are kept. They are added to the shared rule's selector list rather than renamed, so the tests that pin them keep passing unchanged.
   - Flat fills and 1px borders only: no `box-shadow`, no gradients, no animation or transition (so `prefers-reduced-motion` needs no special case), and one visible `:focus-visible` outline style for every control.
   - `body` stays at 16px. 13px is only for the small labels under the nutrition numbers and the tab labels.
2. **The rules are tests, not taste.** Two offline tests run in `make check`.
   - `tests/web/test_stylesheet.py` parses `app.css` and fails on:
     - a `font-size` that is not one of the four tokens
     - a `font-weight` other than 400 or 700
     - `box-shadow` or `gradient(`
     - `text-transform: uppercase`
     - `border-left`, `border-right`, `border-inline-start` or `border-inline-end` (rule 1: a card has a full outline or none). `border-top` and `border-bottom` are allowed only as `1px solid var(--line)`, the neutral row divider real grocery lists use.
     - a colour literal outside `:root`
   - The same test file holds the **contrast table**: every text-on-background token pair the stylesheet uses (for example `--ink` on `--ground`, `--ink` on `--card`, `--muted` on `--card`, `--green` on `--lime`, `--lime` on `--green`, `--card` on `--green`, `--danger` on `--card`, and the greyed checked-off grocery text on `--card`). It computes WCAG 2.x contrast from the parsed `:root` values: 4.5:1, or 3:1 for 24px+ text and for control outlines (WCAG 1.4.11). A new pair in the CSS is added to the table in the same PR. The reviewer checks that the table matches the CSS.
   - `tests/web/test_ui_rules.py` renders every page through `TestClient` and fails on:
     - an emoji or decorative glyph, scanned by Unicode ranges (U+2190 to U+2BFF, U+1F000 and up, and their `&#...;` entities such as today's `&#10003;`)
     - a `style=` attribute (the CSP blocks inline styles anyway)
     - any `<script>` other than exactly `<script src="/static/app.js" defer></script>`, or that one on any page but `/plan` (Decision 8)
     - a `<script>` with inline content, or any `on*=` event-handler attribute
     - a button whose label is "Submit", "OK", "Go" or "Send"
     - two links or buttons on one page with the same accessible name (the flow driver's locators are strict)
3. **Icons and the plate tile (rule 12; settles the spec's plate-tile question).**
   - One inline-SVG icon set lives as Jinja macros in `templates/_icons.html`: check, plus, home, basket, book, person, clock. Inline `<svg>` markup is not a fetched resource, so the CSP is unaffected. Icons are `aria-hidden="true"`; the text label beside each one carries the meaning.
   - The fallback tile is **one generic plate drawing** (an SVG partial) recoloured by class. There are six classes `.tile-0` to `.tile-5`, chosen by `option_id % 6` in code.
   - No model call, no schema change, and no inline style. The same meal keeps its colour across reloads.
   - A model-chosen dish shape was not adopted: it would need a schema field, a prompt change and validation (P5) for decoration only.
4. **Tab bar and pick bar without JavaScript.**
   - The tab bar is `<nav class="tabbar" aria-label="Main">` in `base.html`, fixed to the bottom with the reserved height `--tabbar-h`. It has four links: This week (`/`), Groceries (`/grocery`), Recipes (`/recipes`), Profile (`/profile`).
   - Each page template sets `{% set tab = "week" %}` (or `"groceries"`, `"recipes"`, `"profile"`). The current tab gets `aria-current="page"` and differs by more than colour: a filled indicator plus bold text.
   - The "Home" text links on the pages go; the tab bar replaces them.
   - In-page links may not repeat a tab's name. The confirmed `/plan`'s "Recipes" link becomes "This week's recipes".
   - On the open `/plan`, the pick bar is `position: sticky; bottom: var(--tabbar-h)`. It shows "N meals picked", the four totals and a "Review picks" link to `#summary`. N and the totals come from `view.summary`, the same computation as the summary section.
   - `main` gets `padding-bottom` equal to both bar heights, so the last card is never hidden (AC-5).
5. **Content stays; it moves (rules 2 and 5, "no change to what data is shown").**
   - The card shows the photo or tile, the name, the description, one plain line ("30 min, quick, high protein": cook time then tags, comma-separated, no chips), the nutrition strip, and the actions.
   - The ingredients and "Written for N servings" move into a native `<details><summary>Ingredients</summary>` on the card. They are still on the page with JavaScript off, and nothing is a modal (rule 3).
   - "per serving" is said once per page, above the cards, not on every card. The recipe pages keep their own "per serving" text.
6. **Tab links on `/plan` while the week is open (amends ADR 0024 and ADR 0026).**
   - Those ADRs say `/plan` shows no grocery link and no `/recipes` link while the week is open. That sentence now reads: **apart from the tab bar's own two links**.
   - Constitution P4 and #8 AC-4 are about what is *generated*: "no grocery list exists" before confirmation, and the only recipes are previews the user asked for. That does not change. `/grocery` already answers an open week with "Confirm your week's meals to get a grocery list", and `/recipes` with "Confirm your week's plan to get recipes". Neither generates anything.
   - The three tests are **narrowed, not deleted**: `test_no_downstream_links_while_open` (`tests/web/test_plan_confirm.py`), `test_plan_open_still_has_no_downstream_links` (`tests/web/test_recipe_preview.py`) and `test_plan_no_grocery_link_while_open` (`tests/web/test_grocery.py`).
     - Each removes exactly the `<nav class="tabbar" aria-label="Main">...</nav>` block before its existing checks, which stay as they are.
     - Each also asserts that the removed block holds exactly the four tab links and nothing else, so the exemption cannot hide grocery content, step text or a recipe form.
7. **Grocery check-offs are stored per confirmation, one form post per tick (AC-7, AC-13, AC-15, AC-22).**
   - **Storage.** Migration `0008_grocery_checks.sql` (ADR 0033 takes `0007`; `migrate.py` applies any pending version, so the two can land in either order):
     ```sql
     CREATE TABLE grocery_checks (
         confirmation_id INTEGER NOT NULL REFERENCES selection_confirmations(id),
         user_id         INTEGER NOT NULL REFERENCES users(id),
         ingredient_id   TEXT    NOT NULL,
         checked_at      TEXT    NOT NULL,
         PRIMARY KEY (confirmation_id, ingredient_id)
     );
     ```
     - A row means "checked"; unchecking deletes it. Every row carries `user_id`, and every query filters on it (P10, ADR 0006).
     - **The key is the confirmation, not the week.** Each confirm inserts a new `selection_confirmations` row (ADR 0021), so a new week starts with nothing checked and no cleanup code is needed. Reopening and re-confirming the same week also starts empty. That is on purpose: re-confirming can change the meals and grow an amount (1 onion becomes 3), and a kept tick would then hide that more is needed.
     - The ticks are the user's own record, not a copy of the list. The list is still derived on every read and never stored (ADR 0024).
   - **Module.** `src/mealplanner/grocery/checks.py`: `checked_ids(conn, user_id, confirmation_id) -> frozenset[str]` and `set_checked(conn, user_id, confirmation_id, ingredient_id, checked: bool, *, now)`. `set_checked` is idempotent: `INSERT OR IGNORE` to check, `DELETE` to uncheck. `load_grocery_page` returns `Ready(list, confirmation_id)`, so the page reads the ticks without a second plan lookup. `build_grocery_list` stays pure.
   - **Route.** `POST /grocery/items/{ingredient_id}` with the form field `checked` = `1` or `0`. Catalog ids match `^[a-z][a-z0-9_]*$` (enforced in `nutrition/catalog.py`), so they are safe as a path segment, an HTML `id` and a URL fragment without escaping.
     - It posts the **target state**, not a toggle, so a double tap, a resubmit or two devices cannot flip a tick back.
     - The server gets `confirmation_id` from `load_grocery_page` (that is, `get_confirmed_plan`), never from the form. It refuses, with `409` and no write, when the week is open, a planned meal no longer fits, no meals are planned, or `ingredient_id` is not in the current derived list. An unknown `checked` value is `422`.
     - Success is `303` to `/grocery#item-<ingredient_id>`, so the page reloads at the row the user just ticked. The existing cross-site check (ADR 0012) covers the post.
     - `GET /grocery` still writes nothing.
   - **Markup.**
     - Each `<li class="item" id="item-<ingredient_id>" data-item="..." data-checked="true|false">` keeps its existing content and classes and gains one small `<form method="post" action="/grocery/items/<ingredient_id>">` holding a hidden `checked` field (the target state) and one `<button class="check" role="checkbox" aria-checked="true|false">`.
     - The button is the 44 x 44 px box, with the `check` icon when checked. Its accessible name is "Check off <item>" or "Uncheck <item>", which names the action (rule 16) and stays unique.
     - The button does not wrap the item text, because a button may hold only inline content and its name would become the whole row. Instead `li.item` is `position: relative` and `.check::after` covers the row (`inset: 0`), so a tap anywhere on the row submits (AC-13, rule 8).
     - It works with JavaScript off. No script is added: Decision 2 keeps `app.js` to `/plan`.
   - **Look (AC-15).** `.item[data-checked="true"]` strikes the item text through and sets it to `--muted`. The muted text still meets AA, and is in the contrast table. The item stays in its aisle and order. Unchecking restores it.
   - **Print** hides the check forms and prints every item in plain black with no strike-through.
   - **Tests** (the task lists them in full):
     - store: idempotent check and uncheck, rows filtered by `user_id`, and a new confirmation (new week, or reopen and re-confirm) starts empty;
     - web: the post is refused for an open week, an unplanned `ingredient_id`, a bad `checked` value and a cross-site origin, with no row written; `GET /grocery` writes nothing; another user's ticks never show;
     - browser: a tick survives a reload and shows in a second browser context, and a JS-off context saves a tick.
     - No existing grocery test asserts "no form" or "no post", so none is narrowed.
8. **AC-12: loading placeholders of the final size, as a progressive enhancement (ADR 0005).**
   - **The no-JavaScript base already holds the space.**
     - Every media box (photo or tile) has a fixed `aspect-ratio: 8 / 5` (the spec's 4:2.5). Every `<img>` carries `width` and `height` attributes. The bars have reserved heights.
     - Generating and replacing stay full-page form posts. With JavaScript off, the browser keeps the current page until the finished one replaces it, and every flow works (AC-9).
   - **The script.**
     - One hand-written file, `src/mealplanner/web/static/app.js`, shows the placeholders while a slate loads or an option is rerolled.
     - Only `plan.html` loads it, as `<script src="/static/app.js" defer></script>`.
     - It is served from the app's own `/static`, so the CSP (`default-src 'self'`) allows it and still blocks inline script. The CSP does not change.
     - There is no inline script, no `on*=` attribute, no library and no build step.
   - **One skeleton (rule 10).**
     - The placeholder markup is server-rendered. `plan.html` holds one `<template id="card-placeholder">`: a `.card.is-placeholder` built from the same `.card`, `.card-media` box, strip and action row as a real card.
     - Its text lines and strip are empty `--line` blocks, with no digits and no made-up text (rule 19).
   - **Generate.** On submit of the generate form, the script reads the Lunches and Dinners counts from the form. It appends that many clones under "Lunches" and "Dinners" headings below the form. Nothing sits below the form except the fixed tab bar, so nothing moves.
   - **Replace.** On submit of a card's Replace form, the script adds `is-loading` to that card. CSS sets the card's children to `visibility: hidden` and fills the same box with the placeholder look. `visibility` keeps the card's exact size, so the cards below do not move.
   - **Safety.**
     - The handler never removes or replaces the submitting `<form>`, because a disconnected form cancels its submission. It only adds classes and appends nodes.
     - The region gets `aria-busy="true"`, the placeholders are `aria-hidden="true"`, and the visible "Generating can take a minute" text stays.
     - On `pageshow` with `event.persisted` (back/forward cache), the script removes the placeholders and `is-loading`, so Back never shows a page stuck loading.
     - Placeholders are static fills, with no shimmer, pulse, animation or transition (Decision 1, rule 13). So `prefers-reduced-motion` needs nothing extra.
   - **Tests.**
     - Web tests check the template: it reuses `.card` and `.card-media`, is `aria-hidden` and has no digits. They also check that only `/plan` carries the script tag, and that `GET /static/app.js` has a JavaScript content type (`nosniff` would block a wrong one).
     - Browser tests with JavaScript on hold the generate and replace POSTs open with Playwright routing.
       - Generate: the lunch plus dinner count of placeholders appears, each with an 8:5 media box. Released, the navigation completes and the slate renders (wired mode, whose stub answers a slate call).
       - Replace: the replaced card's box and the next card's top do not move. Demo mode has no canned reroll answer, so the held request is answered with a redirect to `/plan`. The replacement itself stays proven by the existing reroll web tests.
     - A browser test with `java_script_enabled=False` generates a slate with no script. Replace without JavaScript is the plain form post the existing `TestClient` reroll tests already cover.
     - A browser test measures zero cumulative layout shift (Chromium's `layout-shift` entries) on `/plan` with photos.
9. **Home becomes a page with data.**
   - `GET /` reads the current week through `load_selection_view`, the same read as `/plan`.
   - It shows "This week", the week label, the picked count, the average per meal (`view.summary.average`), the primary action "Choose this week's meals" (to `/plan`), and the picks as full-row links: the recipe preview `/plan/options/{id}/recipe` while open, `/recipes/{id}` once confirmed.
   - With no profile or no slate it shows an empty state with the same primary action.
   - No new computation and no new route.

## Alternatives considered
- **A CSS framework or utility classes.** Rejected by ADR 0005, and it would bring many font sizes and shadows the rules forbid.
- **Checking the rules by eye in review only.** The rules are exact enough to test, and a test keeps holding after this feature ships.
- **Contrast checked in the browser on every element.** More complete, but slow and flaky to keep in `make check`. The token pair table is exact for a token-only stylesheet, which the same test enforces.
- **Hiding the Groceries and Recipes tabs while the week is open.** It keeps ADR 0024's wording, but the bar would change shape between states (rule 7) and the spec asks for four tabs on every page.
- **Grocery ticks in the browser only** (a plain checkbox, no post). Simplest, but the ticks reset on reload and stay on one device, which fails AC-22.
- **Ticks in `localStorage`, or a checkbox posted by a script.** Both need JavaScript, which AC-22 rules out ("saving works with JavaScript off"), and `localStorage` is per device anyway. A script would also be a second one beyond `/plan` (Decision 2).
- **Ticks keyed by `(user_id, week_start)`**, so they survive a reopen and re-confirm of the same week. A kept tick could then hide an amount that grew. Keying by confirmation needs no cleanup and matches ADR 0021's snapshots.
- **One "Save ticks" button for the whole list.** Ticks made before the save would be lost on a reload, and AC-22 says each tick is saved as it is made.
- **A model-chosen plate shape.** See Decision 3.
- **No JavaScript, reading AC-12 as "nothing loads in later".** Full-page posts keep the old page until the new one arrives, so nothing moves. But the page would show no placeholders, and AC-12 and rule 7 ask for them in so many words. An ADR does not reword an approved acceptance criterion (P6).
- **Placeholders without JavaScript** (redirect to an interim "generating" page that refreshes itself with `<meta http-equiv="refresh">`). It needs a background worker and a stored job state, for a moment a short script covers. The repeated reloads are also page loads the user did not ask for.

## Consequences
- Every page changes, so every feature-map entry's `actions` (the old "Home" links), several `reach` steps ("This week's options" on home, "Recipes" on the confirmed plan) and `tests/flows/home.json` are updated by the tasks that change them.
- The stylesheet test makes later styling stricter: a new colour, size or weight needs a token and, for text, a row in the contrast table.
- Grocery ticks are stored in `grocery_checks`, keyed to the confirmation, so a reopen and re-confirm clears them. Each tick is a full page load. The `#item-...` fragment keeps the user's place, but on a slow phone a tick is not instant.
- `/grocery` gains its first write route. The feature map's `grocery` entry lists `POST /grocery/items/{ingredient_id}`.
- The app gets its first script, `app.js`. It is an enhancement only: every flow works with it off (AC-9). The UI-rules test keeps any later script to a same-origin file on the page that needs it.
- The sticky pick bar and fixed tab bar cover the bottom of the viewport. The reserved padding and a browser test of the last card (AC-5) guard it, but a real phone's browser chrome is still a manual check (`docs/mobile-checklist.md`).

## Constitution check
- P1 Local first: no external assets; icons are inline markup. The photos are ADR 0033.
- P2 Nutrition transparent: the strip and the bars show only values computed in code (`display_nutrition`, `view.summary`); nothing is invented (rule 19).
- P4 The user decides: no grocery list or week's recipes before confirmation. Only the tab links are newly allowed (Decision 6). Ticks can only be saved against a confirmed plan (Decision 7).
- P7 Tests first, never weakened: the three narrowed tests keep every assertion about content and gain one about the tab bar.
- P6 Spec before code: AC-12 and rule 7 are met as worded, with placeholders of the final size. No acceptance criterion is reinterpreted.
- P8 Simple over clever: no new dependency and no build step. One small hand-written `app.js`, a progressive enhancement on `/plan` only, as ADR 0005 allows.
- P10 One user first: the one new table, `grocery_checks`, carries `user_id` on every row and every query filters on it, like other user-owned data. No accounts.
