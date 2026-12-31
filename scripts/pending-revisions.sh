#!/usr/bin/env bash
# Lists agent pull requests and plan issues that have unanswered feedback from a trusted human.
# Prints a JSON array on stdout, for example:
#   [{"kind":"pr","number":15,"agent":"architect","branch":"arch-5-x","trigger_time":"...","linked_issue":null},
#    {"kind":"issue","number":5,"agent":"architect","trigger_time":"..."}]
#
# Feedback is a comment containing the word /revise, or a review submitted as "Request changes",
# written by an OWNER, MEMBER, or COLLABORATOR. It is pending when it is newer than the latest
# comment that carries an agent marker (<!-- agent:NAME -->), which every agent reply and the
# coordinator's acknowledgement include. The automated reports (agent:reviewer, agent:merge-gate,
# agent:review-skipped, agent:e2e-evidence) are markers too but are not replies, so they do not count. Agents post as a GitHub App bot (docs/adr/0014), or as the
# owner when run locally without one, so the marker, not the author, is what tells agent comments
# from human ones. A bot's author_association is not trusted, so a bot can never trigger a revision.
#
# Scope: open PRs on branches named arch-* (architect) or issue-* (developer), and open
# type:feature / type:architecture issues (plan feedback, architect). Other PRs are ignored.
# A /revise on a task issue counts for the open PR on that task's issue-<N>-* branch
# ("linked_issue" in the output names the issue). With no such PR open, a /revise on an open type:task
# or type:bug issue is a request to restart a stalled task: {"kind":"task","number":N,"agent":"developer"}.
# coordinator.sh decides whether the task is really stalled (its card is Blocked), see #183.
#
# Env: REPO owner/name (default: the current repository)
# Requires: gh, jq. Works with macOS (BSD) tools and bash 3.2.
set -euo pipefail

for cmd in gh jq; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "missing required command: $cmd" >&2; exit 1; }
done
cd "$(dirname "$0")/.."
REPO="${REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"

TRUSTED='["OWNER","MEMBER","COLLABORATOR"]'

# Input: array of {t, body, assoc, state}. Output: {trigger_time, pending}.
# /revise must be its own word (not "/revised" or "a/revise/b"); punctuation after it is fine.
PENDING_JQ='
  def is_agent: ((.body // "") | contains("<!-- agent:"));
  # The reviewer, the merge gate, the cap-skip notice and the e2e evidence (#175) are automated reports that land at arbitrary
  # times after a push. None of them answers a /revise, so they must not make one look handled (#168).
  def is_reply: is_agent and ((.body // "") | test("<!-- agent:(reviewer|merge-gate|review-skipped|e2e-evidence)[ >-]") | not);
  ([.[] | select(is_reply) | .t] | max) as $agent_last
  | ([.[] | select((is_agent | not)
                   and ((.assoc as $a | ($trusted | index($a))) != null)
                   and ((((.body // "") | test("(^|\\s)/revise(\\s|$|[.,!?:;])")) or (.state == "CHANGES_REQUESTED"))))
       | .t] | max) as $trigger
  | {trigger_time: $trigger,
     pending: ($trigger != null and ($agent_last == null or $trigger > $agent_last))}
'

api_list() { gh api "$1" --paginate | jq -s 'add // []'; }

results=""
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# --- agent pull requests -------------------------------------------------------------------
prs=$(gh pr list --state open --limit 100 --json number,headRefName)
while IFS=$'\t' read -r number branch; do
  [ -n "$number" ] || continue
  case "$branch" in
    arch-*)  agent="architect" ;;
    issue-*) agent="developer" ;;
    *) continue ;;
  esac
  ic=$(api_list "repos/$REPO/issues/$number/comments?per_page=100")
  rc=$(api_list "repos/$REPO/pulls/$number/comments?per_page=100")
  rv=$(api_list "repos/$REPO/pulls/$number/reviews?per_page=100")
  # A developer PR on issue-<N>-<slug> belongs to task issue N, and owners naturally comment
  # /revise there. Its comments count as feedback on the PR (and an agent reply on either one
  # answers it). Architect PRs (arch-*) have no linked issue.
  linked=$(sed -nE 's/^issue-([0-9]+)-.*/\1/p' <<<"$branch")
  li="[]"
  if [ -n "$linked" ]; then li=$(api_list "repos/$REPO/issues/$linked/comments?per_page=100"); fi
  # The comment lists go in as files, not --argjson: a long history exceeds the 128 KiB limit on a
  # single command-line argument ("Argument list too long", #275).
  printf '%s' "$ic" > "$work/ic.json"; printf '%s' "$rc" > "$work/rc.json"
  printf '%s' "$rv" > "$work/rv.json"; printf '%s' "$li" > "$work/li.json"
  verdict=$(jq -n --slurpfile ic "$work/ic.json" --slurpfile rc "$work/rc.json" --slurpfile rv "$work/rv.json" \
    --slurpfile li "$work/li.json" --argjson trusted "$TRUSTED" \
    "[(\$ic[0] + \$rc[0] + \$li[0])[] | {t: .created_at, body: .body, assoc: .author_association, state: null}]
     + [\$rv[0][] | {t: .submitted_at, body: .body, assoc: .author_association, state: .state}]
     | $PENDING_JQ")
  if [ "$(jq -r .pending <<<"$verdict")" = "true" ]; then
    obj=$(jq -nc --argjson n "$number" --arg agent "$agent" --arg branch "$branch" \
            --arg t "$(jq -r .trigger_time <<<"$verdict")" --arg linked "$linked" \
            '{kind: "pr", number: $n, agent: $agent, branch: $branch, trigger_time: $t,
              linked_issue: (if $linked == "" then null else ($linked | tonumber) end)}')
    results="$results$obj"$'\n'
  fi
done < <(jq -r '.[] | select(.headRefName | test("^(arch|issue)-[A-Za-z0-9._/-]*$")) | "\(.number)\t\(.headRefName)"' <<<"$prs")

# --- plan feedback on feature / architecture issues -------------------------------------------
issues=$(gh issue list --state open --limit 200 --json number,labels)
while IFS= read -r number; do
  [ -n "$number" ] || continue
  ic=$(api_list "repos/$REPO/issues/$number/comments?per_page=100")
  printf '%s' "$ic" > "$work/ic.json"
  verdict=$(jq -n --slurpfile ic "$work/ic.json" --argjson trusted "$TRUSTED" \
    "[\$ic[0][] | {t: .created_at, body: .body, assoc: .author_association, state: null}] | $PENDING_JQ")
  if [ "$(jq -r .pending <<<"$verdict")" = "true" ]; then
    obj=$(jq -nc --argjson n "$number" --arg t "$(jq -r .trigger_time <<<"$verdict")" \
            '{kind: "issue", number: $n, agent: "architect", trigger_time: $t}')
    results="$results$obj"$'\n'
  fi
done < <(jq -r '.[] | select([.labels[].name] | any(. == "type:feature" or . == "type:architecture")) | .number' <<<"$issues")

# --- stalled tasks: /revise on a task or bug issue with no open PR (#183) --------------------------
while IFS= read -r number; do
  [ -n "$number" ] || continue
  # An open PR on issue-<number>-* takes the /revise (the PR section above handles it).
  if jq -e --arg p "issue-$number-" 'any(.[]; .headRefName | startswith($p))' <<<"$prs" >/dev/null; then continue; fi
  # The comments go to jq as a file, not as an argument: a long history exceeds the 128 KiB limit on
  # a single command-line argument.
  ic_file=$(mktemp)
  api_list "repos/$REPO/issues/$number/comments?per_page=100" > "$ic_file"
  verdict=$(jq -n --slurpfile ic "$ic_file" --argjson trusted "$TRUSTED" \
    "[\$ic[0][] | {t: .created_at, body: .body, assoc: .author_association, state: null}] | $PENDING_JQ")
  rm -f "$ic_file"
  if [ "$(jq -r .pending <<<"$verdict")" = "true" ]; then
    obj=$(jq -nc --argjson n "$number" --arg t "$(jq -r .trigger_time <<<"$verdict")" \
            '{kind: "task", number: $n, agent: "developer", trigger_time: $t}')
    results="$results$obj"$'\n'
  fi
done < <(jq -r '.[] | select([.labels[].name] | any(. == "type:task" or . == "type:bug")) | .number' <<<"$issues")

printf '%s' "$results" | jq -s '.'
