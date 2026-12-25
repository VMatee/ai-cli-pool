#!/usr/bin/env bash
# StopFailure hook: a turn ended because of an API error.
# If the account is the problem (usage limit, or its login no longer works):
# remember it and, inside a claudefullpool session, continue on another account.
# Outside claudefullpool (plain claude) it only remembers it.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen StopFailure
mkdir -p "$STATE_DIR/debug"
printf '%s\n' "$input" > "$STATE_DIR/debug/stop-failure-last.json" 2>/dev/null

case "$(jq -r '.error // ""' <<<"$input" 2>/dev/null)" in
  rate_limit)            reason=limit ;;
  authentication_failed) reason=login ;;
  *) exit 0 ;;
esac

load_accounts
acct=$(current_account) || exit 0
IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
text=$(jq -r '[.error_details, .last_assistant_message] | map(select(. != null) | tostring) | join(" ")' <<<"$input" 2>/dev/null | head -c 2000)

if [ "$reason" = limit ]; then
  until=$(guess_reset "$acct" "$text")
  log_event "LIMIT  $acct hit its usage limit — free again about $(fmt_time "$until")  [conversation $sid]  ${text:0:160}"
else
  until=$((EPOCHSECONDS + 1800))                # try it again later; "claudefullpool login" clears this at once
  log_event "LOGIN  $acct is logged out — log it in again: claudefullpool login ${acct#acct}  [conversation $sid]  ${text:0:160}"
fi
mark_limited "$acct" "$until" "$reason"
pool_handoff "$sid" "$reason" "$acct" "$cwd"
exit 0
