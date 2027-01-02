#!/usr/bin/env bash
# Structural tests over .github/workflows/*.yml, using grep/awk only (no YAML dependency).
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1
FIX=tests/scripts/fixtures

# trigger_branches FILE TRIGGER: prints the `branches:` value under the trigger (empty if none).
trigger_branches() {
  awk -v t="$2" '
    $0 ~ "^  " t ":" { inb = 1; next }
    inb && /^  [^ ]/ { inb = 0 }
    inb && /^    branches:/ { sub(/^    branches:[ ]*/, ""); print; exit }
  ' "$1"
}
# unpinned_uses FILE: prints every `uses:` line not pinned to a 40-hex-character SHA.
unpinned_uses() {
  grep -E '^[[:space:]-]*uses:' "$1" | grep -Ev 'uses:[[:space:]]*[^@[:space:]]+@[0-9a-f]{40}([[:space:]]|$)' || true
}

echo "workflows: SHA-pin checker bites on a fixture using @v4"
if [ -n "$(unpinned_uses "$FIX/unpinned.yml")" ]; then ok "@v4 reported as a violation"; else bad "@v4 reported as a violation"; fi
echo "workflows: trigger checker bites on bad fixtures"
assert_eq "$(trigger_branches "$FIX/unpinned.yml" pull_request)" "" "pull_request without branches filter yields nothing"
assert_eq "$(trigger_branches "$FIX/wrong-branch.yml" pull_request)" "[develop]" "different branch is visible"

echo "workflows: every uses: in every workflow is pinned to a SHA"
for f in .github/workflows/*.yml; do
  [ -f "$f" ] || continue
  v=$(unpinned_uses "$f")
  if [ -z "$v" ]; then ok "$f pins its actions"; else bad "$f has unpinned actions: $v"; fi
done

# --- agent auth and kill-switch checks (ADR 0015; AC-8, AC-10 of #4) -------------------------
# A workflow "runs claude" when a non-comment line runs the claude CLI, or a script that launches it.
RUNS_CLAUDE_RE='(^|[[:space:]|&;(])claude[[:space:]]|scripts/(coordinator|review)\.sh|agent-guard\.sh[[:space:]]+run'

# workflow_violations FILE: prints one line per violation (nothing when the workflow is fine).
#  - file level: a workflow that runs claude passes CLAUDE_CODE_OAUTH_TOKEN from the secret; no
#    workflow sets ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / DISABLE_TELEMETRY or uses --bare.
#  - job level: a job that runs claude or enables auto-merge (gh pr merge without --disable-auto)
#    has a job-level if: containing vars.AGENTS_PAUSED != 'true'.
workflow_violations() {
  local f="$1" body
  body=$(grep -Ev '^[[:space:]]*#' "$f")
  if grep -Eq "$RUNS_CLAUDE_RE" <<<"$body" \
     && ! grep -Eq 'CLAUDE_CODE_OAUTH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.CLAUDE_CODE_OAUTH_TOKEN[[:space:]]*\}\}' <<<"$body"; then
    echo "runs claude without CLAUDE_CODE_OAUTH_TOKEN from secrets.CLAUDE_CODE_OAUTH_TOKEN"
  fi
  grep -Eq 'ANTHROPIC_API_KEY' <<<"$body" && echo "sets ANTHROPIC_API_KEY"
  grep -Eq 'ANTHROPIC_AUTH_TOKEN' <<<"$body" && echo "sets ANTHROPIC_AUTH_TOKEN"
  grep -Eq -- '--bare' <<<"$body" && echo "uses --bare"
  grep -Eq 'DISABLE_TELEMETRY' <<<"$body" && echo "sets DISABLE_TELEMETRY"
  # A workflow that runs claude must not leave the read-only checkout token in git's config: git would
  # push with it instead of the App token (#66).
  if grep -Eq "$RUNS_CLAUDE_RE" <<<"$body"; then
    awk '
      function flush() { if (co && !ok) print "checkout leaves persist-credentials at its default (set persist-credentials: false)"; co = 0; ok = 0 }
      /^[[:space:]]*#/ { next }
      /^[[:space:]]*-[[:space:]]/ { flush() }
      /uses:[[:space:]]*actions\/checkout@/ { co = 1 }
      /persist-credentials:[[:space:]]*false/ { ok = 1 }
      END { flush() }
    ' "$f"
  fi
  # The daily cap is a repository variable (ADR 0015); the guard reads it from its environment, so the step
  # that runs the preflight must pass it (#71). Without it the guard silently uses its default of 12.
  awk '
    function flush() { if (pre && !cap) print "runs the preflight without passing vars.AGENT_DAILY_RUNS in that step"; pre = 0; cap = 0 }
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*-[[:space:]]/ { flush() }
    /agent-guard\.sh[[:space:]]+preflight/ { pre = 1 }
    /AGENT_DAILY_RUNS:[[:space:]]*\$\{\{[[:space:]]*vars\.AGENT_DAILY_RUNS[[:space:]]*\}\}/ { cap = 1 }
    END { flush() }
  ' "$f"
  awk -v runs_re="$RUNS_CLAUDE_RE" '
    function flush() {
      if (job != "" && (runs || merges) && !paused)
        print "job " job " runs claude or enables auto-merge without an AGENTS_PAUSED job-level if"
    }
    /^[[:space:]]*#/ { next }
    /^jobs:/ { injobs = 1; next }
    injobs && /^[^ ]/ { flush(); job = ""; injobs = 0 }
    injobs && /^  [A-Za-z0-9_-]+:[[:space:]]*$/ {
      flush(); job = $1; sub(/:$/, "", job); runs = 0; merges = 0; paused = 0; inif = 0; next
    }
    job == "" { next }
    /^    if:/ { inif = 1; ifbody = $0 }
    inif && /^    [^ ]/ && !/^    if:/ { inif = 0 }
    inif && /^      / { ifbody = ifbody " " $0 }
    inif && ifbody ~ /vars\.AGENTS_PAUSED[[:space:]]*!=[[:space:]]*.true./ { paused = 1 }
    $0 ~ runs_re { runs = 1 }
    /gh pr merge/ && !/--disable-auto/ { merges = 1 }
    END { flush() }
  ' "$f"
}

echo "workflows: the auth and kill-switch checker passes a good fixture"
v=$(workflow_violations "$FIX/workflows/good.yml")
if [ -z "$v" ]; then ok "good.yml has no violations"; else bad "good.yml has no violations: $v"; fi
v=$(workflow_violations "$FIX/workflows/ok-disable-auto-only.yml")
if [ -z "$v" ]; then ok "a job that only runs gh pr merge --disable-auto is exempt"; else bad "disable-auto-only job is exempt: $v"; fi

echo "workflows: the auth and kill-switch checker bites on bad fixtures"
for pair in "bad-api-key:ANTHROPIC_API_KEY" "bad-auth-token:ANTHROPIC_AUTH_TOKEN" "bad-bare:--bare" \
            "bad-telemetry:DISABLE_TELEMETRY" "bad-no-oauth:CLAUDE_CODE_OAUTH_TOKEN" \
            "bad-no-paused:AGENTS_PAUSED" "bad-merge-no-paused:AGENTS_PAUSED" "bad-persist-credentials:persist-credentials" \
            "bad-no-cap-var:AGENT_DAILY_RUNS" "bad-cap-var-other-step:AGENT_DAILY_RUNS"; do
  name="${pair%%:*}"; want="${pair#*:}"
  v=$(workflow_violations "$FIX/workflows/$name.yml")
  if grep -q -- "$want" <<<"$v"; then ok "$name is reported ($want)"; else bad "$name is reported ($want); got: $v"; fi
done

echo "workflows: every real workflow passes the auth and kill-switch checks"
checked=0
claude_files=0
for f in .github/workflows/*.yml; do
  [ -f "$f" ] || continue
  checked=$((checked + 1))
  if grep -Ev '^[[:space:]]*#' "$f" | grep -Eq "$RUNS_CLAUDE_RE"; then claude_files=$((claude_files + 1)); fi
  v=$(workflow_violations "$f")
  if [ -z "$v" ]; then ok "$f passes"; else bad "$f violates: $v"; fi
done
echo "  checked $checked workflows, $claude_files of them run claude"
if [ "$checked" -ge 1 ]; then ok "the checker saw $checked workflows"; else bad "the checker saw at least one workflow"; fi

# --- git pushes as the GitHub App, not as the read-only checkout token (#66, ADR 0014) ---------
for f in .github/workflows/coordinator.yml .github/workflows/review.yml .github/workflows/revise.yml; do
  assert_grep "$f" 'persist-credentials:[[:space:]]*false' "$f: checkout does not persist the workflow token"
done
CO_=.github/workflows/coordinator.yml
assert_grep "docs/workflow.md" 'agent:permission' "workflow.md documents the comment a revision leaves when the App cannot push (#78)"
assert_grep "docs/workflow.md" 'Contents: Read & write' "workflow.md lists the App's Contents permission"
assert_grep "docs/workflow.md" 'Pull requests: Read & write' "workflow.md lists the App's pull request permission"
# revise.yml pushes the PR branch, so it needs git to act as the App too (#39).
assert_grep ".github/workflows/revise.yml" 'gh auth setup-git' "revise.yml: git authenticates through gh auth setup-git"
assert_grep "$CO_" 'gh auth setup-git' "coordinator.yml: git authenticates through gh auth setup-git"
mint=$(grep -n 'create-github-app-token' "$CO_" | head -1 | cut -d: -f1)
setup=$(grep -n 'gh auth setup-git' "$CO_" | head -1 | cut -d: -f1)
run=$(grep -n 'run: scripts/coordinator.sh' "$CO_" | head -1 | cut -d: -f1)
if [ -n "$mint" ] && [ -n "$setup" ] && [ -n "$run" ] && [ "$mint" -lt "$setup" ] && [ "$setup" -lt "$run" ]; then ok "setup-git runs after the App token is minted and before the coordinator"; else bad "setup-git runs after the App token is minted and before the coordinator (mint=$mint setup=$setup run=$run)"; fi
step=$(awk '/- name:/ { name = $0 } /gh auth setup-git/ { print name; exit }' "$CO_")
if sed -n "/$(printf '%s' "$step" | sed 's/[][\.*^$/]/\\&/g')/,/gh auth setup-git/p" "$CO_" | grep -Eq 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.app\.outputs\.token'; then ok "that step's GH_TOKEN is the App token"; else bad "that step's GH_TOKEN is the App token"; fi

# --- the agents' workflows can run uv, so a developer agent can run make check on a Python task (#89) ----
# uv_violations FILE: a workflow that runs scripts/coordinator.sh (an agent may run) must install uv and Python
# 3.12 with the same pinned setup-uv as ci.yml, before the step that runs the coordinator.
uv_violations() {
  local f="$1" want sha runl uvl
  want=$(grep -h 'astral-sh/setup-uv@' .github/workflows/ci.yml | head -1 | sed -E 's/.*setup-uv@([0-9a-f]{40}).*/\1/')
  grep -Eq 'scripts/coordinator\.sh' "$f" || return 0
  uvl=$(grep -n 'astral-sh/setup-uv@' "$f" | head -1 | cut -d: -f1)
  runl=$(grep -n 'run: scripts/coordinator\.sh' "$f" | head -1 | cut -d: -f1)
  if [ -z "$uvl" ]; then echo "does not install uv before it runs an agent"; return 0; fi
  sha=$(sed -n "${uvl}p" "$f" | sed -E 's/.*setup-uv@([0-9a-f]{40}).*/\1/')
  [ "$sha" = "$want" ] || echo "setup-uv is not the pin ci.yml uses"
  sed -n "$uvl,$((uvl + 3))p" "$f" | grep -Eq 'python-version:[[:space:]]*"?3\.12"?' || echo "setup-uv does not select Python 3.12"
  # An agent job installs uv but never runs it before the job ends, so the action's default cache has nothing to
  # save and its post step fails the whole run ("Cache path ... does not exist on disk"). Turn the cache off.
  sed -n "$uvl,$((uvl + 4))p" "$f" | grep -Eq 'enable-cache:[[:space:]]*"?false"?' || echo "setup-uv leaves its cache on (its post step then fails the run)"
  if [ -n "$runl" ] && [ "$uvl" -gt "$runl" ]; then echo "uv is installed after the coordinator runs"; fi
}
echo "workflows: the uv checker bites on a fixture that runs an agent without uv"
if [ -n "$(uv_violations "$FIX/workflows/no-uv.yml")" ]; then ok "reported as a violation"; else bad "reported as a violation"; fi
echo "workflows: the uv checker bites on a fixture that leaves the setup-uv cache on"
if [ -n "$(uv_violations "$FIX/workflows/uv-cache-on.yml")" ]; then ok "reported as a violation"; else bad "reported as a violation"; fi
echo "workflows: every workflow that can run an agent installs uv (#89)"
for f in .github/workflows/*.yml; do
  v=$(uv_violations "$f")
  if [ -z "$v" ]; then ok "$f: ok"; else bad "$f: $v"; fi
done

# --- the developer's workflows provide the browser for the agent-browser commands (#105, ADR 0028) ----
# browser_violations FILE: a workflow that runs scripts/coordinator.sh must, before that step, restore
# ~/.cache/ms-playwright with a SHA-pinned actions/cache keyed on uv.lock, run uv sync, and run make browser-install.
browser_violations() {
  local f="$1" runl cachel syncl instl
  grep -Eq 'scripts/coordinator\.sh' "$f" || return 0
  runl=$(grep -n 'run: scripts/coordinator\.sh' "$f" | head -1 | cut -d: -f1)
  cachel=$(grep -n 'actions/cache@' "$f" | head -1 | cut -d: -f1)
  syncl=$(grep -nE 'run:[[:space:]]+uv sync[[:space:]]*$' "$f" | head -1 | cut -d: -f1)
  instl=$(grep -nE 'run:[[:space:]]+make browser-install[[:space:]]*$' "$f" | head -1 | cut -d: -f1)
  if [ -z "$cachel" ]; then echo "has no actions/cache step for the browser"; else
    grep -Eq 'actions/cache@[0-9a-f]{40}( |$)' "$f" || echo "actions/cache is not pinned to a commit SHA"
    sed -n "$cachel,$((cachel + 4))p" "$f" | grep -Eq '~/\.cache/ms-playwright' || echo "the cache does not cover ~/.cache/ms-playwright"
    sed -n "$cachel,$((cachel + 4))p" "$f" | grep -Fq "hashFiles('uv.lock')" || echo "the cache key does not use hashFiles('uv.lock')"
    if [ -n "$runl" ] && [ "$cachel" -gt "$runl" ]; then echo "the browser cache is restored after the coordinator runs"; fi
  fi
  if [ -z "$syncl" ]; then echo "does not run uv sync before the coordinator"; elif [ -n "$runl" ] && [ "$syncl" -gt "$runl" ]; then echo "uv sync runs after the coordinator"; fi
  if [ -z "$instl" ]; then echo "does not run make browser-install"; elif [ -n "$runl" ] && [ "$instl" -gt "$runl" ]; then echo "make browser-install runs after the coordinator"; fi
}
for fx in no-browser browser-after-coordinator browser-cache-unpinned; do
  echo "workflows: the browser checker bites on $fx.yml"
  if [ -n "$(browser_violations "$FIX/workflows/$fx.yml")" ]; then ok "reported as a violation"; else bad "reported as a violation"; fi
done
echo "workflows: every workflow that can run the developer installs the browser (#105)"
for f in .github/workflows/*.yml; do
  v=$(browser_violations "$f")
  if [ -z "$v" ]; then ok "$f: ok"; else bad "$f: $v"; fi
done
echo "workflows: review.yml and ci.yml's check job do not install the browser here (#105, #143)"
assert_no_grep .github/workflows/review.yml 'browser-install|ms-playwright' "review.yml has no browser steps"
# ci.yml's `e2e` job (#143) is the one place besides the developer workflows that installs the browser.
assert_no_grep <(awk '/^  check:/ { on = 1; print; next } on && /^  [A-Za-z0-9_-]+:/ { exit } on { print }' .github/workflows/ci.yml) 'browser-install|ms-playwright' "ci.yml's check job has no browser steps"

CI=.github/workflows/ci.yml
echo "workflows: ci.yml"
if [ -f "$CI" ]; then ok "ci.yml exists"; else bad "ci.yml exists"; finish; exit; fi
assert_grep "$CI" '^  check:' "has a job with id check"
assert_eq "$(trigger_branches "$CI" pull_request)" "[main]" "pull_request restricted to main"
assert_eq "$(trigger_branches "$CI" push)" "[main]" "push restricted to main"
assert_grep "$CI" '^[[:space:]]+run:[[:space:]]+make check[[:space:]]*$' "runs make check"
assert_no_grep "$CI" 'secrets\.' "no secrets reference"
assert_grep "$CI" '^permissions:' "declares permissions"
assert_grep "$CI" '^  contents:[[:space:]]+read' "contents: read"
assert_no_grep "$CI" ':[[:space:]]+write' "no write permission"
assert_grep "$CI" 'timeout-minutes:[[:space:]]+10' "sets timeout-minutes"
assert_grep "$CI" 'uses:[[:space:]]+astral-sh/setup-uv@' "installs uv with setup-uv"
assert_grep "$CI" 'python-version:[[:space:]]+"?3\.12"?' "uses Python 3.12"

# --- the e2e job in ci.yml (#143, ADR 0028) ----------------------------------------------------------
# e2e_violations FILE: the `e2e` job holds no secret and no write permission, always reports (no workflow
# `paths:` filter, scope decided inside the job), has a timeout, pins its actions, uploads its evidence with
# `if: always()`, and calls the protected module directly, never through the unprotected Makefile.
e2e_violations() {
  local f="$1" job
  job=$(awk '/^  e2e:/ { on = 1; print; next } on && /^  [A-Za-z0-9_-]+:/ { exit } on { print }' "$f")
  if [ -z "$job" ]; then echo "has no e2e job"; return; fi
  grep -Eq '^    timeout-minutes:[[:space:]]+15[[:space:]]*$' <<<"$job" || echo "e2e has no timeout-minutes: 15"
  grep -q 'secrets\.' <<<"$job" && echo "e2e references a secret"
  grep -Eq ':[[:space:]]+write' <<<"$job" && echo "e2e has a write permission"
  grep -q 'pull_request_target' "$f" && echo "ci.yml uses pull_request_target"
  grep -Eq '^[[:space:]]+paths(-ignore)?:' "$f" && echo "ci.yml has a paths: filter, so a required e2e check could hang"
  grep -E '^[[:space:]]+(-[[:space:]]+)?uses:' <<<"$job" | grep -Evq '@[0-9a-f]{40}( |$)' && echo "e2e uses an action that is not pinned to a SHA"
  grep -q 'persist-credentials: false' <<<"$job" || echo "e2e checkout keeps credentials"
  grep -Eq 'fetch-depth:[[:space:]]+0' <<<"$job" || echo "e2e checkout is not full depth (the scope diff needs the base)"
  grep -Eq 'python -m agentbrowser scope' <<<"$job" || echo "e2e does not call python -m agentbrowser scope"
  grep -Eq 'python -m agentbrowser e2e' <<<"$job" || echo "e2e does not call python -m agentbrowser e2e"
  grep -Eq '(^|[^a-z])make e2e' <<<"$job" && echo "e2e runs make e2e (the Makefile is not protected)"
  grep -Eq 'run:[[:space:]]+make browser-install' <<<"$job" || echo "e2e does not run make browser-install"
  grep -Eq '~/\.cache/ms-playwright' <<<"$job" || echo "e2e does not cache ~/.cache/ms-playwright"
  grep -Eq 'AGENTBROWSER_HEAD_SHA:' <<<"$job" || echo "e2e does not pass the head commit"
  awk '/uses: actions\/upload-artifact@/ { u = 1 } u && /if: always\(\)/ { f = 1 } END { exit !f }' <<<"$job" || echo "the upload step has no if: always()"
  grep -Eq 'retention-days:[[:space:]]+14' <<<"$job" || echo "the upload has no retention-days: 14"
  grep -Eq 'if-no-files-found:[[:space:]]+ignore' <<<"$job" || echo "the upload does not ignore a missing bundle"
  grep -Eq 'name:[[:space:]]+e2e-evidence' <<<"$job" || echo "the artifact is not named e2e-evidence"
}
echo "workflows: ci.yml's e2e job"
assert_grep "$CI" '^  e2e:' "has a job with id e2e"
assert_grep "$CI" '^  check:' "and still has check"
assert_eq "$(e2e_violations "$CI")" "" "the e2e job meets every rule"
E2E_FX=$(mktemp -d)
sed 's/^    timeout-minutes: 15$//' "$CI" > "$E2E_FX/no-timeout.yml"
sed 's/^  pull_request:$/  pull_request:\n    paths: ["src\/**"]/' "$CI" > "$E2E_FX/paths.yml"
sed 's/python -m agentbrowser e2e/make e2e/' "$CI" > "$E2E_FX/make-e2e.yml"
{ cat "$CI"; printf '      - run: echo "${{ secrets.TOKEN }}"\n'; } > "$E2E_FX/secret.yml"
{ cat "$CI"; printf '      - uses: actions/checkout@v4\n'; } > "$E2E_FX/unpinned.yml"
sed 's/^    permissions:$/    permissions:\n      contents: write/;s/^permissions:$/permissions:\n  pull-requests: write/' "$CI" > "$E2E_FX/write.yml"
sed 's/if: always()/if: success()/' "$CI" > "$E2E_FX/no-always.yml"
# Each mutated copy must be reported for its own reason (not just "has no e2e job").
for pair in "no-timeout:no timeout-minutes" "paths:paths: filter" "make-e2e:runs make e2e" "secret:references a secret" \
            "unpinned:not pinned" "no-always:no if: always()"; do
  fx=${pair%%:*}; want=${pair#*:}
  if e2e_violations "$E2E_FX/$fx.yml" | grep -qF -- "$want"; then ok "the e2e checker reports '$want' for a workflow with: $fx"; else bad "the e2e checker reports '$want' for a workflow with: $fx"; fi
done
assert_grep .github/workflows/ci-fix.yml 'workflows:[[:space:]]*\[CI\]' "ci-fix.yml still triggers on a failed CI run, so it sees e2e with no trigger change"
assert_grep "$CI" 'scope' "the scope step is in the job"
assert_grep "$CI" 'git diff --name-only' "and lists the files changed against the base"
assert_grep "$CI" "steps\.scope\.outputs\.run == 'true'|run == 'true'" "the later steps run only when the scope says so"
assert_grep "$CI" 'e2e: no runtime change, skipped|github\.event_name' "and a push to main always runs"

# --- the visual review probe (#172, ADR 0030) ------------------------------------------------------
VP=.github/workflows/visual-review-probe.yml
echo "workflows: visual-review-probe.yml"
if [ -f "$VP" ]; then ok "visual-review-probe.yml exists"; else bad "visual-review-probe.yml exists"; fi
assert_grep "$VP" '^  workflow_dispatch:' "is started by workflow_dispatch"
for other in pull_request pull_request_target push schedule issue_comment workflow_run; do
  if grep -Eq "^  $other:" "$VP"; then bad "is not started by $other"; else ok "is not started by $other"; fi
done
assert_grep "$VP" '^permissions:' "declares permissions"
assert_grep "$VP" '^  contents:[[:space:]]+read' "contents: read"
assert_no_grep "$VP" ':[[:space:]]+write' "no write permission"
assert_grep "$VP" '^    timeout-minutes:[[:space:]]+20' "timeout-minutes: 20"
if grep -E '^[[:space:]]+(-[[:space:]]+)?uses:' "$VP" | grep -Evq '@[0-9a-f]{40}( |$)'; then bad "every action is pinned to a SHA"; else ok "every action is pinned to a SHA"; fi
assert_grep "$VP" 'persist-credentials: false' "the checkout keeps no credentials"
assert_grep "$VP" 'ref:[[:space:]]+\$\{\{[[:space:]]*github\.event\.repository\.default_branch' "checks out the default branch"
assert_no_grep "$VP" 'github\.event\.pull_request|github\.head_ref' "never the PR's code"
assert_grep "$VP" "vars\\.AGENTS_PAUSED != 'true'" "honours the AGENTS_PAUSED kill switch"
assert_grep "$VP" 'CLAUDE_CODE_OAUTH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.CLAUDE_CODE_OAUTH_TOKEN' "uses the OAuth token secret"
assert_no_grep "$VP" 'ANTHROPIC_' "sets no ANTHROPIC_* variable"
rv_pin=$(grep -o 'claude-code@[0-9.]*' .github/workflows/review.yml | head -1)
if [ -n "$rv_pin" ] && grep -q "$rv_pin" "$VP"; then ok "installs the same pinned CLI as review.yml ($rv_pin)"; else bad "installs the same pinned CLI as review.yml ($rv_pin)"; fi
assert_grep "$VP" 'scripts/agent-guard\.sh preflight' "runs the guard's preflight"
assert_grep "$VP" 'run: make browser-install' "installs the browser"
assert_grep "$VP" '~/\.cache/ms-playwright' "with the ADR 0028 cache"
assert_grep "$VP" 'bash scripts/visual-review-probe\.sh' "runs the probe script"
assert_grep "$VP" '^name: Visual review probe$' "is named as the guard counts it"
pl=$(grep -n 'agent-guard.sh preflight' "$VP" | head -1 | cut -d: -f1); pr=$(grep -n 'visual-review-probe.sh' "$VP" | grep -v '^#' | head -1 | cut -d: -f1)
if [ -n "$pl" ] && [ -n "$pr" ] && [ "$pl" -lt "$pr" ]; then ok "the preflight runs before the probe"; else bad "the preflight runs before the probe"; fi
assert_grep "$VP" 'name: Daily cap skip' "a cap-skipped run is marked for the guard"
assert_grep scripts/agent-guard.sh "AGENT_WORKFLOWS='[^']*Visual review probe" "the guard counts its runs"

RL=.github/workflows/risk-label.yml
echo "workflows: risk-label.yml"
assert_eq "$(trigger_branches "$FIX/no-branch-filter.yml" pull_request_target)" "" "fixture without branch filter is visible"
if [ -f "$RL" ]; then ok "risk-label.yml exists"; else bad "risk-label.yml exists"; finish; exit; fi
assert_grep "$RL" '^  pull_request_target:' "uses pull_request_target"
assert_eq "$(trigger_branches "$RL" pull_request_target)" "[main]" "restricted to main"
assert_grep "$RL" 'types:[[:space:]]*\[opened, synchronize, reopened, labeled\]' "opened, synchronize, reopened, labeled"
# job_block FILE JOB: the lines of one job
job_block() { awk -v j="  $2:" '$0 == j { on = 1; print; next } on && /^  [A-Za-z0-9_-]+:/ { exit } on { print }' "$1"; }
label_job=$(job_block "$RL" label)
if grep -q "github.event.action != 'labeled'" <<<"$label_job"; then ok "the labeling job skips the labeled event"; else bad "the labeling job skips the labeled event"; fi
da_job=$(job_block "$RL" disable-auto-merge)
if grep -q 'gh pr merge .*--disable-auto' <<<"$da_job"; then ok "a job runs gh pr merge --disable-auto"; else bad "a job runs gh pr merge --disable-auto"; fi
if grep -q "github.event.label.name == 'risk:high'" <<<"$da_job" && grep -q "github.event.action == 'labeled'" <<<"$da_job"; then ok "the disable job runs only when the label added is risk:high"; else bad "the disable job runs only when the label added is risk:high"; fi
if grep -q 'AGENTS_PAUSED' <<<"$da_job"; then bad "the disable job has no AGENTS_PAUSED condition"; else ok "the disable job has no AGENTS_PAUSED condition"; fi
if grep -q 'actions/checkout' <<<"$da_job"; then bad "the disable job has no checkout step"; else ok "the disable job has no checkout step"; fi
if grep -q 'create-github-app-token@' <<<"$da_job" && grep -Eq 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.app\.outputs\.token' <<<"$da_job"; then ok "the disable job uses the App token"; else bad "the disable job uses the App token"; fi
if grep -Eq 'github\.token|secrets\.GITHUB_TOKEN' <<<"$da_job"; then bad "the disable job does not use the workflow token"; else ok "the disable job does not use the workflow token"; fi
assert_no_grep "$RL" 'ref:' "checkout has no ref: (base only)"
assert_no_grep "$RL" 'github\.event\.pull_request\.head' "never references the PR head"
assert_no_grep "$RL" 'remove-label' "never removes the label"
assert_no_grep "$RL" 'contents:[[:space:]]+write' "no contents: write"
assert_grep "$RL" 'pull-requests:[[:space:]]+write' "pull-requests: write"
assert_grep "$RL" 'pulls/.*/files.* --paginate' "lists PR files with pagination"
assert_grep "$RL" 'previous_filename' "includes previous paths of renames"
assert_grep "$RL" 'scripts/classify-risk\.sh' "runs the classifier"
assert_grep "$RL" '--add-label risk:high' "adds risk:high"

CO=.github/workflows/coordinator.yml
echo "workflows: coordinator.yml"
if [ -f "$CO" ]; then ok "coordinator.yml exists"; else bad "coordinator.yml exists"; finish; exit; fi
assert_grep "$CO" '^  schedule:' "has a schedule trigger"
assert_grep "$CO" "cron:[[:space:]]*['\"]17 \* \* \* \*['\"]" "runs hourly at minute 17"
assert_grep "$CO" '^  workflow_dispatch:' "has workflow_dispatch"
assert_grep "$CO" "^    if:[[:space:]]*vars\.AGENTS_PAUSED != 'true'" "job is gated by the AGENTS_PAUSED kill switch"
# At job level, so a run whose job if: is false (an unrelated label, a stranger's issue) never enters
# the group and cannot cancel a pending run (#55). Workflow-level concurrency would apply first.
assert_grep "$CO" '^    concurrency:' "concurrency is set on the job"
assert_no_grep "$CO" '^concurrency:' "and not on the workflow"
assert_grep "$CO" '^      group:[[:space:]]*coordinator[[:space:]]*$' "concurrency group is coordinator"
assert_grep "$CO" '^      cancel-in-progress:[[:space:]]*false' "never cancels a run in progress"
tm=$(sed -nE 's/^    timeout-minutes:[[:space:]]*([0-9]+).*/\1/p' "$CO" | head -1)
if [ -n "$tm" ] && [ "$tm" -le 55 ]; then ok "timeout-minutes is $tm (at most 55)"; else bad "timeout-minutes is at most 55 (got '$tm')"; fi
assert_grep "$CO" '^  contents:[[:space:]]+read' "contents: read"
assert_no_grep "$CO" ':[[:space:]]+write' "no write permission (the App token carries the writes)"
assert_grep "$CO" 'fetch-depth:[[:space:]]*0' "checks out full history"
g=$(grep -n 'scripts/agent-guard.sh preflight' "$CO" | head -1 | cut -d: -f1)
c=$(grep -n 'scripts/coordinator.sh --once' "$CO" | head -1 | cut -d: -f1)
m=$(grep -n 'actions/create-github-app-token@' "$CO" | head -1 | cut -d: -f1)
i=$(grep -n '@anthropic-ai/claude-code@[0-9]' "$CO" | head -1 | cut -d: -f1)
if [ -n "$g" ] && [ -n "$c" ] && [ "$g" -lt "$c" ]; then ok "preflight runs before the coordinator"; else bad "preflight runs before the coordinator"; fi
if [ -n "$m" ] && [ -n "$i" ] && [ -n "$g" ] && [ "$m" -lt "$i" ] && [ "$i" -lt "$g" ]; then ok "token minted, claude installed, then preflight"; else bad "token minted, claude installed, then preflight"; fi
assert_grep "$CO" '78' "handles preflight exit code 78"
assert_grep "$CO" '::notice' "78 ends the job with a notice"
assert_grep "$CO" 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.[A-Za-z_-]+\.outputs\.token[[:space:]]*\}\}' "GH_TOKEN comes from the App-token step output"
assert_grep "$CO" 'AGENT_GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.[A-Za-z_-]+\.outputs\.token' "AGENT_GH_TOKEN comes from the App-token step output"
assert_no_grep "$CO" 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.PROJECT_TOKEN' "GH_TOKEN is never the project token"
assert_grep "$CO" '^[[:space:]]+PROJECT_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.PROJECT_TOKEN' "PROJECT_TOKEN comes from secrets"
assert_grep "$CO" 'PROJECT_NUMBER:[[:space:]]*\$\{\{[[:space:]]*vars\.PROJECT_NUMBER[[:space:]]*\|\|[[:space:]]*.1.[[:space:]]*\}\}' "PROJECT_NUMBER defaults to 1"
assert_grep "$CO" 'MAX_PARALLEL:[[:space:]]*\$\{\{[[:space:]]*vars\.MAX_PARALLEL[[:space:]]*\|\|[[:space:]]*.1.[[:space:]]*\}\}' "MAX_PARALLEL defaults to 1"
assert_grep "$CO" 'AGENT_GIT_NAME' "sets AGENT_GIT_NAME"
assert_grep "$CO" 'AGENT_GIT_EMAIL' "sets AGENT_GIT_EMAIL"
assert_no_grep "$CO" 'ANTHROPIC_' "sets no ANTHROPIC_* variable"

# --- event-driven triggers (#55, ADR 0015) ---------------------------------------------------------
# job_if FILE: the whole job-level if: expression (continuation lines joined), one per file.
job_if() {
  awk '/^    if:/ { on = 1; print; next } on && /^    [A-Za-z-]+:/ { exit } on { print }' "$1" | tr '\n' ' '
}
# trigger_types FILE TRIGGER: the `types:` value under the trigger.
trigger_types() {
  awk -v t="$2" '
    $0 ~ "^  " t ":" { inb = 1; next }
    inb && /^  [^ ]/ { inb = 0 }
    inb && /^    types:/ { sub(/^    types:[ ]*/, ""); print; exit }
  ' "$1"
}
# trigger_violations FILE: an issues:labeled trigger needs a job condition naming the label.
trigger_violations() {
  local f="$1" cond
  cond=$(job_if "$f")
  if grep -Eq '^  issues:' "$f" && trigger_types "$f" issues | grep -q labeled \
     && ! grep -Eq "github\.event\.label\.name[[:space:]]*==[[:space:]]*'ready'" <<<"$cond"; then
    echo "issues: labeled has no job condition on the label name"
  fi
  # A closed issue can be opened and closed by any stranger (the issue template labels it type:task),
  # and every run counts toward the daily cap: the closed branch must name a trusted author.
  if grep -Eq '^  issues:' "$f" && trigger_types "$f" issues | grep -q closed \
     && ! grep -Eq "github\.event\.issue\.author_association" <<<"$cond"; then
    echo "issues: closed has no trusted-author condition (author_association)"
  fi
}

echo "workflows: the label-trigger checker bites on a fixture with no label-name condition"
if [ -n "$(trigger_violations "$FIX/workflows/bad-label-no-name.yml")" ]; then ok "reported as a violation"; else bad "reported as a violation"; fi

echo "workflows: the closed-issue checker bites on a fixture with no trusted-author condition"
if trigger_violations "$FIX/workflows/bad-closed-no-actor.yml" | grep -q 'trusted-author'; then ok "reported as a violation"; else bad "reported as a violation"; fi

echo "workflows: coordinator.yml event triggers"
assert_grep "$CO" '^  issues:' "has an issues trigger"
assert_grep "$CO" '^  pull_request:' "has a pull_request trigger"
assert_eq "$(trigger_types "$CO" pull_request)" "[closed]" "pull_request types: closed"
assert_eq "$(trigger_branches "$CO" pull_request)" "[main]" "pull_request restricted to main"
types=$(trigger_types "$CO" issues)
if grep -q labeled <<<"$types" && grep -q closed <<<"$types"; then ok "issues types: labeled and closed"; else bad "issues types: labeled and closed (got $types)"; fi
assert_no_grep "$CO" 'pull_request_target' "never uses pull_request_target"
cond=$(job_if "$CO")
if [ -z "$(trigger_violations "$CO")" ]; then ok "the labeled job condition names the label"; else bad "the labeled job condition names the label"; fi
if [ -z "$(trigger_violations "$CO" | grep trusted-author)" ]; then ok "the closed job condition names a trusted author"; else bad "the closed job condition names a trusted author"; fi
for role in OWNER MEMBER COLLABORATOR; do
  if grep -qF -- "'$role'" <<<"$cond"; then ok "closed issues from a $role start a pass"; else bad "closed issues from a $role start a pass"; fi
done
for want in "github.event.label.name == 'ready'" "type:task" "type:bug" "github.event.pull_request.merged == true" \
            "startsWith(github.event.pull_request.head.ref, 'issue-')" \
            "github.event.pull_request.head.repo.full_name == github.repository" "vars.AGENTS_PAUSED != 'true'"; do
  if grep -qF -- "$want" <<<"$cond"; then ok "job condition has: $want"; else bad "job condition has: $want"; fi
done
assert_grep "$CO" 'scripts/coordinator\.sh --ready-label \$\{\{[[:space:]]*github\.event\.issue\.number[[:space:]]*\}\}' "a label event runs --ready-label with the issue number"
assert_grep "$CO" 'scripts/coordinator\.sh --once' "other events run --once"
rl_line=$(grep -n -- '--ready-label' "$CO" | head -1 | cut -d: -f1)
if [ -n "$rl_line" ] && [ -n "$g" ] && [ "$g" -lt "$rl_line" ]; then ok "preflight runs before the label-event pass too"; else bad "preflight runs before the label-event pass too"; fi

RV=.github/workflows/review.yml
echo "workflows: review.yml"
assert_eq "$(trigger_branches "$FIX/unpinned.yml" pull_request)" "" "a fixture without the branches filter is visible as a violation"
if [ -f "$RV" ]; then ok "review.yml exists"; else bad "review.yml exists"; finish; exit; fi
assert_grep "$RV" '^name:[[:space:]]*Review[[:space:]]*$' "is named Review (the daily cap counts that name)"
# #166: the workflow file must come from the base branch, so a PR cannot rewrite its own review job. The PR's
# code is only ever read (see the checks below); under pull_request the PR's own copy of this file would run.
assert_grep "$RV" '^  pull_request_target:' "uses pull_request_target (the workflow file comes from the base branch)"
assert_no_grep "$RV" '^  pull_request:' "does not also use pull_request (a PR could rewrite that copy of the workflow)"
assert_eq "$(trigger_branches "$RV" pull_request_target)" "[main]" "pull_request_target restricted to main"
assert_grep "$RV" 'types:[[:space:]]*\[opened, synchronize, ready_for_review, reopened\]' "opened, synchronize, ready_for_review, reopened"
rv_if=$(awk '/^    if:/ { on = 1 } on && /^    [a-z-]+:/ && !/^    if:/ { exit } on { print }' "$RV")
if grep -q 'github\.event\.pull_request\.head\.repo\.full_name == github\.repository' <<<"$rv_if"; then ok "job runs only for PRs from this repository"; else bad "job runs only for PRs from this repository"; fi
if grep -q 'github\.event\.pull_request\.draft == false\|!github\.event\.pull_request\.draft' <<<"$rv_if"; then ok "drafts are excluded"; else bad "drafts are excluded"; fi
if grep -q "startsWith(github.event.pull_request.head.ref, 'issue-')" <<<"$rv_if" && grep -q "startsWith(github.event.pull_request.head.ref, 'arch-')" <<<"$rv_if"; then ok "head branch must match issue-* or arch-*"; else bad "head branch must match issue-* or arch-*"; fi
if grep -q "vars\.AGENTS_PAUSED != 'true'" <<<"$rv_if"; then ok "job is gated by the AGENTS_PAUSED kill switch"; else bad "job is gated by the AGENTS_PAUSED kill switch"; fi
assert_grep "$RV" '^  group:[[:space:]]*review-\$\{\{[[:space:]]*github\.event\.pull_request\.number[[:space:]]*\}\}' "concurrency group is keyed by PR number"
assert_grep "$RV" '^  cancel-in-progress:[[:space:]]*true' "a newer push supersedes the review"
# A review skipped by the cap is announced on the PR (#69), only on the cap-skip path.
rv_skipstep=$(awk '/- name: Comment that the daily cap skipped the review/ { on = 1; print; next } on && /^      - name:/ { exit } on { print }' "$RV")
if grep -q "if: steps.preflight.outputs.skip == 'true'" <<<"$rv_skipstep"; then ok "review.yml: the cap-skip comment step runs only when the preflight skipped"; else bad "review.yml: the cap-skip comment step runs only when the preflight skipped"; fi
if grep -q 'agent-guard.sh skip-comment --number "$PR_NUMBER" --sha "$HEAD_SHA"' <<<"$rv_skipstep"; then ok "review.yml: the cap-skip step posts through agent-guard.sh skip-comment with the PR and head SHA"; else bad "review.yml: the cap-skip step posts through agent-guard.sh skip-comment with the PR and head SHA"; fi
if grep -q 'github.event.pull_request.head.sha' <<<"$rv_skipstep" && grep -q 'vars.AGENT_DAILY_RUNS' <<<"$rv_skipstep"; then ok "review.yml: the cap-skip step gets the head SHA and AGENT_DAILY_RUNS"; else bad "review.yml: the cap-skip step gets the head SHA and AGENT_DAILY_RUNS"; fi
# Coordinator and Revise mark a cap-skipped run with a step that runs only on that path (the guard reads it).
for wf in "$CO" .github/workflows/revise.yml; do
  capstep=$(awk '/- name: Daily cap skip$/ { on = 1; print; next } on && /^      - name:/ { exit } on { print }' "$wf")
  if grep -q "if: steps.preflight.outputs.skip == 'true'" <<<"$capstep"; then ok "$wf: the Daily cap skip step runs only when the preflight skipped"; else bad "$wf: the Daily cap skip step runs only when the preflight skipped"; fi
done
assert_grep "$RV" '^      - name: Run the reviewer$' "review.yml: the reviewer step keeps the name the guard looks for when it discounts cap-skipped runs"
assert_grep .github/workflows/coordinator.yml 'daily cap does count' "coordinator.yml: the concurrency comment says cancelled runs are counted"
# review_budget_violations FILE: the reviewer's time budget (#61). The wait loop is bounded to at most
# 720 seconds and its warning says 12 minutes; the job timeout is 30; the wait step has timeout 12 and
# the review step 18; wait step + review step <= job timeout.
review_budget_violations() {
  local f="$1" bound job wstep rstep
  # The wait is an inline loop (fixtures) or scripts/wait-for-check.sh with WAIT_SECONDS set in the workflow.
  local src="$f"
  if grep -q 'scripts/wait-for-check\.sh' "$f"; then src="$f $ROOT/scripts/wait-for-check.sh"; fi
  bound=$(sed -nE 's/.*while \[ "\$waited" -lt ([0-9]+) \].*/\1/p' "$f" | head -1)
  [ -n "$bound" ] || bound=$(sed -nE 's/^[[:space:]]*WAIT_SECONDS:[[:space:]]*"?([0-9]+)"?.*/\1/p' "$f" | head -1)
  job=$(sed -nE 's/^    timeout-minutes:[[:space:]]*([0-9]+).*/\1/p' "$f" | head -1)
  wstep=$(awk '/^      - name:/ { n = $0 } /^        timeout-minutes:/ && n ~ /Wait for the check/ { print $2; exit }' "$f")
  rstep=$(awk '/^      - name:/ { n = $0 } /^        timeout-minutes:/ && n ~ /Run the reviewer/ { print $2; exit }' "$f")
  if [ ! -r "$f" ] || [ -z "$bound" ] || [ -z "$job" ]; then echo "could not read the time budget from $f"; return; fi
  if [ "$bound" -gt 720 ]; then echo "wait bound is '$bound' seconds, want at most 720"; fi
  # The loop is bounded by wall-clock time, and a timed-out wait step must not skip the reviewer.
  { cat $src | grep -q 'start=\$SECONDS' && cat $src | grep -q 'waited=\$((SECONDS - start))'; } || echo "wait loop is not bounded by wall-clock time (SECONDS)"
  awk '/^      - name:/ { n = $0 } /^        continue-on-error:[[:space:]]*true/ && n ~ /Wait for the check/ { f = 1 } END { exit !f }' "$f" || echo "wait step is not continue-on-error, so a timeout would skip the reviewer"
  cat $src | grep -q 'did not finish within 12 minutes' || echo "warning text does not say 12 minutes"
  [ "$job" = "30" ] || echo "job timeout-minutes is '$job', want 30"
  [ "$wstep" = "12" ] || echo "wait step timeout-minutes is '$wstep', want 12"
  [ "$rstep" = "18" ] || echo "review step timeout-minutes is '$rstep', want 18"
  # The wait step plus the review step must fit in the job timeout (12 + 18 = 30).
  if [ -n "$wstep" ] && [ -n "$job" ] && [ -n "$rstep" ] && [ $((wstep + rstep)) -gt "$job" ]; then
    echo "wait step ($wstep) + review step ($rstep) exceeds the job timeout ($job)"
  fi
  if [ -n "$job" ] && { [ "${wstep:-0}" -gt "$job" ] || [ "${rstep:-0}" -gt "$job" ]; }; then
    echo "a step timeout exceeds the job timeout ($job)"
  fi
}
echo "workflows: the time-budget checker bites on fixtures"
if review_budget_violations "$FIX/review-wait900.yml" | grep -q 'wait bound'; then ok "a 900-second wait is reported"; else bad "a 900-second wait is reported"; fi
if review_budget_violations "$FIX/review-timeout20.yml" | grep -q 'job timeout-minutes'; then ok "a 20-minute job timeout is reported"; else bad "a 20-minute job timeout is reported"; fi
if [ "$(review_budget_violations "$FIX/review-timeout20.yml" | grep -c 'wait bound\|job timeout-minutes')" = 2 ]; then ok "a 20-minute job with a 900-second wait is reported for both"; else bad "a 20-minute job with a 900-second wait is reported for both"; fi
rbv=$(review_budget_violations "$RV")
if [ -z "$rbv" ]; then ok "review.yml: wait <= 720 s (12 minutes), job 30, wait step 12, review step 18"; else bad "review.yml time budget: $rbv"; fi
assert_grep "$RV" '^  contents:[[:space:]]+read' "contents: read"
assert_grep "$RV" '^  pull-requests:[[:space:]]+write' "pull-requests: write"
assert_grep "$RV" '^  issues:[[:space:]]+read' "issues: read"
assert_grep "$RV" '^  checks:[[:space:]]+read' "checks: read"
assert_no_grep "$RV" 'contents:[[:space:]]+write' "no contents: write"
assert_grep "$RV" 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*github\.token[[:space:]]*\}\}' "GH_TOKEN is github.token"
assert_no_grep "$RV" 'AGENT_GH_TOKEN|PROJECT_TOKEN' "uses neither AGENT_GH_TOKEN nor PROJECT_TOKEN"
# The reviewer's own steps use the workflow token (never the PR author); only the merge gate uses the App token.
rv_review_step=$(awk '/- name: Run the reviewer/ { on = 1; print; next } on && /^      - / { exit } on { print }' "$RV")
if grep -Eq 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*github\.token' <<<"$rv_review_step" && ! grep -q 'steps\.app' <<<"$rv_review_step"; then ok "the reviewer step uses github.token, not the App token"; else bad "the reviewer step uses github.token, not the App token"; fi
rv_merge_step=$(awk '/- name: Enable auto-merge/ { on = 1; print; next } on && /^      - / { exit } on { print }' "$RV")
if grep -Eq 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.app\.outputs\.token' <<<"$rv_merge_step"; then ok "the merge step uses the App token"; else bad "the merge step uses the App token"; fi
if grep -Eq 'github\.token|secrets\.GITHUB_TOKEN' <<<"$rv_merge_step"; then bad "the merge step does not use github.token"; else ok "the merge step does not use github.token"; fi
assert_grep "$RV" 'actions/create-github-app-token@' "mints the App token"
assert_grep "$RV" 'path:[[:space:]]*trusted' "the merge gate comes from a separate base-branch checkout"
assert_grep "$RV" 'trusted/scripts/after-review\.sh' "runs after-review.sh from the base-branch checkout"
r=$(grep -n 'scripts/review\.sh "' "$RV" | head -1 | cut -d: -f1)
a=$(grep -n 'scripts/after-review\.sh "' "$RV" | head -1 | cut -d: -f1)
if [ -n "$r" ] && [ -n "$a" ] && [ "$r" -lt "$a" ]; then ok "after-review.sh runs after review.sh"; else bad "after-review.sh runs after review.sh"; fi
# The merge gate is its own job on a fresh runner, so no review-job step can alter its env or PATH.
rv_mg=$(awk '/^  merge-gate:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
rv_rj=$(awk '/^  review:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
if [ -n "$rv_mg" ]; then ok "there is a separate merge-gate job"; else bad "there is a separate merge-gate job"; fi
if grep -Eq '^    needs:[[:space:]]*review[[:space:]]*$' <<<"$rv_mg"; then ok "merge-gate needs the review job"; else bad "merge-gate needs the review job"; fi
if grep -q "vars\.AGENTS_PAUSED != 'true'" <<<"$rv_mg" && grep -q 'head\.repo\.full_name == github\.repository' <<<"$rv_mg"; then ok "merge-gate keeps the AGENTS_PAUSED and same-repository conditions"; else bad "merge-gate keeps the AGENTS_PAUSED and same-repository conditions"; fi
if [ "$(grep -c 'actions/checkout@' <<<"$rv_mg")" = 1 ] && grep -Eq 'ref:[[:space:]]*\$\{\{[[:space:]]*github\.event\.pull_request\.base\.ref' <<<"$rv_mg" && ! grep -q 'head\.sha\|head\.ref' <<<"$rv_mg"; then ok "merge-gate checks out only the base ref"; else bad "merge-gate checks out only the base ref"; fi
if [ "$(grep -E '^[[:space:]]*run:.*scripts/' <<<"$rv_mg" | grep -vc 'trusted/scripts/')" = 0 ]; then ok "merge-gate runs no script from the PR checkout"; else bad "merge-gate runs no script from the PR checkout"; fi
if grep -q 'create-github-app-token\|steps\.app' <<<"$rv_rj"; then bad "the review job never sees the App token"; else ok "the review job never sees the App token"; fi
assert_grep "$RV" 'CLAUDE_CODE_OAUTH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.CLAUDE_CODE_OAUTH_TOKEN' "CLAUDE_CODE_OAUTH_TOKEN comes from secrets"
assert_no_grep "$RV" 'ANTHROPIC_' "sets no ANTHROPIC_* variable"
assert_grep "$RV" 'wait-for-check\.sh|check-runs|gh pr checks' "waits for the check status on the head SHA"
assert_grep "$RV" 'github\.event\.pull_request\.head\.sha' "looks at the head SHA"
w=$(grep -n 'wait-for-check\.sh\|check-runs\|gh pr checks' "$RV" | head -1 | cut -d: -f1)
g=$(grep -n 'scripts/agent-guard.sh preflight' "$RV" | head -1 | cut -d: -f1)
c=$(grep -n 'scripts/review.sh' "$RV" | head -1 | cut -d: -f1)
if [ -n "$w" ] && [ -n "$g" ] && [ -n "$c" ] && [ "$w" -lt "$g" ] && [ "$g" -lt "$c" ]; then ok "wait for check, then preflight, then review.sh"; else bad "wait for check, then preflight, then review.sh"; fi
assert_grep "$RV" '78' "handles preflight exit code 78"

# --- review.yml runs no PR code next to the tokens (#166) -------------------------------------------
echo "workflows: review.yml never runs the PR's code or uses it as configuration (#166)"
rv_ci=$(awk '/^  ci-output:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
rv_rj=$(awk '/^  review:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
rv_mg=$(awk '/^  merge-gate:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
# Secrets reach every job of a pull_request_target run, so each job is limited to this repository's own PRs,
# in its `if:` and again as its first step, which fails the run if someone later loosens the `if:`.
for jobname in review merge-gate ci-output; do
  jb=$(awk -v j="  $jobname:" '$0 == j { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
  jif=$(awk '/^    if:/ { on = 1 } on && /^    [a-z-]+:/ && !/^    if:/ { exit } on { print }' <<<"$jb")
  if grep -q 'github\.event\.pull_request\.head\.repo\.full_name == github\.repository' <<<"$jif"; then ok "review.yml: job $jobname runs only for PRs from this repository"; else bad "review.yml: job $jobname runs only for PRs from this repository"; fi
  first=$(awk '/^    steps:/ { s = 1; next } s && /^      - / { n++ } s && n == 1 { print } s && n == 2 { exit }' <<<"$jb")
  if grep -q 'HEAD_REPO:[[:space:]]*\${{[[:space:]]*github\.event\.pull_request\.head\.repo\.full_name' <<<"$first" && grep -q 'exit 1' <<<"$first"; then ok "review.yml: job $jobname fails its first step for a PR from another repository"; else bad "review.yml: job $jobname fails its first step for a PR from another repository"; fi
done
# The review job holds the login token and a write token, so its code and configuration come from the base branch.
if [ "$(grep -c 'uses: actions/checkout@' <<<"$rv_rj")" = 2 ]; then ok "review.yml: the review job has two checkouts (base branch and PR)"; else bad "review.yml: the review job has two checkouts (base branch and PR)"; fi
step_of() { awk -v n="- name: $1" 'index($0, n) { on = 1; print; next } on && /^      - / { exit } on { print }'; }
rv_co_trusted=$(step_of "Check out the base branch (trusted)" <<<"$rv_rj")
if grep -Eq 'ref:[[:space:]]*\${{[[:space:]]*github\.event\.pull_request\.base\.ref' <<<"$rv_co_trusted" && grep -Eq 'path:[[:space:]]*trusted' <<<"$rv_co_trusted"; then ok "review.yml: the review job's trusted checkout is the base ref"; else bad "review.yml: the review job's trusted checkout is the base ref"; fi
rv_co_pr=$(step_of "Check out the pull request (data only)" <<<"$rv_rj")
if grep -Eq 'ref:[[:space:]]*\${{[[:space:]]*github\.event\.pull_request\.head\.sha' <<<"$rv_co_pr" && grep -Eq 'path:[[:space:]]*pr[[:space:]]*$' <<<"$rv_co_pr" && grep -q 'persist-credentials:[[:space:]]*false' <<<"$rv_co_pr"; then ok "review.yml: the PR is checked out at its head SHA into pr/ without saved credentials"; else bad "review.yml: the PR is checked out at its head SHA into pr/ without saved credentials"; fi
if grep -q 'persist-credentials:[[:space:]]*false' <<<"$rv_co_trusted"; then ok "review.yml: the trusted checkout keeps no credentials"; else bad "review.yml: the trusted checkout keeps no credentials"; fi
if grep -Eq '(^|[^a-z/])pr/|working-directory:[[:space:]]*pr' <<<"$(grep -v '^[[:space:]]*#' <<<"$rv_rj" | grep -E 'run:|working-directory:|bash |source ')"; then bad "review.yml: no review-job step runs or sources anything under pr/"; else ok "review.yml: no review-job step runs or sources anything under pr/"; fi
# Every script the review job runs comes from trusted/.
bare=$(awk '
  function flush() { if (blk != "" && blk !~ /working-directory:[[:space:]]*trusted/) { n = split(blk, ls, "\n"); for (k = 1; k <= n; k++) if (ls[k] ~ /(^|[[:space:]])scripts\// && ls[k] !~ /trusted\/scripts\//) print ls[k] } blk = "" }
  /^[[:space:]]*#/ { next }
  /^      - / { flush() }
  { blk = blk (blk == "" ? "" : "\n") $0 }
  END { flush() }' <<<"$rv_rj")
if [ -z "$bare" ]; then ok "review.yml: the review job runs only scripts from trusted/scripts"; else bad "review.yml: the review job runs a script that is not from trusted/: $bare"; fi
if grep -q "hashFiles('scripts/" <<<"$rv_rj"; then bad "review.yml: the review job checks trusted/ files, not scripts/ at the root"; else ok "review.yml: the review job checks trusted/ files, not scripts/ at the root"; fi
rv_rstep=$(awk '/- name: Run the reviewer/ { on = 1; print; next } on && /^      - / { exit } on { print }' "$RV")
if grep -Eq 'working-directory:[[:space:]]*trusted' <<<"$rv_rstep"; then ok "review.yml: the reviewer starts in trusted/, so Claude loads only base-branch configuration"; else bad "review.yml: the reviewer starts in trusted/, so Claude loads only base-branch configuration"; fi
if grep -Eq 'PR_TREE:[[:space:]]*\${{[[:space:]]*github\.workspace[[:space:]]*}}/pr[[:space:]]*$' <<<"$rv_rstep"; then ok "review.yml: the reviewer step tells review.sh where the PR's files are"; else bad "review.yml: the reviewer step tells review.sh where the PR's files are"; fi
for st in "Write the CI output for the reviewer" "Download the e2e evidence for the reviewer"; do
  sb=$(awk -v n="- name: $st" 'index($0, n) { on = 1; print; next } on && /^      - / { exit } on { print }' <<<"$rv_rj")
  if grep -Eq 'trusted/\.agent-tmp|working-directory:[[:space:]]*trusted' <<<"$sb"; then ok "review.yml: '$st' writes into trusted/.agent-tmp"; else bad "review.yml: '$st' writes into trusted/.agent-tmp"; fi
done
# A PR can commit a symlink to a runner file; every symlink in pr/ is deleted before claude starts.
sl=$(grep -n 'find pr -type l -delete' <<<"$rv_rj" | head -1 | cut -d: -f1)
rr=$(grep -n 'Run the reviewer' <<<"$rv_rj" | head -1 | cut -d: -f1)
if [ -n "$sl" ] && [ -n "$rr" ] && [ "$sl" -lt "$rr" ]; then ok "review.yml: symlinks are deleted from pr/ before the reviewer runs"; else bad "review.yml: symlinks are deleted from pr/ before the reviewer runs"; fi
# The App token and the Actions permission stay out of the job that reads PR files.
if grep -q 'create-github-app-token\|steps\.app\|actions:' <<<"$rv_rj"; then bad "review.yml: the review job has no App token and no actions permission"; else ok "review.yml: the review job has no App token and no actions permission"; fi

# --- revise.yml (event-driven revisions, #39) ---------------------------------------------------
# job_if FILE JOB: the job-level if: of one job, folded onto one line.
job_if() {
  awk -v j="  $2:" '
    $0 == j { on = 1; next }
    on && /^  [A-Za-z0-9_-]+:/ { exit }
    on && /^    if:/ { inif = 1; sub(/^    if:[ ]*>?-?[ ]*/, ""); out = $0; next }
    inif && /^    [^ ]/ { inif = 0 }
    inif && /^      / { out = out " " $0 }
    END { print out }
  ' "$1"
}
# revise_violations FILE: one line per violation of the revise.yml contract.
revise_violations() {
  local f="$1" body rj
  body=$(grep -Ev '^[[:space:]]*#' "$f")
  for t in issue_comment pull_request_review pull_request_review_comment workflow_dispatch; do
    grep -Eq "^  $t:" <<<"$body" || echo "missing the $t trigger"
  done
  grep -Eq 'pull_request_target' <<<"$body" && echo "uses pull_request_target"
  rj=$(job_if "$f" resolve)
  grep -q "vars\.AGENTS_PAUSED != 'true'" <<<"$rj" || echo "resolve: the if: lacks the AGENTS_PAUSED condition"
  grep -q 'OWNER' <<<"$rj" && grep -q 'MEMBER' <<<"$rj" && grep -q 'COLLABORATOR' <<<"$rj" && grep -q 'author_association' <<<"$rj" \
    || echo "resolve: the if: lacks the trusted author_association check"
  grep -Eq "!contains\([^)]*'<!-- agent:'\)" <<<"$rj" || echo "resolve: the if: lacks the agent-marker exclusion"
  grep -q "'/revise'" <<<"$rj" && grep -q "changes_requested" <<<"$rj" || echo "resolve: the if: lacks the /revise or changes_requested condition"
  grep -Eq '^[[:space:]]+group:[[:space:]]*revise-\$\{\{[^}]*kind[^}]*\}\}-\$\{\{[^}]*number[^}]*\}\}' <<<"$body" || echo "concurrency group is not keyed by kind and number"
  grep -Eq '^[[:space:]]+cancel-in-progress:[[:space:]]*false' <<<"$body" || echo "concurrency may cancel a run in progress"
}

RE=.github/workflows/revise.yml
echo "workflows: revise.yml checker bites on a fixture without the association check"
v=$(revise_violations "$FIX/workflows/revise-no-association.yml")
if grep -q 'author_association' <<<"$v"; then ok "a missing association check is reported"; else bad "a missing association check is reported; got: $v"; fi
echo "workflows: revise.yml"
if [ -f "$RE" ]; then ok "revise.yml exists"; else bad "revise.yml exists"; finish; exit; fi
v=$(revise_violations "$RE")
if [ -z "$v" ]; then ok "revise.yml meets the contract (four triggers, trust, marker, trigger and pause conditions, concurrency)"; else bad "revise.yml violates: $v"; fi
assert_grep "$RE" '^name:[[:space:]]*Revise[[:space:]]*$' "is named Revise (the daily cap counts that name)"
assert_no_grep "$RE" 'pull_request_target' "never uses pull_request_target"
assert_no_grep "$RE" 'ANTHROPIC_' "sets no ANTHROPIC_* variable"
assert_grep "$RE" 'CLAUDE_CODE_OAUTH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.CLAUDE_CODE_OAUTH_TOKEN' "CLAUDE_CODE_OAUTH_TOKEN comes from secrets"
assert_grep "$RE" '^  contents:[[:space:]]+read' "contents: read at workflow level"
assert_no_grep "$RE" ':[[:space:]]+write' "no write permission (the App token carries the writes)"
tm=$(sed -nE 's/^    timeout-minutes:[[:space:]]*([0-9]+).*/\1/p' "$RE" | tail -1)
if [ -n "$tm" ] && [ "$tm" -le 55 ]; then ok "the revise job's timeout-minutes is $tm (at most 55)"; else bad "the revise job's timeout-minutes is at most 55 (got '$tm')"; fi
assert_grep "$RE" 'ARCHITECT_MAX_TURNS:[[:space:]]*\$\{\{[[:space:]]*vars\.ARCHITECT_MAX_TURNS' "ARCHITECT_MAX_TURNS comes from the variable"
assert_grep "$RE" 'DEVELOPER_MAX_TURNS:[[:space:]]*\$\{\{[[:space:]]*vars\.DEVELOPER_MAX_TURNS' "DEVELOPER_MAX_TURNS comes from the variable"
assert_grep "$RE" 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.[A-Za-z_-]+\.outputs\.token[[:space:]]*\}\}' "GH_TOKEN comes from the App-token step output"
assert_grep "$RE" 'AGENT_GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*steps\.[A-Za-z_-]+\.outputs\.token' "AGENT_GH_TOKEN comes from the App-token step output"
assert_no_grep "$RE" 'GH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.PROJECT_TOKEN' "GH_TOKEN is never the project token"
assert_grep "$RE" '^[[:space:]]+PROJECT_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.PROJECT_TOKEN' "PROJECT_TOKEN comes from secrets"
# Untrusted event text never reaches a shell: no ${{ github.event.* }} inside a run: block.
if awk '/^[[:space:]]+run:/ { inrun = 1 } /^[[:space:]]+(env|with|name|if|uses|id):/ { inrun = 0 } inrun && /\$\{\{[^}]*github\.event\.(comment|review|issue|pull_request)/ { bad = 1 } END { exit !bad }' "$RE"; then
  bad "no run: block interpolates comment, review or issue text"
else
  ok "no run: block interpolates comment, review or issue text"
fi
assert_grep "$RE" 'ref:[[:space:]]*\$\{\{[[:space:]]*github\.event\.repository\.default_branch' "checks out the default branch, not the PR merge ref"
assert_eq "$(grep -c 'ref:[[:space:]]*\${{[[:space:]]*github\.event\.repository\.default_branch' "$RE")" "$(grep -c 'actions/checkout@' "$RE")" "every checkout names that ref"
assert_grep "$RE" 'fetch-depth:[[:space:]]*0' "the revise job checks out full history"
rev_job=$(job_block "$RE" revise)
rj_if=$(job_if "$RE" revise)
if grep -q "vars\.AGENTS_PAUSED != 'true'" <<<"$rj_if"; then ok "the revise job is gated by AGENTS_PAUSED too"; else bad "the revise job is gated by AGENTS_PAUSED too"; fi
if grep -q 'needs: resolve' <<<"$rev_job"; then ok "the revise job needs the resolve job"; else bad "the revise job needs the resolve job"; fi
if grep -q 'secrets\.' <<<"$(job_block "$RE" resolve)"; then bad "the resolve job sees no secret"; else ok "the resolve job sees no secret"; fi
g=$(grep -n 'scripts/agent-guard.sh preflight' "$RE" | head -1 | cut -d: -f1)
c=$(grep -n 'scripts/coordinator.sh --revise' "$RE" | head -1 | cut -d: -f1)
m=$(grep -n 'actions/create-github-app-token@' "$RE" | head -1 | cut -d: -f1)
i=$(grep -n '@anthropic-ai/claude-code@[0-9]' "$RE" | head -1 | cut -d: -f1)
k=$(grep -n 'actions/checkout@' "$RE" | tail -1 | cut -d: -f1)
if [ -n "$g" ] && [ -n "$c" ] && [ "$g" -lt "$c" ]; then ok "preflight runs before coordinator.sh --revise"; else bad "preflight runs before coordinator.sh --revise"; fi
if [ -n "$k" ] && [ -n "$m" ] && [ -n "$i" ] && [ -n "$g" ] && [ "$k" -lt "$m" ] && [ "$m" -lt "$i" ] && [ "$i" -lt "$g" ]; then ok "checkout, token, claude install, then preflight"; else bad "checkout, token, claude install, then preflight"; fi
assert_grep "$RE" '78' "handles preflight exit code 78"
assert_grep "$RE" '::notice' "78 ends the job with a notice"
assert_grep "$RE" 'scripts/revise-target\.sh' "the event is mapped by scripts/revise-target.sh"
assert_grep "$RE" '--source "\$REVISE_SOURCE"' "the source is passed to coordinator.sh --revise"

# review.yml dispatches revise.yml through after-review.sh, on the merge-gate job only.
rv_mg=$(awk '/^  merge-gate:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
rv_rj=$(awk '/^  review:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
if grep -Eq '^      actions:[[:space:]]+write' <<<"$rv_mg"; then ok "review.yml: the merge-gate job has actions: write (to dispatch revise.yml)"; else bad "review.yml: the merge-gate job has actions: write (to dispatch revise.yml)"; fi
if grep -q 'actions:' <<<"$rv_rj"; then bad "review.yml: the review job (which runs PR scripts) has no actions permission"; else ok "review.yml: the review job (which runs PR scripts) has no actions permission"; fi
assert_no_grep <(sed -n '1,/^jobs:/p' "$RV") 'actions:' "review.yml: no workflow-level actions permission"
# The failing CI output (#192): a separate trusted job on base-branch code is the only one with actions: read.
rv_ci=$(awk '/^  ci-output:/ { on = 1; print; next } on && /^  [a-z-]+:/ { exit } on { print }' "$RV")
if grep -Eq '^      actions:[[:space:]]+read' <<<"$rv_ci"; then ok "review.yml: the ci-output job has actions: read"; else bad "review.yml: the ci-output job has actions: read"; fi
if grep -Eq 'actions:[[:space:]]+write' <<<"$rv_ci"; then bad "review.yml: the ci-output job has no write permission"; else ok "review.yml: the ci-output job has no write permission"; fi
if grep -q 'ref: \${{ github.event.pull_request.base.ref }}' <<<"$rv_ci" && ! grep -q 'head.sha }}$' <<<"$(grep -A3 'checkout' <<<"$rv_ci")"; then ok "review.yml: the ci-output job checks out the base branch"; else bad "review.yml: the ci-output job checks out the base branch"; fi
if grep -q 'needs: ci-output' <<<"$rv_rj"; then ok "review.yml: the review job waits for ci-output"; else bad "review.yml: the review job waits for ci-output"; fi
if grep -q 'needs.ci-output.outputs.text' <<<"$rv_rj"; then ok "review.yml: the review job takes the text from ci-output"; else bad "review.yml: the review job takes the text from ci-output"; fi
if grep -Eq '^[[:space:]]+run:.*needs\.ci-output' <<<"$rv_rj"; then bad "review.yml: the CI text is never on a command line"; else ok "review.yml: the CI text is never on a command line"; fi
# The e2e evidence hand-off (#107, option B): the trusted ci-output job collects and sanitises it and passes it to
# the review job as a same-run artifact; the review job downloads it as data and gets no Actions permission.
if grep -q 'scripts/e2e-evidence\.sh' <<<"$rv_ci"; then ok "review.yml: ci-output runs scripts/e2e-evidence.sh"; else bad "review.yml: ci-output runs scripts/e2e-evidence.sh"; fi
if grep -q 'scripts/e2e-evidence\.sh\|gh run download' <<<"$rv_rj"; then bad "review.yml: the review job runs no evidence script and no gh run download"; else ok "review.yml: the review job runs no evidence script and no gh run download"; fi
if grep -Eq 'uses: actions/upload-artifact@[0-9a-f]{40}' <<<"$rv_ci" && grep -Eq 'name: e2e-handoff' <<<"$rv_ci"; then ok "review.yml: ci-output uploads the report as e2e-handoff with a pinned action"; else bad "review.yml: ci-output uploads the report as e2e-handoff with a pinned action"; fi
if grep -Eq 'uses: actions/download-artifact@[0-9a-f]{40}' <<<"$rv_rj" && grep -Eq 'name: e2e-handoff' <<<"$rv_rj"; then ok "review.yml: the review job downloads e2e-handoff with a pinned action"; else bad "review.yml: the review job downloads e2e-handoff with a pinned action"; fi
if grep -Eq 'actions:' <<<"$rv_rj"; then bad "review.yml: the review job still has no actions permission"; else ok "review.yml: the review job still has no actions permission"; fi
if awk '/uses: actions\/download-artifact@/ { d = 1 } d && /continue-on-error: true/ { f = 1 } END { exit !f }' <<<"$rv_rj"; then ok "review.yml: a failed download never blocks a review"; else bad "review.yml: a failed download never blocks a review"; fi
# The PR number reaches the evidence script (#174): UI scope is computed from the PR's own file list.
collect_step=$(awk '/- name: Collect the e2e evidence/ { on = 1; print; next } on && /^      - name:/ { exit } on { print }' "$RV")
if grep -Eq 'PR_NUMBER:[[:space:]]+\$\{\{[[:space:]]*github\.event\.pull_request\.number[[:space:]]*\}\}' <<<"$collect_step"; then ok "review.yml: the collect step passes the PR number by the environment"; else bad "review.yml: the collect step passes the PR number by the environment"; fi
if grep -Eq 'run: bash scripts/e2e-evidence\.sh "\$HEAD_SHA" e2e-handoff "\$PR_NUMBER"$' <<<"$collect_step"; then ok "review.yml: the collect step calls e2e-evidence.sh with the PR number"; else bad "review.yml: the collect step calls e2e-evidence.sh with the PR number"; fi
if grep -Eq '^[[:space:]]+run:.*\$\{\{' <<<"$collect_step"; then bad "review.yml: no expression on the collect step's command line"; else ok "review.yml: no expression on the collect step's command line"; fi
# Both wait steps run scripts/wait-for-check.sh, which looks at the newest `check` run (a re-run is waited
# for) and gives up early when no run appears (#192). No loop is left inline in the workflow.
if [ "$(grep -Ec '^[[:space:]]+run: bash (trusted/)?scripts/wait-for-check\.sh "\$HEAD_SHA"$' "$RV")" = 3 ]; then ok "review.yml: the three wait steps run scripts/wait-for-check.sh (review: check; ci-output: check and e2e)"; else bad "review.yml: the three wait steps run scripts/wait-for-check.sh (review: check; ci-output: check and e2e)"; fi
if grep -Eq 'CHECK_NAME:[[:space:]]+"?e2e"?' <<<"$rv_ci"; then ok "review.yml: ci-output also waits for the e2e check"; else bad "review.yml: ci-output also waits for the e2e check"; fi
if grep -q 'while \[ "\$waited"' "$RV"; then bad "review.yml: no wait loop is left inline"; else ok "review.yml: no wait loop is left inline"; fi
assert_grep scripts/wait-for-check.sh 'sort_by\(\.id\) \| if length == 0 then "missing" else last \| \.status end' "wait-for-check.sh reads the newest check run"
assert_grep "$RV" 'REVISION_BUDGET:[[:space:]]*\$\{\{[[:space:]]*vars\.REVISION_BUDGET' "review.yml passes REVISION_BUDGET to the merge gate"

# A workflow step that runs a script directly (scripts/x.sh, not "bash scripts/x.sh") needs the git
# executable bit, or the runner fails with "Permission denied" (this broke the coordinator and review
# workflows). direct_script_calls FILE prints each repo script a workflow runs directly.
direct_script_calls() {
  grep -E '(^|[[:space:]])(\./)?(scripts|tests/scripts/fixtures)/[A-Za-z0-9_.-]+\.sh' "$1" \
    | grep -vE '^[[:space:]]*#' \
    | grep -vE '(bash|sh)[[:space:]]+(\./)?(scripts|tests/scripts/fixtures)/' \
    | grep -oE '(scripts|tests/scripts/fixtures)/[A-Za-z0-9_.-]+\.sh' | sort -u
}
non_executable() { # path: succeeds when git records the file without the executable bit
  local mode; mode=$(git ls-files -s -- "$1" | awk '{print $1}')
  [ -n "$mode" ] && [ "$mode" != "100755" ]
}

echo "workflows: scripts that a workflow runs directly are executable in git"
if [ -n "$(direct_script_calls "$FIX/direct-call.yml" | while read -r sc; do non_executable "$sc" && echo "$sc"; done)" ]; then
  ok "a fixture that runs a non-executable script directly is reported"
else
  bad "a fixture that runs a non-executable script directly is reported"
fi
for f in .github/workflows/*.yml; do
  [ -f "$f" ] || continue
  for sc in $(direct_script_calls "$f"); do
    if non_executable "$sc"; then bad "$f runs $sc directly but it is not executable (mode $(git ls-files -s -- "$sc" | awk '{print $1}'))"; else ok "$f runs $sc directly and it is executable"; fi
  done
done

# The claude CLI that workflows install must be new enough for the API to accept it (the first review run
# failed with "Claude Code 2.1.0 does not support this model; version 2.1.280 or newer is required"),
# and every workflow must install the same version.
MIN_CLAUDE=2.1.280
claude_pins() { grep -ohE '@anthropic-ai/claude-code@[0-9][0-9.]*' "$1" | sed 's/.*@//' | sort -u; }
too_old() { # version: succeeds when it is older than MIN_CLAUDE
  [ "$(printf '%s\n%s\n' "$1" "$MIN_CLAUDE" | sort -V | head -1)" != "$MIN_CLAUDE" ]
}

echo "workflows: the pinned claude CLI is recent enough, and the same everywhere"
if too_old "$(claude_pins "$FIX/old-claude.yml")"; then ok "a fixture pinned to 2.1.0 is reported as too old"; else bad "a fixture pinned to 2.1.0 is reported as too old"; fi
all_pins=""
for f in .github/workflows/*.yml; do
  [ -f "$f" ] || continue
  for v in $(claude_pins "$f"); do
    all_pins="$all_pins $v"
    if too_old "$v"; then bad "$f installs claude-code@$v, older than $MIN_CLAUDE"; else ok "$f installs claude-code@$v (at least $MIN_CLAUDE)"; fi
  done
done
distinct=$(printf '%s\n' $all_pins | sort -u | grep -c . || true)
if [ "$distinct" -le 1 ]; then ok "all workflows install the same claude-code version"; else bad "all workflows install the same claude-code version (found:$(printf ' %s' $all_pins | tr ' ' '\n' | sort -u | tr '\n' ' '))"; fi

# --- ci-fix.yml (revise a PR when its CI check fails, #56) -------------------------------------
# ci_fix_violations FILE: one line per violation of the ci-fix.yml contract.
ci_fix_violations() {
  local f="$1" body fj
  body=$(grep -Ev '^[[:space:]]*#' "$f")
  grep -Eq '^  workflow_run:' <<<"$body" || echo "missing the workflow_run trigger"
  grep -Eq 'workflows:[[:space:]]*\[CI\]' <<<"$body" || echo "does not watch the CI workflow"
  grep -Eq 'types:[[:space:]]*\[completed\]' <<<"$body" || echo "does not trigger on completed"
  grep -Eq 'pull_request_target' <<<"$body" && echo "uses pull_request_target"
  fj=$(job_if "$f" fix)
  grep -q "vars\.AGENTS_PAUSED != 'true'" <<<"$fj" || echo "the if: lacks the AGENTS_PAUSED condition"
  grep -q "workflow_run\.conclusion == 'failure'" <<<"$fj" || echo "the if: lacks the conclusion == 'failure' condition"
  grep -q "workflow_run\.event == 'pull_request'" <<<"$fj" || echo "the if: lacks the event == 'pull_request' condition"
  grep -Eq 'workflow_run\.head_repository\.full_name == github\.repository' <<<"$fj" || echo "the if: lacks the same-repository head check"
  grep -Eq "startsWith\([^)]*head_branch, 'issue-'\)" <<<"$fj" && grep -Eq "startsWith\([^)]*head_branch, 'arch-'\)" <<<"$fj" || echo "the if: lacks the issue-/arch- branch prefix check"
  grep -Eq '^[[:space:]]+group:[[:space:]]*revise-pr-\$\{\{[^}]*workflow_run\.pull_requests\[0\]\.number[^}]*\}\}' <<<"$body" || echo "concurrency group is not revise-pr-<PR number>"
  grep -Eq '^[[:space:]]+cancel-in-progress:[[:space:]]*false' <<<"$body" || echo "concurrency may cancel a run in progress"
}

CF=.github/workflows/ci-fix.yml
echo "workflows: ci-fix.yml checker bites on a fixture without the same-repository check"
v=$(ci_fix_violations "$FIX/workflows/ci-fix-no-same-repo.yml")
if grep -q 'same-repository' <<<"$v"; then ok "a missing same-repository check is reported"; else bad "a missing same-repository check is reported; got: $v"; fi
if [ "$(grep -c . <<<"$v")" -eq 1 ]; then ok "and it is the only violation of that fixture"; else bad "the fixture has only that violation; got: $v"; fi
echo "workflows: ci-fix.yml"
if [ -f "$CF" ]; then ok "ci-fix.yml exists"; else bad "ci-fix.yml exists"; finish; exit; fi
v=$(ci_fix_violations "$CF")
if [ -z "$v" ]; then ok "ci-fix.yml meets the contract (trigger, job condition, concurrency)"; else bad "ci-fix.yml violates: $v"; fi
assert_no_grep "$CF" 'ANTHROPIC_' "sets no ANTHROPIC_* variable"
assert_no_grep "$CF" 'pull_request_target' "never uses pull_request_target"
assert_grep "$CF" 'CLAUDE_CODE_OAUTH_TOKEN:[[:space:]]*\$\{\{[[:space:]]*secrets\.CLAUDE_CODE_OAUTH_TOKEN' "CLAUDE_CODE_OAUTH_TOKEN comes from secrets"
assert_grep "$CF" '^  contents:[[:space:]]+read' "contents: read at workflow level"
assert_no_grep "$CF" ':[[:space:]]+write' "no write permission (the App token carries the writes)"
assert_grep "$CF" 'persist-credentials:[[:space:]]*false' "the checkout does not persist the workflow token"
assert_grep "$CF" 'ref:[[:space:]]*\$\{\{[[:space:]]*github\.event\.repository\.default_branch' "checks out the default branch, not the PR"
assert_grep "$CF" 'fetch-depth:[[:space:]]*0' "checks out full history"
tm=$(sed -nE 's/^    timeout-minutes:[[:space:]]*([0-9]+).*/\1/p' "$CF" | tail -1)
if [ -n "$tm" ] && [ "$tm" -le 55 ]; then ok "timeout-minutes is $tm (at most 55)"; else bad "timeout-minutes is at most 55 (got '$tm')"; fi
g=$(grep -n 'scripts/agent-guard.sh preflight' "$CF" | head -1 | cut -d: -f1)
c=$(grep -n 'scripts/coordinator.sh --revise' "$CF" | head -1 | cut -d: -f1)
m=$(grep -n 'actions/create-github-app-token@' "$CF" | head -1 | cut -d: -f1)
i=$(grep -n '@anthropic-ai/claude-code@[0-9]' "$CF" | head -1 | cut -d: -f1)
k=$(grep -n 'actions/checkout@' "$CF" | tail -1 | cut -d: -f1)
if [ -n "$g" ] && [ -n "$c" ] && [ "$g" -lt "$c" ]; then ok "preflight runs before coordinator.sh --revise"; else bad "preflight runs before coordinator.sh --revise"; fi
if [ -n "$k" ] && [ -n "$m" ] && [ -n "$i" ] && [ -n "$g" ] && [ "$k" -lt "$m" ] && [ "$m" -lt "$i" ] && [ "$i" -lt "$g" ]; then ok "checkout, token, claude install, then preflight"; else bad "checkout, token, claude install, then preflight"; fi
assert_grep "$CF" '--source ci --run "\$RUN_ID"' "coordinator.sh gets --source ci and the failed run id"
assert_grep "$CF" '78' "handles preflight exit code 78"
# Event text reaches the shell only through env: (never ${{ }} inside a run: block).
if awk '/^[[:space:]]+run:/ { inrun = 1 } /^[[:space:]]+(env|with|name|if|uses|id):/ { inrun = 0 } inrun && /\$\{\{[^}]*github\.event\./ { bad = 1 } END { exit !bad }' "$CF"; then
  bad "no run: block interpolates event data"
else
  ok "no run: block interpolates event data"
fi

# --- e2e-evidence.yml: publishes CI's screenshots on the PR (#175, ADR 0030) -----------------------
EE=.github/workflows/e2e-evidence.yml
echo "workflows: e2e-evidence.yml"
if [ -f "$EE" ]; then ok "e2e-evidence.yml exists"; else bad "e2e-evidence.yml exists"; fi
ee_on=$(sed -n '/^on:/,/^[a-z]/p' "$EE" | sed '$d')
if grep -Eq 'workflow_run:' <<<"$ee_on" && grep -Eq 'workflows:[[:space:]]*\[CI\]' <<<"$ee_on" && grep -Eq 'types:[[:space:]]*\[requested,[[:space:]]*completed\]' <<<"$ee_on"; then ok "e2e-evidence.yml triggers on workflow_run for CI, requested and completed"; else bad "e2e-evidence.yml triggers on workflow_run for CI, requested and completed"; fi
assert_eq "$(grep -E '^  [a-z_]+:' <<<"$ee_on" | tr -d ' :' | sort | tr '\n' ' ')" "schedule workflow_dispatch workflow_run " "and on schedule and workflow_dispatch (cleanup, #176), and on no pull_request trigger"
ee_perm=$(sed -n '/^permissions:/,/^[a-z]/p' "$EE" | sed '1d;$d' | sed 's/^ *//' | grep . | sort | tr '\n' ' ')
assert_eq "$ee_perm" "actions: read contents: write pull-requests: write " "e2e-evidence.yml has exactly contents: write, pull-requests: write and actions: read"
assert_grep "$EE" 'ref:[[:space:]]*\$\{\{[[:space:]]*github\.event\.repository\.default_branch' "e2e-evidence.yml checks out the default branch"
assert_eq "$(grep -c "actions/checkout@" "$EE")" "2" "once per job (publish and cleanup)"
assert_grep "$EE" 'persist-credentials:[[:space:]]*false' "with persist-credentials: false"
assert_no_grep "$EE" 'secrets\.' "e2e-evidence.yml uses no secrets"
if awk '/^[[:space:]]+run:/{r=1; next} r && /^[[:space:]]+[a-z-]+:/ && !/^[[:space:]]{10,}/{r=0} r' "$EE" | grep -q 'github\.event'; then bad "no \${{ github.event.* }} inside a run: block"; else ok "no \${{ github.event.* }} inside a run: block"; fi
if grep -E '^[[:space:]]+run:' "$EE" | grep -q '\${{'; then bad "no expression on a run: line"; else ok "no expression on a run: line"; fi
for v in EVIDENCE_RUN_ID EVIDENCE_HEAD_SHA EVIDENCE_EVENT EVIDENCE_HEAD_REPO EVIDENCE_ACTION; do
  assert_grep "$EE" "^[[:space:]]+$v:[[:space:]]*\\$\\{\\{[[:space:]]*github\\.event\\." "the event's $v goes in through env:"
done
assert_grep "$EE" 'concurrency:' "e2e-evidence.yml has a concurrency group"
assert_grep "$EE" 'e2e-evidence-\$\{\{[[:space:]]*github\.event\.workflow_run\.head_branch' "per head branch"
assert_grep "$EE" 'cancel-in-progress:[[:space:]]*false' "that does not cancel a run in progress"
assert_no_grep "$EE" 'uses:[[:space:]]*[^@[:space:]]+@[^0-9a-f[:space:]]' "e2e-evidence.yml: every action is pinned to a commit SHA"
assert_grep "$EE" 'run: bash scripts/publish-evidence\.sh$' "the publish job runs scripts/publish-evidence.sh from the base-branch checkout"
assert_grep "$EE" 'run: bash scripts/publish-evidence\.sh cleanup$' "the cleanup job runs scripts/publish-evidence.sh cleanup"
if grep -q 'publish-evidence\.sh' "$ROOT/scripts/publish-evidence.sh" && [ -x "$ROOT/scripts/publish-evidence.sh" ]; then ok "scripts/publish-evidence.sh exists and is executable"; else bad "scripts/publish-evidence.sh exists and is executable"; fi
ee_job() { awk -v j="  $1:" '$0 == j {on=1; print; next} on && /^  [a-z-]+:/ {exit} on' "$EE"; }
ee_pub=$(ee_job publish); ee_clean=$(ee_job cleanup)
if grep -Eq "^    if: github\.event_name == 'schedule' \|\| github\.event_name == 'workflow_dispatch'" <<<"$ee_clean"; then ok "the cleanup job runs only on schedule or workflow_dispatch"; else bad "the cleanup job runs only on schedule or workflow_dispatch"; fi
if grep -Eq "^    if: github\.event_name == 'workflow_run'" <<<"$ee_pub" && ! grep -q "schedule\|workflow_dispatch" <<<"$ee_pub"; then ok "the publish job runs only for workflow_run, never on schedule or dispatch"; else bad "the publish job runs only for workflow_run, never on schedule or dispatch"; fi
if grep -Eq 'ref:[[:space:]]*\$\{\{[[:space:]]*github\.event\.repository\.default_branch' <<<"$ee_clean" && grep -q 'persist-credentials: false' <<<"$ee_clean"; then ok "the cleanup job checks out the default branch without credentials"; else bad "the cleanup job checks out the default branch without credentials"; fi
if ! grep -qE 'workflow_run|pull_request|github\.event\.(comment|issue|pull)' <<<"$ee_clean"; then ok "no pull request or workflow_run data reaches the cleanup job"; else bad "no pull request or workflow_run data reaches the cleanup job"; fi
cron_min=$(sed -nE "s/^[[:space:]]*- cron: '([0-9]+) .*/\1/p" "$EE")
if [ -n "$cron_min" ] && [ "$cron_min" != 17 ]; then ok "the cron minute is $cron_min, not the coordinator's 17"; else bad "the cron minute is not the coordinator's 17 ('$cron_min')"; fi
assert_grep "$EE" "cron: '[0-9]+ [0-9]+ \* \* \*'" "and the schedule is daily"
assert_grep docs/workflow.md 'RETENTION_DAYS' "docs/workflow.md names the retention constant"
# The only push the publisher makes names one ref, and no other script force-pushes (ADR 0030).
assert_eq "$(grep -cE 'git .*push' "$ROOT/scripts/publish-evidence.sh")" "1" "publish-evidence.sh pushes in one place"
assert_grep "$ROOT/scripts/publish-evidence.sh" 'push -q --force "\$REMOTE" "\$EV_SHA:refs/heads/\$BRANCH"' "and that push names only refs/heads/evidence/pr-<N>"
if grep -rlE 'push (--force|-f)|--force-with-lease' "$ROOT/.github/workflows" "$ROOT/scripts" | grep -v 'publish-evidence\.sh' | grep -q .; then bad "no other workflow or script force-pushes"; else ok "no other workflow or script force-pushes"; fi

finish
