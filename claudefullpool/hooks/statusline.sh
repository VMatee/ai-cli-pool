#!/usr/bin/env bash
# claudefullpool status bar, used by every account in the pool.
# Shows which account this window runs on and how much 5-hour quota it has left,
# and saves the quota numbers so claudefullpool can pick the best account.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
load_accounts
acct=$(current_account)

IFS='|' read -r u5 r5 u7 r7 model ctx effort < <(jq -r '[
    .rate_limits.five_hour.used_percentage, .rate_limits.five_hour.resets_at,
    .rate_limits.seven_day.used_percentage, .rate_limits.seven_day.resets_at,
    .model.display_name, .context_window.used_percentage, .effort.level
  ] | map(if . == null then "" else tostring end) | join("|")' <<<"$input" 2>/dev/null)
u5=$(to_int "$u5"); u7=$(to_int "$u7"); ctx=$(to_int "$ctx")
r5=$(to_epoch "$r5"); r7=$(to_epoch "$r7")

if [ -n "$acct" ]; then
  mkdir -p "$STATE_DIR/debug"
  printf '%s\n' "$input" > "$STATE_DIR/debug/statusline-$acct.json" 2>/dev/null
  if [ -n "$u5" ] || [ -n "$u7" ]; then save_usage "$acct" "$u5" "$r5" "$u7" "$r7"; fi
fi
if [ -n "$CLAUDEFULLPOOL_RUN_ID" ]; then
  [ -z "$effort" ] || printf '%s\n' "$effort" > "$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.effort" 2>/dev/null     # the next account goes on with it
  watch_mode "$input" "$acct"
fi

e=$'\e'; RST="$e[0m"; DIM="$e[2m"; BLD="$e[1m"; CY="$e[36m"; GR="$e[32m"; YL="$e[33m"; RD="$e[31m"

line="${BLD}${CY}${acct:-account?}${RST}"
[ -n "$CLAUDEFULLPOOL_RUN_ID" ] && line+=" ${DIM}(${CLAUDEFULLPOOL_MODE:-auto})${RST}"

if [ -n "$u5" ]; then
  U5=$u5 R5=$r5 UPD=$EPOCHSECONDS
  left=$(five_left)
  if [ "$left" -ge 50 ]; then col=$GR; elif [ "$left" -ge 20 ]; then col=$YL; else col=$RD; fi
  line+=" │ 5h left ${col}${left}%${RST}"
  if [ -n "$r5" ] && [ "$r5" -gt "$EPOCHSECONDS" ]; then line+=" ${DIM}resets $(fmt_time "$r5")${RST}"; fi
else
  line+=" │ 5h left ${DIM}?${RST}"
fi
[ -n "$u7" ] && line+=" │ week ${u7}% used"

if [ -n "$acct" ]; then
  read_limits "$acct"                           # set with "claudefullpool setlimitquota"
  limit=$(limit_text)
  [ -z "$limit" ] || line+=" │ ${DIM}swap at $limit left${RST}"
  pick_account "$acct" fast
  if [ -n "$PICK" ]; then
    read_usage "$PICK"
    line+=" │ ${DIM}next: $PICK $(five_left)%${RST}"
  fi
fi
[ -n "$model" ] && line+=" │ ${DIM}${model}${ctx:+ · ctx ${ctx}%}${RST}"
printf '%s\n' "$line"
