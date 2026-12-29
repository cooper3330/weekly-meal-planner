# ADR 0032: One design system in the one stylesheet (Fresh Market), a bottom tab bar on every page, saved grocery check-offs, and two page scripts as progressive enhancement (loading placeholders, background check-off saves)
- Status: Proposed
- Date: 2026-12-27
- Amends: ADR 0024 and ADR 0026 (one sentence each: `/plan` may carry the tab bar's Groceries and Recipes links while the week is open, see Decision 6). ADR 0024 also gets a second change: the list itself stays derived and unstored, but the user's check-offs are stored and, with JavaScript on, saved in the background by `grocery.js`, see Decision 7.
- Amended by: ADR 0035 (Decisions 1, 2, 3, 5 and 7: button variants and borders, added tests, the icon set and the tile tints as the one colour exception, the meta line in columns, the "Not saved" wording, the reload link after a refused save and no row outline; see its Decision 12)
- Builds on: ADR 0005 (server-rendered, one hand-written stylesheet, no build step, no external assets, works without JavaScript, and "small, page-specific vanilla JS is allowed only as progressive enhancement"), ADR 0012 (Content-Security-Policy `default-src 'self'`)

## Context
Issue #234 restyles every server-rendered page in the Fresh Market direction the owner chose. It adds a bottom tab bar, meal cards with a four-column nutrition strip, a sticky pick bar, a data-driven home page and grocery rows that can be checked off. It also adopts 19 UI rules ("How to unslop your UI"). The spec allows no change to what data is shown or how it is computed, with two exceptions, both stored per user: recipe photos (ADR 0033) and saved grocery check-offs (story 8, AC-22). Everything must keep working with JavaScript off, at 360 x 640, with 44 px tap targets, 16 px body text and WCAG AA contrast.

Some things the spec leaves to the plan, or that touch Accepted ADRs:
- How the rules are enforced, so a later change cannot quietly break them (AC-8, AC-11, AC-14).
- The tab bar puts links to `/grocery` and `/recipes` on `/plan` while the week is open. ADR 0024 and ADR 0026 say `/plan` shows no such link then, and three web tests enforce that.
- The spec's open question on plate tiles: one generic drawing recoloured per meal, or a dish shape chosen by the model.
- How grocery check-offs are saved. AC-22 says they survive a reload and show on another device, a new confirmed week starts with nothing checked, each tick is saved as it is made even with JavaScript off, and they are stored under the user. ADR 0024 says the grocery page writes nothing.
- How ticking feels instant, which touches ADR 0005's rule that every flow works without JavaScript and ADR 0012's CSP (story 8, AC-23 to AC-27, the owner's decision of 2026-12-28). With JavaScript on, a tap updates the row at once and is saved in the background without a page load. Taps on several items all save, a failed save is retried and then shown as "not saved", and the plain form post still works with JavaScript off or when the script fails.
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
     - a `<script>` that is not its page's one allowed file, given as a map in the test: `/plan` may carry exactly `<script src="/static/app.js" defer></script>` (Decision 8) and `/grocery` exactly `<script src="/static/grocery.js" defer></script>` (Decision 7). Every other page carries none, and no page carries two.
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
7. **Grocery check-offs are stored per confirmation. Each tick is one form post, sent in the background when JavaScript is on (AC-7, AC-13, AC-15, AC-22 to AC-27).**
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
     - **Two success answers, one write path.** A plain form post gets `303` to `/grocery#item-<ingredient_id>`, so the page reloads at the row the user just ticked. A background post is one that carries the request header `X-Background-Save: 1`, which only the script sets. It gets **`204 No Content`** with no body and no redirect. Everything before the reply is shared: the same checks, the same `set_checked` call, and the same `409`, `422` and `403` refusals with no write. There is no JSON reply and no second route, so this is not the JSON API that ADR 0005 rejected.
     - The existing cross-site check (ADR 0012) covers both kinds of post. A same-origin `fetch` sends `Sec-Fetch-Site: same-origin`, which the middleware already allows.
     - `GET /grocery` still writes nothing.
   - **Markup.**
     - Each `<li class="item" id="item-<ingredient_id>" data-item="..." data-checked="true|false">` keeps its existing content and classes and gains one small `<form method="post" action="/grocery/items/<ingredient_id>">` holding a hidden `checked` field (the target state) and one `<button class="check" role="checkbox" aria-checked="true|false">`.
     - The button is the 44 x 44 px box. The `check` icon is always in its markup, and CSS shows it only when `aria-checked="true"`, so the script never builds SVG. Its accessible name is "Check off <item>" or "Uncheck <item>", which names the action (rule 16) and stays unique. The verb sits in its own visually hidden span, so the script can swap it.
     - The button does not wrap the item text, because a button may hold only inline content and its name would become the whole row. Instead `li.item` is `position: relative` and `.check::after` covers the row (`inset: 0`), so a tap anywhere on the row submits (AC-13, rule 8).
     - This markup is the whole feature with JavaScript off (AC-26): each tap is a full form post and a reload at the row.
   - **Background saving (AC-23 to AC-27).** One hand-written file, `src/mealplanner/web/static/grocery.js`. Only `grocery.html` loads it, as `<script src="/static/grocery.js" defer></script>`, through the `{% block scripts %}` in `base.html`. It is a separate file from `app.js` because ADR 0005 allows *page-specific* scripts, and the two pages share no behaviour.
     - **Binding.** The script binds a `submit` handler to the `form`s in `li.item` only if `window.fetch` exists. If the script is missing, fails to load or throws while binding, the forms post as before.
     - **A tap, in this order.**
       1. Read the target from the form's hidden `checked` field.
       2. Flip the row's look: `data-checked`, the button's `aria-checked`, and the verb in the accessible name ("Check off" or "Uncheck").
       3. Queue the save with that target.
       4. Call `event.preventDefault()`.
       5. Only then set the hidden `checked` field to the next target.

       A browser builds a form's submitted data after its `submit` handlers run. So if anything throws before step 4, the native post goes ahead with the field still holding the tapped target, and the tick is saved the plain way. That is what AC-26's "the script fails" means here. Writing the field earlier would make a failed handler post the opposite state. The page does not reload, scroll or move, and focus stays on the button (AC-23).
     - **The save.** `fetch(form.action, {method: "POST", body: new URLSearchParams({checked}), headers: {"X-Background-Save": "1"}, credentials: "same-origin", redirect: "error"})`. Only `204` counts as saved. `redirect: "error"` makes a stray redirect a failure, so it is never read as a save. No `keepalive`: the spec does not ask for offline or leave-the-page saving (AC-27), and a queued follow-up or a pending retry would be lost on leaving anyway.
     - **Different items are independent (AC-24).** Each item has its own queue, and there is no shared lock, no global queue and no `AbortController`. A slow save for one item never delays, cancels or replaces a save for another.
     - **The same item is serialised.** An item has at most one request in flight. A tap while one is in flight only records the new target state. When the in-flight request settles, the script sends the latest target if it differs from what the server last accepted, and otherwise sends nothing. So replies cannot arrive out of order, and the last tap wins. There is no client-side timeout: an aborted request can still reach the server after the next one, which is the out-of-order write this rule prevents.
     - **Retry.** A network error or a `5xx` reply is retried twice, after 1 s and then 3 s, so there are three attempts in all. Each retry sends the item's latest target. A `403`, `409` or `422` is not retried, because the same request cannot succeed (for example, the week was reopened).
     - **"Not saved" (AC-25), on the row itself, with no layout shift (rule 7).** When the attempts run out, or on a reply that is not retried, the row keeps the look the user tapped to and gets `data-save="failed"`. The row then shows the sign and the way to try again, in words, not by colour alone (AC-3's "more than colour", story 11).
       - **The sign** is one element, `<div class="save-failed">`, cloned from one server-rendered `<template id="save-failed">` in `grocery.html` and appended inside the failed `li.item`. It reads "Not saved: <item>" in `--danger`, bold, followed by a `<button type="button" class="retry">` that reads "Try again".
       - **It takes no layout space.** It is `position: absolute` inside `li.item` (already `position: relative`), anchored to the row's bottom edge, from the check box's right edge to the row's right edge, 44 px tall, with an opaque `--card` background. A row is at least 44 px tall (the check box sets that), so the sign always fits inside the row's own box and no row grows or moves.
       - **What it covers.** At 360 px it lies over the bottom 44 px of the row's text: the "Used in" line, and on a two-line row also the item name. That is why the sign repeats the item name. The amounts it may hide come back as soon as the item saves. The check box stays uncovered, so the user can still tap it.
       - **The button.** It sits outside the form, so it never submits or toggles. Its `z-index` is above `.check::after`, so a tap on the sign retries instead of ticking. It uses the shared outline `.button` variant and is at least 44 px tall. Its accessible name is "Try again <item>", with the item in a visually hidden span, so every failed row's button has a unique name (rule 16). It resends the item's latest target in its own queue with the same retry rules.
       - **Screen readers.** The check button gets `aria-describedby` pointing at the span that holds the sign's "Not saved: <item>" text (not the whole sign, so the description leaves out the button), so it reads "Uncheck <item>, Not saved: <item>". Its accessible name does not change, so the `Uncheck <item>` locators keep working. `grocery.html` also holds one empty, visually hidden `<p class="sr-only" role="status" id="save-status">`, rendered with the page, because a live region inserted later is often not announced. The script writes "Not saved: <item>" into it when a row fails.
       - **Also** the row gets an `outline` in `--danger`, which takes no layout space, as a second cue. It is a full outline, not a one-sided border (rule 1).
       - When an item saves, or a new tap starts a save for it, its sign, its `aria-describedby` and its outline go.
       - A known failure is never shown as saved.
     - **No other change.** There is no animation and no spinner, and no "saving" sign during the normal sub-second save, which would only flicker. The cost is that a tick can look saved a moment before it is (see Consequences).
     - **CSP.** The header stays `default-src 'self'; frame-ancestors 'none'`. With no `script-src` or `connect-src` of its own, both fall back to `default-src 'self'`. So the same-origin `grocery.js` and its same-origin `fetch` are allowed with no header change, and inline script stays blocked (ADR 0012).
   - **Look (AC-15).** `.item[data-checked="true"]` strikes the item text through and sets it to `--muted`. The muted text still meets AA, and is in the contrast table. The item stays in its aisle and order. Unchecking restores it.
   - **Print** hides the check forms, the "Not saved" sign and the row outline, and prints every item in plain black with no strike-through.
   - **Tests** (the tasks list them in full):
     - store: idempotent check and uncheck, rows filtered by `user_id`, and a new confirmation (new week, or reopen and re-confirm) starts empty;
     - web: the post is refused for an open week, an unplanned `ingredient_id`, a bad `checked` value and a cross-site origin, with no row written; `GET /grocery` writes nothing; another user's ticks never show; a background post gets `204` with an empty body and the refusals keep their codes, while a plain post still gets `303`; `/grocery` carries exactly the `grocery.js` tag, and `GET /static/grocery.js` has a JavaScript content type;
     - browser, JavaScript off: a tick survives a reload and shows in a second browser context;
     - browser, JavaScript on, with Playwright routing the posts:
       - quick taps on three items while the first save is held open: all three rows flip at once, all three requests are in flight together, the URL and `scrollY` do not change, and after release and a reload all three are checked;
       - a same-item double tap while the first save is held open: no second request is sent until the first settles, and the final saved state is the last tap's;
       - a save answered with `500` three times shows "Not saved: <item>" and "Try again <item>" inside that row's box after exactly three attempts, gives its check button the "Not saved" description, and writes it to the status region, with no layout shift; "Try again" then saves and clears the sign without toggling the row; one `500` followed by `204` shows no sign; a `409` shows the sign after one attempt; an aborted connection counts like a `500`; two failed rows each show their own sign, with unique button names;
       - with `grocery.js` answered `404`, replaced by a script that throws on load, or with `window.fetch` made to throw inside the handler, a tap still saves the tapped state through the form post;
       - every persistence check waits for the save's response before it reloads or opens a second context, so it never races the save.
     - No existing grocery test asserts "no form" or "no post", so none is narrowed.
8. **AC-12: loading placeholders of the final size, as a progressive enhancement (ADR 0005).**
   - **The no-JavaScript base already holds the space.**
     - Every media box (photo or tile) has a fixed `aspect-ratio: 8 / 5` (the spec's 4:2.5). Every `<img>` carries `width` and `height` attributes. The bars have reserved heights.
     - Generating and replacing stay full-page form posts. With JavaScript off, the browser keeps the current page until the finished one replaces it, and every flow works (AC-9).
   - **The script.**
     - One hand-written file, `src/mealplanner/web/static/app.js`, shows the placeholders while a slate loads or an option is rerolled.
     - Only `plan.html` loads it, as `<script src="/static/app.js" defer></script>`, through the same `{% block scripts %}` in `base.html` (empty by default).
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
     - Web tests check the template: it reuses `.card` and `.card-media`, is `aria-hidden` and has no digits. They also check that only `/plan` carries the `app.js` tag, and that `GET /static/app.js` has a JavaScript content type (`nosniff` would block a wrong one).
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
- **Ticks in `localStorage`, or saving only through a script.** Both fail with JavaScript off, which AC-22 and AC-26 rule out, and `localStorage` is per device anyway (AC-27). The script in Decision 7 is an enhancement on top of the form post, not a replacement for it.
- **Plain form posts only, with no script.** This was the design before the owner's decision of 2026-12-28. Every tick reloads the page, which AC-23 ("the page does not reload or move") now rules out.
- **A JSON reply, or a separate API route, for background saves.** The script needs only "saved" or "not saved", and the status code says that. A second route would duplicate the checks, and a JSON API is what ADR 0005 rejected.
- **A client-side timeout that aborts a slow save.** An aborted request may still reach the server and be applied after a later tap's request, which is the out-of-order write the spec forbids. Avoiding that would need a sequence number checked on the server. Instead, one request in flight per item makes ordering hold with no server change.
- **Reverting a row whose save failed.** That loses what the user meant to do, and it reads as if the tap never happened. Keeping the tapped look with a "Not saved" sign and "Try again" says plainly what is true (AC-25).
- **A "Not saved" line and button added to the failed row's flow.** Simple to place, but the row would grow a few seconds after the tap and push every row below it down, just as the user taps further down the list. That is the layout shift rule 7 and AC-23 forbid. The chosen sign sits over the row inside its existing box, so it takes no layout space.
- **A `--danger` outline on the row plus one fixed "Not saved" notice above the tab bar** (an earlier revision of this ADR). It also took no layout space, but the row itself showed the failure by colour alone, and the words and "Try again" were away from the row. AC-25 says the row shows the sign, and the spec asks for states that differ by more than colour (AC-3, story 11). An ADR does not reword an approved acceptance criterion (P6).
- **An empty sign slot reserved in every row.** Nothing would be covered, but every row would carry a blank 44 px band, which makes the list much longer to scroll for a state that is rare.
- **Reusing `app.js` on `/grocery`.** One file would hold two unrelated behaviours and load on two pages. ADR 0005 asks for page-specific scripts.
- **Ticks keyed by `(user_id, week_start)`**, so they survive a reopen and re-confirm of the same week. A kept tick could then hide an amount that grew. Keying by confirmation needs no cleanup and matches ADR 0021's snapshots.
- **One "Save ticks" button for the whole list.** Ticks made before the save would be lost on a reload, and AC-22 says each tick is saved as it is made.
- **A model-chosen plate shape.** See Decision 3.
- **No JavaScript, reading AC-12 as "nothing loads in later".** Full-page posts keep the old page until the new one arrives, so nothing moves. But the page would show no placeholders, and AC-12 and rule 7 ask for them in so many words. An ADR does not reword an approved acceptance criterion (P6).
- **Placeholders without JavaScript** (redirect to an interim "generating" page that refreshes itself with `<meta http-equiv="refresh">`). It needs a background worker and a stored job state, for a moment a short script covers. The repeated reloads are also page loads the user did not ask for.

## Consequences
- Every page changes, so every feature-map entry's `actions` (the old "Home" links), several `reach` steps ("This week's options" on home, "Recipes" on the confirmed plan) and `tests/flows/home.json` are updated by the tasks that change them.
- The stylesheet test makes later styling stricter: a new colour, size or weight needs a token and, for text, a row in the contrast table.
- Grocery ticks are stored in `grocery_checks`, keyed to the confirmation, so a reopen and re-confirm clears them.
- With JavaScript on, a tick is instant and saved in the background. **A tick can look saved a moment before it is.** Until the reply comes back there is no sign. If the phone loses signal, the user sees "Not saved" only after the three attempts, about 4 s plus the time the requests take. A save that has not finished when the user leaves `/grocery` or closes the tab may be lost, with no sign. The tick then shows unchecked on the next load, so it is never shown as saved.
- With JavaScript off, each tick is a full page load, and the `#item-...` fragment keeps the user's place.
- While a row shows "Not saved", its sign covers the bottom of the row's text, so the amounts on that row may be hidden until it saves or the user taps "Try again".
- `/grocery` gains its first write route. The feature map's `grocery` entry lists `POST /grocery/items/{ingredient_id}`.
- The app gets its first two scripts, `app.js` on `/plan` and `grocery.js` on `/grocery`. Both are enhancements only: every flow works with them off (AC-9). The UI-rules test holds a page-to-file map, so any later script is a same-origin file on the page that needs it, added to the map in its own PR.
- The flow driver cannot hold a request, fail one, turn JavaScript off or open a second context. So AC-24 to AC-27 are proven by browser tests in `make e2e`, not by flows. Those tests wait for each save's response (`page.expect_response`) before they reload or open a second context, so they are the exact proof of persistence with JavaScript on. The flow driver also cannot wait for a request, so a flow that reloads after a background tick cannot be made race-free. The `grocery-saved` flow (#241) ticks two items before it reloads and then checks only the first, so the first save has the whole second tap to land. That makes a race unlikely, not impossible. #249 runs that flow 20 times before its PR and says so, and if it ever flakes the fix is in the flow's steps, never a skip.
- The sticky pick bar and fixed tab bar cover the bottom of the viewport. The reserved padding and a browser test of the last card (AC-5) guard it, but a real phone's browser chrome is still a manual check (`docs/mobile-checklist.md`).

## Constitution check
- P1 Local first: no external assets; icons are inline markup. The photos are ADR 0033.
- P2 Nutrition transparent: the strip and the bars show only values computed in code (`display_nutrition`, `view.summary`); nothing is invented (rule 19).
- P4 The user decides: no grocery list or week's recipes before confirmation. Only the tab links are newly allowed (Decision 6). Ticks can only be saved against a confirmed plan (Decision 7).
- P7 Tests first, never weakened: the three narrowed tests keep every assertion about content and gain one about the tab bar.
- P6 Spec before code: AC-12 and rule 7 are met as worded, with placeholders of the final size. No acceptance criterion is reinterpreted.
- P8 Simple over clever: no new dependency and no build step. Two small hand-written page scripts, `app.js` on `/plan` and `grocery.js` on `/grocery`, each a progressive enhancement as ADR 0005 allows. The background save reuses the form's route and adds only a `204` answer.
- P10 One user first: the one new table, `grocery_checks`, carries `user_id` on every row and every query filters on it, like other user-owned data. No accounts.
