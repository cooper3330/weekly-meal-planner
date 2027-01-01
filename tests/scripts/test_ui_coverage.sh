#!/usr/bin/env bash
# scripts/ui-coverage.sh checks a task's UI criteria against the flows in summary.json (#131 AC-2, ADR 0030). Offline.
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
S="$T/summary.json"
B="$T/task.md"

flows_ok='{"flows":[
  {"name":"home","status":"passed","proves":[{"issue":92,"criteria":["AC-2","AC-4"]}]},
  {"name":"profile-edit","status":"passed","proves":[{"issue":92,"criteria":["AC-4"]},{"issue":99,"criteria":["AC-1"]}]}]}'

# run SUMMARY-JSON TASK-TEXT: sets rc and out.
run() {
  printf '%s' "$1" > "$S"; printf '%b' "$2" > "$B"
  rc=0; out=$(bash scripts/ui-coverage.sh "$S" "$B" 2>/dev/null) || rc=$?
}

echo "ui-coverage: every criterion covered by a passing flow"
run "$flows_ok" 'Goal\n\nUI criteria: #92 AC-2, #92 AC-4\n'
assert_eq "$rc" "0" "exit 0"
assert_eq "$out" "#92 AC-2: home (passed)
#92 AC-4: home (passed), profile-edit (passed)" "one line per criterion, flows sorted"

echo "ui-coverage: gaps"
run "$flows_ok" 'UI criteria: #92 AC-2, #92 AC-9\n'
assert_eq "$rc" "1" "a criterion with no flow: exit 1"
assert_grep <(echo "$out") '^#92 AC-9: MISSING$' "is printed as MISSING"
run '{"flows":[{"name":"home","status":"failed","proves":[{"issue":92,"criteria":["AC-2"]}]}]}' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "1" "covered only by a failing flow: exit 1"
assert_eq "$out" "#92 AC-2: home (failed)" "the failing flow is shown"
run '{"flows":[{"name":"a","status":"failed","proves":[{"issue":92,"criteria":["AC-2"]}]},{"name":"b","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]}]}' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "0" "one failing and one passing flow: exit 0"
assert_eq "$out" "#92 AC-2: a (failed), b (passed)" "both are shown"
run "$flows_ok" 'UI criteria: #99 AC-2\n'
assert_eq "$rc" "1" "a flow proving the same AC of another issue does not count"
assert_eq "$out" "#99 AC-2: MISSING" "so it is MISSING"
run '{"flows":[]}' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "1" "no flows at all: exit 1"

echo "ui-coverage: lettered criteria (#296)"
lettered='{"flows":[{"name":"fb","status":"passed","proves":[{"issue":11,"criteria":["AC-1a","AC-3"]}]}]}'
run "$lettered" 'UI criteria: #11 AC-1a, #11 AC-3\n'
assert_eq "$rc" "0" "AC-1a and AC-3 covered: exit 0"
assert_eq "$out" "#11 AC-1a: fb (passed)
#11 AC-3: fb (passed)" "the lettered criterion is printed whole"
run "$lettered" 'UI criteria: #11 AC-1b\n'
assert_eq "$rc" "1" "AC-1b has no flow: exit 1"
assert_eq "$out" "#11 AC-1b: MISSING" "and is MISSING"
run "$lettered" 'UI criteria: #11 AC-1\n'
assert_eq "$out" "#11 AC-1: MISSING" "AC-1 is not AC-1a"
for bad in AC-1ab AC-1A AC-a AC-; do
  run "$lettered" "UI criteria: #11 $bad\n"
  assert_eq "$rc" "1" "$bad is unreadable: exit 1"
  assert_grep <(echo "$out") 'unreadable entry' "$bad reports an unreadable entry"
done

echo "ui-coverage: none, or no line"
run "$flows_ok" 'UI criteria: none\n'
assert_eq "$rc" "0" "none: exit 0"
assert_eq "$out" "" "none: prints nothing"
run "$flows_ok" 'Goal\n\nBlocked by: #1\n'
assert_eq "$rc" "3" "no UI criteria line: exit 3"
run "$flows_ok" 'UI criteria: #92 AC-9\nUI criteria: #92 AC-2\n'
assert_eq "$out" "#92 AC-9: MISSING" "two lines: the first counts"
run "$flows_ok" 'UI criteria: none\nUI criteria: #92 AC-9\n'
assert_eq "$rc" "0" "none first, a criterion second: the first counts"

echo "ui-coverage: spacing"
run "$flows_ok" 'UI criteria:   #92   AC-2 ,   #92 AC-4  \n'
assert_eq "$rc" "0" "extra spaces parse"
assert_eq "$(printf '%s\n' "$out" | wc -l | tr -d ' ')" "2" "and give two lines"
run "$flows_ok" 'UI criteria: #92 AC-2,#92 AC-4\r\n'
assert_eq "$rc" "0" "no space after the comma, CRLF: parses"
assert_eq "$(printf '%s\n' "$out" | wc -l | tr -d ' ')" "2" "and gives two lines"

echo "ui-coverage: nothing from the files is printed except numbers, criteria and plain flow names"
run '{"flows":[{"name":"bad`id","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]},
  {"name":"$(touch x)","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]},
  {"name":"Upper","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]},
  {"name":"ok-flow","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]}]}' 'UI criteria: #92 AC-2\n'
assert_eq "$out" "#92 AC-2: ok-flow (passed)" "flow names that do not match the pattern are never printed"
run '{"flows":[{"name":"a`b","status":"passed","proves":[{"issue":92,"criteria":["AC-2"]}]}]}' 'UI criteria: #92 AC-2\n'
assert_eq "$out" "#92 AC-2: MISSING" "a flow whose name has a backtick does not count"
run "$flows_ok" 'UI criteria: #92 AC-2; rm -rf /, #92 AC-4\n'
assert_eq "$rc" "1" "a criterion with trailing text: exit 1"
if grep -qE 'rm|;' <<<"$out"; then bad "AC-2; rm -rf is never printed"; else ok "AC-2; rm -rf is never printed"; fi
assert_grep <(echo "$out") '^#92 AC-4: ' "the valid entry is still checked"
long=$(printf 'a%.0s' $(seq 1 70))
run "{\"flows\":[{\"name\":\"$long\",\"status\":\"passed\",\"proves\":[{\"issue\":92,\"criteria\":[\"AC-2\"]}]}]}" 'UI criteria: #92 AC-2\n'
assert_eq "$out" "#92 AC-2: MISSING" "a 70-character flow name is never printed"

echo "ui-coverage: odd summary shapes do not crash it"
run '{"flows":[null,1,"x",{"name":5},{"name":"a","status":"passed","proves":"AC-2"},{"name":"b","status":"passed","proves":[7,{"issue":"92","criteria":"AC-2"}]}]}' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "1" "wrong types: a gap, exit 1"
run '{}' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "1" "no flows key: exit 1"

echo "ui-coverage: unreadable input"
run '' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "2" "an empty summary.json: exit 2"
run 'not json {' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "2" "an invalid summary.json: exit 2"
run '[1,2]' 'UI criteria: #92 AC-2\n'
assert_eq "$rc" "2" "a summary.json that is not an object: exit 2"
rc=0; bash scripts/ui-coverage.sh "$T/missing.json" "$B" >/dev/null 2>&1 || rc=$?
assert_eq "$rc" "2" "a missing summary file: exit 2"
printf '%s' "$flows_ok" > "$S"
rc=0; bash scripts/ui-coverage.sh "$S" "$T/missing.md" >/dev/null 2>&1 || rc=$?
assert_eq "$rc" "2" "a missing task file: exit 2"
rc=0; bash scripts/ui-coverage.sh "$S" >/dev/null 2>&1 || rc=$?
assert_eq "$rc" "2" "a missing argument: exit 2"

echo "ui-coverage: pure"
grep -Ev '^[[:space:]]*#' scripts/ui-coverage.sh > "$T/code"
assert_no_grep "$T/code" '(^|[^[:alnum:]_-])(gh|curl|wget|eval|source)[[:space:]]' "no network call, eval or source"

finish
