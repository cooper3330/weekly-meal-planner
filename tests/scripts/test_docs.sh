#!/usr/bin/env bash
# Guards against drift: docs/workflow.md must list every secret and variable the workflows use,
# in its "Manual repository settings" section, plus the settings an agent cannot make.
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1

DOC="docs/workflow.md"
WF_DIR=".github/workflows"
CLAUDE_MD="CLAUDE.md"

# section FILE: prints the "Manual repository settings" section (heading to the next "## " heading).
section() { awk '/^## Manual repository settings/{f=1; print; next} f && /^## /{exit} f' "$1"; }

# refs DIR KIND: names referenced as KIND.NAME in the workflows. GITHUB_TOKEN is automatic, not a setting.
refs() { grep -rhoE "\b$2\.[A-Z][A-Z0-9_]*" "$1"/*.yml 2>/dev/null | sed "s/^$2\.//" | grep -vx GITHUB_TOKEN | sort -u; }

check_doc() { # doc workflows_dir
  local doc="$1" dir="$2" sec name
  sec=$(section "$doc")
  if [ -z "$sec" ]; then bad "$doc has a 'Manual repository settings' section"; return; fi
  ok "$doc has a 'Manual repository settings' section"
  for name in $(refs "$dir" secrets); do
    if grep -Fq -- "$name" <<<"$sec"; then ok "secret $name is listed"; else bad "secret $name is listed"; fi
  done
  for name in $(refs "$dir" vars); do
    if grep -Fq -- "$name" <<<"$sec"; then ok "variable $name is listed"; else bad "variable $name is listed"; fi
  done
}

echo "docs: every secret and variable the workflows use is in the manual settings section"
check_doc "$DOC" "$WF_DIR"

echo "docs: a new secret or variable in a workflow makes the check fail (fixture)"
new_sandbox
mkdir -p "$T/wf"
cp "$WF_DIR"/*.yml "$T/wf/"
printf 'jobs:\n  x:\n    steps:\n      - run: echo ${{ secrets.NEW_ONE }} ${{ vars.NEW_VAR }}\n' > "$T/wf/fixture.yml"
out=$(check_doc "$DOC" "$T/wf")
if grep -q 'FAIL  secret NEW_ONE' <<<"$out" && grep -q 'FAIL  variable NEW_VAR' <<<"$out"; then
  ok "undocumented secret and variable are reported"
else
  bad "undocumented secret and variable are reported"
fi

echo "docs: the section names the settings the owner must make"
sec=$(section "$DOC")
for phrase in '`check`' 'Require review from Code Owners' 'Allow auto-merge' 'Automatically delete head branches' \
  'Allow GitHub Actions to create and approve pull requests' 'claude setup-token' 'scripts/setup-project.sh' \
  'risk:high' 'needs-human' '60 days' 'Do not allow bypassing'; do
  if grep -Fq -- "$phrase" <<<"$sec"; then ok "mentions $phrase"; else bad "mentions $phrase"; fi
done

echo "docs: no stale 'until #4' wording"
assert_no_grep "$DOC" 'until #4' "workflow.md has no 'until #4'"
assert_no_grep "$DOC" '#4 (lands|will take)' "workflow.md does not say #4 is pending"

echo "docs: the gate is described, and the protected list is not copied"
assert_grep "$DOC" '\.github/risk-paths' "workflow.md points to .github/risk-paths"
assert_grep "$DOC" 'AGENTS_PAUSED' "workflow.md describes the kill switch"
assert_grep "$DOC" '`ci\.yml`.*`check`.*`e2e`|`ci\.yml`.*`e2e`.*`check`' "workflow.md's ci.yml row names both jobs (#143)"
assert_grep <(section "$DOC") 'select the `e2e` status|`check` and `e2e`' "the branch protection step selects the e2e status (#143)"
assert_grep <(section "$DOC") 'always reports' "and says why it can be required at once"
assert_grep "$DOC" 'A failed `e2e` is handled like a failed `check`' "workflow.md: a failed e2e is handled like a failed check (#146)"
assert_grep "$DOC" 'Reproduce: make e2e FLOW' "workflow.md names the Reproduce command (#146)"
assert_no_grep "$DOC" 'src/mealplanner/config\.py' "workflow.md does not copy the protected list"
assert_no_grep "$DOC" 'PROJECT_NUMBER.*none' "PROJECT_NUMBER default is not documented as none (Actions falls back to 1)"
assert_grep "$CLAUDE_MD" 'risk:high' "CLAUDE.md mentions risk:high"
assert_grep README.md 'Running the agents' "README.md has a 'Running the agents' note"

echo "docs: README explains how to run the app (#90)"
run_sec() { awk '/^## Running the app/{f=1; print; next} f && /^## /{exit} f' README.md; }
assert_grep <(run_sec) '`make run`' "README 'Running the app' names make run"
assert_grep <(run_sec) '127\.0\.0\.1' "README 'Running the app' says it listens on loopback"
assert_grep <(run_sec) 'PYTHONPATH=src' "README 'Running the app' says a bare uv run needs PYTHONPATH=src"
assert_grep <(run_sec) '\.env\.example' "README 'Running the app' points to .env.example"
for v in $(grep -oE '^MEALPLANNER_[A-Z_]+' .env.example | sort -u); do
  assert_grep <(run_sec) "$v" "README 'Running the app' lists $v"
done

echo "docs: the tailnet steps start the bridge, and the Mac start-up guide exists (#311)"
tail_sec() { awk '/^## Run it on your tailnet/{f=1; print; next} f && /^## /{exit} f' README.md; }
assert_grep <(tail_sec) 'make run' "README 'Run it on your tailnet' starts with make run"
assert_no_grep <(tail_sec) 'uv run --env-file \.env python -m mealplanner' "README no longer starts the app without the bridge"
assert_grep <(tail_sec) '~/\.local/bin/claude' "README names the only place the bridge looks for claude"
assert_grep <(tail_sec) 'make bridge-smoke' "README says to run make bridge-smoke before make run"
assert_grep <(tail_sec) '2\.1\.248' "README gives the minimum Claude CLI version"
assert_grep <(tail_sec) 'start-on-mac-startup\.md' "README links the Mac start-up guide"
assert_grep docs/start-on-mac-startup.md 'FileVault' "start-up guide covers FileVault"
assert_grep docs/start-on-mac-startup.md 'launchctl bootout' "start-up guide says how to stop it"
assert_grep docs/start-on-mac-startup.md 'tailscale serve --bg' "start-up guide covers tailscale serve"
assert_grep docs/start-on-mac-startup.md 'not run on a Mac|Nothing below was run on a Mac' "start-up guide says what was not tested"

echo "docs: the agent-browser document, bug template and PR template (#106)"
assert_grep "$DOC" 'agent-browser\.md' "workflow.md links docs/agent-browser.md"
assert_grep .github/pull_request_template.md '^## User-visible behaviour' "PR template has the User-visible behaviour section"
assert_grep .github/pull_request_template.md 'no user-visible change' "PR template offers 'no user-visible change'"
assert_grep .github/ISSUE_TEMPLATE/bug.yml 'type:bug' "bug template carries the type:bug label"
assert_grep .github/ISSUE_TEMPLATE/bug.yml 'render: json' "bug template renders steps as json"
for t in browser-install app-up app-down browse e2e; do
  assert_grep docs/agent-browser.md "make $t" "agent-browser.md covers make $t"
done

echo "docs: the visual evidence section (#175)"
ev=$(awk '/^## Visual evidence on pull requests/{on=1;next} on && /^## /{exit} on' "$DOC")
for pat in 'evidence/pr-' 'commit-SHA|SHA' 'Evidence rejected' 'unavailable' 'Out of date|out of date' 'Not re-run' '14 days' 'git config --add remote\.origin\.fetch' 'not a real phone' 'exactly the screenshots'; do
  if grep -Eq "$pat" <<<"$ev"; then ok "the section covers: $pat"; else bad "the section covers: $pat"; fi
done

finish
