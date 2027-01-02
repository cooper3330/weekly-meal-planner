# Agent browser

How to start the app, drive it in a phone-sized browser, check it and reproduce a bug, without a Claude sign-in or network (ADR 0028). Everything here runs on loopback with fixture data. `make run` is never used for this.

## Install the browser

`make browser-install` downloads Chromium's headless shell (about 100 MB) through Playwright. Run it once per machine; it is not part of `make check`, which stays offline and browser-free.

## Start and stop the app

- `make app-up` starts a demo app on a free loopback port and prints its URL. `APP_NAME` (default `default`) names the instance, so several can run at once; `SCENARIO` (default `profile`) names the data it starts with.
- `make app-down APP_NAME=<name>` stops it.

Example: `make app-up APP_NAME=bug SCENARIO=confirmed_week`, then `make app-down APP_NAME=bug`. The instance's URL, port, pid, data directory and log are in `.agent-tmp/app/<name>.json`.

Scenarios are the files in `src/mealplanner/demo/scenarios/`: `empty` (nothing saved), `profile` (a saved profile), `confirmed_week` (a confirmed week) and `open_week` (a slate with two picks, not confirmed; a scenario's week may set `"confirm": false`) and `week_with_recipes` (a confirmed week whose three meals each have a stored recipe; a scenario's optional `"recipes"` key maps a planned dish name to its steps, which are checked and stored through the recipes package, and an unknown dish raises `DemoError`) and `past_week` (the `confirmed_week` data plus a confirmed past week, Mon 29 Dec 2025, with two picked meals and no feedback; a scenario's optional `"past_weeks"` list seeds earlier weeks as of their own Monday, before the current week, and their meals must differ from the current week's in name and ingredient set because of the "don't repeat" rule) and `rated_week` (`past_week` plus feedback on the past week: "Teriyaki chicken bowl" liked with a summarized note and two key points, "Lentil soup" disliked with a note that is `not_summarized`; a scenario's optional `"feedback"` list names a week, a planned meal, a rating and a note, and is stored through `save_feedback` with a fake model whose `"tags"` are the summary, or `null` for a model that is down; an unknown meal raises `DemoError`) and `learned_conflict` (`rated_week` with a third key point on the liked meal, `likes ingredient: peanuts`, while the profile excludes peanuts, so the learned page shows it under "Not used").

## Demo mode

`python -m mealplanner.demo` is the real app (`create_app`) with three things faked:

- **Canned model answers.** A `DemoLLMClient` answers from `src/mealplanner/demo/llm/<Model>.json`, by output model. It never runs out. Its answers go through the same schema validation and the same checks in code (nutrition computed from ingredients, exclusion filters) as real ones.
- **Fixture data.** The scenario is seeded into a fresh data directory. The only user is `demo-owner@example.test`, sent by the browser as the `Tailscale-User-Login` header; Host, cross-site and header checks stay on.
- **A fixed clock.** Monday 2026-01-05 12:00 UTC, so dates in the page never change.

No setting switches a real run into demo mode or back.

**The rule: a new page adds its scenario and canned answers.** A task that adds a page which needs saved state adds a scenario file, and one that calls the model adds the canned answers for its output model, in the same pull request. Otherwise the page cannot be reached or its flow cannot pass.

## The flow format

A flow is a JSON file. Flows that guard the app live in `tests/flows/<name>.json` (`<name>` is lower-case letters, digits and hyphens). Fields:

- `proves`: the issue and criteria the flow shows, required in `tests/flows/`.
- `mode`: `demo` (default) or `wired` (the real supervisor with a stub `claude`).
- `scenario`: the data to start with (default `profile`).
- `viewport`: `WIDTHxHEIGHT`, default `360x640`.
- `steps`: `goto` (a path), `click`, `fill`, `select`, `press` (a key), `expect_text`, `expect_no_text`, and `expect` (an element visible within 5 seconds). A step may add `"shows": "AC-n"`, one of the `proves` criteria, to mark the screenshot that shows it. A `goto`, `click` or `press` step may add `"expect_status": 400` (any 4xx or 5xx) when the step is written to get the app to reject a request, such as a form with invalid input. Only that step may see that status, and it fails if the status never arrives; every other 4xx or 5xx, on any step, still fails the flow.
- Scrolling keys such as `End` and `PageDown` animate for about 300 ms in Chromium, and a step's screenshot is taken right after the press, so it can catch the page mid-scroll (blank, or with the fixed bars out of place, depending on machine speed). To show the end of a page, scroll by focus instead: `Shift+Tab` from the top wraps to the last control, and focus scrolling is instant. A browser test (`tests/e2e`) can press `End` and wait for the scroll to finish before measuring.

There is no skip, retry or general expected-failure field; a flaky flow is a bug to fix.

Worked example, a flow that opens the options page from the home page and fills in the form:

```json
{
  "proves": [{"issue": 99, "criteria": ["AC-4"]}],
  "mode": "demo",
  "scenario": "profile",
  "viewport": "360x640",
  "steps": [
    {"goto": "/"},
    {"expect_text": "This week"},
    {"click": {"role": "link", "name": "Choose this week's meals"}},
    {"fill": {"label": "Lunches", "value": "2"}},
    {"expect_no_text": "Traceback", "shows": "AC-4"}
  ]
}
```

**Locator rules.** An element is found the way a person finds it, never by CSS or an id: `{"role": "link", "name": "Profile"}` (role and name, both needed), `{"label": "Lunches"}` (a form field by its label) or `{"text": "Generate"}` (by visible text). `fill` and `select` add a `"value"`. Copy names from the templates. When an element is not found, the failure lists the visible links and buttons by role and name.

## Drive the app: `make browse`

`make browse STEPS=<file>` runs a steps file (the same format; `proves` is optional) against the app from `make app-up` (`APP_NAME`), or against `URL=<loopback url>`. It writes the evidence bundle and prints its path (or set `OUT=<dir>`). Use it to look at a page or try a bug's steps.

## Run the checks: `make e2e`

`make e2e` runs every flow in `tests/flows/`, each against its own fresh demo app, then walks every page in the feature map (see "Feature map" below), then the browser tests in `tests/e2e/`. `make e2e FLOW=tests/flows/<name>.json` runs one flow; `make e2e FEATURE=<name>` walks one page. It needs `make browser-install`. Nothing is retried.

## Read the evidence

Every run writes a bundle to `.agent-tmp/e2e/<run-id>/` (the path is printed). Start with `summary.md`: one line per flow, `pass` or `FAIL`, the phone checks, and for a failure the step, what was expected, what happened and the line `Reproduce: make e2e FLOW=tests/flows/<name>.json`. Per flow, in `<flow>/`:

- `NN-<kind>.png`: a screenshot after every step (`NN-<kind>--AC-n.png` where the step says `shows`), and `final-full.png` of the whole page. Open the screenshot of the step before the failure and the failing one.
- `NN-<kind>.txt`: the page's visible text and accessibility snapshot after the step, for reading without an image.
- `trace.zip`: the Playwright trace. Open it with `uv run playwright show-trace <flow>/trace.zip` to step through DOM, network and console.
- `console.json`, `requests.json`, `checks.json`: browser console messages, every request (any non-loopback one fails the run) and the phone-check results per page.
- `summary.json`: the same as `summary.md` for programs.

## Phone checks

On every page of every run, at 360x640: no horizontal scroll, body text at least 16 px, tap targets at least 44 px (links inside running text are exempt), loopback-only requests, and the security headers. A failing check names the element and its size. Fix the page CSS, never the check. `docs/mobile-checklist.md` lists what stays manual.

## Reproduce first

For a reported UI bug, the failing flow comes before the fix, and it stays afterwards as the regression test.

1. Write a flow in `tests/flows/<name>.json` from the report's steps (`viewport` and `steps` paste in unchanged; add `proves` and the demo `scenario` the bug needs).
2. Run `make e2e FLOW=tests/flows/<name>.json`. A flow starts its own fresh demo app and stops it afterwards; nothing is retried.
3. Check that it fails for the reason in the report: the failure block names the step, what was expected and what happened, and the artifact directory. A flow that fails for another reason (a typo in a name, a wrong scenario) is not yet the reproduction; fix the flow.
4. Fix the bug.
5. Run `make e2e FLOW=tests/flows/<name>.json` again until it is green, then `make e2e` for every flow.
6. Keep the flow file in the pull request.

`make e2e` also runs the browser tests in `tests/e2e/` when no `FLOW` is given. A flow with `mode: wired` starts the real `python -m bridge.supervisor` (the bridge and the app, every Host, CSRF, identity and token check on) with `HOME` set to a temporary directory whose `.local/bin/claude` is the stub `agentbrowser.stub_cli`, which answers from the canned files in `src/mealplanner/demo/llm/`. The flow's `scenario` is seeded first, as in demo mode. The clock is the real one, so a wired flow asserts no dates. Nothing contacts the real Claude CLI; `make bridge-smoke` stays the owner's check.

## Feature map

`tests/e2e/feature-map.json` says where each page lives, how to reach it from the home page, what state it needs and what it shows once it rendered (ADR 0029). It holds fixture data only: labels of the pages, issue and criteria numbers, file paths.

The file has two keys.

- `internal`: routes that are not pages, each as `{"route": "GET /healthz", "why": "..."}`. Today: `GET /healthz` and `MOUNT /static`.
- `features`: one entry per page, with these fields (all required, unknown keys fail):
  - `name`: matches `^[a-z0-9][a-z0-9-]{0,63}$` (`NAME_PATTERN` in `src/agentbrowser/evidence.py`), unique. It names the entry's folder `walk/<name>/` in the evidence bundle. `load` fails naming the entry.
  - `routes`: `"METHOD /path"` strings as FastAPI's path template is written (`GET /profile/history/{version}`). At least one `GET` (the page). A form's `POST` belongs to the entry whose page submits it.
  - `scenario`: a demo scenario name (`src/mealplanner/demo/scenarios/`) seeded before the page is visited.
  - `reach`: steps from the home page. The first is `{"goto": "/"}`; no other `goto` is allowed, so a page is always reached by clicking through. Later steps are `click`, `fill`, `select` or `press`, using the real accessible names from the templates.
  - `landmarks`: what must be visible once the page is reached. A locator is `{"role": ..., "name": ...}`, `{"label": ...}` or `{"text": ...}`, never CSS.
  - `actions`: the controls the page offers, each `{"control": <locator>, "result": "prose"}`.
  - `implements`: `{"issue": N, "criteria": ["AC-n"]}`, the story and the criteria the page serves.
  - `flows`: names of files in `tests/flows/` that verify the page. Each must exist.
  - `sources`: the page's own template and route module. Each must exist. Never list a shared layout file (`base.html`, `app.css`).
  - `phone_notes`: free text, may be empty.

### The route rule

`tests/unit/test_feature_map.py` runs in `make check`, offline. It builds the real app with `create_app` and reads its routes: one `"METHOD path"` per method of each API route (HEAD ignored) and `"MOUNT path"` per mount. Any other kind of route fails the test. Each route must be in exactly one entry's `routes` or in `internal`; matching is by the template string. The test fails and names the route or entry when a route has no entry, when an entry lists a route the app does not have, or when a route is listed twice. It also checks the schema rules above.

### The walk

`make e2e` runs every flow, then walks every entry of the map from the home page (ADR 0029). Each entry becomes a demo-mode flow: its `scenario`, a 360x640 phone viewport, its `reach` steps, then one `expect` step per landmark. Every entry runs in its own fresh app, in name order, and nothing is retried. The console, failed and external requests and the phone checks apply as for any flow. A flow may use `{"expect": <locator>}` too: the element must be visible within 5 seconds.

After the reach steps the page's path must match one of the entry's `GET` routes (`{param}` matches one path segment). Otherwise the walk fails with `reached /profile, expected /profile/history`.

Run it:

- `make e2e`: all flows, then the whole walk, then the browser tests in `tests/e2e/`.
- `make e2e FEATURE=profile`: walk only that feature (no flows, no browser tests). An unknown name fails and lists the known ones.
- `make e2e FLOW=tests/flows/home.json`: one flow, no walk.

Read the result in the evidence bundle (`.agent-tmp/e2e/<run>/`, or the path the run prints):

- `summary.md`, "Walk" section: one line per feature, `pass` or `FAIL`, with its neighbours (its parent and children, worked out from the `reach` prefixes). A failed feature gets its own block below it.
- `summary.json`, `walk`: per feature `feature`, `status`, `neighbours`, `steps` (with screenshots) and `failures`.
- Screenshots, trace, `console.json` and `requests.json` are in `walk/<feature>/`.

A failure names the feature, the step number and kind, what was expected and what was seen, and ends with the command that reproduces it: `Reproduce: make e2e FEATURE=<name>`. When a `click`, `fill`, `select` or `expect` finds no element, the failure lists what the page offered instead: the visible links and buttons by role and name, at most 30 (in `summary.json` as `offered`). A renamed button therefore shows up as `step 2 (click) failed ... link: Your profile`, and the fix is in the entry's `reach` or `landmarks` (or in the page, if the rename was a mistake).

Fix a failing feature like any other failure: run its `Reproduce:` command, change the page or the entry, and run it again until it is green.

### Adding an entry

When a task adds or changes a page, in the same pull request:

1. Add the entry (and any `internal` route) to `tests/e2e/feature-map.json`.
2. Copy the link and button names from the template into `reach`, `landmarks` and `actions`.
3. Add the page's demo scenario data if it needs state, and list its flows once they exist.
4. Run `make check`; the test names whatever is missing.

## The evidence bundle and its limits

`make e2e` writes a bundle (`.agent-tmp/e2e/<run>/`) that CI uploads and that the evidence publisher posts on the pull request (ADR 0030). What the runner writes stays inside the publisher's rules.

- **Flow files**: `tests/flows/<name>.json`, where `<name>` matches `^[a-z0-9][a-z0-9-]{0,63}$` and is not `walk` (the walk's folder). `load` rejects any other file name, naming the file.
- **`shows`**: a step may say `"shows": "AC-n"`. It must match `^AC-[0-9]+[a-z]?$` (`AC-4` and `AC-4a` pass; `AC-4A` and `AC-4ab` do not) and be one of the flow's `proves` criteria; a steps file without `proves` may not use it. The step's screenshot is then `NN-<kind>--AC-n.png`; other steps write `NN-<kind>.png`. Walk entries write the same names under `walk/<feature>/`.
- **Text snapshot**: every step also writes `NN-<kind>.txt`: the page's visible text, a line `--- accessibility snapshot ---`, then the accessibility snapshot. The file is cut at 8 KB (`TEXT_SNAPSHOT_BYTES`) with a note.
- **Limits**, module constants in `src/agentbrowser/evidence.py` (not settings): `MAX_SCREENSHOT_BYTES` = 1,048,576 per PNG; `MAX_SCREENSHOTS` = 400 and `MAX_TOTAL_BYTES` = 62,914,560 (60 MB) per run, counted across flows, `final-full.png` and the walk; `RUN_SECONDS` = 600 (10 minutes). The name patterns are `NAME_PATTERN` and `SCREENSHOT_NAME_PATTERN`.
- **A screenshot over 1 MB** is not written. Its flow fails with `screenshot <path> is <n> bytes, over the 1 MB limit`, that step's `screenshot` in `summary.json` is `null`, and `oversized` lists `{"path", "bytes"}`. The run goes on with the next flow. A long page's `final-full.png` can hit this: use a shorter page or a smaller fixture.
- **A cut-off** happens when the time, screenshot or byte budget is reached. No further step or flow starts, a screenshot that would cross the limit is not written (its step's `screenshot` is `null`), the running app is stopped, and the run says `cut off: <limit> reached after <n> flows` (`summary.md`, stderr, and `cut_off` in `summary.json` as `{"limit": "time" | "screenshots" | "bytes", "after_flows": n}`). `n` counts the flows and walk features that started, including the one that was running. The exit status is non-zero and everything already written stays.
- **`summary.json` values**: flow, feature and step `status` are `passed` or `failed`; the phone checks are `no_horizontal_scroll`, `body_font_size`, `tap_targets`, `loopback_only` and `security_headers`; each flow and the run record their `viewport`.

## Bug reports and pull requests

- The bug report form (`.github/ISSUE_TEMPLATE/bug.yml`) asks for the page, the viewport and a `steps` field pre-filled with `{"viewport": "360x640", "steps": [{"goto": "/"}]}`. What the reporter pastes there saves unchanged as a steps file for `make browse`, and becomes the start of the reproducing flow (see "Reproduce first").
- The pull request template has a "User-visible behaviour" section: the flow files added or changed with the criteria each proves, and the result of your last `make e2e` run, or "no user-visible change".

## How the reviewer gets the evidence

The reviewer never runs the browser. CI's `e2e` job runs the flows, uploads the bundle as `e2e-evidence`, and a trusted job turns it into data for the review: the report `.agent-tmp/e2e-report.md` (the quoted `summary.md` plus the paths of the screenshots, kept under `.agent-tmp/e2e/`). The reviewer reads that report and opens the screenshots. A missing report says `unavailable` or `no runtime change` and never blocks a review. See `docs/workflow.md` for the details.

## What CI's `e2e` does

One job, `e2e` in `.github/workflows/ci.yml`, with no secrets and a read-only token. It first decides from the changed files whether a runtime path changed: a docs-only or process-only pull request passes in seconds without a browser. Otherwise it installs the browser (cached), runs `python -m agentbrowser e2e` (every flow and the walk, the same as `make e2e`) and the tests in `tests/e2e/`, and uploads the evidence even when the run fails. A failed `e2e` is handled like a failed `check`: the developer reruns the `Reproduce:` command from the log.

## What none of this can show

- **A real phone.** The browser is desktop Chromium with a phone-sized viewport: touch, the on-screen keyboard, real fonts and browser chrome are not tested. `docs/mobile-checklist.md` has the manual checks.
- **Other browsers.** Only Chromium's headless shell runs; Safari and Firefox may differ.
- **Real model output.** Demo and wired runs use canned answers, so they show that the page handles a valid answer, not what Claude really says. `make bridge-smoke` is the owner's check against the real CLI.
