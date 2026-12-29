# ADR 0034: A flow step may name the one HTTP error status it is written to provoke
- Status: Proposed
- Date: 2026-12-29
- Amends: ADR 0028 (two statements: "no skip, expected failure or retry exists", and a run "fails on a failed request, status 400 or more")
- Builds on: ADR 0028 (the flow format and the e2e gate), ADR 0010 (tests offline)

## Context
Issue #259, part of the UI redesign epic #234. The forms restyle (#243) has a flow, `profile-errors`, that submits an invalid profile form to show the restyled error summary. The app answers invalid input with HTTP 400 (pinned by `test_invalid_post_rejected_nothing_stored` and `test_invalid_edit_keeps_previous_profile`). ADR 0028 makes any response of 400 or more a failed run and says no expected-failure field exists, so the flow cannot pass. The developer rightly refused to loosen the gate from inside a task PR; the gate (`src/agentbrowser/`) is a protected path, so the change is an owner decision. Later flows will need the same thing (for example the grocery "Not saved" path in #249).

## Decision
1. A `goto`, `click` or `press` step may carry `"expect_status": N`, an integer from 400 to 599. It is rejected on every other step kind and outside that range.
2. During that step only, a response with exactly status N is not a failure, and the step fails with "expected a N response but none arrived" if no such response came.
3. Nothing else is relaxed: any other 4xx or 5xx on that step, the same status on any other step, a request that failed outright and any request to a host other than the app's loopback address still fail the run, and nothing is retried.
4. This is not a general expected-failure field. It excuses one named status on one named step and requires it to happen, so it cannot hide a regression: if the app stops rejecting the input, the step fails.
5. The flow format in `docs/agent-browser.md` documents the key. ADR 0028 is reworded in two places: its "no skip, expected failure or retry" rule becomes "no skip, retry or general expected-failure field; a `goto`, `click` or `press` step may name the single error status it is written to provoke (ADR 0034)", and its list of run failures excepts "the one status a step names with `expect_status`".

## Alternatives considered
- **Make the app answer invalid forms with 200.** Changes correct HTTP behaviour and two pinned tests, and the same limit returns for the next error flow.
- **Edit or drop the flow.** Hides the case the flow exists to show.
- **A flow-wide allow-list of statuses.** Wider than needed; a regression on another step would pass.

## Consequences
- Flows can show rejected input and failure handling; the gate stays strict everywhere else.
- Any flow that adds the key is reviewed for the status it excuses (the PR's evidence bundle shows the step).
- `src/agentbrowser/` changes, so the PR is `risk:high` and the owner merges it.

## Constitution check
- P7 (tests first, never weakened) is touched: the ADR 0028 rule against expected failures is labelled P7 (#142 FR-7), and this ADR narrows it. P7 still holds: only one named status on one `goto`, `click` or `press` step is excused, that step fails if the status never arrives, nothing is skipped or retried, and no existing test is changed or removed.
- P1 (local first) is respected: a request to any host other than the app's loopback address still fails the run whatever its status.
- The other principles are not touched; the change is to test tooling only.
