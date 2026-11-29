# Agent browser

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
- **`shows`**: a step may say `"shows": "AC-n"`. It must match `^AC-[0-9]+$` and be one of the flow's `proves` criteria; a steps file without `proves` may not use it. The step's screenshot is then `NN-<kind>--AC-n.png`; other steps write `NN-<kind>.png`. Walk entries write the same names under `walk/<feature>/`.
- **Text snapshot**: every step also writes `NN-<kind>.txt`: the page's visible text, a line `--- accessibility snapshot ---`, then the accessibility snapshot. The file is cut at 8 KB (`TEXT_SNAPSHOT_BYTES`) with a note.
- **Limits**, module constants in `src/agentbrowser/evidence.py` (not settings): `MAX_SCREENSHOT_BYTES` = 1,048,576 per PNG; `MAX_SCREENSHOTS` = 200 and `MAX_TOTAL_BYTES` = 31,457,280 (30 MB) per run, counted across flows, `final-full.png` and the walk; `RUN_SECONDS` = 600 (10 minutes). The name patterns are `NAME_PATTERN` and `SCREENSHOT_NAME_PATTERN`.
- **A screenshot over 1 MB** is not written. Its flow fails with `screenshot <path> is <n> bytes, over the 1 MB limit`, that step's `screenshot` in `summary.json` is `null`, and `oversized` lists `{"path", "bytes"}`. The run goes on with the next flow. A long page's `final-full.png` can hit this: use a shorter page or a smaller fixture.
- **A cut-off** happens when the time, screenshot or byte budget is reached. No further step or flow starts, a screenshot that would cross the limit is not written (its step's `screenshot` is `null`), the running app is stopped, and the run says `cut off: <limit> reached after <n> flows` (`summary.md`, stderr, and `cut_off` in `summary.json` as `{"limit": "time" | "screenshots" | "bytes", "after_flows": n}`). `n` counts the flows and walk features that started, including the one that was running. The exit status is non-zero and everything already written stays.
- **`summary.json` values**: flow, feature and step `status` are `passed` or `failed`; the phone checks are `no_horizontal_scroll`, `body_font_size`, `tap_targets`, `loopback_only` and `security_headers`; each flow and the run record their `viewport`.
