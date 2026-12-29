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
2. **Files and source.**
   - Two static WOFF2 files, Latin subset, one per weight, in `src/mealplanner/web/static/fonts/`: `bricolage-grotesque-400.woff2` and `bricolage-grotesque-700.woff2`.
   - The licence text sits beside them as `OFL.txt`, with a `README.md` naming the source, its version and each file's SHA-256.
   - **The source is the Fontsource package `@fontsource/bricolage-grotesque`**: its files `bricolage-grotesque-latin-400-normal.woff2` and `bricolage-grotesque-latin-700-normal.woff2`, renamed. Fontsource ships static per-weight Latin subsets of the Google Fonts build, so the app needs no subsetting tool and no build step (P8). The upstream project is `github.com/ateliertriay/bricolage` (the designer's repository, OFL 1.1), and Google Fonts lists it as `ofl/bricolagegrotesque`. The task takes `OFL.txt` from the package or upstream unchanged.
   - The files are committed: a font is an app asset, not user data, and the OFL allows redistribution with the licence.
   - **The licence and size check is open, and this ADR waits on the owner for it.** The owner's decision on #234 gives the check to the architect. The architecture runs for this ADR had no network access: `npm view`, `curl`, web fetch and web search were all refused. So the package version, the two files' byte sizes and the licence as published in the package could not be read, and nothing here is estimated. This ADR is not to be accepted (merged) until this bullet holds the figures. The owner either supplies them or allows a run with network access, which runs:
     - `npm view @fontsource/bricolage-grotesque version license`;
     - a download of `https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@<version>/files/bricolage-grotesque-latin-400-normal.woff2` and the same for `-700-normal`, then `wc -c` and `sha256sum` on each;
     - a check that the package's `LICENSE` is the SIL Open Font License 1.1.

     The figures then go here, as: version, each file's bytes against Decision 3's 40 KB, their total against 80 KB, and the licence. If either file is over budget, this ADR switches to Decision 6's fallback before merging, rather than leaving that to the task. The font task (#270) then downloads the same version, checks that the SHA-256s match the ones recorded here, and records them in `README.md`.
3. **Budget.** Each file is at most 40 KB and the two together at most 80 KB. A test fails above it. If the Latin subset of a weight does not fit, the task does not raise the budget; it uses the fallback font (Decision 6) or asks the owner.
4. **Serving.**
   - `@font-face` in `app.css` (the only stylesheet), one rule per weight: `src: url("/static/fonts/....woff2") format("woff2")`, `font-weight` 400 or 700, and **`font-display: optional`**.
   - `body` sets `font-family: "Bricolage Grotesque", system-ui, sans-serif`.
   - `base.html`'s `<head>` carries exactly two preload links, before the stylesheet: `<link rel="preload" href="/static/fonts/bricolage-grotesque-400.woff2" as="font" type="font/woff2" crossorigin>` and the same for 700. `crossorigin` is required even on the app's own origin, because fonts are fetched in CORS mode; without it the browser fetches each file twice.
   - StaticFiles serves the files with the `font/woff2` type and the same headers as every response. The CSP needs no change, because `font-src` falls back to `default-src 'self'`, and a preload of a same-origin file is allowed by it.
5. **No layout shift (rule 7, and ADR 0032 Decision 8's zero-shift test unchanged).**
   - With `font-display: optional`, the browser gives the font a short block period (about 100 ms). If the file has arrived by then, the page renders in it. If not, the page uses the fallback for its whole life and never swaps. So text never moves when a font arrives.
   - The preload starts both downloads as soon as the `<head>` is read. Chromium also holds the first render for a preloaded `optional` font up to that block period. The files come from the app's own server: the same machine, or the phone on home Wi-Fi. Two files of at most 80 KB together normally arrive well inside the block period, so the font shows on the first visit. Every later page and visit uses the cached files.
   - A cold, slow first load (a weak Wi-Fi signal) may show the system font for that one page. The files still finish loading into the cache, so the next page shows the font. This is rare for a local app, not the normal first visit, so the rule holds without an owner decision.
   - ADR 0032 Decision 8's browser test of zero cumulative layout shift is **not** changed and not amended: it does not wait for `document.fonts.ready`, and no first-load shift is accepted. `tests/e2e/test_page_frame.py` (ADR 0035 Decision 4) measures as written too.
6. **Fallback choice.** If Bricolage Grotesque cannot meet the licence check or the budget, the task uses **Atkinson Hyperlegible Next** (Braille Institute, SIL OFL 1.1) under the same rules, and says so in its PR. Any other font needs a new decision.
7. **Tests** (`tests/web/test_font.py`, offline):
   - the two files exist, start with the WOFF2 signature `wOF2`, and are within the budget;
   - `OFL.txt` exists and contains "SIL OPEN FONT LICENSE Version 1.1"; `README.md` lists each file's SHA-256 and they match;
   - `app.css` has exactly two `@font-face` rules, each with a `/static/fonts/` URL, `font-display: optional` and weight 400 or 700, and `body`'s `font-family` ends in a generic family;
   - every page in the `site` fixture carries exactly the two preload links of Decision 4, with `as="font"`, `type="font/woff2"`, `crossorigin` and a `/static/fonts/` path, and no other `rel="preload"`;
   - `GET /static/fonts/<file>` is 200 with `font/woff2` and the security headers;
   - in the browser (`tests/e2e/test_page_frame.py`): on a fresh context, after `load`, `document.fonts.check('16px "Bricolage Grotesque"')` is true and each font file was fetched once, from the app's own host. With the font files routed to `404`, the page renders in the fallback with no horizontal scroll at 360 px. ADR 0032's zero-shift test runs on the first, uncached load and still reports 0;
   - no page or stylesheet names any other host (the existing `test_no_external_urls` and the walk's `loopback_only` check still pass).
8. **ADR 0005 is amended in one line.** "No CDNs, web fonts, or third-party scripts" becomes "No CDNs or third-party scripts, and no font that is not served by the app itself (ADR 0036)". Its header gains "Amended by: ADR 0036".

## Alternatives considered
- **Keep `system-ui`.** No file and no swap, but it fails AC-35 and Part 5 rule 9.
- **A variable font with every axis.** One file, but several times the size of two static subsets for the two weights the app allows.
- **Inter, Roboto or another very common face.** Open-licence and small, but they are the default look the rule asks to change.
- **A web font from a CDN.** A third-party request, which P1 and ADR 0012 forbid.
- **`font-display: swap`, with the zero-shift test moved to after `document.fonts.ready`** (this ADR's first draft). It always shows the font, but text moves once on a first visit. That breaks rule 7, and moving the test would weaken it (P7).
- **`font-display: block`.** No swap either, but text stays invisible until the font arrives, for up to about 3 s on a slow link.
- **A metric-matched fallback (`size-adjust` and the `*-override` descriptors on a local `system-ui` face).** It shrinks the shift but does not remove it, and the overrides depend on which system font each device has.

## Consequences
- A rare cold, slow first load shows the system font for that one page; the next page shows the app font. Text never swaps in place.
- Every page's `<head>` carries two preload links, so both weights load even on a page that uses only one. Together they are within the 80 KB budget.
- The repo carries about 80 KB of binary font files and their licence.
- The ADR cannot be accepted until the owner supplies the version, the sizes and the licence check, or allows a run with network access (Decision 2).
- A developer run may also be unable to download the files. Then the task stops and asks the owner to add the two files and their licence, with the SHA-256s recorded here, rather than committing a font from anywhere else.

## Constitution check
- P1 Local first: the browser loads the font from the app's own address; no outbound call is added.
- P8 Simple over clever: no build step and no dependency; two static files and two `@font-face` rules.
- P7: the licence, budget and serving rules are tests. No existing test is changed: ADR 0032's zero-layout-shift test still measures the first load as written.
- P6: AC-35 is planned as worded (one self-hosted open-licence font, no external request, a system-font fallback, a budget, the licence in the repo, and ADR 0005 amended). The budget and licence are not verified for Bricolage Grotesque until Decision 2's figures are recorded, and that is the open question for the owner.
- The other principles are not touched.
