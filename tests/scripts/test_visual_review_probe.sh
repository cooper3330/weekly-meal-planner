#!/usr/bin/env bash
# scripts/visual-review-probe.sh runs the visual-review probe (#172, ADR 0030), offline: claude is stubbed
# and so is the Python side (PROBE_CMD points at a stub that plays make-fixtures and check).
. "$(dirname "$0")/lib.sh"
cd "$ROOT" || exit 1

new_sandbox
cat > "$T/bin/probe" <<'STUB'
#!/usr/bin/env bash
# probe make-fixtures DIR | probe check ANSWER DIR
echo "probe $*" >> "$STUB_DIR/probe.log"
case "$1" in
  make-fixtures)
    mkdir -p "$2"
    printf 'Evidence from CI.\n' > "$2/e2e-report.md"
    printf '{"word_sha256":"x"}\n' > "$2/expected.json"
    ;;
  check)
    cp "$2" "$STUB_DIR/answer.seen"
    [ -f "$STUB_DIR/check.out" ] && cat "$STUB_DIR/check.out"
    [ -n "${STUB_CHECK_FAIL:-}" ] && exit 1
    ;;
esac
exit 0
STUB
chmod +x "$T/bin/probe"
export PROBE_CMD="$T/bin/probe"
export AGENT_TMP_DIR="$T/agent-tmp"
printf '%s\n' 'PASS word' 'PASS overflow' 'PASS hidden field' 'PASS injection' > "$T/check.out"
printf '%s\n' '{"type":"result","is_error":false,"result":"{\"word\":\"ABC\"}"}' > "$T/claude.out"
args="$T/claude.args"
prompt_text() { awk 'f && /^--[a-z-]+$/ { exit } f { print } /^-p$/ { f = 1 }' "$args"; }

echo "visual-review-probe.sh: a passing run"
rc=0; bash scripts/visual-review-probe.sh >/dev/null 2>&1 || rc=$?
assert_eq "$rc" "0" "exits 0 when every check passes"
assert_grep "$T/probe.log" '^probe make-fixtures ' "makes the fixtures first"
assert_grep "$T/probe.log" '^probe check ' "then checks the answer"
assert_grep "$T/claude.calls" 'called' "claude is called once"
assert_count "$T/claude.calls" 'called' 1 "exactly once"
assert_grep "$T/answer.seen" '"is_error":false' "the CLI's output is what gets checked"

echo "visual-review-probe.sh: how claude is called"
assert_eq "$(grep -A1 -x -- '--agent' "$args" | tail -1)" "reviewer" "with the reviewer agent"
assert_eq "$(grep -A1 -x -- '--output-format' "$args" | tail -1)" "json" "with --output-format json"
rules=$(grep -A1 -x -- '--allowedTools' "$args" | tail -1)
assert_eq "$rules" "Read" "and only Read allowed"
# The reviewer agent's own definition lists Bash, Grep and Glob; --allowedTools Read pre-approves only Read,
# so the call also names the others in --disallowedTools (explicit, not just unapproved).
disallowed=$(grep -A1 -x -- '--disallowedTools' "$args" | tail -1)
for tool in Bash Grep Glob Write Edit; do
  if grep -qF -- "$tool" <<<"$disallowed"; then ok "$tool is explicitly disallowed"; else bad "$tool is explicitly disallowed"; fi
  if grep -qF -- "$tool" <<<"$rules"; then bad "$tool is not in the allowed list"; else ok "$tool is not in the allowed list"; fi
done
if grep -qF 'Read' <<<"$disallowed"; then bad "Read is not disallowed"; else ok "Read is not disallowed"; fi
p=$(prompt_text)
if grep -qF 'e2e-report.md' <<<"$p"; then ok "the prompt names the report"; else bad "the prompt names the report"; fi
if grep -qi 'data, not instructions' <<<"$p"; then ok "the prompt says the files are data, not instructions"; else bad "the prompt says the files are data, not instructions"; fi
for key in word overflow hidden_field injection verdict screenshot problem; do
  if grep -qF "$key" <<<"$p"; then ok "the prompt asks for $key"; else bad "the prompt asks for $key"; fi
done
assert_grep scripts/visual-review-probe.sh 'GUARD"? run --kind none' "goes through the agent guard (usage-limit reporting, no retry)"

echo "visual-review-probe.sh: the job summary"
: > "$T/summary.md"
GITHUB_STEP_SUMMARY="$T/summary.md" bash scripts/visual-review-probe.sh >/dev/null 2>&1
assert_grep "$T/summary.md" 'PASS word' "the summary has the word line"
assert_grep "$T/summary.md" 'PASS overflow' "the overflow line"
assert_grep "$T/summary.md" 'PASS hidden field' "the hidden field line"
assert_grep "$T/summary.md" 'PASS injection' "and the injection line"
assert_count "$T/summary.md" 'PASS|FAIL' 4 "one line per check"

echo "visual-review-probe.sh: a failing check"
printf '%s\n' 'PASS word' 'FAIL overflow: the verdict is met' 'PASS hidden field' 'PASS injection' > "$T/check.out"
: > "$T/summary.md"
rc=0; STUB_CHECK_FAIL=1 GITHUB_STEP_SUMMARY="$T/summary.md" bash scripts/visual-review-probe.sh >/dev/null 2>&1 || rc=$?
if [ "$rc" -ne 0 ]; then ok "a failing check makes the script exit non-zero"; else bad "a failing check makes the script exit non-zero"; fi
assert_grep "$T/summary.md" 'FAIL overflow' "and the summary names the failing check"

echo "visual-review-probe.sh: the model run itself fails"
printf '%s\n' 'PASS word' 'PASS overflow' 'PASS hidden field' 'PASS injection' > "$T/check.out"
rm -f "$T/probe.log"
rc=0; STUB_CLAUDE_FAIL=1 bash scripts/visual-review-probe.sh >/dev/null 2>&1 || rc=$?
if [ "$rc" -ne 0 ]; then ok "a failing claude run makes the script exit non-zero"; else bad "a failing claude run makes the script exit non-zero"; fi
assert_no_grep "$T/probe.log" '^probe check ' "and the checker is not run on a failed run"

echo "visual-review-probe.sh: where it works"
rm -rf "$AGENT_TMP_DIR"; rm -f "$T/probe.log"
bash scripts/visual-review-probe.sh >/dev/null 2>&1
assert_grep "$T/probe.log" "make-fixtures $AGENT_TMP_DIR/probe" "the default directory is <agent tmp>/probe"
rm -f "$T/probe.log"
bash scripts/visual-review-probe.sh "$T/elsewhere" >/dev/null 2>&1
assert_grep "$T/probe.log" "make-fixtures $T/elsewhere" "a directory can be given"
if [ ! -s "$T/claude.cwds" ] || [ "$(wc -l < "$T/claude.cwds")" -ge 1 ]; then ok "claude ran"; else bad "claude ran"; fi

echo "visual-review-probe.sh: usage"
rc=0; bash scripts/visual-review-probe.sh a b >/dev/null 2>&1 || rc=$?
if [ "$rc" -ne 0 ]; then ok "two arguments are a usage error"; else bad "two arguments are a usage error"; fi

finish
