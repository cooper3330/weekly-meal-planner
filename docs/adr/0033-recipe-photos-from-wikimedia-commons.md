# ADR 0033: Recipe photos are looked up on Wikimedia Commons at generation time, stored in the data directory and served by the app; this amends constitution principle 1
- Status: Proposed
- Date: 2026-12-27
- Amends: constitution P1 (wording below, applied by its own task) and the matching line in `CLAUDE.md`
- Builds on: ADR 0005 (no external assets in the page), ADR 0006 (SQLite, forward-only migrations, `user_id` on user rows), ADR 0008 (external calls behind an injectable boundary, faked in tests), ADR 0010 (tests offline), ADR 0012 (CSP `default-src 'self'`), ADR 0019 (slates and reroll), ADR 0032 (cards and the plate-tile fallback)

## Context
Issue #234 story 12 and its "Recipe photos" requirements: each option card shows a real photo of the dish. The photo is found automatically when the options are generated, and the plate tile is the fallback. The owner decided (comment on #234, 2026-12-27) three things:
- the app is for his personal use, so internet images may be used without a licence check;
- the app may call a photo source;
- he accepts the P1 amendment by merging it.

Today P1 says "The only outbound call is to the Claude API". The spec proposes Wikimedia Commons, a keyless source that permits automated requests and rate-limited the design work. AC-16 to AC-21 fix the behaviour:
- the photo comes from the app's own address;
- a failed, empty or slow lookup never fails generation;
- a reroll gets its own photo;
- photos sit under the data directory, at most 800 px wide, never in git;
- tests never touch the network;
- lookups are sequential, identify the app, and stop after the first failure in a run.

## Decision
1. **P1 is amended to name a second outbound call.** The task that applies it replaces P1 with exactly:

   > 1. **Local first.** The app runs on the user's machine. Data (preferences, history, plans) lives in local storage the user owns. The app makes two kinds of outbound call and no others: to the Claude API, and to Wikimedia Commons to find a photo of each generated dish (ADR 0033). A photo lookup sends only the dish name. The browser loads only what the app serves.

   `CLAUDE.md`'s line "No hosted backends; the only network call is to the Claude API." becomes "No hosted backends; the only network calls are to the Claude API and, for dish photos, Wikimedia Commons (ADR 0033)." No photo code merges before this wording does.
2. **The source and what is sent.**
   - **Request.** One search request per option to `https://commons.wikimedia.org/w/api.php` with:
     - `action=query&format=json&formatversion=2`
     - `generator=search&gsrnamespace=6&gsrlimit=5&gsrsearch=<dish name> filetype:bitmap`
     - `prop=imageinfo&iiprop=url|mime&iiurlwidth=1024`

     The dish name is the only user-derived value sent. Profile data, exclusions and identity are never sent.
   - **Pick.** The result with the lowest search `index` whose `mime` is `image/jpeg`, `image/png` or `image/webp` and whose `thumburl` is on `upload.wikimedia.org`. Then one download of that `thumburl`.
   - **Allowlist.** Only those two hosts, over `https`, are ever contacted. A redirect is followed only to an allowlisted host. Anything else counts as a failure.
   - **HTTP client.** The standard library's `urllib.request`. No HTTP dependency is added.
3. **Politeness (AC-21).**
   - Every request sends the User-Agent `weekly-meal-planner/0.1 (personal single-user app; https://github.com/cooper3330/weekly-meal-planner)`.
   - A process-wide lock means only one request is in flight at a time, even with two browser tabs.
   - The source waits at least **1 s** after the previous request ends before starting the next.
   - Each request has an **8 s** timeout.
   - The constants live in the photos module, not in settings.
4. **Image handling in code: Pillow is added (P8).**
   - The download is capped at 5 MB (read with a limit, not trusted from `Content-Length`).
   - The image is opened with Pillow, limited to the formats JPEG, PNG and WebP, under a pixel cap (`Image.MAX_IMAGE_PIXELS` = 40 million; a decompression-bomb warning is an error).
   - It is converted to RGB and downscaled to **at most 800 px wide**, keeping its aspect ratio and never upscaling. It is re-encoded as JPEG at quality 80, with no metadata.
   - Re-encoding guarantees AC-19's width whatever size Commons returns. It also means the browser only ever decodes bytes the app wrote.
   - Pillow is the boring, widely used choice. A hand-written header parser could check a width but could not downscale. This is the one new runtime dependency, recorded here as P8 asks.
5. **Boundary and fakes (AC-20, ADR 0008).**
   - `mealplanner/photos/source.py` defines a `PhotoSource` protocol with one method:
     - `find(dish_name: str) -> FoundPhoto | None`, which returns `FoundPhoto(data: bytes, url: str)` (the raw image bytes and the URL they came from), or `None` when the search had no usable result
     - it raises `PhotoLookupError` on any error, timeout, non-200 status, malformed JSON or host off the allowlist
   - `CommonsPhotoSource` implements it. Its opener, sleep and clock are injectable, so its tests feed it hand-written Commons-shaped JSON and image bytes through a fake opener.
   - `FakePhotoSource` (tests) is scripted per call: an image, `None`, or an exception.
   - `DemoPhotoSource` (demo mode) draws a flat-colour image per dish name with Pillow in memory.
   - No image file is committed anywhere. Test and demo images are generated in code.
6. **When lookups run (AC-16 to AC-18, AC-21).**
   - `attach_photos(conn, source, data_dir, user_id, options, *, clock, budget_s=60) -> PhotoRun` lives in `mealplanner/photos/fetch.py`. `options` is the `(option_id, dish name)` list.
   - The route calls it **after** `generate_slate` has saved the slate (`POST /plan/generate`), and after `reroll_option` succeeds, for the replacement only (`POST /plan/options/{id}/reroll`).
   - `generate_slate`, `fill_options`, `reroll_option` and the demo seed's planning calls stay photo-free. The planning tests and nutrition checks are untouched.
   - Options are looked up one at a time, in slate order.
   - The **first failure** (a `PhotoLookupError`) ends the run, and the remaining options are skipped.
   - An empty result, or bytes Pillow refuses, is "no photo" for that option, not a failure, and the run goes on. This follows the spec's own split: AC-17 lists "returns nothing, errors or times out" as separate outcomes, and the requirements name a "failed, slow or empty lookup". So AC-21's "stop after the first failure" applies to errors and timeouts, not to a search that found nothing.
   - No new lookup starts once **60 s** have passed in the run. The requirements say a "slow lookup never blocks ... generating options", and this cap is what bounds a run of many slow but successful answers. AC-16 ("a photo source that answers") holds: a source answering at its normal speed fills 16 options in about 35 to 50 s, inside the cap (see Consequences). Only a source that is slow on every request leaves later options on the tile, the same outcome AC-17 gives a timeout.
   - `attach_photos` never raises for a lookup, image or file error. It logs one warning line per run (counts and the error type, never the response body) to the app log and returns.
   - The redirect to `/plan` happens whatever it returns. An option without a photo shows the plate tile and is never retried later.
7. **Storage (AC-19, P10).**
   - Migration `0007_option_photos.sql`:

     ```sql
     CREATE TABLE option_photos (
         slate_option_id INTEGER PRIMARY KEY REFERENCES slate_options(id),
         user_id         INTEGER NOT NULL REFERENCES users(id),
         file_name       TEXT    NOT NULL,
         width           INTEGER NOT NULL CHECK (width BETWEEN 1 AND 800),
         height          INTEGER NOT NULL CHECK (height >= 1),
         source_url      TEXT    NOT NULL,
         fetched_at      TEXT    NOT NULL
     );
     ```

   - The file is `<data_dir>/photos/<user_id>/<option_id>.jpg`. It is written to a temporary name and renamed into place, and the row is inserted after the rename, so a row always has a whole file.
   - `data/` (the default data directory) is already in `.gitignore`.
   - A replaced option keeps its option row as history, as `slate_options` does.
   - **Pruning (owner's decision, #246).** Photos of picked options are kept for good, so past weeks' meals keep theirs. Once a week is over, the photos of that week's options that were not picked are deleted, and an option replaced by a reroll counts as not picked. Only the photo goes (the file and its `option_photos` row); the option row stays. A week is over from `week_start + 7 days` (a Monday-to-Sunday week), so the current and the upcoming week are never touched. `mealplanner/photos/prune.py` has `prune_unpicked_photos(conn, data_dir, user_id, *, today)`; `POST /plan/generate` runs it first, whether or not photo lookups are on. It deletes the file, then the row; a file that cannot be deleted keeps its row and is tried again next time; a missing file still loses its row; it never raises, so pruning cannot stop a generation. It deletes the files it names by user and option id, never a path read from the database.
8. **Serving (AC-16).**
   - `GET /photos/{option_id}` returns the file for the requesting user's own row as `image/jpeg`, with `Cache-Control: private, max-age=604800` and the usual security headers.
   - It returns 404 for an unknown id, another user's option, or a missing file.
   - It is not a `StaticFiles` mount of the data directory, so ownership is checked on every request.
   - The route goes in `tests/e2e/feature-map.json` under `internal` ("photo bytes for option cards, not a page").
   - The card and the recipe preview use `<img src="/photos/{id}" width=... height=... alt="Photo of {name}">` inside ADR 0032's fixed 8:5 box with `object-fit: cover`. The page never names a third-party address, and the CSP is unchanged.
9. **Switch and test safety.**
   - `MEALPLANNER_PHOTOS` (`on` or `off`; default `on`; any other value is a `ConfigError`) is read in `config.py` into `Settings.photos`. The dataclass default is `False`, so a test that builds `Settings` directly never gets a real source.
   - `create_app(..., photo_source=None)` uses the given source, else a `CommonsPhotoSource` when `settings.photos`, else no lookups.
   - `build_demo_app` passes `DemoPhotoSource`.
   - Wired mode's `wired_env` (`src/agentbrowser/lifecycle.py`) drops every `MEALPLANNER_*` variable already. It also sets `MEALPLANNER_PHOTOS=off` explicitly, so the real app in a wired flow never looks up photos.
   - A test asserts that `CommonsPhotoSource` is never constructed by the test app factories or by demo mode, mirroring `test_bridge_client_never_constructed`. The conftest offline guard stays the backstop.

## Alternatives considered
- **Look up photos in a background thread after redirecting.** Generation would return sooner, but it needs a worker, its own database connection and a page that fills in later. With JavaScript off that page would also need a reload. The spec says the photo is pulled "as part of generating".
- **Fetch at view time, or hot-link Commons URLs.** Hot-linking breaks ADR 0005 and the CSP and leaks every page view to a third party. Fetching at view time makes every page load wait on the network.
- **Trust Commons' thumbnail width and only check it.** No dependency, but if the thumbnailer rounds widths up to its standard sizes, every photo would fail the 800 px check. Re-encoding in code is the only way to guarantee AC-19.
- **Another source (Unsplash, Pexels, a search engine).** Those need an API key or forbid automated use. Commons is keyless and allows bots that identify themselves.
- **A model-written image query.** It would add a prompt and schema field for a small relevance gain. The dish name is a good query on its own.

## Consequences
- Generating a slate takes longer. With 16 options it is up to about 16 searches and 16 downloads with 1 s gaps, roughly 35 to 50 s, capped at 60 s. The page already says generating can take a minute. A reroll adds about 3 s.
- The async route handlers already call blocking code (the model call). The photo lookups block the event loop the same way, which is acceptable for one user.
- Some photos will be wrong or unappetising: search relevance is not checked. The owner judges real results. A rejected photo cannot be swapped in this feature (out of scope).
- Pillow joins `pyproject.toml` and `uv.lock`, so a security update to it is now ours to take.
- The data directory grows by about 16 x 50 to 150 KB per week, then shrinks when the week is over: only picked options keep their photo, so it grows by about the picks' share (for example 8 of 16) per week. Pruning runs when the next slate is generated, so a week with no later generation keeps its photos until then.
- The photos task is `risk:high`: it touches `config.py` and `src/agentbrowser/lifecycle.py`, both protected paths.

## Constitution check
- P1 Local first: amended by this ADR, with the owner's approval on #234. The browser still loads only the app's own address. The only new outbound traffic is the dish name to Commons.
- P2 Nutrition transparent: photos are decoration. No number comes from them.
- P5 Structured outputs: no model call is added. The Commons JSON is parsed defensively, and anything unexpected is "no photo" or a failure, never rendered.
- P7 Tests first and offline: the source is injected and faked; tests never reach the network.
- P8 Simple over clever: one dependency (Pillow), justified above. Lookups run inline, not in a worker.
- P9 Safe by default: unaffected. Exclusions are enforced before an option is saved, and photos are attached only to saved options.
- P10 One user first: rows carry `user_id`, files sit under `photos/<user_id>/`, and the route checks ownership.
