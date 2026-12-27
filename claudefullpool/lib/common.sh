#!/usr/bin/env bash
# claudefullpool shared code. Sourced by ./claudefullpool and by the hook scripts — not run directly.

# ---------- where things live ----------
POOL_HOME="${CLAUDEFULLPOOL_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
STATE_DIR="${CLAUDEFULLPOOL_STATE:-$POOL_HOME/state}"
ACCOUNTS_FILE="${CLAUDEFULLPOOL_ACCOUNTS:-$POOL_HOME/accounts.conf}"
CONF_FILE="${CLAUDEFULLPOOL_CONF:-$POOL_HOME/pool.conf}"

declare -a ACC_NAMES=() ACC_DIRS=() KEEP=()
declare -A RUNNING=()
declare -A PROFILE=() SIGNED_OUT=()
PICK="" PICK_WAIT_UNTIL="" FREE_AT=""
U5="" R5="" U7="" R7="" UPD=""

# ---------- small helpers ----------
expand_path() {           # "~/x" -> "$HOME/x"
  local p="$1"
  case "$p" in
    "~") p="$HOME" ;;
    "~/"*) p="$HOME/${p:2}" ;;
  esac
  printf '%s\n' "$p"
}

norm_path() { realpath -m -- "$(expand_path "$1")"; }

pretty_path() {           # "$HOME/x" -> "~/x"
  local p="$1"
  case "$p" in
    "$HOME") p="~" ;;
    "$HOME"/*) p="~/${p#"$HOME"/}" ;;
  esac
  printf '%s\n' "$p"
}

fmt_time() {              # epoch -> "18:40" (today) or "Tue 18:40"
  [ -n "$1" ] || { echo "-"; return 0; }
  if [ "$(LC_ALL=C date -d "@$1" +%F)" = "$(LC_ALL=C date +%F)" ]; then
    LC_ALL=C date -d "@$1" +%H:%M
  else
    LC_ALL=C date -d "@$1" '+%a %H:%M'
  fi
}

fmt_dur() {               # seconds -> "2h 05m" / "7m" / "40s"
  local s=${1:-0}
  [ "$s" -lt 0 ] && s=0
  if [ "$s" -ge 3600 ]; then printf '%dh %02dm\n' $((s / 3600)) $((s % 3600 / 60))
  elif [ "$s" -ge 60 ]; then printf '%dm\n' $((s / 60))
  else printf '%ds\n' "$s"; fi
}

to_int() {                # "63.4" -> 63; not a number -> nothing
  [[ "$1" =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || return 0
  LC_ALL=C printf '%.0f\n' "$1"
}

to_epoch() {              # epoch seconds / milliseconds / date text -> epoch seconds
  local v="$1"
  [ -n "$v" ] && [ "$v" != null ] || return 0
  if [[ "$v" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
    v=${v%%.*}
    [ "$v" -gt 100000000000 ] && v=$((v / 1000))
    printf '%s\n' "$v"
  else
    LC_ALL=C date -d "$v" +%s 2>/dev/null
  fi
  return 0
}

log_event() {
  mkdir -p "$STATE_DIR" 2>/dev/null
  local f="$STATE_DIR/pool.log"
  printf '%s  %s\n' "$(LC_ALL=C date '+%F %T')" "$*" >> "$f"
  if [ "$(stat -c %s "$f" 2>/dev/null || echo 0)" -gt 1000000 ]; then
    tail -n 3000 "$f" > "$f.tmp.$$" && mv -f "$f.tmp.$$" "$f"
  fi
  return 0
}

hook_seen() {             # remember when a hook last ran (shown by "claudefullpool doctor")
  mkdir -p "$STATE_DIR/debug" 2>/dev/null
  printf '%s\n' "$EPOCHSECONDS" > "$STATE_DIR/debug/seen-$1" 2>/dev/null
  return 0
}

# ---------- settings (change them in pool.conf, not here) ----------
SWITCH_AT=95
YOLO=1
SWITCH_COUNTDOWN=5
WAIT_POLL=30
RESET_MARGIN=60          # seconds added to a reset time, to be safe
SHARED_HOME="~/.claude"
SHARED_DIRS="projects file-history"
CONTINUE_PROMPT="The last turn was cut off, because the account reached a limit or was changed. It can go on now. First check where the work stands (git status, the files you were editing, anything that was running), then continue from where you stopped. If it was already finished, just say so."
# shellcheck disable=SC1090
[ -f "$CONF_FILE" ] && . "$CONF_FILE"
SHARED_HOME=$(norm_path "$SHARED_HOME")

# ---------- accounts ----------
load_accounts() {         # accounts.conf has the permanent profile names, account-order has the current numbers
  ACC_NAMES=() ACC_DIRS=() PROFILE=() SIGNED_OUT=()
  [ -f "$ACCOUNTS_FILE" ] || return 0
  local name dir _rest profile flag order="$STATE_DIR/account-order"
  local -A display=() folders=()
  local -a numbered=() named=()
  if [ -f "$order" ]; then
    while read -r name profile flag; do
      if ! [[ "$name" =~ ^[A-Za-z0-9_][A-Za-z0-9_-]*$ && ( -z "$flag" || "$flag" = out ) &&
              ( "$name" = "$profile" || ( "$name" =~ ^acct[1-9][0-9]*$ && "$profile" =~ ^acct[1-9][0-9]*$ ) ) &&
              -z "${PROFILE[$name]}" && -z "${display[$profile]}" ]]; then
        echo "Invalid account order in $order" >&2; exit 1
      fi
      PROFILE[$name]=$profile display[$profile]=$name
      [ "$flag" != out ] || SIGNED_OUT[$name]=1
    done < "$order" || exit 1
    for name in "${!PROFILE[@]}"; do
      [ -n "${display[$name]}" ] || { echo "Invalid account order in $order" >&2; exit 1; }
    done
  fi
  while read -r name dir _rest || [ -n "$name" ]; do
    case "$name" in ""|\#*) continue ;; esac
    [ -n "$dir" ] || continue
    name=${display[$name]:-$name}
    folders[$name]=$(norm_path "$dir")
    ACC_NAMES+=("$name")
    if [[ "$name" =~ ^acct[1-9][0-9]*$ ]]; then numbered+=("$name"); else named+=("$name"); fi
  done < "$ACCOUNTS_FILE"
  if [ -f "$order" ] && [ ${#numbered[@]} -gt 0 ]; then
    mapfile -t ACC_NAMES < <(printf '%s\n' "${numbered[@]}" | sort -V)
    ACC_NAMES+=("${named[@]}")
  fi
  for name in "${ACC_NAMES[@]}"; do ACC_DIRS+=("${folders[$name]}"); done
  return 0
}

account_dir() {           # name -> config folder
  local i
  for i in "${!ACC_NAMES[@]}"; do
    if [ "${ACC_NAMES[$i]}" = "$1" ]; then printf '%s\n' "${ACC_DIRS[$i]}"; return 0; fi
  done
  return 1
}

account_of_dir() {        # config folder -> name
  local d i
  d=$(norm_path "$1")
  for i in "${!ACC_DIRS[@]}"; do
    if [ "${ACC_DIRS[$i]}" = "$d" ]; then printf '%s\n' "${ACC_NAMES[$i]}"; return 0; fi
  done
  return 1
}

acct_name() {             # "3" -> "acct3" (a number is short for acctN); names stay as they are
  if [[ "$1" =~ ^[0-9]+$ ]]; then printf 'acct%s\n' "$1"; else printf '%s\n' "$1"; fi
}

in_group() {              # may this account be used in this run? ("claudefullpool 1,2" sets CLAUDEFULLPOOL_ONLY)
  [ -z "$CLAUDEFULLPOOL_ONLY" ] || [[ " $CLAUDEFULLPOOL_ONLY " == *" $1 "* ]]
}

current_account() {       # the account this Claude process runs as
  account_of_dir "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" && return 0
  if [ -n "$CLAUDEFULLPOOL_ACCOUNT" ]; then printf '%s\n' "$CLAUDEFULLPOOL_ACCOUNT"; return 0; fi
  return 1
}

is_default_dir() { [ "$(norm_path "$1")" = "$(norm_path "$HOME/.claude")" ]; }

global_json() {           # Claude keeps the login and per-folder state here
  if is_default_dir "$1"; then printf '%s\n' "$HOME/.claude.json"; else printf '%s\n' "$1/.claude.json"; fi
}

# ---------- running Claude processes ----------
scan_running() {          # RUNNING[<config folder>] = number of Claude processes using it
  RUNNING=()
  local pid kv cdir chome d
  for pid in $(pgrep -x claude 2>/dev/null); do
    [ -r "/proc/$pid/environ" ] || continue
    cdir="" chome=""
    {
      while IFS= read -r -d '' kv; do
        case "$kv" in
          CLAUDE_CONFIG_DIR=*) cdir=${kv#*=} ;;
          HOME=*) chome=${kv#*=} ;;
        esac
      done < "/proc/$pid/environ"
    } 2>/dev/null
    d=$(norm_path "${cdir:-${chome:-$HOME}/.claude}")
    RUNNING[$d]=$(( ${RUNNING[$d]:-0} + 1 ))
  done
  return 0
}

# ---------- quota numbers (saved by the status bar) ----------
read_usage() {            # account -> U5 R5 U7 R7 UPD (empty when unknown)
  U5="" R5="" U7="" R7="" UPD=""
  local f="$STATE_DIR/usage/${PROFILE[$1]:-$1}.json"
  [ -f "$f" ] || return 0
  IFS='|' read -r U5 R5 U7 R7 UPD < <(jq -r '[.five_hour.used, .five_hour.resets_at, .seven_day.used, .seven_day.resets_at, .updated_at] | map(if . == null then "" else tostring end) | join("|")' "$f" 2>/dev/null)
  return 0
}

save_usage() {            # account used5 reset5 used7 reset7
  mkdir -p "$STATE_DIR/usage"
  local f="$STATE_DIR/usage/${PROFILE[$1]:-$1}.json"
  jq -n --arg u5 "$2" --arg r5 "$3" --arg u7 "$4" --arg r7 "$5" --argjson t "$EPOCHSECONDS" '
    def num: if . == "" then null else tonumber end;
    {five_hour: {used: ($u5 | num), resets_at: ($r5 | num)},
     seven_day: {used: ($u7 | num), resets_at: ($r7 | num)},
     updated_at: $t}' > "$f.tmp.$$" && mv -f "$f.tmp.$$" "$f"
}

five_left() {             # % of the 5-hour quota left (uses the read_usage values)
  local l
  if [ -z "$U5" ]; then echo 100; return 0; fi
  if [ -n "$R5" ] && [ "$R5" -le "$EPOCHSECONDS" ]; then echo 100; return 0; fi      # window already reset
  if [ -z "$R5" ] && [ -n "$UPD" ] && [ $((EPOCHSECONDS - UPD)) -gt 18000 ]; then echo 100; return 0; fi
  l=$((100 - U5))
  [ "$l" -lt 0 ] && l=0
  [ "$l" -gt 100 ] && l=100
  echo "$l"
}

week_used() {
  if [ -z "$U7" ] || { [ -n "$R7" ] && [ "$R7" -le "$EPOCHSECONDS" ]; }; then echo 0; else echo "$U7"; fi
}

usage_block_until() {     # when a full 5-hour or weekly quota frees up (empty if not full)
  local t=""
  if [ -n "$U7" ] && [ "$U7" -ge 100 ] && [ -n "$R7" ] && [ "$R7" -gt "$EPOCHSECONDS" ]; then t=$R7; fi
  if [ -n "$U5" ] && [ "$U5" -ge 100 ] && [ -n "$R5" ] && [ "$R5" -gt "$EPOCHSECONDS" ]; then
    if [ -z "$t" ] || [ "$R5" -gt "$t" ]; then t=$R5; fi
  fi
  printf '%s\n' "$t"
}

limited_until() {         # account -> epoch, while it is marked as limited
  local f="$STATE_DIR/limited/${PROFILE[$1]:-$1}" t _r
  [ -f "$f" ] || return 0
  read -r t _r < "$f"
  if [[ "$t" =~ ^[0-9]+$ ]] && [ "$t" -gt "$EPOCHSECONDS" ]; then printf '%s\n' "$t"; else rm -f "$f"; fi
  return 0
}

limited_reason() {        # account -> limit | login (its login no longer works)
  local _t r="" f="$STATE_DIR/limited/${PROFILE[$1]:-$1}"
  [ -f "$f" ] && read -r _t r < "$f"
  printf '%s\n' "$r"
}

mark_limited() {          # account until reason: limit | login
  mkdir -p "$STATE_DIR/limited"
  printf '%s %s\n' "$2" "$3" > "$STATE_DIR/limited/${PROFILE[$1]:-$1}"
}

account_free_at() {       # account -> FREE_AT = when it can be used again (empty = now); also runs read_usage
  local lu bu
  lu=$(limited_until "$1")
  read_usage "$1"
  bu=$(usage_block_until)
  if [ -n "$bu" ] && { [ -z "$lu" ] || [ "$bu" -gt "$lu" ]; }; then lu=$bu; fi
  FREE_AT=$lu
}

# ---------- the no-API rule ----------
# With one of these Claude uses an API key or a cloud account, which costs money per use
PAID="ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_PROFILE ANTHROPIC_FEDERATION_RULE_ID ANTHROPIC_IDENTITY_TOKEN
  ANTHROPIC_IDENTITY_TOKEN_FILE CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY
  CLAUDE_CODE_USE_ANTHROPIC_AWS CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD CLAUDE_CODE_USE_MANTLE CLAUDE_CODE_USE_GATEWAY"

has_api_key() {           # has_api_key <settings.json>
  [ -f "$1" ] && jq -e --arg paid "$PAID" '.apiKeyHelper // ((.env // {}) as $env
    | any($paid | splits("\\s+"); ($env[.] // "" | tostring) as $value | $value != "" and $value != "0" and $value != "false"))' "$1" >/dev/null 2>&1
}

account_problem() {       # prints why an account must not be used; prints nothing if it is fine
  local dir gj s
  dir=$(account_dir "$1") || { echo "not in accounts.conf"; return 0; }
  [ -d "$dir" ] || { echo "folder missing"; return 0; }
  jq -e '.claudeAiOauth | (.refreshToken // .accessToken // "") != ""' "$dir/.credentials.json" >/dev/null 2>&1 \
    || { echo "not logged in"; return 0; }
  if has_api_key "$dir/settings.json"; then
    echo "API key in settings.json (not allowed)"; return 0
  fi
  gj=$(global_json "$dir")
  if [ -f "$gj" ]; then
    s=$(jq -r 'if .primaryApiKey then "API-key login (not allowed)"
               elif .oauthAccount.hasExtraUsageEnabled == true then "paid extra usage is on (not allowed)"
               elif .hasCompletedOnboarding != true then "first start not finished"
               else empty end' "$gj" 2>/dev/null)
    [ -n "$s" ] && { echo "$s"; return 0; }
  fi
  return 0
}

# ---------- choosing an account ----------
recent_claims() {         # starts in the last 20 s, so two terminals don't pile onto one account
  find "$STATE_DIR/claims" -maxdepth 1 -type f -name "${PROFILE[$1]:-$1}.*" -newermt '20 seconds ago' 2>/dev/null | wc -l
}

claim_account() {
  mkdir -p "$STATE_DIR/claims"
  find "$STATE_DIR/claims" -maxdepth 1 -type f -mmin +5 -delete 2>/dev/null
  : > "$STATE_DIR/claims/${PROFILE[$1]:-$1}.$$"
}

# pick_account [exclude] [fast]
#   PICK            = usable account with the most 5-hour quota left
#                     (ties: fewer Claude sessions running on it, then less weekly use)
#   PICK_WAIT_UNTIL = when the first limited account frees up (useful when PICK is empty)
#   fast            = skip the slow checks (used by the status bar)
pick_account() {
  local exclude="$1" fast="$2" i a dir lu bu left week run
  local b_left=-1 b_run=0 b_week=0
  PICK="" PICK_WAIT_UNTIL=""
  [ -n "$fast" ] || scan_running
  for i in "${!ACC_NAMES[@]}"; do
    a=${ACC_NAMES[$i]}; dir=${ACC_DIRS[$i]}
    [ "$a" = "$exclude" ] && continue
    in_group "$a" || continue
    if [ -n "$fast" ]; then
      [ -f "$dir/.credentials.json" ] || continue
    else
      [ -z "$(account_problem "$a")" ] || continue
    fi
    account_free_at "$a"
    lu=$FREE_AT
    if [ -n "$lu" ]; then
      if [ -z "$PICK_WAIT_UNTIL" ] || [ "$lu" -lt "$PICK_WAIT_UNTIL" ]; then PICK_WAIT_UNTIL=$lu; fi
      continue
    fi
    left=$(five_left); week=$(week_used)
    run=$(( ${RUNNING[$dir]:-0} ))
    [ -n "$fast" ] || run=$((run + $(recent_claims "$a")))
    if [ -z "$PICK" ] || [ "$left" -gt "$b_left" ] \
       || { [ "$left" -eq "$b_left" ] && [ "$run" -lt "$b_run" ]; } \
       || { [ "$left" -eq "$b_left" ] && [ "$run" -eq "$b_run" ] && [ "$week" -lt "$b_week" ]; }; then
      PICK=$a b_left=$left b_run=$run b_week=$week
    fi
  done
  return 0
}

# ---------- moving a conversation to another account ----------
is_launcher() {           # pid -> is that a running claudefullpool? ("claudepool" was the command's name before)
  [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -gt 1 ] || return 1
  # it runs as "bash …/claudefullpool"; something in a folder with that name does not count
  { tr '\0' '\n' < "/proc/$1/cmdline"; } 2>/dev/null | head -n 2 | grep -qaE '^(.*/)?claude(full)?pool$'
}

find_claude_pid() {       # the Claude process running this hook — only if claudefullpool started it directly
  local lp="$CLAUDEFULLPOOL_LAUNCHER_PID" pid ppid comm
  is_launcher "$lp" || return 1
  pid=$$
  while [ -n "$pid" ] && [ "$pid" -gt 1 ]; do
    read -r ppid comm < <(ps -o ppid=,comm= -p "$pid" 2>/dev/null)
    [ -n "$ppid" ] || return 1
    if [ "$comm" = claude ] && [ "$pid" != "$$" ]; then
      # the nearest Claude above us: act only if claudefullpool started it
      # (not for a claude that was run inside another Claude session)
      if [ "$ppid" = "$lp" ]; then printf '%s\n' "$pid"; return 0; fi
      return 1
    fi
    if [ "$ppid" = "$lp" ]; then printf '%s\n' "$pid"; return 0; fi
    pid=$ppid
  done
  return 1
}

stop_claude_later() {     # claude-pid launcher-pid delay run-id account
  # The handoff file gets Claude's own last status: busy, idle or waiting. SIGTERM is Claude's normal shutdown; SIGKILL only if it hangs.
  setsid bash -c '
    sleep "$3"
    [ "$(ps -o ppid= -p "$1" 2>/dev/null | tr -d " ")" = "$2" ] || exit 0
    if jq --slurpfile w "$5" ".status = \$w[0].status" "$4" > "$4.new" 2>/dev/null; then mv -f "$4.new" "$4"; else rm -f "$4.new"; fi
    kill -TERM "$1" 2>/dev/null
    for _ in $(seq 1 80); do kill -0 "$1" 2>/dev/null || exit 0; sleep 0.1; done
    kill -KILL "$1" 2>/dev/null' _ "$1" "$2" "$3" "$STATE_DIR/handoff/$4.json" "$(account_dir "$5")/sessions/$1.json" </dev/null >/dev/null 2>&1 &
}

write_handoff() {         # run-id session reason from-account folder [to-account] [message]
  mkdir -p "$STATE_DIR/handoff"
  local f="$STATE_DIR/handoff/$1.json"
  jq -n --arg sid "$2" --arg reason "$3" --arg from "$4" --arg cwd "$5" --arg to "${6:-}" --arg message "${7:-}" --argjson at "$EPOCHSECONDS" \
    '{session_id: $sid, reason: $reason, from: $from, to: $to, cwd: $cwd, message: $message, at: $at}' > "$f.tmp.$$" && mv -f "$f.tmp.$$" "$f"
}

pool_handoff() {          # session reason from-account folder — only acts inside a claudefullpool session
  [ -n "$CLAUDEFULLPOOL_RUN_ID" ] && [ -n "$CLAUDEFULLPOOL_LAUNCHER_PID" ] || return 0
  local cpid
  if ! cpid=$(find_claude_pid); then
    log_event "WARN   could not find the Claude process of run $CLAUDEFULLPOOL_RUN_ID — not switching"
    return 0
  fi
  write_handoff "$CLAUDEFULLPOOL_RUN_ID" "$@" && stop_claude_later "$cpid" "$CLAUDEFULLPOOL_LAUNCHER_PID" 1.5 "$CLAUDEFULLPOOL_RUN_ID" "$3"
}

transcript() {            # conversation -> its file
  [[ "$1" =~ ^[0-9a-fA-F-]{36}$ ]] && compgen -G "$SHARED_HOME/projects/*/$1.jsonl" | head -n 1
}

cut_off() {               # conversation last-status -> was Claude still working on it when it was stopped?
  local f
  [ "$2" != idle ] || return 1                  # it had finished, or the user had stopped it with Esc
  f=$(transcript "$1")
  [ -n "$f" ] || return 1
  # Then the conversation ends with a message or a tool, not with an answer. "!" and local commands do not count.
  grep -aE '"type": ?"(user|assistant)"' "$f" | tail -n 50 | jq -Rne '
    def words: .message.content // "" | if type == "array" then map(.text? // "") | join(" ") else . end;
    [ inputs | fromjson? | select((.type == "user" or .type == "assistant") and (.isSidechain | not))
      | select(words | test("^<(bash|command|local-command)-|^Caveat:") | not) ] | last // {}
    | if .type == "user" then words | startswith("[Request interrupted") | not
      else any(.message.content[]?; .type? == "tool_use") end' >/dev/null
}

# ---------- when does a limit end? ----------
parse_reset_text() {      # "…resets 6:40pm…", "…resets Dec 3, 11pm…", "…resets in 2h 5m…" or "…|1764412800" -> epoch
  local txt="$1" e t h m d y
  e=$(grep -oE '\|[0-9]{10}\b' <<<"$txt" | head -n1 | tr -d '|')
  if [ -n "$e" ]; then printf '%s\n' "$e"; return 0; fi
  t=$(grep -oiE 'resets in ([0-9]+ ?h[a-z]*)? ?([0-9]+ ?m[a-z]*)?' <<<"$txt" | head -n1)
  if [ -n "$t" ]; then
    h=$(grep -oiE '[0-9]+ ?h' <<<"$t" | tr -dc '0-9'); m=$(grep -oiE '[0-9]+ ?m' <<<"$t" | tr -dc '0-9')
    if [ -n "$h$m" ]; then printf '%s\n' $((EPOCHSECONDS + ${h:-0} * 3600 + ${m:-0} * 60)); return 0; fi
  fi
  t=$(grep -oiE 'resets( at| on)? [a-z]{3,9} [0-9]{1,2},?( at)? [0-9]{1,2}(:[0-9]{2})? ?[ap]m' <<<"$txt" | head -n1)
  if [ -n "$t" ]; then                          # a weekly limit: the date is there too, but not the year
    read -r m d t < <(sed -E 's/^resets( at| on)? //I; s/,//; s/ at / /' <<<"$t")
    y=$(date +%Y)
    e=$(LC_ALL=C date -d "$d $m $y $t" +%s 2>/dev/null) || return 0
    [ "$e" -gt $((EPOCHSECONDS - 120)) ] || e=$(LC_ALL=C date -d "$d $m $((y + 1)) $t" +%s 2>/dev/null)
    printf '%s\n' "$e"
    return 0
  fi
  t=$(grep -oiE 'resets( at)? [0-9]{1,2}(:[0-9]{2})? ?([ap]m)?' <<<"$txt" | head -n1 | sed -E 's/^[Rr][Ee][Ss][Ee][Tt][Ss]( [Aa][Tt])? //')
  [ -n "$t" ] || return 0
  e=$(LC_ALL=C date -d "today $t" +%s 2>/dev/null) || return 0
  [ "$e" -le $((EPOCHSECONDS - 120)) ] && e=$((e + 86400))      # "6:40pm" at 18:40:20 means now, not tomorrow
  printf '%s\n' "$e"
}

guess_reset() {           # account message -> epoch when it should work again (+1 min margin)
  local e x
  e=$(parse_reset_text "$2")
  read_usage "$1"
  if [ -n "$e" ]; then
    for x in "$R5" "$R7"; do                    # the message knows the minute, the status bar the second
      if [ -n "$x" ] && [ $((x - e)) -ge -90 ] && [ $((x - e)) -le 90 ]; then e=$x; break; fi
    done
  else
    if [ -n "$U7" ] && [ "$U7" -ge 99 ] && [ -n "$R7" ] && [ "$R7" -gt "$EPOCHSECONDS" ]; then e=$R7
    elif [ -n "$R5" ] && [ "$R5" -gt "$EPOCHSECONDS" ]; then e=$R5
    else e=$((EPOCHSECONDS + 1800)); fi
  fi
  printf '%s\n' $((e + RESET_MARGIN))
}

# ---------- Claude's own config file ----------
edit_config() {           # file jq-arguments… — change it safely, also while Claude is open on that account
  # Claude locks the file with a folder "<file>.lock", reads it again, and renames a new file over it. So do we.
  local gj=$1 lock="$1.lock" tmp="$1.claudefullpool.$$" i rc=1
  shift
  [ -f "$gj" ] && [ ! -L "$gj" ] || return 1
  for ((i = 0; ; i++)); do
    mkdir "$lock" 2>/dev/null && break
    [ "$i" -lt 60 ] || return 1
    if [ $((EPOCHSECONDS - $(stat -c %Y "$lock" 2>/dev/null || echo "$EPOCHSECONDS"))) -gt 15 ]; then
      rmdir "$lock" 2>/dev/null                 # left over from a crash
    fi
    sleep 0.1
  done
  if jq "$@" "$gj" > "$tmp" 2>/dev/null && [ -s "$tmp" ]; then chmod 600 "$tmp" && mv -f "$tmp" "$gj" && rc=0; fi
  rm -f "$tmp"
  rmdir "$lock" 2>/dev/null
  return "$rc"
}

# ---------- folder trust (so no "trust this folder?" question blocks an automatic switch) ----------
trust_candidates() {      # folder -> the folder and its parents (Claude never stores trust for $HOME)
  local p home
  p=$(norm_path "$1"); home=$(norm_path "$HOME")
  while [ -n "$p" ] && [ "$p" != "/" ]; do
    [ "$p" != "$home" ] && printf '%s\n' "$p"
    p=$(dirname "$p")
  done
}

seed_trust() {            # account folder — what you accepted for a folder on one account counts on all of them
  local acct=$1 path dir gj f i folders missing
  local -a others=()
  path=$(norm_path "$2")
  dir=$(account_dir "$acct") || return 0
  gj=$(global_json "$dir")
  [ -f "$gj" ] || return 0
  for i in "${!ACC_NAMES[@]}"; do
    f=$(global_json "${ACC_DIRS[$i]}")
    [ "${ACC_NAMES[$i]}" != "$acct" ] && [ -f "$f" ] && others+=("$f")
  done
  [ ${#others[@]} -gt 0 ] || return 0
  folders=$(trust_candidates "$path" | jq -R . | jq -s -c .)
  missing=$(jq -c --argjson folders "$folders" --slurpfile others <(jq -c '{projects}' "${others[@]}" 2>/dev/null) '
    [ $others[] as $o | $folders[] as $p
      | ("hasTrustDialogAccepted", "hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown") as $k
      | select($o.projects[$p][$k] == true and .projects[$p][$k] != true) | [$p, $k] ] | unique' "$gj" 2>/dev/null)
  [ -n "$missing" ] && [ "$missing" != "[]" ] || return 0
  if edit_config "$gj" --argjson m "$missing" 'reduce $m[] as $x (.; .projects[$x[0]][$x[1]] = true)'; then
    log_event "TRUST  $acct now trusts $(pretty_path "$path"), as your other accounts do"
  else
    log_event "WARN   could not tell $acct to trust $(pretty_path "$path") — Claude may ask"
  fi
  return 0
}
