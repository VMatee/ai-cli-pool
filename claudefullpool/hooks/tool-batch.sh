#!/usr/bin/env bash
# PostToolBatch hook: Claude has finished one step of its work and is about to go on with the next one.
# If this account is down to the limit that the user set with "claudefullpool setlimitquota", this is the moment to
# change: nothing is half done, and running commands go on. The conversation continues at once on another account.
# SubagentStop hook: a sub-agent has finished. Closing Claude would stop the others in the middle of their work.
[ -n "$CLAUDEFULLPOOL_RUN_ID" ] || exit 0       # this runs at every step, so be quick
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"
input=$(cat)
save_mode "$input"
[ -n "$CLAUDEFULLPOOL_EARLY" ] && [ -n "$CLAUDEFULLPOOL_LIMITS" ] && [ -f "$STATE_DIR/quota-limits" ] || exit 0      # only automatic mode with limits
cpid=$(find_claude_pid) || exit 0               # a claude started inside a claudefullpool session is not ours

IFS='|' read -r event agent sid cwd < <(jq -r '[.hook_event_name, .agent_id, .session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
if [[ "$agent" =~ ^[A-Za-z0-9_-]+$ ]]; then     # a file for every sub-agent at work, touched at each of its steps
  at_work="${STATE_DIR:?}/runs/${CLAUDEFULLPOOL_RUN_ID:?}.agent-${agent:?}"
  if [ "$event" = SubagentStop ]; then rm -f "$at_work"; else : > "$at_work"; fi
  exit 0
fi
[ "$event" = PostToolBatch ] && [ -n "$sid" ] || exit 0

load_accounts
acct=$(current_account) || exit 0
account_free_at "$acct"
has_limit && [ -n "$FREE_AT" ] || exit 0
[ -z "$(find "$STATE_DIR/runs" -maxdepth 1 -name "$CLAUDEFULLPOOL_RUN_ID.agent-*" -newermt '15 minutes ago')" ] || exit 0

reached=$(limit_reached)
pick_account "$acct"
write_handoff "$CLAUDEFULLPOOL_RUN_ID" "$sid" mylimit "$acct" "$cwd" || exit 0
log_event "SWITCH $acct reached the limit you set ($reached) — going on with ${PICK:-the first account that is free again}  [conversation $sid]"
stop_claude_later "$cpid" "$CLAUDEFULLPOOL_LAUNCHER_PID" idle "$CLAUDEFULLPOOL_RUN_ID" "$acct"
jq -n --arg why "$acct reached the limit you set ($reached)." '{continue: false, stopReason: $why}'
