#!/usr/bin/env bash
# Tests for scripts/agent-guard.sh (offline, stubbed gh/claude/date).
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1
SENTINEL="sk-ant-oat-SENTINEL"
guard() { bash scripts/agent-guard.sh "$@"; }

echo "preflight: the token is required"
new_sandbox
for v in unset empty blank; do
  case "$v" in
    unset) out=$(env -u CLAUDE_CODE_OAUTH_TOKEN bash scripts/agent-guard.sh preflight 2>&1); rc=$? ;;
    empty) out=$(CLAUDE_CODE_OAUTH_TOKEN="" guard preflight 2>&1); rc=$? ;;
    blank) out=$(CLAUDE_CODE_OAUTH_TOKEN="   " guard preflight 2>&1); rc=$? ;;
  esac
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 78 ]; then ok "token $v fails (exit $rc)"; else bad "token $v fails (exit $rc)"; fi
  if grep -q 'CLAUDE_CODE_OAUTH_TOKEN' <<<"$out" && grep -q 'claude setup-token' <<<"$out"; then ok "token $v: message names the variable and the fix"; else bad "token $v: message names the variable and the fix"; fi
done
assert_count "$T/claude.calls" "called" 0 "claude is never called by preflight"

echo "preflight: API billing variables are rejected"
for var in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN; do
  out=$(env "$var=whatever-secret" CLAUDE_CODE_OAUTH_TOKEN="$SENTINEL" bash scripts/agent-guard.sh preflight 2>&1); rc=$?
  if [ "$rc" -ne 0 ]; then ok "$var set fails"; else bad "$var set fails"; fi
  if grep -q "$var" <<<"$out"; then ok "$var is named"; else bad "$var is named"; fi
  if grep -q 'whatever-secret' <<<"$out"; then bad "$var value not echoed"; else ok "$var value not echoed"; fi
done

echo "preflight: the token never appears in output"
out=$(CLAUDE_CODE_OAUTH_TOKEN="$SENTINEL" guard preflight 2>&1); rc=$?
assert_eq "$rc" "0" "valid token passes"
if grep -q "$SENTINEL" <<<"$out"; then bad "success output is free of the token"; else ok "success output is free of the token"; fi
out=$(CLAUDE_CODE_OAUTH_TOKEN="$SENTINEL" ANTHROPIC_API_KEY=x guard preflight 2>&1)
if grep -q "$SENTINEL" <<<"$out"; then bad "failure output is free of the token"; else ok "failure output is free of the token"; fi
out=$(CLAUDE_CODE_OAUTH_TOKEN="$SENTINEL" AGENT_DAILY_RUNS=abc guard preflight 2>&1)
if grep -q "$SENTINEL" <<<"$out"; then bad "cap-error output is free of the token"; else ok "cap-error output is free of the token"; fi

echo "preflight: daily cap"
today=$(date -u +%Y-%m-%d)
yday=$(date -u -r $(( $(date -u +%s) - 86400 )) +%Y-%m-%d 2>/dev/null || date -u -d yesterday +%Y-%m-%d)
mkruns() { # count date conclusion [workflow]
  jq -n --argjson n "$1" --arg d "$2" --arg c "$3" --arg w "${4:-Coordinator}" \
    '[range($n) | {workflowName:$w, conclusion:$c, status:"completed", createdAt:($d + "T10:00:00Z")}]'
}
pf() { CLAUDE_CODE_OAUTH_TOKEN="$SENTINEL" guard preflight 2>&1; }
mkruns 11 "$today" success > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "11 runs with cap 12 passes"
mkruns 12 "$today" success > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "12 runs with cap 12 exits 78"
if grep -qi 'cap' <<<"$out"; then ok "a notice is printed at the cap"; else bad "a notice is printed at the cap"; fi
mkruns 13 "$today" success > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "over the cap exits 78"
{ mkruns 11 "$today" success; mkruns 5 "$yday" success; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "yesterday's runs are not counted"
{ mkruns 11 "$today" success; mkruns 5 "$today" skipped; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "skipped runs are not counted"
{ mkruns 11 "$today" success; mkruns 5 "$today" cancelled; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "cancelled Coordinator runs are counted (a timed-out or hand-cancelled run called claude; a run cannot be told apart from a superseded pending one)"
{ mkruns 11 "$today" success; mkruns 5 "$today" cancelled Review; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "cancelled Review runs (cancel-in-progress, they called claude) are counted"
# The visual review probe (#172) is a manual workflow that calls claude like a review does: it counts too.
{ mkruns 11 "$today" success; mkruns 5 "$today" cancelled "Visual review probe"; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "Visual review probe runs are counted toward the daily cap"
{ mkruns 11 "$today" success; mkruns 5 "$today" skipped "Visual review probe"; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "skipped Visual review probe runs (the kill switch) are not counted"
# A Review run that concluded success but skipped the reviewer step was cap-skipped: not counted.
mkrr() { jq -n --argjson n "$1" --argjson id "$2" --arg d "$today" '[range($n) | {databaseId:($id + .), workflowName:"Review", conclusion:"success", status:"completed", createdAt:($d + "T10:00:00Z")}]'; }
for i in 901 902 903 904 905; do
  echo '{"jobs":[{"name":"review","steps":[{"name":"Preflight","conclusion":"success"},{"name":"Run the reviewer","conclusion":"skipped"}]},{"name":"merge-gate","conclusion":"skipped","steps":[]}]}' > "$T/run_view_$i.json"
done
{ mkruns 11 "$today" success; mkrr 5 901; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "cap-skipped Review runs (reviewer step skipped) are not counted"
for i in 901 902 903 904 905; do
  echo '{"jobs":[{"name":"review","steps":[{"name":"Run the reviewer","conclusion":"success"}]}]}' > "$T/run_view_$i.json"
done
{ mkruns 11 "$today" success; mkrr 5 901; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "Review runs that ran the reviewer are counted"
rm -f "$T"/run_view_9*.json
{ mkruns 11 "$today" success; mkrr 5 901; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "a Review run whose jobs cannot be read is counted"
# Coordinator and Revise runs the cap skipped conclude success with only their "Daily cap skip" step run.
mkwr() { jq -n --argjson n "$1" --argjson id "$2" --arg w "$3" --arg d "$today" '[range($n) | {databaseId:($id + .), workflowName:$w, conclusion:"success", status:"completed", createdAt:($d + "T10:00:00Z")}]'; }
for i in 911 912 913 914 915; do
  echo '{"jobs":[{"name":"pass","steps":[{"name":"Preflight","conclusion":"success"},{"name":"Daily cap skip","conclusion":"success"},{"name":"Run the coordinator (ready label)","conclusion":"skipped"},{"name":"Run the coordinator","conclusion":"skipped"}]}]}' > "$T/run_view_$i.json"
done
{ mkruns 11 "$today" success; mkwr 5 911 Coordinator; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "cap-skipped Coordinator runs (Daily cap skip step ran) are not counted"
for i in 911 912 913 914 915; do
  echo '{"jobs":[{"name":"revise","steps":[{"name":"Preflight","conclusion":"success"},{"name":"Daily cap skip","conclusion":"success"},{"name":"Revise","conclusion":"skipped"}]}]}' > "$T/run_view_$i.json"
done
{ mkruns 11 "$today" success; mkwr 5 911 Revise; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "cap-skipped Revise runs (Daily cap skip step ran) are not counted"
for i in 911 912 913 914 915; do
  echo '{"jobs":[{"name":"pass","steps":[{"name":"Preflight","conclusion":"success"},{"name":"Daily cap skip","conclusion":"skipped"},{"name":"Run the coordinator (ready label)","conclusion":"skipped"},{"name":"Run the coordinator","conclusion":"success"}]}]}' > "$T/run_view_$i.json"
done
{ mkruns 11 "$today" success; mkwr 5 911 Coordinator; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "78" "Coordinator runs that ran claude (one run step skipped by event type) are counted"
rm -f "$T"/run_view_9*.json
{ mkruns 11 "$today" success; mkruns 5 "$today" success Other; } | jq -s add > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS=12 pf); rc=$?; assert_eq "$rc" "0" "workflows outside the list are not counted"
mkruns 12 "$today" success > "$T/run_list.json"
out=$(AGENT_DAILY_RUNS= pf); rc=$?; assert_eq "$rc" "78" "an empty cap (an unset repository variable passed through) means 12"
mkruns 12 "$today" success > "$T/run_list.json"
out=$(unset AGENT_DAILY_RUNS; pf); rc=$?; assert_eq "$rc" "78" "unset cap means 12"
mkruns 11 "$today" success > "$T/run_list.json"
out=$(unset AGENT_DAILY_RUNS; pf); rc=$?; assert_eq "$rc" "0" "unset cap, 11 runs passes"
out=$(AGENT_DAILY_RUNS=abc pf); rc=$?
if [ "$rc" -ne 0 ] && [ "$rc" -ne 78 ]; then ok "non-numeric cap fails"; else bad "non-numeric cap fails (exit $rc)"; fi
if grep -q 'AGENT_DAILY_RUNS' <<<"$out"; then ok "non-numeric cap names the variable"; else bad "non-numeric cap names the variable"; fi
assert_grep "$T/gh.log" '^gh run list .*--created' "counts with gh run list --created"

echo "skip-comment: one comment per head SHA"
new_sandbox
mkruns 12 "$today" success > "$T/run_list.json"
out=$(REPO=o/r AGENT_DAILY_RUNS=12 guard skip-comment --number 7 --sha abc123 2>&1); rc=$?
assert_eq "$rc" "0" "skip-comment exits 0"
assert_count "$T/gh.log" '^gh pr comment 7 ' 1 "posts one PR comment"
assert_grep "$T/gh.log" 'daily agent cap' "comment says the daily cap was reached"
assert_grep "$T/gh.log" '12 agent runs.*AGENT_DAILY_RUNS=12' "comment gives the count and the cap"
assert_grep "$T/gh.log" '00:00 UTC' "comment says to wait for 00:00 UTC"
assert_grep "$T/gh.log" 're-run' "comment says to re-run the job"
assert_grep "$T/gh.log" '<!-- agent:review-skipped sha=abc123 -->' "comment carries the per-SHA marker"
echo '[{"body":"x <!-- agent:review-skipped sha=abc123 --> y"}]' > "$T/issue_comments_7.json"
: > "$T/gh.log"
out=$(REPO=o/r AGENT_DAILY_RUNS=12 guard skip-comment --number 7 --sha abc123 2>&1); rc=$?
assert_eq "$rc" "0" "a re-run on the same SHA exits 0"
assert_count "$T/gh.log" '^gh pr comment' 0 "a re-run on the same SHA posts nothing"
out=$(REPO=o/r AGENT_DAILY_RUNS=12 guard skip-comment --number 7 --sha def456 2>&1)
assert_count "$T/gh.log" '^gh pr comment 7 ' 1 "a new head SHA gets its own comment"
# The marker first, then far more output than a pipe holds: an early-exiting grep must not make gh die
# with SIGPIPE (pipefail) and the check conclude "not posted".
jq -n '[{body:"<!-- agent:review-skipped sha=abc123 -->"}] + [range(40000) | {body:("filler " + ("x" * 200))}]' > "$T/issue_comments_7.json"
: > "$T/gh.log"
out=$(REPO=o/r AGENT_DAILY_RUNS=12 guard skip-comment --number 7 --sha abc123 2>&1); rc=$?
assert_eq "$rc" "0" "a marker followed by many more comments exits 0"
assert_count "$T/gh.log" '^gh pr comment' 0 "a marker followed by many more comments posts nothing"
out=$(guard skip-comment --number 7 2>&1); rc=$?; assert_eq "$rc" "2" "skip-comment without --sha is a usage error"

echo "run: argument errors"
out=$(guard run --kind pr --number 5 2>&1); rc=$?; assert_eq "$rc" "2" "missing -- is a usage error"
out=$(guard run --kind pr --number 5 -- 2>&1); rc=$?; assert_eq "$rc" "2" "missing command is a usage error"
out=$(guard run --kind pr -- true 2>&1); rc=$?; assert_eq "$rc" "2" "pr without --number is a usage error"
out=$(guard run --kind bogus --number 5 -- true 2>&1); rc=$?; assert_eq "$rc" "2" "unknown kind is a usage error"

echo "run: success and plain failure post nothing"
new_sandbox
guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
assert_eq "$rc" "0" "success passes exit 0"
assert_no_grep "$T/gh.log" 'comment' "no comment on success"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
assert_eq "$rc" "1" "failure exit code passes through"
assert_no_grep "$T/gh.log" 'comment' "no comment on a plain failure"
guard run --kind pr --number 5 -- bash -c 'exit 7' >/dev/null 2>&1; rc=$?
assert_eq "$rc" "7" "exit code 7 passes through"
out=$(guard run --kind pr --number 5 -- bash -c 'echo hello; echo oops >&2' 2>"$T/err")
assert_eq "$out" "hello" "stdout is passed through"
assert_grep "$T/err" 'oops' "stderr is passed through"

echo "run: a usage limit posts one comment and does not retry"
new_sandbox
echo "Claude AI usage limit reached" > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
if [ "$rc" -ne 0 ]; then ok "exits non-zero"; else bad "exits non-zero"; fi
assert_count "$T/gh.log" '^gh pr comment 5 ' 1 "one gh pr comment on PR 5"
assert_count "$T/gh.log" 'agent:limit' 1 "comment carries the marker"
assert_grep "$T/gh.log" 'subscription usage limit' "comment says the subscription usage limit was hit"
assert_count "$T/claude.calls" "called" 1 "the command ran exactly once"
new_sandbox
echo "5-hour limit reached ∙ resets 3pm (UTC)" > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind issue --number 9 -- claude -p hi >/dev/null 2>&1; rc=$?
if [ "$rc" -ne 0 ]; then ok "exits non-zero when the command also failed"; else bad "exits non-zero when the command also failed"; fi
assert_count "$T/gh.log" '^gh issue comment 9 ' 1 "one gh issue comment for --kind issue"
assert_grep "$T/gh.log" 'resets 3pm' "reset time is included"
assert_count "$T/claude.calls" "called" 1 "no retry after a failed limit run"
new_sandbox
echo "You've hit your limit" > "$T/claude.err"
STUB_CLAUDE_FAIL=1 REPO=o/r guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1
assert_grep "$T/gh.log" '^gh pr comment 5 --repo o/r' "comment goes to REPO when set"
assert_no_grep "$T/gh.log" 'resets' "no reset time when the output gives none"
new_sandbox
echo "Claude AI usage limit reached" > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind none -- claude -p hi >/dev/null 2>"$T/err"; rc=$?
if [ "$rc" -ne 0 ]; then ok "--kind none exits non-zero on a limit"; else bad "--kind none exits non-zero on a limit"; fi
assert_no_grep "$T/gh.log" 'comment' "--kind none posts nothing"
assert_grep "$T/err" 'usage limit' "--kind none logs the limit"

echo "run: the final is_error result of --output-format json counts as the CLI's own message"
new_sandbox
echo '{"type":"result","subtype":"success","is_error":true,"result":"Claude AI usage limit reached|1760000000. Your limit resets at 5pm"}' > "$T/claude.out"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
if [ "$rc" -ne 0 ]; then ok "json is_error limit exits non-zero"; else bad "json is_error limit exits non-zero"; fi
assert_count "$T/gh.log" '^gh pr comment 5 .*agent:limit' 1 "json is_error limit posts one comment"
assert_grep "$T/gh.log" 'resets at 5pm' "json is_error limit reports the reset time"
new_sandbox
echo '{"type":"result","subtype":"success","is_error":false,"result":"Usage limit reached. Your limit resets at 5pm"}' > "$T/claude.out"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1
assert_no_grep "$T/gh.log" 'comment' "a non-error json result that mentions the limit posts nothing"

echo "run: agent-written text that mentions a limit is not a limit stop"
new_sandbox
echo "Usage limit reached. Your limit resets at 5pm" > "$T/claude.out"
guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
assert_eq "$rc" "0" "a zero-exit run that mentions the limit exits zero"
assert_no_grep "$T/gh.log" 'comment' "and posts nothing"
new_sandbox
echo "Usage limit reached. Your limit resets at 5pm" > "$T/claude.err"
guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
assert_eq "$rc" "0" "a zero-exit run with the message on stderr exits zero"
assert_no_grep "$T/gh.log" 'comment' "and posts nothing (a non-zero exit is required)"
new_sandbox
{ for i in 1 2 3 4 5 6; do echo "Here is a long summary line $i of what I did."; done
  echo 'echo "Usage limit reached. Your limit resets at 5pm" > "$T/claude.out"'
  echo "More text after."; } > "$T/claude.out"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1; rc=$?
assert_eq "$rc" "1" "a non-limit failure keeps its exit code"
assert_no_grep "$T/gh.log" 'comment' "a limit mention in model text on stdout posts nothing"

echo "run: the reset text is a strict time phrase"
new_sandbox
echo 'Usage limit reached. Your limit resets at 5pm" > "$T/claude.out"\nrc=0; bash scripts/review.sh 71 >/dev/null' > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1
assert_grep "$T/gh.log" 'Limit resets at 5pm\.' "reports at most the time phrase"
assert_no_grep "$T/gh.log" 'claude\.out|review\.sh' "no output fragment leaks into the comment"
new_sandbox
echo "Usage limit reached. Your limit resets at 17:00 UTC" > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1
assert_grep "$T/gh.log" 'resets at 17:00 UTC' "a 24-hour time with UTC is reported"
new_sandbox
echo 'Usage limit reached. Your limit resets soon, see "$T/claude.out"' > "$T/claude.err"
STUB_CLAUDE_FAIL=1 guard run --kind pr --number 5 -- claude -p hi >/dev/null 2>&1
assert_count "$T/gh.log" 'agent:limit' 1 "still one comment when there is no time phrase"
assert_no_grep "$T/gh.log" 'resets|claude\.out' "the reset sentence is omitted"

finish
