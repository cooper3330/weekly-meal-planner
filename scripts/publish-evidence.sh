#!/usr/bin/env bash
# Publishes the screenshots of CI's e2e run on the pull request (#175, ADR 0030, #131).
#
# Usage: scripts/publish-evidence.sh            publish (or mark out of date) for one CI workflow_run
#        scripts/publish-evidence.sh cleanup    delete expired evidence branches (#176), see below
# Env (all passed through `env:` by .github/workflows/e2e-evidence.yml, never interpolated into a shell):
#   EVIDENCE_RUN_ID      the CI run's id
#   EVIDENCE_HEAD_SHA    its head commit (40 hex digits)
#   EVIDENCE_EVENT       the run's event; only `pull_request` is published
#   EVIDENCE_HEAD_REPO   the run's head repository (owner/name); only this repository is published
#   EVIDENCE_ACTION      `requested` (a new head commit started CI) or `completed`
#   REPO                 owner/name (default: the current repository)
#   GH_TOKEN             the workflow token (contents: write, pull-requests: write, actions: read)
#   EVIDENCE_REMOTE      where the evidence branch is pushed (default https://github.com/$REPO.git;
#                        tests point it at a local bare repository)
#
# What it does, as ADR 0030 says:
#   verify    exits 0 and publishes nothing unless the event is a pull_request of THIS repository and
#             exactly one open pull request into main has the head SHA as its current head;
#   requested if the PR has an evidence comment, its first line says it is out of date. Nothing else;
#   completed UI scope is computed from the PR's changed files (`.github/ui-paths`), never from the
#             artifact. Not UI: a "Not re-run" line on an existing comment, else nothing. UI: download
#             the `e2e-evidence` artifact, validate it, and publish every PNG byte for byte to
#             `evidence/pr-<N>` (one orphan commit, one force-push naming only that ref) and write the
#             one comment, edited in place.
#
# cleanup (daily, from the schedule and workflow_dispatch triggers; no pull request input reaches it):
#   deletes `evidence/pr-<N>` for every pull request closed more than RETENTION_DAYS (14) days ago, and
#   edits that PR's evidence comment to `Evidence expired on <date>; the CI artifact (kept 14 days) is gone
#   too.` An open PR, or one closed 14 days ago or less, is kept. A branch whose name is not exactly
#   `evidence/pr-<digits>` is left alone and logged. A failure on one branch is logged and the others are
#   still handled; the exit status is then non-zero. Env: REPO, GH_TOKEN, and for tests EVIDENCE_NOW
#   (a UTC time like 2026-12-31T00:00:00Z; default: now).
#
# The artifact was written by the PR's own e2e run, so it is untrusted. Nothing in it is executed,
# sourced or interpolated into a command line; only validated file paths are used as paths. If anything
# fails validation, nothing is pushed and the comment says `Evidence rejected for <sha>:` and why (all
# or nothing). The numbers and patterns below equal the runner's (src/agentbrowser/evidence.py); a test
# keeps them equal. Validation proves the bundle's shape only, not who wrote it (ADR 0030, Consequences).
# Works with macOS (BSD) tools and bash 3.2.
set -uo pipefail
export LC_ALL=C

# The limits and patterns of ADR 0030 / ADR 0037, equal to src/agentbrowser/evidence.py.
MAX_PNG_BYTES=1048576        # 1 MB per screenshot
MAX_PNGS=400                 # per bundle
MAX_TOTAL_BYTES=62914560     # 60 MB of PNG bytes per bundle
NAME_RE='^[a-z0-9][a-z0-9-]{0,63}$'                              # flow and feature names
FILE_RE='^([0-9]{2}-[a-z_]+(--AC-[0-9]+[a-z]?)?|final-full)\.png$'     # screenshot file names
MAX_SUMMARY_BYTES=5242880    # summary.json is read by jq only; a bigger one is rejected
FREE_TEXT_MAX=300            # free text shown in the comment is cut here
COMMENT_MAX=60000            # GitHub refuses comments of 65,536 characters
RETENTION_DAYS=14            # evidence branches live this long after their pull request closes (#176)
MARKER='<!-- agent:e2e-evidence -->'
BOT='github-actions[bot]'

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
log() { echo "publish-evidence: $*" >&2; }
skip() { log "not publishing: $*"; exit 0; }

REPO="${REPO:-${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}}"
case "$REPO" in */*) ;; *) echo "publish-evidence: REPO must be owner/name" >&2; exit 2 ;; esac
REMOTE="${EVIDENCE_REMOTE:-https://github.com/$REPO.git}"

usage() { echo "usage: scripts/publish-evidence.sh [cleanup]  (publish needs env: EVIDENCE_RUN_ID, EVIDENCE_HEAD_SHA, EVIDENCE_EVENT, EVIDENCE_HEAD_REPO, EVIDENCE_ACTION)" >&2; exit 2; }
api_list() { gh api "$1" --paginate | jq -s 'add // []'; }

# --- cleanup (#176) -------------------------------------------------------------------------------------
if [ "${1:-}" = cleanup ]; then
  [ $# -eq 1 ] || usage
  now_iso="${EVIDENCE_NOW:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
  now=$(jq -nr --arg t "$now_iso" '$t | fromdateiso8601' 2>/dev/null) || { echo "publish-evidence: bad EVIDENCE_NOW '$now_iso'" >&2; exit 2; }
  today=${now_iso%%T*}
  limit=$((RETENTION_DAYS * 86400))
  refs=$(gh api "repos/$REPO/git/matching-refs/heads/evidence/" --paginate --jq '.[].ref' 2>/dev/null) \
    || { log "could not list the evidence branches"; exit 1; }
  failed=0
  while IFS= read -r ref; do
    [ -n "$ref" ] || continue
    name=${ref#refs/heads/}
    if ! printf '%s' "$name" | grep -Eq '^evidence/pr-[0-9]+$'; then
      log "leaving '$name' alone: not an evidence/pr-<N> branch"; continue
    fi
    n=${name#evidence/pr-}
    if ! info=$(gh api "repos/$REPO/pulls/$n" --jq '[.state, (.closed_at // "")] | @tsv' 2>/dev/null); then
      log "$name: could not read pull request #$n; keeping it"; failed=1; continue
    fi
    state=${info%%$'\t'*}; closed_at=${info#*$'\t'}
    if [ "$state" != closed ] || [ -z "$closed_at" ]; then log "$name: #$n is $state; keeping it"; continue; fi
    closed=$(jq -nr --arg t "$closed_at" '$t | fromdateiso8601' 2>/dev/null) || { log "$name: unreadable closed_at; keeping it"; failed=1; continue; }
    if [ $((now - closed)) -le "$limit" ]; then log "$name: #$n closed within $RETENTION_DAYS days; keeping it"; continue; fi
    if ! gh api -X DELETE "repos/$REPO/git/refs/heads/$name" >/dev/null 2>&1; then
      log "$name: could not delete the branch"; failed=1; continue
    fi
    log "$name: deleted (#$n closed $closed_at)"
    cid_body=$(api_list "repos/$REPO/issues/$n/comments?per_page=100" 2>/dev/null) || { log "$name: could not read the comments of #$n"; failed=1; continue; }
    cid=$(jq -r --arg m "$MARKER" --arg bot "$BOT" '[.[]? | objects | select(.user.login == $bot and ((.body // "") | contains($m)))] | last | .id // empty' <<<"$cid_body" 2>/dev/null) || cid=""
    [ -n "$cid" ] || continue
    old=$(jq -r --argjson id "$cid" '[.[] | select(.id == $id)] | first | .body // ""' <<<"$cid_body")
    cleanup_tmp=$(mktemp)
    { printf 'Evidence expired on %s; the CI artifact (kept %s days) is gone too.\n' "$today" "$RETENTION_DAYS"; printf '%s\n' "$old" | sed '1d'; } > "$cleanup_tmp"
    if ! gh api -X PATCH "repos/$REPO/issues/comments/$cid" -F "body=@$cleanup_tmp" >/dev/null 2>&1; then log "$name: could not edit the evidence comment"; failed=1; fi
    rm -f "$cleanup_tmp"
  done <<<"$refs"
  exit "$failed"
fi

RUN="${EVIDENCE_RUN_ID:-}"; SHA="${EVIDENCE_HEAD_SHA:-}"; EVENT="${EVIDENCE_EVENT:-}"
HEAD_REPO="${EVIDENCE_HEAD_REPO:-}"; ACTION="${EVIDENCE_ACTION:-}"
case "$RUN" in ''|*[!0-9]*) usage ;; esac
printf '%s' "$SHA" | grep -Eq '^[0-9a-f]{40}$' || usage
case "$ACTION" in requested|completed) ;; *) usage ;; esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
RUN_URL="https://github.com/$REPO/actions/runs/$RUN"

# --- verify ---------------------------------------------------------------------------------------
[ "$EVENT" = pull_request ] || skip "the run's event is '$EVENT', not pull_request"
[ "$HEAD_REPO" = "$REPO" ] || skip "the head repository '$HEAD_REPO' is not $REPO (no evidence for forks)"

open=$(api_list "repos/$REPO/pulls?state=open&base=main&per_page=100") || skip "could not list the open pull requests"
matches=$(jq -c --arg s "$SHA" '[.[]? | objects | select(.head.sha == $s) | {number, repo: (.head.repo.full_name // "")}]' <<<"$open" 2>/dev/null) \
  || skip "could not read the open pull requests"
[ "$(jq length <<<"$matches")" = 1 ] || skip "$(jq length <<<"$matches") open pull requests into main have $SHA as their head (need exactly one)"
[ "$(jq -r '.[0].repo' <<<"$matches")" = "$REPO" ] || skip "the pull request's head is not in $REPO"
PR=$(jq -r '.[0].number' <<<"$matches")
case "$PR" in ''|*[!0-9]*) skip "unreadable pull request number" ;; esac

# --- the evidence comment ----------------------------------------------------------------------------
# The one comment, found by its marker and written by the workflow token's bot.
comments=$(api_list "repos/$REPO/issues/$PR/comments?per_page=100") || comments="[]"
CID=$(jq -r --arg m "$MARKER" --arg bot "$BOT" '[.[]? | objects | select(.user.login == $bot and ((.body // "") | contains($m)))] | last | .id // empty' <<<"$comments" 2>/dev/null) || CID=""
OLD_BODY=""
OLD_SHA=""
if [ -n "$CID" ]; then
  OLD_BODY=$(jq -r --argjson id "$CID" '[.[] | select(.id == $id)] | first | .body // ""' <<<"$comments")
  OLD_SHA=$(printf '%s\n' "$OLD_BODY" | sed -n 's/^<!-- evidence-sha:\([0-9a-f]\{40\}\) -->$/\1/p' | tail -1)
fi

# write_comment FILE: edits the one comment in place, or posts it (once) if there is none.
write_comment() {
  if [ -n "$CID" ]; then
    gh api -X PATCH "repos/$REPO/issues/comments/$CID" -F "body=@$1" >/dev/null || log "could not edit comment $CID"
  else
    gh api -X POST "repos/$REPO/issues/$PR/comments" -F "body=@$1" >/dev/null || log "could not post the comment"
  fi
}

# set_first_line TEXT: replaces the first line of the existing comment, keeping the rest.
set_first_line() {
  { printf '%s\n' "$1"; printf '%s\n' "$OLD_BODY" | sed '1d'; } > "$tmp/edit.md"
  write_comment "$tmp/edit.md"
}

# A short comment that says why there is no evidence: `<first line>`, the run link, the markers.
short_comment() { # first-line [detail-lines-file]
  { printf '%s\n\n' "$1"
    if [ -n "${2:-}" ] && [ -s "$2" ]; then cat "$2"; printf '\n'; fi
    printf 'CI run: %s\n\n%s\n<!-- evidence-sha:%s -->\n' "$RUN_URL" "$MARKER" "$SHA"; } > "$tmp/short.md"
  write_comment "$tmp/short.md"
}

# --- requested: a new head commit started CI ----------------------------------------------------------
if [ "$ACTION" = requested ]; then
  if [ -z "$CID" ]; then log "no evidence comment on #$PR: nothing to mark"; exit 0; fi
  if [ "$OLD_SHA" = "$SHA" ]; then log "the comment already shows $SHA"; exit 0; fi
  set_first_line "Out of date: this shows ${OLD_SHA:-an earlier commit}; $SHA is being checked."
  log "marked the evidence comment on #$PR out of date"
  exit 0
fi

# --- completed: UI scope, from the changed files (never from the artifact) -------------------------------
ui=yes
if prj=$(gh api "repos/$REPO/pulls/$PR" 2>/dev/null) \
   && changed=$(jq -r '.changed_files | numbers' <<<"$prj" 2>/dev/null) && [ -n "$changed" ] \
   && pages=$(gh api "repos/$REPO/pulls/$PR/files" --paginate 2>/dev/null) \
   && names=$(jq -r '.[]? | objects | .filename | strings' <<<"$pages" 2>/dev/null) \
   && prev=$(jq -r '.[]? | objects | .previous_filename | strings' <<<"$pages" 2>/dev/null) \
   && [ "$(printf '%s\n' "$names" | grep -c .)" = "$changed" ]; then
  verdict=$(printf '%s\n%s\n' "$names" "$prev" | bash -- "$HERE/classify-risk.sh" --rules "$HERE/../.github/ui-paths" 2>/dev/null) || verdict=""
  case "$verdict" in low) ui=no ;; *) ui=yes ;; esac   # fail closed: anything else counts as UI
else
  log "could not read the pull request's files in full: treating #$PR as a UI pull request"
fi
PR_BODY=$(jq -r '.body | strings' <<<"${prj:-}" 2>/dev/null) || PR_BODY=""

if [ "$ui" = no ]; then
  if [ -n "$CID" ]; then
    set_first_line "Not re-run for $SHA: no UI change. The screenshots below show ${OLD_SHA:-an earlier commit} and may not match."
    log "#$PR is not a UI pull request: marked the existing comment"
  else
    log "#$PR is not a UI pull request and has no evidence comment: nothing to post"
  fi
  exit 0
fi

# --- UI: the artifact ----------------------------------------------------------------------------------
# e2e skipped or cancelled: nothing to download.
e2e=$(gh api "repos/$REPO/actions/runs/$RUN/jobs?per_page=50" --jq '[.jobs[] | select(.name == "e2e")] | if length == 0 then "none" else (.[0].conclusion // "none") end' 2>/dev/null) || e2e=unknown
case "$e2e" in
  skipped|cancelled) short_comment "Evidence for $SHA: unavailable: the e2e job was $e2e."; exit 0 ;;
esac
mkdir -p "$tmp/dl"
if ! gh run download "$RUN" -n e2e-evidence -D "$tmp/dl" >/dev/null 2>&1; then
  short_comment "Evidence for $SHA: unavailable: CI run $RUN has no e2e-evidence artifact (the job did not upload one)."
  exit 0
fi

# Validation. Every problem is one line "<path>: <reason>" in $tmp/problems.txt; paths come from
# find, and are cleaned of anything but plain characters before they reach the comment.
: > "$tmp/problems.txt"
: > "$tmp/pngs.txt"
problem() { printf '%s: %s\n' "$1" "$2" >> "$tmp/problems.txt"; }

# Anything that is not a regular file or a directory (a symlink, a device) rejects the bundle.
while IFS= read -r p; do
  [ -n "$p" ] || continue
  problem "${p#"$tmp/dl/"}" "a symlink or special file"
done < <(find "$tmp/dl" -mindepth 1 ! -type f ! -type d 2>/dev/null | sort)

count=0
total=0
while IFS= read -r p; do
  [ -n "$p" ] || continue
  rel=${p#"$tmp/dl/"}
  case "$rel" in *.png) ;; *) continue ;; esac     # every other file is ignored, never published
  count=$((count + 1))
  ok=1
  case "$rel" in
    */*/*/*) ok=0 ;;
    walk/*/*) f=${rel##*/}; d=${rel#walk/}; d=${d%%/*}
      printf '%s' "$d" | grep -Eq "$NAME_RE" || ok=0
      printf '%s' "$f" | grep -Eq "$FILE_RE" || ok=0 ;;
    */*/*) ok=0 ;;                                  # a third level that is not walk/<feature>/<file>
    */*) f=${rel##*/}; d=${rel%%/*}
      printf '%s' "$d" | grep -Eq "$NAME_RE" || ok=0
      [ "$d" != walk ] || ok=0
      printf '%s' "$f" | grep -Eq "$FILE_RE" || ok=0 ;;
    *) ok=0 ;;                                      # a PNG at the bundle root
  esac
  if [ "$ok" -eq 0 ]; then problem "$rel" "not <flow>/<file> or walk/<feature>/<file> with valid names"; continue; fi
  size=$(wc -c < "$p" | tr -d ' ')
  if [ "$(od -An -tx1 -N8 "$p" | tr -d ' \n')" != "89504e470d0a1a0a" ]; then problem "$rel" "not a PNG (bad signature)"; continue; fi
  if [ "$size" -gt "$MAX_PNG_BYTES" ]; then problem "$rel" "$size bytes, over the limit of $MAX_PNG_BYTES"; continue; fi
  total=$((total + size))
  printf '%s\n' "$rel" >> "$tmp/pngs.txt"
done < <(find "$tmp/dl" -mindepth 1 -type f 2>/dev/null | sort)
[ "$count" -le "$MAX_PNGS" ] || problem "(bundle)" "$count PNGs, over the limit of $MAX_PNGS"
[ "$total" -le "$MAX_TOTAL_BYTES" ] || problem "(bundle)" "$total PNG bytes, over the limit of $MAX_TOTAL_BYTES"

SUMMARY="$tmp/dl/summary.json"
have_summary=1
if [ ! -f "$SUMMARY" ] || [ -L "$SUMMARY" ]; then
  have_summary=0
elif [ "$(wc -c < "$SUMMARY" | tr -d ' ')" -gt "$MAX_SUMMARY_BYTES" ]; then
  problem "summary.json" "over $MAX_SUMMARY_BYTES bytes"
elif ! jq -e 'type == "object"' "$SUMMARY" >/dev/null 2>&1; then
  problem "summary.json" "not a JSON object"
else
  # Every field the comment uses must match its pattern (ADR 0030). Written to never fail on odd
  # shapes: a wrong type is itself a problem line.
  jq -r --rawfile list "$tmp/pngs.txt" --arg name_re "$NAME_RE" --arg file_re "$FILE_RE" '
    ($list | split("\n") | map(select(length > 0))) as $pngs
    | def isname: type == "string" and test($name_re);
      def isstatus: . == "passed" or . == "failed";
      def isviewport: type == "string" and test("^[0-9]{2,4}x[0-9]{2,4}$");
      def iscrit: type == "string" and test("^AC-[0-9]+[a-z]?$");
      def isint: type == "number" and . >= 0 and (. | floor) == .;
      def pngok: type == "string" and (split("/") as $p
        | (($p | length) == 2 and ($p[0] | isname) and $p[0] != "walk" and ($p[1] | test($file_re)))
          or (($p | length) == 3 and $p[0] == "walk" and ($p[1] | isname) and ($p[2] | test($file_re))));
      def shotok: . == null or (type == "string" and (. as $x | $pngs | index($x)) != null);
      def list: if type == "array" then .[] else empty end;
      def need($ok; $what): if $ok then empty else $what end;
      def entry($section; $key):
        . as $e
        | if type != "object" then "\($section): an entry is not an object"
          else
            (if ($e[$key] | isname) then "\($section).\($e[$key])" else $section end) as $w
            | (need(($e[$key] | isname); "\($w): name"),
               need(($e.status | isstatus); "\($w): status"),
               need(($e.viewport | isviewport); "\($w): viewport"),
               need(($e.steps | type) == "array"; "\($w): steps is not a list"),
               need(($e.checks | type) == "array"; "\($w): checks is not a list"),
               need((($e.failures // []) | type) == "array"; "\($w): failures is not a list"),
               ((($e.proves // []) | list) as $pr
                  | need(($pr | type) == "object" and ($pr.issue | isint); "\($w): proves.issue"),
                    (if ($pr | type) == "object" then (($pr.criteria // []) | list | need(iscrit; "\($w): proves criterion")) else empty end)),
               ($e.steps | list | . as $s
                  | if ($s | type) != "object" then "\($w): a step is not an object" else
                      (need(($s.kind | type) == "string" and ($s.kind | test("^[a-z_]+$")); "\($w): step kind"),
                       need(($s.status | isstatus); "\($w): step status"),
                       need(($s.shows == null) or ($s.shows | iscrit); "\($w): step shows"),
                       need(($s.screenshot | shotok); "\($w): step screenshot is not in the bundle")) end),
               ($e.checks | list | . as $c
                  | if ($c | type) != "object" then "\($w): a page check is not an object" else
                      (need(($c.status | isstatus); "\($w): page status"),
                       need(($c.screenshot | shotok); "\($w): page screenshot is not in the bundle"),
                       (($c.checks // []) | list | . as $k
                          | if ($k | type) != "object" then "\($w): a check is not an object" else
                              (need(($k.check | type) == "string" and ($k.check | test("^[a-z0-9_]{1,64}$")); "\($w): check name"),
                               need(($k.status | isstatus); "\($w): check status")) end)) end))
          end;
      (need((.viewport | isviewport); "viewport"),
       need((((.flows // []) | type) == "array"); "flows is not a list"),
       need((((.walk // []) | type) == "array"); "walk is not a list"),
       ((.flows // []) | list | entry("flows"; "name")),
       ((.walk // []) | list | entry("walk"; "feature")),
       ((.oversized // []) | list | . as $o
          | if ($o | type) != "object" then "oversized: an entry is not an object" else
              (need(($o.path | pngok); "oversized: a path does not match the screenshot path rules"),
               need(($o.bytes | isint); "oversized: bytes")) end),
       (if has("cut_off") and .cut_off != null then
          (.cut_off as $c
           | need(($c | type) == "object" and (["time", "screenshots", "bytes"] | index($c.limit)) != null; "cut_off.limit"),
             need(($c | type) == "object" and ($c.after_flows | isint); "cut_off.after_flows"))
        else empty end))
  ' "$SUMMARY" 2>/dev/null | sed 's/^/summary.json: /' >> "$tmp/problems.txt" \
    || problem "summary.json" "could not be validated"
  [ "${PIPESTATUS[0]}" -eq 0 ] || problem "summary.json" "could not be validated"
fi

# Free text (a rejected path, an error message) goes into the comment cleaned: no backtick, `<`, `>`,
# control characters, at most 300 characters (ADR 0030).
clean_text() { tr -d '`<>\r\000-\010\013\014\016-\037' | cut -c1-"$FREE_TEXT_MAX"; }

if [ -s "$tmp/problems.txt" ]; then
  { echo "Each file below failed validation; nothing from this bundle was published (all or nothing)."
    echo
    echo '<details><summary>Problems</summary>'
    echo
    echo '```text'
    head -n 50 "$tmp/problems.txt" | clean_text
    [ "$(wc -l < "$tmp/problems.txt" | tr -d ' ')" -le 50 ] || echo "... and more"
    echo '```'
    echo
    echo '</details>'; } > "$tmp/detail.md"
  short_comment "Evidence rejected for $SHA:" "$tmp/detail.md"
  log "rejected the bundle for $SHA ($(wc -l < "$tmp/problems.txt" | tr -d ' ') problems)"
  exit 0
fi
if [ "$have_summary" -eq 0 ]; then
  short_comment "Evidence for $SHA: unavailable: no summary.json (the e2e job did not write one, so nothing was published)."
  exit 0
fi

# --- publish: one orphan commit, one force-push naming only evidence/pr-<N> ------------------------------
BRANCH="evidence/pr-$PR"
ev="$tmp/ev"
mkdir -p "$ev"
git -C "$ev" init -q || { log "git init failed"; exit 1; }
while IFS= read -r rel; do
  [ -n "$rel" ] || continue
  mkdir -p "$ev/$(dirname "$rel")" && cp -- "$tmp/dl/$rel" "$ev/$rel" || { log "could not copy $rel"; exit 1; }
done < "$tmp/pngs.txt"
{ echo "# Evidence for pull request #$PR"
  echo
  echo "Screenshots of CI run $RUN at commit $SHA, published by .github/workflows/e2e-evidence.yml."
  echo "Replaced on every publish; deleted 14 days after the pull request closes."; } > "$ev/README.md"
git -C "$ev" add -A >/dev/null 2>&1
git -C "$ev" -c core.hooksPath=/dev/null -c user.name="$BOT" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q --no-gpg-sign -m "Evidence for #$PR at $SHA" || { log "git commit failed"; exit 1; }
EV_SHA=$(git -C "$ev" rev-parse HEAD)
if ! git -C "$ev" push -q --force "$REMOTE" "$EV_SHA:refs/heads/$BRANCH" 2>"$tmp/push.err"; then
  log "could not push $BRANCH: $(head -c 300 "$tmp/push.err")"
  exit 1
fi
RAW="https://raw.githubusercontent.com/$REPO/$EV_SHA"

# --- the comment ------------------------------------------------------------------------------------------
coverage=""
task=$(printf '%s\n' "$PR_BODY" | grep -ioE '(closes|fixes|resolves) +#[0-9]+' | head -1 | grep -oE '[0-9]+' || true)
if [ -z "$task" ]; then
  coverage="Coverage unavailable: the pull request has no linked task (no Closes #N line)."
elif ! gh api "repos/$REPO/issues/$task" --jq '.body // ""' > "$tmp/task.md" 2>/dev/null; then
  coverage="Coverage unavailable: could not read task #$task."
else
  rc=0
  lines=$(bash -- "$HERE/ui-coverage.sh" "$SUMMARY" "$tmp/task.md" 2>/dev/null) || rc=$?
  case "$rc" in
    0|1)
      if [ "$rc" -eq 0 ]; then verdict="every UI criterion has a passing flow"; else verdict="GAP: a UI criterion has no passing flow"; fi
      if [ -n "$lines" ]; then
        coverage="UI criteria of task #$task ($verdict):"$'\n\n'"$(printf '%s\n' "$lines" | sed 's/^/- /')"
      else
        coverage="UI criteria of task #$task: none ($verdict)."
      fi ;;
    3) coverage="Coverage unavailable: task #$task has no UI criteria line (planned before #131); the reviewer decides which criteria are user-visible." ;;
    *) coverage="Coverage unavailable: summary.json or task #$task could not be read." ;;
  esac
fi

# The body, built only from validated summary.json fields and the validated PNG list. $1 is the image
# mode: img (inline images), or tree (one link to the evidence tree, for a comment too long for GitHub).
build_body() {
  jq -r --arg mode "$1" --arg sha "$SHA" --arg run_url "$RUN_URL" --arg raw "$RAW" --arg repo "$REPO" \
        --arg ev_sha "$EV_SHA" --arg coverage "$coverage" --arg marker "$MARKER" --argjson max "$FREE_TEXT_MAX" \
        --rawfile list "$tmp/pngs.txt" '
    def clean: tostring | gsub("[`<>\r\u0000-\u0008\u000b\u000c\u000e-\u001f]"; "") | .[0:$max];
    def cell: clean | gsub("[|\n@\\[\\]()!]"; " ") | .[0:80];
    ($list | split("\n") | map(select(length > 0))) as $pngs
    | ([(.flows // [])[] | . + {kind: "flow", label: .name}] + [(.walk // [])[] | . + {kind: "walk", label: .feature}]) as $entries
    | def failures_of: ((.failures // []) | map(tostring));
      def ext: failures_of | map(select(test("external request"))) ;
      def cons: failures_of | map(select(test("console error|uncaught exception")));
      def reqs: failures_of | map(select(test("request failed")));
      def phone: if (.checks // []) | length == 0 then "none" else
          ([.checks[] | .checks[]? | select(.status == "failed") | .check] | unique) as $bad
          | if ($bad | length) == 0 then "all passed" else "failed: " + ($bad | join(", ")) end end;
      def shown_status: if (ext | length) > 0 then "failed" else .status end;
      def img($p): "![\($p)](\($raw)/\($p))";
      ($entries | map(
          . as $e
          | [($e.steps // [])[] | select(.shows != null and .screenshot != null) | .screenshot],
            (if $e.status == "failed" then [[($e.steps // [])[] | .screenshot | select(. != null)] | last | select(. != null)] else [] end)
        ) | add // [] | unique) as $inline
    | ([$pngs[] | select(. as $p | ($inline | index($p)) == null)]) as $rest
    | (.viewport // "360x640") as $vp
    | [ "Visual evidence for \($sha) - CI run: \($run_url)",
        "",
        "Demo data and the fake model (no real recipes), headless Chromium at \($vp), not a real phone. The owner'"'"'s real-phone pass is separate.",
        "",
        "| Flow | Proves | Result | Phone checks | Console errors | Failed requests | External requests |",
        "|---|---|---|---|---|---|---|",
        ($entries[] | "| \(.kind == "walk" | if . then "walk: " else "" end)\(.label) | \(((.proves // []) | map("#\(.issue) \((.criteria // []) | join(", "))") | join("; ")) | if . == "" then "-" else . end) | \(shown_status) | \(phone) | \(cons | length) | \(reqs | length) | \(ext | length)\(if (ext | length) > 0 then ": " + (ext | map(cell) | join("; ")) else "" end) |"),
        "",
        $coverage,
        "",
        (if $mode == "tree" then "Screenshots: [the evidence branch at this commit](https://github.com/\($repo)/tree/\($ev_sha)) (\($pngs | length) images)."
         else
          ("Screenshots (\($pngs | length)):", "",
           ($inline[] | img(.)),
           (if ($rest | length) > 0 then
              ("", "<details><summary>All other screenshots (\($rest | length))</summary>", "",
               ($rest | group_by(split("/")[:-1] | join("/"))[] | ("**\(.[0] | split("/")[:-1] | join("/"))**", "", (.[] | img(.)), "")),
               "</details>")
            else empty end))
         end),
        (if .cut_off != null then "", "Cut off: the \(.cut_off.limit) limit was reached after \(.cut_off.after_flows) flows; later flows have no screenshots." else empty end),
        ([$entries[] | select(.status == "failed" or (ext | length) > 0) | . as $f
           | (failures_of | .[0:20] | map(clean)) as $fl
           | select(($fl | length) > 0)
           | "**\($f.label)**", "", "```text", ($fl[]), "```", ""] | if length > 0 then ["<details><summary>Failures (free text from the page, cleaned)</summary>", ""] + . + ["</details>"] else [] end | .[]),
        "",
        $marker,
        "<!-- evidence-sha:\($sha) -->" ]
    | flatten | join("\n")' "$SUMMARY"
}

body=$(build_body img)
if [ "${#body}" -gt "$COMMENT_MAX" ]; then body=$(build_body tree); fi
if [ -z "$body" ]; then log "could not build the comment"; exit 1; fi
printf '%s\n' "$body" > "$tmp/comment.md"
write_comment "$tmp/comment.md"
log "published $(wc -l < "$tmp/pngs.txt" | tr -d ' ') screenshots for #$PR at $EV_SHA"
exit 0
