#!/usr/bin/env bash
# UserPromptSubmit hook: the user has sent a message.
# If this account has used SWITCH_AT% (default 95%) of its 5-hour quota and another account has more left,
# the message is answered there. Here the limit would cut off the work in the middle.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen UserPromptSubmit
[ -n "$CLAUDEFULLPOOL_EARLY" ] || exit 0       # only "claudefullpool" in automatic mode
note="$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.done"
[ -f "$note" ] || exit 0                        # Claude is still working on the last message
cpid=$(find_claude_pid) || exit 0
finished=$(<"$note")
rm -f "$note"

load_accounts
acct=$(current_account) || exit 0
read_usage "$acct"
[ -n "$U5" ] || exit 0
left=$(five_left)
used=$((100 - left))
[ "$used" -ge "$SWITCH_AT" ] || exit 0

IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
[ -n "$sid" ] && [ "$sid" = "$finished" ] || exit 0      # another conversation (/clear), or something runs in the background
prompt=$(jq -r '.prompt // empty' <<<"$input")
case "$prompt" in ""|"<"*|*"[Image #"*) exit 0 ;; esac   # not from the user, or with a picture, which can't be taken along
[ "$(wc -c <<<"$prompt")" -lt 100000 ] || exit 0         # too long for a command line

pick_account "$acct"
best=$PICK
[ -n "$best" ] || exit 0
read_usage "$best"
best_left=$(five_left)
[ "$best_left" -gt "$left" ] || exit 0

write_handoff "$CLAUDEFULLPOOL_RUN_ID" "$sid" early "$acct" "$cwd" "" "$prompt" || exit 0
log_event "SWITCH $acct has used ${used}% of its 5-hour quota — the next message goes to $best (${best_left}% left)  [conversation $sid]"
stop_claude_later "$cpid" "$CLAUDEFULLPOOL_LAUNCHER_PID" 0 "$CLAUDEFULLPOOL_RUN_ID" "$acct"
sleep 9                                         # Claude closes now. It must not take the message before that.
echo '{"decision": "block", "reason": "This message goes to another account, because this one is almost used up."}'
