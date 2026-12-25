#!/usr/bin/env bash
# SessionStart hook: inside a claudepool session, remember which conversation is open,
# so "claudepool switch" knows what to move. Must print nothing (Claude would read it).
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen SessionStart
[ -n "$CLAUDEPOOL_RUN_ID" ] || exit 0
find_claude_pid >/dev/null || exit 0           # a claude started inside a claudepool session is not ours

load_accounts
acct=$(current_account)
IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input" 2>/dev/null)
mkdir -p "$STATE_DIR/runs"
f="$STATE_DIR/runs/$CLAUDEPOOL_RUN_ID.json"
jq -n --arg sid "$sid" --arg acct "$acct" --arg cwd "$cwd" --arg mode "${CLAUDEPOOL_MODE:-auto}" \
      --argjson lp "${CLAUDEPOOL_LAUNCHER_PID:-0}" --argjson at "$EPOCHSECONDS" \
      '{session_id: $sid, account: $acct, cwd: $cwd, mode: $mode, launcher_pid: $lp, started: $at}' > "$f.tmp.$$" \
  && mv -f "$f.tmp.$$" "$f"
log_event "OPEN   $acct  conversation $sid  run=$CLAUDEPOOL_RUN_ID"
exit 0
