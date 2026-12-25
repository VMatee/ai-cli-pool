#!/usr/bin/env bash
# StopFailure hook: a turn ended because of an API error.
# If the error is a usage limit: remember that this account is limited and,
# inside a claudepool session, move the conversation to another account.
# Outside claudepool (plain claudefull) it only records the limit.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen StopFailure
mkdir -p "$STATE_DIR/debug"
printf '%s\n' "$input" > "$STATE_DIR/debug/stop-failure-last.json" 2>/dev/null

[ "$(jq -r '.error // ""' <<<"$input" 2>/dev/null)" = "rate_limit" ] || exit 0

load_accounts
acct=$(current_account) || exit 0
IFS='|' read -r sid cwd < <(jq -r '[.session_id, .cwd] | map(. // "") | join("|")' <<<"$input")
text=$(jq -r '[.error_details, .last_assistant_message] | map(select(. != null) | tostring) | join(" ")' <<<"$input" 2>/dev/null | head -c 2000)

until=$(guess_reset "$acct" "$text")
mark_limited "$acct" "$until" limit
log_event "LIMIT  $acct hit its usage limit — usable again about $(fmt_time "$until")  [conversation $sid]  ${text:0:160}"
pool_handoff "$sid" limit "$acct" "$cwd"
exit 0
