# ADR 0037: Raise the e2e run budget to 400 screenshots and 60 MB
- Status: Proposed
- Date: 2026-12-30
- Amends: ADR 0030 (change 2, the run budget: "at most 200 screenshots and 30 MB of PNG bytes", the same numbers in its size and "same limits" statements, and the publisher validation bullet "at most 200 of them, and at most 30 MB in total")
- Builds on: ADR 0028 (the e2e job and evidence bundle), ADR 0029 (the walk)

## Context
Issue #280, part of the UI redesign epic #234. ADR 0030 caps one e2e run at 200 screenshots and 30 MB of PNG bytes, flows and the feature walk together. A full run of `main` now writes 197 screenshots and 23.6 MB, an average of 126 KB. Task #267 (PR #278) adds two flows and ten screenshots and passes the cap: the run is cut off with `cut off: screenshots reached after 30 flows`, and CI's `e2e` job fails although every flow passes. Every step takes a screenshot, and the developer rightly refuses to drop steps or edit existing flows to fit. Six UI tasks are still to build (#240, #245 to #249, #271), about 15 to 20 screenshots each.

## Decision
1. The run's limits become 400 screenshots and 60 MB (62,914,560 bytes) of PNG bytes, flows, `final-full.png` and the walk together. Raising only the count would stop at about 238 screenshots on the 30 MB limit, so both change, in the same ratio.
2. The reasoning for the numbers: the estimate for the remaining tasks is about 310 screenshots in all, so 400 leaves a margin of about a quarter and the cap should not need raising again for this epic. The byte limit keeps room for 400 at an average of 150 KB.
3. Unchanged: at most 1 MB per screenshot, the 10-minute run limit (a full run takes under two minutes), the name patterns, the cut-off behaviour and its message, and the rule that the publisher checks the same numbers as the runner.
4. The numbers live in `src/agentbrowser/evidence.py` (`MAX_SCREENSHOTS`, `MAX_TOTAL_BYTES`) and in the publisher's copy (`tests/e2e/publisher_rules.py`); `test_the_runner_limits_equal_the_publishers_copy` in `tests/unit/agentbrowser/test_screenshots.py` keeps the two equal. ADR 0030's statements of the limits now say 400 and 60 MB, and point here.

## Consequences
- Evidence for one pull request can be up to 60 MB on its `evidence/pr-<N>` branch (ADR 0030), published on the pull request and deleted 14 days after it closes. A typical run stays near 30 to 45 MB.
- A run costs a little more time and upload size; no flow or assertion changes.
- A future run over 400 is cut off exactly as before. Raising the cap again is a new ADR.

## Constitution check
- P7: no test is weakened. The tests that pin the numbers change to the new numbers, and the cut-off tests still exercise the limit through a monkeypatched small value.
- P8: two constants and their copies; no new mechanism.
- P1 (local first), P2 to P6, P9, P10: not touched.
