#!/usr/bin/env bash
# The "finish small fixes in the PR" standing rule must be stated where every session and agent reads it:
# CLAUDE.md (every session), developer.md (who writes the PR) and reviewer.md (who gates it).
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1

C=CLAUDE.md
D=.claude/agents/developer.md
R=.claude/agents/reviewer.md

echo "rules: a small fix related to a PR's own work is finished in that PR"
for f in "$C" "$D" "$R"; do
  assert_grep "$f" 'small fix' "$f names the small-fix rule"
  assert_grep "$f" 'never (defer|push (it )?off)|never defers' "$f says never to defer it"
  assert_grep "$f" 'follow-up' "$f rules out a follow-up PR or issue for it"
  assert_grep "$f" 'unrelated' "$f keeps the PR off unrelated work"
done
assert_grep "$C" 'fully complete' "CLAUDE.md says the work is fully complete within the PR"
assert_grep "$D" 'fully complete' "developer.md says the work is fully complete within the PR"
assert_grep "$R" 'request changes' "reviewer.md asks for changes when a related gap is deferred"
assert_no_grep "$D" 'never expand scope \(file a new issue for discovered work\)' "developer.md no longer files every discovery as a new issue"
assert_grep "$D" 'new issue' "developer.md still files unrelated discovered work as a new issue"
