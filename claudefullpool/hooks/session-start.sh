#!/usr/bin/env bash
# SessionStart hook: inside a claudefullpool session, remember which conversation is open,
# so "claudefullpool switch" knows what to move. What it prints is read by Claude: only the
# note about commands that went on while the account was changed.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen SessionStart
[ -n "$CLAUDEFULLPOOL_RUN_ID" ] || exit 0
find_claude_pid >/dev/null || exit 0           # a claude started inside a claudefullpool session is not ours

load_accounts
acct=$(current_account)
IFS='|' read -r sid cwd source < <(jq -r '[.session_id, .cwd, .source] | map(. // "") | join("|")' <<<"$input" 2>/dev/null)
mkdir -p "$STATE_DIR/runs"
f="$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.json"
jq -n --arg sid "$sid" --arg acct "$acct" --arg cwd "$cwd" --arg mode "${CLAUDEFULLPOOL_MODE:-auto}" --arg only "$CLAUDEFULLPOOL_ONLY" \
      --argjson lp "${CLAUDEFULLPOOL_LAUNCHER_PID:-0}" --argjson at "$EPOCHSECONDS" \
      '{session_id: $sid, account: $acct, cwd: $cwd, mode: $mode, only: $only, launcher_pid: $lp, started: $at}' > "$f.tmp.$$" \
  && mv -f "$f.tmp.$$" "$f"
log_event "OPEN   $acct  conversation $sid  run=$CLAUDEFULLPOOL_RUN_ID"

case "$source" in resume|compact) note=$(commands_note "$CLAUDEFULLPOOL_RUN_ID") ;; *) note="" ;; esac
[ -z "$note" ] || jq -n --arg note "$note" '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $note}}'
exit 0
