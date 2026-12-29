# ADR 0036: One self-hosted open-licence font (Bricolage Grotesque), served by the app
- Status: Proposed
- Date: 2026-12-29
- Amends: ADR 0005 (its "No external assets" decision: "no CDNs, web fonts, or third-party scripts")
- Builds on: ADR 0012 (Content-Security-Policy `default-src 'self'`), ADR 0032 (tokens, weights 400 and 700), ADR 0035 (UI rules parts 3 to 5)

## Context
Issue #234, story 25 and AC-35 (Part 5 rule 9, "change the default font and icons"): one distinctive self-hosted open-licence font, served by the app with no external request, a system-font fallback, a file-size budget and its licence in the repo. The owner decided on 2026-12-29 to self-host one font, accepted by merging an amendment of ADR 0005, and left the choice of font to the architect. The mockups use Bricolage Grotesque as a stand-in. The app today uses `system-ui`.

ADR 0005 forbids "web fonts". Its reasons were no third-party requests (P1, the CSP) and no build step; a font file served from the app's own `/static` breaks neither.

## Decision
1. **The font is Bricolage Grotesque**, by Mathieu Triay, under the SIL Open Font License 1.1 (the licence it is published under on Google Fonts and in its upstream repository). It is what the owner's mockups use, it has the two weights the app allows (400 and 700), and it is distinctive without hurting reading at 16 px.
2. **Files.** Two static WOFF2 files, Latin subset, one per weight, in `src/mealplanner/web/static/fonts/`: `bricolage-grotesque-400.woff2` and `bricolage-grotesque-700.woff2`, with the licence text as `OFL.txt` beside them and a `README.md` naming the upstream source, the version and each file's SHA-256. The files come from the upstream release or the Fontsource package of the same font (both carry the OFL text); the task records which. They are committed: a font is an app asset, not user data, and the OFL allows redistribution with the licence.
3. **Budget.** Each file is at most 40 KB and the two together at most 80 KB. A test fails above it. If the Latin subset of a weight does not fit, the task does not raise the budget; it uses the fallback font (Decision 6) or asks the owner.
4. **Serving.** `@font-face` in `app.css` (the only stylesheet) with `src: url("/static/fonts/....woff2") format("woff2")`, `font-weight` 400 and 700, and `font-display: swap`. `body` sets `font-family: "Bricolage Grotesque", system-ui, sans-serif`. StaticFiles serves the files with the `font/woff2` type, the same headers as every response, and the CSP needs no change because `font-src` falls back to `default-src 'self'`. No `<link rel="preload">` is needed; if one is added it points at `/static` only.
5. **Layout shift.** `font-display: swap` can move text once when the font arrives. The fallback stack is metric-close enough that the zero-layout-shift test of ADR 0032 Decision 8 is run after fonts load (`document.fonts.ready`), and the first-load swap is accepted (see Consequences).
6. **Fallback choice.** If Bricolage Grotesque cannot meet the licence check or the budget, the task uses **Atkinson Hyperlegible Next** (Braille Institute, SIL OFL 1.1) under the same rules, and says so in its PR. Any other font needs a new decision.
7. **Tests** (`tests/web/test_font.py`, offline):
   - the two files exist, start with the WOFF2 signature `wOF2`, and are within the budget;
   - `OFL.txt` exists and contains "SIL OPEN FONT LICENSE Version 1.1"; `README.md` lists each file's SHA-256 and they match;
   - `app.css` has exactly two `@font-face` rules, each with a `/static/fonts/` URL, `font-display: swap` and weight 400 or 700, and `body`'s `font-family` ends in a generic family;
   - `GET /static/fonts/<file>` is 200 with `font/woff2` and the security headers;
   - no page or stylesheet names any other host (the existing `test_no_external_urls` and the walk's `loopback_only` check still pass).
8. **ADR 0005 is amended in one line.** "No CDNs, web fonts, or third-party scripts" becomes "No CDNs or third-party scripts, and no font that is not served by the app itself (ADR 0036)". Its header gains "Amended by: ADR 0036".

## Alternatives considered
- **Keep `system-ui`.** No file and no swap, but it fails AC-35 and Part 5 rule 9.
- **A variable font with every axis.** One file, but several times the size of two static subsets for the two weights the app allows.
- **Inter, Roboto or another very common face.** Open-licence and small, but they are the default look the rule asks to change.
- **A web font from a CDN.** A third-party request, which P1 and ADR 0012 forbid.

## Consequences
- The first visit (and the first after a cache clear) may show the system font for a moment before swapping. Later visits are cached.
- The repo carries about 80 KB of binary font files and their licence.
- A developer run may be unable to download the files. Then the task stops and asks the owner to add the two files and their licence, rather than committing a font from anywhere else.

## Constitution check
- P1 Local first: the browser loads the font from the app's own address; no outbound call is added.
- P8 Simple over clever: no build step and no dependency; two static files and two `@font-face` rules.
- P7: the licence, budget and serving rules are tests.
- The other principles are not touched.
