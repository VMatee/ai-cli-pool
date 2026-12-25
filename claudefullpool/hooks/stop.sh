#!/usr/bin/env bash
# Stop hook: a turn finished normally.
# Inside a claudefullpool session: if this account has used SWITCH_AT% (default 95%) of its
# 5-hour quota and another account has more left, move the conversation now —
# between turns, instead of being cut off in the middle of the next one.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen Stop
[ -n "$CLAUDEFULLPOOL_RUN_ID" ] || exit 0          # not started by claudefullpool
case "$CLAUDEFULLPOOL_MODE" in manual*|fixed*) exit 0 ;; esac   # manual / fix: stay until the real limit
[ -z "$CLAUDEFULLPOOL_PRINT_MODE" ] || exit 0      # claude -p: nothing to move between turns
[[ "$SWITCH_AT" =~ ^[0-9]+$ ]] || exit 0       # SWITCH_AT=off
[ "$(jq -r '.stop_hook_active // false' <<<"$input" 2>/dev/null)" = true ] && exit 0

load_accounts
acct=$(current_account) || exit 0
read_usage "$acct"
[ -n "$U5" ] || exit 0
left=$(five_left)
used=$((100 - left))
[ "$used" -ge "$SWITCH_AT" ] || exit 0

pick_account "$acct"
best=$PICK
[ -n "$best" ] || exit 0
read_usage "$best"
best_left=$(five_left)
[ "$best_left" -gt "$left" ] || exit 0

IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
log_event "SWITCH $acct has used ${used}% of its 5-hour quota — moving to $best (${best_left}% left)  [conversation $sid]"
pool_handoff "$sid" proactive "$acct" "$cwd"
exit 0
