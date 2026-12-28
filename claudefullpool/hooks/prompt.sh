#!/usr/bin/env bash
# UserPromptSubmit hook: the user has sent a message.
# If this account is down to the limit that the user set with "claudefullpool setlimitquota", the message is answered
# on another account. Without such a limit: if the account has used SWITCH_AT% (default 95%) of its 5-hour quota and
# another account has more left. Here the real limit would cut off the work in the middle.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen UserPromptSubmit
save_mode "$input"
[ -n "$CLAUDEFULLPOOL_EARLY" ] || exit 0       # only "claudefullpool" in automatic mode
note="$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.done"
[ -f "$note" ] || exit 0                        # Claude is still working on the last message
cpid=$(find_claude_pid) || exit 0
{ read -r nothing_runs; read -r may_move; } < "$note"       # see stop.sh
rm -f "$note"

load_accounts
acct=$(current_account) || exit 0
account_free_at "$acct"
IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
prompt=$(jq -r '.prompt // empty' <<<"$input")
case "$prompt" in ""|"<"*|*"[Image #"*) exit 0 ;; esac   # not from the user, or with a picture, which can't be taken along
[ "$(wc -c <<<"$prompt")" -lt 100000 ] || exit 0         # too long for a command line

if has_limit && [ -n "$FREE_AT" ]; then
  [ -n "$sid" ] && [ "$sid" = "$may_move" ] || exit 0    # another conversation (/clear), or sub-agents are at work
  reached=$(limit_reached)
  pick_account "$acct"
  write_handoff "$CLAUDEFULLPOOL_RUN_ID" "$sid" mylimit "$acct" "$cwd" "" "$prompt" || exit 0
  log_event "SWITCH $acct reached the limit you set ($reached) — the next message goes to ${PICK:-the first account that is free again}  [conversation $sid]"
  why="This message goes to another account, because $acct reached the limit you set."
else
  [ "$L5" -eq 0 ] || exit 0                     # the user has set another moment for this account
  [[ "$SWITCH_AT" =~ ^[0-9]+$ ]] && [ -n "$U5" ] || exit 0
  left=$(five_left)
  used=$((100 - left))
  [ "$used" -ge "$SWITCH_AT" ] || exit 0
  [ -n "$sid" ] && [ "$sid" = "$nothing_runs" ] || exit 0
  pick_account "$acct"
  best=$PICK
  [ -n "$best" ] || exit 0
  read_usage "$best"
  best_left=$(five_left)
  [ "$best_left" -gt "$left" ] || exit 0
  write_handoff "$CLAUDEFULLPOOL_RUN_ID" "$sid" early "$acct" "$cwd" "" "$prompt" || exit 0
  log_event "SWITCH $acct has used ${used}% of its 5-hour quota — the next message goes to $best (${best_left}% left)  [conversation $sid]"
  why="This message goes to another account, because this one is almost used up."
fi
stop_claude_later "$cpid" "$CLAUDEFULLPOOL_LAUNCHER_PID" 0 "$CLAUDEFULLPOOL_RUN_ID" "$acct"
sleep 9                                         # Claude closes now. It must not take the message before that.
jq -n --arg why "$why" '{decision: "block", reason: $why}'
