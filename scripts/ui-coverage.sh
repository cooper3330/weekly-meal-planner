#!/usr/bin/env bash
# Checks every UI criterion of a task against the flows that ran (#131 AC-2, ADR 0030).
#
# Usage: scripts/ui-coverage.sh <summary.json> <task-body-file>
# The task body has a line `UI criteria: #N AC-n, #N AC-n` (or `UI criteria: none`); the first such line
# counts. summary.json is the e2e run's, so it is untrusted data: it is only read with jq.
# Prints one line per UI criterion: `#N AC-n: <flow> (passed|failed)[, ...]` or `#N AC-n: MISSING`.
# Exit: 0 every UI criterion has a passing flow that declares it in `proves` (or the line says none),
#       1 a gap or a failed flow, 2 unreadable input, 3 no `UI criteria:` line (a task planned before #131).
# Pure: no network. Prints nothing from the files except issue numbers, criteria matching AC-[0-9]+[a-z]? and
# flow names matching ^[a-z0-9][a-z0-9-]{0,63}$. Works with macOS (BSD) tools and bash 3.2.
set -uo pipefail
export LC_ALL=C

[ $# -eq 2 ] || { echo "usage: scripts/ui-coverage.sh <summary.json> <task-body-file>" >&2; exit 2; }
summary="$1"
task="$2"
if [ ! -f "$summary" ] || [ ! -r "$summary" ] || [ ! -f "$task" ] || [ ! -r "$task" ]; then
  echo "ui-coverage: unreadable input" >&2; exit 2
fi
jq -e 'type == "object"' "$summary" >/dev/null 2>&1 || { echo "ui-coverage: summary.json is not a JSON object" >&2; exit 2; }

line=$(tr -d '\r' < "$task" | grep -m1 -E '^[[:space:]]*UI criteria:' || true)
[ -n "$line" ] || exit 3
list=${line#*UI criteria:}
list=$(printf '%s' "$list" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
[ "$list" = "none" ] && exit 0

rc=0
found=0
entries=$(printf '%s' "$list" | tr ',' '\n')
while IFS= read -r entry; do
  entry=$(printf '%s' "$entry" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
  if ! printf '%s' "$entry" | grep -Eq '^#[0-9]+[[:space:]]+AC-[0-9]+[a-z]?$'; then
    echo "unreadable entry in the UI criteria line (not '#N AC-n')"
    rc=1; continue
  fi
  found=1
  issue=$(printf '%s' "$entry" | sed -E 's/^#([0-9]+).*/\1/')
  crit=$(printf '%s' "$entry" | sed -E 's/.*(AC-[0-9]+[a-z]?)$/\1/')
  if ! flows=$(jq -r --argjson n "$issue" --arg c "$crit" '
    [ ((.flows | arrays) // [])[] | objects
      | select((.name | strings | test("^[a-z0-9][a-z0-9-]{0,63}$")) // false)
      | select([ ((.proves | arrays) // [])[] | objects
                 | select(.issue == $n and ((((.criteria | arrays) // []) | index($c)) != null)) ] | length > 0)
      | "\(.name) (\(if .status == "passed" then "passed" else "failed" end))" ]
    | unique | join(", ")' "$summary" 2>/dev/null); then
    echo "ui-coverage: could not read summary.json" >&2; exit 2
  fi
  if [ -z "$flows" ]; then
    echo "#$issue $crit: MISSING"; rc=1
  else
    echo "#$issue $crit: $flows"
    case "$flows" in *"(passed)"*) ;; *) rc=1 ;; esac
  fi
done <<EOF_ENTRIES
$entries
EOF_ENTRIES
[ "$found" -eq 1 ] || rc=1
exit "$rc"
