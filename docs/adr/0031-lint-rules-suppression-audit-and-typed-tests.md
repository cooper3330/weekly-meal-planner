# ADR 0031: Wider ruff rule set, audited suppressions, a complexity limit of 10, and `tests/` as a package tree under mypy strict
- Status: Proposed
- Date: 2026-11-29
- Amends: ADR 0010 (the lint rule set, mypy now covers `tests/`, and the test layout becomes a package tree)

## Context
Issue #201. ADR 0010 made `make check` the definition of green with ruff (`E, F, I, B, UP`) and mypy strict on `src/` only. Nothing audits the places where code opts out: `RUF100` is off, so stale `noqa` comments stay; there is no complexity limit; mypy does not look at `tests/`, and `mypy tests` cannot start because four `conftest.py` files share one module name.

The owner decided on 2026-11-28: enable `RUF100, PGH, SIM, C4, PIE, PT, C901, A, ISC, PERF`; keep `S, TRY, PLR, ARG, T20` off; complexity limit at ruff's default of 10; `tests/` strict under mypy; no custom private-name check. This ADR records how those decisions are carried out.

A trial run on `main` (2026-11-29) with the new families on top of the current config finds about 124 findings, among them 6 `RUF100` (unused suppressions), 13 `C901` and 47 `PT018`. Spec #201's FR-4 was written from an earlier trial and lists 11 functions over the limit; this later trial finds 13 (it adds `agentbrowser.driver.run_flow` and `tests/e2e/publisher_rules._summary_problems`), and `agentbrowser.runner.run` has grown from 28 to 30. The list of 13 in this ADR is the one the plan and its tasks use, and FR-4 is amended to match. `mypy` over `src` and `tests` in strict mode finds about 58 errors once the `conftest` clash is removed, plus the ones now hidden behind about 50 imports of sibling helper modules that mypy cannot resolve.

## Decision
**Ruff rule set (`pyproject.toml`)**
- `[tool.ruff.lint] select = ["E", "F", "I", "B", "UP", "RUF100", "PGH", "SIM", "C4", "PIE", "PT", "C901", "A", "ISC", "PERF"]`. Only `RUF100` is taken from `RUF`, not the whole family.
- `[tool.ruff.lint.mccabe] max-complexity = 10` is written out, although it is ruff's default, so the limit is visible and a change to it shows in a diff.
- Every finding is fixed in code when the family is turned on. A family is enabled in the same PR that clears its findings, so `make check` stays green after every PR.

**Suppressions**
- `RUF100` fails the check on a `noqa` that suppresses nothing, including a code for a rule that is not enabled (for example `# noqa: S608` while `S` is off).
- `PGH004` forbids a blanket `# noqa`; every inline suppression names its rule.
- mypy gets `enable_error_code = ["ignore-without-code"]`. A `# type: ignore` must name its error code, and `warn_unused_ignores` (part of `strict`) already fails on a stale one. This is the type-checking side of "every remaining inline suppression names its rule" (#201 AC-3).
- **Stale and misplaced suppressions go first (#201 FR-3).** All 11 `# noqa: E402` are in one file, `tests/unit/recipes/recipe_support.py`, whose imports sit in the middle of the module. They move to the top and the suppressions are deleted; no import there has to be late. When `RUF100` turns on, a `noqa` code for a rule that is not enabled (today `S608` and `BLE001`) is deleted too, and the `F811` pairs go with the fixtures move below. Whatever suppression still has to stay gets a reason (next bullet).
- An inline suppression that stays carries a reason after the code, for example `# noqa: E402 - imported late because ...`.
- Ignores for a whole path live in `[tool.ruff.lint.per-file-ignores]`, one comment per entry saying why. None are expected today. An entry added in the same PR that turns a family on is a net tightening, not a relaxation (ADR 0013).
- **Complexity exemptions are inline, per function.** A function that may stay over the limit gets `# noqa: C901 - <reason>` on its `def` line. A per-file ignore would also exempt every function written later in that file, which defeats the limit. `RUF100` removes the exemption once the function is simple enough. This is the one deliberate exception to "path-wide ignores live in `pyproject.toml`".

**The 13 functions over 10: all are split, none is exempted.** Each is either a long orchestration with clear phases (`agentbrowser.runner.run`, `bridge.app.create_bridge_app`, `bridge.supervisor.supervise`, `bridge.runner._pump`, `agentbrowser.driver._run_step`, `agentbrowser.driver.run_flow`) or a run of numbered checks (`grocery.info._parse_row`, `planning.checks.check_option`, `recipes.checks.check_recipe`, `feature_map._rules`, `feature_map.parse`, `bridge.supervisor._stop_all`, `tests/e2e/publisher_rules._summary_problems`). In both cases each phase or check becomes a named private helper and behavior does not change. Some fall under 10 once the `SIM105` and `PERF401` fixes land (`contextlib.suppress` and comprehensions remove branches), so complexity is measured again after those fixes.

**A test pins the configuration.** `tests/unit/test_lint_config.py` runs the project's ruff (`sys.executable -m ruff check --no-cache --output-format json --stdin-filename src/lint_sample.py -`) with the repository's own `pyproject.toml`, never with `--select` or `--isolated`, on one deliberately broken snippet per enabled family. It asserts that the expected code is reported, and for `RUF100` and `C901` also the line and the name. Each task that turns on a family adds its cases. It needs no network: ruff is a local binary from the dev dependencies.

**`tests/` is a package tree under mypy strict**
- Every directory under `tests/` that holds Python gets an `__init__.py`. `tests/unit/recipes/__init__.py` already exists and is the only one today, so that directory is already a package; the task that adds the missing files leaves it as it is and does not recreate it. The four `conftest.py` files then become distinct modules (`tests.e2e.conftest`, `tests.unit.bridge.conftest`, ...), which is the cause of today's "Duplicate module named conftest".
- Helper modules are imported by their package path (`from tests.unit.planning.slate_support import ...`), never by a bare sibling name that only resolves through pytest's `sys.path` insertion. With `tests/__init__.py` present, pytest's default `prepend` import mode puts the repository root on `sys.path`, so these imports work under pytest and mypy alike.
- Fixtures shared across test modules move into the nearest `conftest.py` instead of being imported from another test module. This removes the `# noqa: F401` and `# noqa: F811` pairs that such imports need today.
- `[tool.mypy] files = ["src", "tests"]`, `strict = true` for both, with no per-module relaxations for tests. `mypy_path` stays `src`.

## Alternatives considered
- **Enable all of `RUF`.** Its other rules are not part of the owner's decision; `RUF100` alone does the audit.
- **Exempt the long orchestration functions instead of splitting them.** The limit would then cover only new code, and the biggest functions (complexity 30, 19, 17) are where a reviewer most needs help. Splitting is mechanical, and the existing tests pin behavior.
- **Put each test directory on `mypy_path` instead of making `tests/` a package tree.** It mirrors pytest's `sys.path`, but `tests/unit/agentbrowser` and `tests/unit/bridge` would then shadow `src/agentbrowser` and `src/bridge`, and the `conftest` names still clash.
- **`--explicit-package-bases` or `namespace_packages` tricks.** They make mypy start but leave the bare sibling imports unresolved, which turns them into `Any` and hollows out strict checking of tests.
- **pytest's `importlib` import mode.** It removes the `sys.path` insertion, but bare sibling imports then fail under pytest too, so it needs the same import rewrite plus a mode change.
- **Exclude `tests/` from strict, or relax selected error codes for tests.** The owner decided `tests/` is strict.

## Consequences
- A stale or bare suppression, a function over complexity 10, or an untyped test fails `make check` with the rule code, file and line, so the developer agent fixes it in the same PR instead of leaving a reviewer note.
- The complexity work touches `src/bridge/` and `src/agentbrowser/`, so those PRs are `risk:high` and wait for the owner (ADR 0013). The plan keeps them separate from the low-risk work.
- mypy now checks about 200 files instead of about 120. Its cache keeps warm runs fast; a cold CI run takes a few seconds longer (#201 AC-7).
- New test helper modules must be imported by package path; a bare sibling import fails mypy.
- The reviewer checklist gains one line: a new `noqa`, `type: ignore` or per-file ignore needs a reason in the diff (#201 FR-7). Relaxing these settings stays `risk:high` through the reviewer (ADR 0013); the path classifier does not cover `pyproject.toml`.

## Constitution check
- P7 Tests first: the configuration test fails before each family is enabled and passes after; the gate gets stricter, no test is weakened, and splitting functions runs under the existing tests.
- P8 Simple over clever: no new dependency. ruff and mypy are already dev dependencies, and the configuration test calls the installed ruff.
- P1 Local first: everything runs offline.
- P2, P9: `check_option` and `check_recipe`, which enforce exclusions and nutrition bounds, are split without changing behavior; their adversarial tests stay as they are.
