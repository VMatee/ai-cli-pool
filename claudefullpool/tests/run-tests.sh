#!/usr/bin/env bash
# Offline tests for claudefullpool, update.sh and install.sh: fake accounts in a temporary HOME and a fake Claude.
# No network, your real accounts are not touched, no quota is used.
#   Run:  tests/run-tests.sh               all sections, side by side
#         tests/run-tests.sh "A new PC"    only the sections with this in their title
HERE=$(cd "$(dirname "$0")" && pwd)
POOL=$(dirname "$HERE")
T=$(realpath "$(mktemp -d)")
trap 'rm -rf "$T"' EXIT

if [ -z "$TEST_SECTION" ]; then              # every section runs in its own process and its own world
  mapfile -t titles < <(sed -n 's/^if section "\(.*\)"; then$/\1/p' "$0")
  for i in "${!titles[@]}"; do
    [[ "${titles[$i]}" == *"$1"* ]] || continue
    { TEST_SECTION=${titles[$i]} timeout -k 5 150 "$0" > "$T/$i.txt" 2>&1 < /dev/null || echo "  FAILED: exit code $?" >> "$T/$i.txt"; } &
  done
  wait
  cat $(ls "$T"/*.txt | sort -V)
  printf '\n\e[1m%d passed, %d failed\e[0m\n' "$(cat "$T"/*.txt | grep -c PASS)" "$(cat "$T"/*.txt | grep -c FAIL)"
  ! grep -q FAIL "$T"/*.txt
  exit
fi

unset ${!CODEXFULLPOOL_*} ${!CLAUDEPOOL_*} ${!CLAUDEFULLPOOL_*} ${!CLAUDE*} ${!ANTHROPIC_*} ${!POOL_*}      # nothing from the shell that runs the tests
export HOME="$T/home" FAKE_DIR="$T/fake"
export CLAUDEFULLPOOL_HOME="$POOL" CLAUDEFULLPOOL_STATE="$T/state" CLAUDEFULLPOOL_ACCOUNTS="$T/accounts.conf"
export CLAUDEFULLPOOL_CONF="$T/pool.conf" CLAUDEFULLPOOL_CLAUDE_BIN="$HERE/fake-claude"
export POOL_NO_UPDATE=1
STATE=$CLAUDEFULLPOOL_STATE
mkdir -p "$HOME" "$FAKE_DIR" "$T/work"
export PATH="$HOME/.local/bin:$PATH"
WORK="$T/work"

ok()      { printf '  \e[32mPASS\e[0m %s\n' "$1"; }
bad()     { printf '  \e[31mFAIL\e[0m %s\n' "$1"; [ -n "$2" ] && printf '         %s\n' "$2"; return 0; }
check()   { local d=$1; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi; }
eq()      { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected [$3], got [$2]"; fi; }
has()     { if [[ "$2" == *"$3"* ]]; then ok "$1"; else bad "$1" "[$3] not found in: $2"; fi; }
hasnt()   { if [[ "$2" != *"$3"* ]]; then ok "$1"; else bad "$1" "[$3] should not be in: $2"; fi; }
section() { [ "$1" = "$TEST_SECTION" ] && printf '\n\e[1m%s\e[0m\n' "$1"; }

cat > "$CLAUDEFULLPOOL_CONF" <<'EOF'
SWITCH_AT=95
YOLO=1
SWITCH_COUNTDOWN=0
WAIT_POLL=1
RESET_MARGIN=0
SHARED_HOME="~/.claude"
SHARED_DIRS="projects file-history"
CONTINUE_PROMPT="CONTINUE-NOW"
EOF
cat > "$CLAUDEFULLPOOL_ACCOUNTS" <<'EOF'
acct1  ~/.claude
acct2  ~/.claude-account2
acct3  ~/.claude-account3
EOF
A1="$HOME/.claude" A2="$HOME/.claude-account2" A3="$HOME/.claude-account3"

gj_of()  { if [ "$1" = "$A1" ]; then echo "$HOME/.claude.json"; else echo "$1/.claude.json"; fi; }
jset()   { local f=$1; shift; jq "$@" "$f" > "$f.t" && mv "$f.t" "$f"; }      # edit a JSON file in place
make_account() {          # folder email
  mkdir -p "$1"
  echo '{"claudeAiOauth":{"accessToken":"t","refreshToken":"r","subscriptionType":"team"}}' > "$1/.credentials.json"
  echo '{}' > "$1/settings.json"
  jq -n --arg e "$2" '{hasCompletedOnboarding: true, oauthAccount: {emailAddress: $e, hasExtraUsageEnabled: false}, projects: {}}' > "$(gj_of "$1")"
}
reset_world() {
  rm -rf "$STATE" "$FAKE_DIR" "$A1" "$A2" "$A3" "$HOME/.claude.json" "$HOME/.local"
  mkdir -p "$STATE" "$FAKE_DIR"
  make_account "$A1" one@example.com
  make_account "$A2" two@example.com
  make_account "$A3" three@example.com
}
usage() {                 # account used5 [seconds-until-reset] [weekly-used]
  mkdir -p "$STATE/usage"
  local now; now=$(date +%s)
  jq -n --argjson u "$2" --argjson r $((now + ${3:-3600})) --argjson w "${4:-10}" --argjson t "$now" \
    '{five_hour: {used: $u, resets_at: $r}, seven_day: {used: $w, resets_at: ($r + 86400)}, updated_at: $t}' > "$STATE/usage/$1.json"
}
limit()  { mkdir -p "$STATE/limited"; echo "$(( $(date +%s) + $2 )) test" > "$STATE/limited/$1"; }
pick()   { ( . "$POOL/lib/common.sh"; load_accounts; pick_account "$@"; echo "$PICK|$PICK_WAIT_UNTIL" ); }
picked() { pick "$@" | cut -d'|' -f1; }
call()   { sed -n "${1}p" "$FAKE_DIR/calls.log"; }
calls()  { cat "$FAKE_DIR/calls.log" 2>/dev/null | wc -l; }
claudefullpool()  { "$POOL/claudefullpool" "$@"; }
no_handoff() { [ -z "$(ls -A "$STATE/handoff" 2>/dev/null)" ]; }
tty_run() { script -qec "$*" /dev/null; }          # login needs a real terminal
plain()   { sed 's/\x1b\[[0-9;]*m//g; s/\r//g'; }   # drop colours and carriage returns

# =====================================================================
if section "Choosing an account (most 5-hour quota left)"; then
reset_world
usage acct1 60; usage acct3 10
eq "an account with no data counts as full (100%)" "$(picked)" acct2
usage acct2 95
eq "the account with the most 5-hour quota left wins" "$(picked)" acct3
usage acct3 95 -60
eq "a window that already reset counts as 100% again" "$(picked)" acct3
reset_world; usage acct1 40 3600 80; usage acct2 40 3600 20; usage acct3 40 3600 50
eq "tie on 5h → the one with less weekly use wins" "$(picked)" acct2
reset_world; usage acct1 100 600; usage acct2 30; usage acct3 20
eq "an account at 100% is skipped" "$(picked)" acct3
limit acct3 900
eq "an account marked limited is skipped" "$(picked)" acct2
limit acct2 300
r=$(pick)
eq "all limited → nothing picked" "${r%%|*}" ""
check "all limited → wait until the earliest reset" test "${r#*|}" -le $(( $(date +%s) + 301 ))
reset_world; usage acct2 30
eq "exclude works (used by 'switch')" "$(picked acct1)" acct3
fi

# =====================================================================
if section "No-API rule"; then
reset_world; usage acct1 90; usage acct3 90
jset "$A2/settings.json" '.apiKeyHelper = "echo key"'
eq "account with an API key helper is never picked" "$(picked)" acct1
reset_world; usage acct1 90; usage acct3 90
jset "$A2/settings.json" '.env.ANTHROPIC_API_KEY = "sk-x"'
eq "account with an API key in settings env is never picked" "$(picked)" acct1
jset "$A2/settings.json" '.env = {CLAUDE_CODE_USE_ANTHROPIC_AWS: "1"}'
eq "account with a cloud account in settings env is never picked" "$(picked)" acct1
jset "$A2/settings.json" '.env = {CLAUDE_CODE_USE_BEDROCK: "0", ANTHROPIC_API_KEY: "", EDITOR: "vi"}'
eq "… but it is used if that is switched off there" "$(picked)" acct2
reset_world; usage acct1 90; usage acct3 90
jset "$(gj_of "$A2")" '.primaryApiKey = "sk-x"'
eq "account logged in with an API key is never picked" "$(picked)" acct1
reset_world; usage acct1 90; usage acct3 90
jset "$(gj_of "$A2")" '.oauthAccount.hasExtraUsageEnabled = true'
eq "account with paid extra usage on is never picked" "$(picked)" acct1
reset_world; usage acct1 90; usage acct3 90
rm "$A2/.credentials.json"
eq "account that is not logged in is never picked" "$(picked)" acct1
reset_world; usage acct1 90; usage acct3 90
jset "$(gj_of "$A2")" '.hasCompletedOnboarding = false'
eq "account that never finished its first start is never picked" "$(picked)" acct1
fi

# =====================================================================
if section "Status bar"; then
reset_world
r5=$(( $(date +%s) + 7200 ))
out=$(printf '{"session_id":"s","model":{"display_name":"Opus"},"context_window":{"used_percentage":41.2},"rate_limits":{"five_hour":{"used_percentage":37.4,"resets_at":%s},"seven_day":{"used_percentage":12,"resets_at":%s}}}' "$r5" $((r5 + 86400)) \
      | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/statusline.sh")
has "shows the account name" "$out" "acct2"
has "shows 5h left (100 - 37)" "$out" "63%"
has "shows the best other account" "$out" "next: acct1 100%"
eq "saves 5h used" "$(jq .five_hour.used "$STATE/usage/acct2.json")" 37
eq "saves the 5h reset time" "$(jq .five_hour.resets_at "$STATE/usage/acct2.json")" "$r5"
eq "saves weekly used" "$(jq .seven_day.used "$STATE/usage/acct2.json")" 12
iso=$(date -u -d "@$r5" +%Y-%m-%dT%H:%M:%SZ)
printf '{"rate_limits":{"five_hour":{"used_percentage":50,"resets_at":"%s"}}}' "$iso" | "$POOL/hooks/statusline.sh" >/dev/null
eq "reads ISO reset times (default folder → acct1)" "$(jq .five_hour.resets_at "$STATE/usage/acct1.json")" "$r5"
printf '{"rate_limits":{"five_hour":{"used_percentage":20,"resets_at":%s000}}}' "$r5" | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/statusline.sh" >/dev/null
eq "reads millisecond reset times" "$(jq .five_hour.resets_at "$STATE/usage/acct3.json")" "$r5"
out=$(printf '{"model":{"display_name":"Opus"}}' | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/statusline.sh")
has "works before any quota data arrives" "$out" "acct3"
fi

# =====================================================================
if section "Hooks outside claudefullpool (plain claude)"; then
reset_world
printf '{"error":"server_error","session_id":"s"}' | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/stop-failure.sh"
check "other errors are ignored" test ! -f "$STATE/limited/acct3"
printf '{"error":"rate_limit","session_id":"s","last_assistant_message":"You have hit your limit · resets 6:40pm (Asia/Bangkok)"}' \
  | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/stop-failure.sh"
check "a usage limit marks the account limited" test -f "$STATE/limited/acct3"
exp=$(date -d 'today 6:40pm' +%s); [ "$exp" -le "$(date +%s)" ] && exp=$((exp + 86400))
eq "the reset time is read from the message" "$(cut -d' ' -f1 "$STATE/limited/acct3")" "$exp"
check "no switch happens outside claudefullpool" no_handoff
printf '{"error":"rate_limit","session_id":"s","error_details":"limit reached, resets in 2h 15m"}' \
  | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop-failure.sh"
got=$(cut -d' ' -f1 "$STATE/limited/acct2"); want=$(( $(date +%s) + 8100 ))
check "'resets in 2h 15m' is understood" test "$got" -ge $((want - 5)) -a "$got" -le $((want + 5))
reset_world; usage acct2 30                    # the weekly quota is used up, but the numbers do not say so yet
for days in 3 -2; do                          # -2: the message has no year, so a day that is over means next year
  day=$(LC_ALL=C date -d "$days days" "+%b %-d"); year=$(date -d "$days days" +%Y); [ "$days" -gt 0 ] || year=$((year + 1))
  printf '{"error":"rate_limit","session_id":"s","last_assistant_message":"You have hit your weekly limit · resets %s, 11pm (Asia/Bangkok)"}' "$day" \
    | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop-failure.sh"
  eq "a weekly limit: the date in the message counts ($days days)" "$(cut -d' ' -f1 "$STATE/limited/acct2")" "$(LC_ALL=C date -d "$day $year 11pm" +%s)"
done
eq "a weekly reset across New Year" "$( . "$POOL/lib/common.sh"; parse_reset_text "weekly limit · resets Jan 2, 2027, 5:17pm (UTC)")" \
   "$(date -d '2027-01-02 17:17' +%s)"
reset_world; r5=$(( $(date +%s) + 25 )); usage acct1 100 25
printf '{"error":"rate_limit","session_id":"s","last_assistant_message":"You have hit your limit · resets %s"}' "$(LC_ALL=C date -d "@$r5" +%-I:%M%P)" | "$POOL/hooks/stop-failure.sh"
eq "a reset within this minute is not taken for tomorrow; the exact second counts" "$(cut -d' ' -f1 "$STATE/limited/acct1")" "$r5"
printf '{"error":"authentication_failed","session_id":"s","last_assistant_message":"Please run /login"}' | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop-failure.sh"
eq "a login that no longer works is remembered" "$(cut -d' ' -f2 "$STATE/limited/acct2")" login
has "… and status says how to fix it" "$(claudefullpool status)" "logged out — claudefullpool login 2"
printf '{"session_id":"s","stop_hook_active":false}' | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop.sh"
check "the early-switch hook does nothing outside claudefullpool" no_handoff
printf '{"error":"rate_limit","session_id":"s"}' \
  | CLAUDEFULLPOOL_RUN_ID=fake CLAUDEFULLPOOL_LAUNCHER_PID=$$ CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/stop-failure.sh"
check "safety: never stops a process whose launcher is not claudefullpool" no_handoff
fi

# =====================================================================
if section "Folder trust (no question may stop an automatic switch)"; then
reset_world
jset "$HOME/.claude.json" --arg w "$WORK" '.projects[$w] = {hasTrustDialogAccepted: true, hasClaudeMdExternalIncludesApproved: true, lastCost: 5}'
jset "$A2/.claude.json" '.projects["/other"] = {hasTrustDialogAccepted: true} | .keep = "me"'
seed() { ( . "$POOL/lib/common.sh"; load_accounts; seed_trust "$1" "$2" ); }
mkdir -p "$T/bin"; ln -sf "$(command -v sleep)" "$T/bin/claude"
CLAUDE_CONFIG_DIR="$A2" "$T/bin/claude" 30 & dummy=$!
sleep 0.2; mkdir "$A2/.claude.json.lock"; ( sleep 0.6; rmdir "$A2/.claude.json.lock" ) &
start=$(date +%s%N); seed acct2 "$WORK/sub/folder"; took=$(( ($(date +%s%N) - start) / 1000000 ))
kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
check "acct2 trusts the folder too, although Claude is open on it" jq -e --arg w "$WORK" '.projects[$w].hasTrustDialogAccepted and .projects[$w].hasClaudeMdExternalIncludesApproved' "$A2/.claude.json"
check "… it waited while Claude had the file locked" test "$took" -ge 400
check "… and released its own lock" test ! -e "$A2/.claude.json.lock"
eq "… the rest of the file is unchanged" "$(jq -c '[.keep, .projects["/other"].hasTrustDialogAccepted, .oauthAccount.emailAddress]' "$A2/.claude.json")" '["me",true,"two@example.com"]'
hasnt "… only the answers are copied" "$(jq -c --arg w "$WORK" '.projects[$w]' "$A2/.claude.json")" "lastCost"
before=$(stat -c %i "$A2/.claude.json"); seed acct2 "$WORK"
eq "nothing new: the file is not written again" "$(stat -c %i "$A2/.claude.json")" "$before"
seed acct3 "$T/never-trusted"
check "a folder you never trusted stays untrusted" jq -e '.projects == {}' "$A3/.claude.json"
mkdir "$A3/.claude.json.lock"; touch -d '1 minute ago' "$A3/.claude.json.lock"; seed acct3 "$WORK"
check "a lock left over from a crash does not block" jq -e --arg w "$WORK" '.projects[$w].hasTrustDialogAccepted' "$A3/.claude.json"
fi

# =====================================================================
if section "Full run: usage limit → the same conversation continues on the next account"; then
reset_world
jset "$HOME/.claude.json" --arg w "$WORK" '.projects[$w] = {hasTrustDialogAccepted: true}'
usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" "hello there") > "$T/out1" 2>&1
eq "claudefullpool finishes cleanly" "$?" 0
eq "Claude was started twice" "$(calls)" 2
has "1st start: acct1 (most quota)" "$(call 1)" "1|DEFAULT|"
has "1st start: yolo + your prompt" "$(call 1)" "--dangerously-skip-permissions hello there"
has "2nd start: moved to acct2 (next most quota)" "$(call 2)" "|$A2|"
has "2nd start: resumes the same conversation" "$(call 2)" "--resume sess-1"
has "2nd start: tells Claude to continue" "$(call 2)" "CONTINUE-NOW"
hasnt "2nd start: does not send your first prompt again" "$(call 2)" "hello there"
check "acct1 is marked limited" test -f "$STATE/limited/acct1"
check "acct2 now trusts the folder (copied from acct1)" jq -e --arg w "$WORK" '.projects[$w].hasTrustDialogAccepted == true' "$A2/.claude.json"
has "the event log shows the limit" "$(cat "$STATE/pool.log")" "LIMIT  acct1"
has "the screen explains the switch" "$(cat "$T/out1")" "acct1 reached its usage limit"
fi

# =====================================================================
if section "What was chosen in the window is kept"; then
kept() {                  # mode options… -> the options Claude gets on the next account
  reset_world; usage acct2 30; usage acct3 50; printf 'limit\nquit\n' > "$FAKE_DIR/plan"
  (cd "$WORK" && FAKE_MODE=$1 timeout 60 "$POOL/claudefullpool" "${@:2}" hi) > "$T/kept" 2>&1
  call 2 | cut -d'|' -f4 | sed 's/ --resume .*//'
}
eq "yolo mode" "$(kept bypassPermissions)" "--dangerously-skip-permissions --effort low"
eq "Claude does not ask about the other account" "$(cat "$FAKE_DIR/no-account-question")" 1
eq "plan mode: Claude must not go on in yolo mode" "$(kept plan)" "--allow-dangerously-skip-permissions --permission-mode plan --effort low"
eq "… also if yolo mode was an option of the user" "$(kept plan --dangerously-skip-permissions --model sonnet)" "--model sonnet --allow-dangerously-skip-permissions --permission-mode plan --effort low"
eq "the last choice counts, not the option at the start" "$(kept acceptEdits --permission-mode plan --effort high)" "--permission-mode plan --effort high --allow-dangerously-skip-permissions --permission-mode acceptEdits --effort low"
sed -i 's/^YOLO=1/YOLO=0/' "$CLAUDEFULLPOOL_CONF"
eq "with YOLO=0 there is no yolo mode at all" "$(kept default)" "--permission-mode default --effort low"
sed -i 's/^YOLO=0/YOLO=1/' "$CLAUDEFULLPOOL_CONF"
eq "a mode it does not know: as at the start" "$(kept something-new)" "--dangerously-skip-permissions --effort low"
fi

# =====================================================================
if section "Full run: at 95% the next message goes to another account"; then
export FAKE_MESSAGE=$'- a "list"\n  with $HOME, `date` and \'quotes\' | 100%'
reset_world
usage acct2 30; usage acct3 50
printf 'stop 96\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" hi) > "$T/out2" 2>&1
eq "claudefullpool finishes cleanly" "$?" 0
has "1st start: acct1 (most quota), whose use then climbs to 96%" "$(call 1)" "1|DEFAULT|"
has "2nd start: moved to acct2" "$(call 2)" "|$A2|"
has "2nd start: resumes the same conversation" "$(call 2)" "--resume sess-1"
eq "2nd start: with the message, exactly as it was typed" "$(cat "$FAKE_DIR/last-argument")" "$FAKE_MESSAGE"
hasnt "2nd start: no 'continue' message (the turn had finished)" "$(call 2)" "CONTINUE-NOW"
check "the first account did not take the message" test ! -e "$FAKE_DIR/answered-here"
check "acct1 is not marked limited" test ! -f "$STATE/limited/acct1"
stays() {                 # what plan options… — the message is answered where it was sent
  reset_world; usage acct2 60; usage acct3 70; echo "$2" > "$FAKE_DIR/plan"
  (cd "$WORK" && FAKE_WAIT=0 timeout 60 "$POOL/claudefullpool" "${@:3}" hi) > "$T/stays" 2>&1
  eq "it stays: $1" "$(calls) $(grep -c SWITCH "$STATE/pool.log") $(cat "$FAKE_DIR/prompt-hook")$(cat "$FAKE_DIR/answered-here")" "1 0 $FAKE_MESSAGE"
}
stays "at 94%" "stop 94"
stays "something runs in the background, which a restart would end" "stop 96 background"
stays "a new conversation (/clear), which can't be opened again yet" "stop 96 clear"
stays "manual" "stop 96" manual
stays "fix" "stop 96" fix acct1
FAKE_MESSAGE="what is this? [Image #1]"; stays "a message with a picture" "stop 96"
FAKE_MESSAGE="<task-notification>done</task-notification>"; stays "a message that is not from the user" "stop 96"
fi

# =====================================================================
if section "Quota limits (claudefullpool setlimitquota)"; then
limits() { printf '%s\n' "$@" > "$STATE/quota-limits"; }
state_of() { ( . "$POOL/lib/common.sh"; load_accounts; CLAUDEFULLPOOL_LIMITS=${LIMITS-1}; account_free_at "$1"
  if [ -z "$FREE_AT" ]; then echo ready; elif [ -n "$AT_LIMIT" ]; then echo "at the limit: $(limit_reached)"; else echo "used up"; fi ); }
reset_world; limits "acct1 5 6" "acct3 0 20"
usage acct1 94; eq "5H 5%: 6% left is still fine" "$(state_of acct1)" "ready"
usage acct1 95; eq "… 5% left: the account rests" "$(state_of acct1)" "at the limit: 5h 5% left"
usage acct1 95 -60; eq "… until its 5 hours are over" "$(state_of acct1)" "ready"
usage acct1 10 3600 93; eq "weekly 6%: 7% left is still fine" "$(state_of acct1)" "ready"
usage acct1 10 3600 94; eq "… 6% left: the account rests" "$(state_of acct1)" "at the limit: week 6% left"
usage acct1 97 3600 99; eq "both at once" "$(state_of acct1)" "at the limit: 5h 3% left, week 1% left"
usage acct1 100; eq "a finished quota is not called a limit of the user" "$(state_of acct1)" "used up"
usage acct1 99; eq "manual and fix: a limit does not count" "$(LIMITS='' state_of acct1)" "ready"
eq "… nor for the account the user asked for" "$(CLAUDEFULLPOOL_NO_LIMIT=acct1 state_of acct1)" "ready"
usage acct2 99; eq "0% is the normal way: used until the quota is finished" "$(state_of acct2)" "ready"
usage acct1 96
for line in "acct1 5" "acct1 x 6" "acct1 105 6" "acct1 -5 6" "acct10 5 6" $'\x01\xff' ""; do
  limits "$line"; eq "a damaged line is no limit: ${line@Q}" "$(state_of acct1)" "ready"
done
limits "acct1 08 09"; eq "08 is 8" "$(state_of acct1)" "at the limit: 5h 4% left"
limits "acct1 5 0"; usage acct2 97; usage acct3 98
eq "an account at its limit is not chosen, even if it has the most quota" "$(CLAUDEFULLPOOL_LIMITS=1 picked)" acct2

reset_world
has "setlimitquota 1 5 6" "$(claudefullpool setlimitquota 1 5 6)" "acct1 swaps when this much is left: 5h 5%, week 6%"
claudefullpool setlimitquota 2 7% 0% > /dev/null
eq "it is saved" "$(cat "$STATE/quota-limits")" $'acct1 5 6\nacct2 7 0'
out=$(claudefullpool setlimitquota list)
has "list: every account" "$(tr -s ' ' <<<"$out")" $'acct1 5H 5% weekly 6% one@example.com\n acct2 5H 7% weekly 0% two@example.com\n acct3 5H 0% weekly 0% three@example.com'
for words in list "2 7 0"; do
  claudefullpool setlimitquota $words > /dev/null 2>&1; eq "exit code 0, so that a script can go on: setlimitquota $words" "$?" 0
done
for words in "9 5 6" "1 5" "1 100 0" "1 5 6 7"; do
  out=$(claudefullpool setlimitquota $words 2>&1 < /dev/null); eq "refused: setlimitquota $words" "$? $(cat "$STATE/quota-limits" | wc -l)" "1 2"
done
out=$(claudefullpool 1,2 startwith 1 setlimitquota 2>&1 < /dev/null)
eq "the menu needs a terminal: starts nothing without one" "$? $(calls)" "1 0"
has "… and says how to do it" "$out" "setlimitquota 1 5 6"
for words in "manual setlimitquota" "setlimitquota manual" "fix 1 setlimitquota"; do has "refused: $words" "$(claudefullpool $words 2>&1)" "does not go with"; done
usage acct1 96
out=$(claudefullpool status | plain)
has "status: at the limit" "$out" "at your limit until"
has "status: shows the limits" "$out" "swap at 5h 7% left"
claudefullpool move 1 2 > /dev/null 2>&1
has "a limit stays with its account when numbers change" "$(claudefullpool setlimitquota list | tr -s ' ')" "acct2 5H 5% weekly 6% one@example.com"
claudefullpool logout 2 --yes > /dev/null 2>&1
eq "logout: its limit is forgotten" "$(cat "$STATE/quota-limits")" "acct2 7 0"
out=$(claudefullpool setlimitquota reset)
eq "setlimitquota reset" "$? $out" "0 All quota limits are back to 0%."
check "… nothing is left of them" test ! -e "$STATE/quota-limits"

working() {               # plan-lines limits… [-- options…] — a session that starts on acct1
  reset_world; usage acct2 30; usage acct3 50; printf "$1" > "$FAKE_DIR/plan"; shift
  while [ $# -gt 0 ] && [ "$1" != -- ]; do echo "$1" >> "$STATE/quota-limits"; shift; done; shift
  (cd "$WORK" && timeout 60 "$POOL/claudefullpool" "$@" hi) > "$T/out-work" 2>&1
}
working 'step 96\nquit\n' "acct1 5 0"
has "in the middle of the work: goes on on acct2" "$(call 2)" "|$A2|"
has "… the same conversation, and it is told to go on" "$(call 2)" "--resume sess-1 -- CONTINUE-NOW"
eq "… Claude ended its turn before it was closed" "$(jq -c '[.continue, .stopReason]' "$FAKE_DIR/step-hook")" '[false,"acct1 reached the limit you set (5h 4% left)."]'
has "… the window says why" "$(plain < "$T/out-work")" "acct1 reached the limit you set (5h 4% left)."
has "… and the log" "$(cat "$STATE/pool.log")" "SWITCH acct1 reached the limit you set (5h 4% left) — going on with acct2"
check "… acct1 is not marked as used up" test ! -f "$STATE/limited/acct1"
working 'step 10 95\nquit\n' "acct1 5 6"
has "the weekly limit in the middle of the work" "$(call 2)" "|$A2|"
export FAKE_WAIT=0
working 'step 94\nquit\n' "acct1 5 0"
eq "not yet at the limit: it stays" "$(calls) $(cat "$FAKE_DIR/step-hook")" "1 "
working 'step 99\nquit\n' "acct1 5 0" -- fix 1
eq "fix: it stays" "$(calls) $(cat "$FAKE_DIR/step-hook")" "1 "
has "… and says that the limits do not count" "$(plain < "$T/out-work")" 'Your quota limits (acct1 5h 5%) do not count here: "fix"'
FAKE_MESSAGE=next working 'stop 96\nquit\n' "acct1 3 0"
eq "the user has set 3%: the 95% rule does not count for this account" "$(calls) $(cat "$FAKE_DIR/answered-here")" "1 next"
FAKE_MESSAGE=next working 'stop 96\nquit\n' "acct1 0 3"
has "only a weekly limit: the 95% rule still counts" "$(call 2)" "|$A2|"
unset FAKE_WAIT
FAKE_MESSAGE=next working 'stop 96 background\nquit\n' "acct1 5 0"
has "the next message goes to acct2, also while a command runs" "$(call 2)" "|$A2|"
eq "… exactly this message" "$(cat "$FAKE_DIR/last-argument")" "next"
fi

# =====================================================================
if section "Commands that go on when the account is changed"; then
reset_world; mkdir -p "$STATE/runs" "$T/tasks"
printf '%s\n' "sleep 61 > '$T/tasks/a.output' & sleep 62 > '$T/other' & tail --pid=\$\$ -f /dev/null > '$T/tasks/b.output' & sleep 63 & wait" > "$T/parent.sh"
bash "$T/parent.sh" > /dev/null & parent=$!
sleep 0.5
lib() { ( . "$POOL/lib/common.sh"; load_accounts; "$@" ); }
found=$(lib running_commands "$parent")
eq "finds the commands of Claude: not its other programs, nor a tail that only waits" "$(wc -l <<<"$found") ${found##* }" "1 $T/tasks/a.output"
pid=${found%% *}
echo "$found" > "$STATE/runs/r1.commands"
eq "kept: process and output" "$(lib kept_commands r1)" "$pid $T/tasks/a.output"
note=$(lib commands_note r1)
has "the note for the next Claude: what runs" "$note" "process $pid: sleep 61"
has "… its output, how to wait and how to stop it" "$note" "output: $T/tasks/a.output"$'\n'"  to get a message when it ends, run this in the background: tail --pid=$pid -f /dev/null"$'\n'"  to stop it: pkill -s $pid"
echo "$pid 12345 $T/tasks/a.output" > "$STATE/runs/r2.commands"
eq "another process with the same number is not taken for it" "$(lib kept_commands r2)" ""
pkill -P "$parent"; wait "$parent" 2>/dev/null
eq "ended: no longer kept, no note" "$(lib kept_commands r1)$(lib commands_note r1)" ""

# Which permission mode does Claude have? Hooks tell it. A status bar with nothing new in it means: the user may have changed it.
export CLAUDEFULLPOOL_RUN_ID=r3
echo '{"session_id": "s-1"}' > "$STATE/runs/r3.json"
mkdir -p "$A1/sessions"
input() { printf '{"session_id":"%s","cwd":"/x","permission_mode":"%s",%s"hook_event_name":"x","tool_calls":[{"tool_input":{"permission_mode":"auto","agent_id":"x"}}]}' "$1" "$2" "$3"; }
bar() { lib watch_mode "$(printf '{"cost":{"total_duration_ms":%s},"prompt_id":"%s","effort":{"level":"%s"},"prompt_cache":{"requests":%s,"warm":%s},"rate_limits":{"five_hour":{"used_percentage":%s}}}' \
  "$RANDOM" "$RANDOM" "$2" "$1" "$([ $((RANDOM % 2)) = 0 ] && echo true || echo false)" "$RANDOM")" acct1; }
claude_is() { echo "{\"status\": \"$1\"}" > "$A1/sessions/.json"; }      # no Claude runs here, so its process number is empty
known() { echo "$(cat "$STATE/runs/r3.mode") $(wc -c < "$STATE/runs/r3.keys")"; }
lib save_mode "$(input s-1 plan)"
eq "a hook tells the mode" "$(known)" "plan 0"
lib save_mode "$(input s-1 acceptEdits '"agent_id":"a1",')"; eq "… not the one of a sub-agent" "$(known)" "plan 0"
lib save_mode "$(input s-2 acceptEdits)"; eq "… nor of another Claude inside this one" "$(known)" "plan 0"
claude_is busy; bar 1 high; bar 2 high; bar 3 high
eq "the status bar after every answer: nothing has changed" "$(known)" "plan 0"
bar 3 high; eq "… once more while a command runs: that is normal" "$(known)" "plan 1"
bar 3 high; eq "… and once more: a key was pressed" "$(known)" "plan 2"
lib save_mode "$(input s-1 manual)"; eq "the next step tells the mode again" "$(known)" "manual 0"
claude_is shell; bar 4 high; bar 4 low
eq "another effort is seen in the status bar" "$(known)" "manual 0"
bar 4 low; eq "Claude does nothing, and the status bar has nothing new: a key was pressed" "$(known)" "manual 2"
unset CLAUDEFULLPOOL_RUN_ID
fi

# =====================================================================
if section "Was a turn cut off?"; then
reset_world
sid=00000000-0000-4000-8000-000000000001
ends_with() {             # transcript-lines… -> yes | no
  mkdir -p "$A1/projects/x"
  printf '%s\n' '{"type":"user","message":{"content":"hi"}}' '{"type":"assistant","message":{"content":[{"type":"text","text":"done"}]}}' "$@" '{"type":"last-prompt","lastPrompt":"hi"}' > "$A1/projects/x/$sid.jsonl"
  ( . "$POOL/lib/common.sh"; cut_off "$sid" "$status" && echo yes || echo no )
}
tool='{"type":"assistant","message":{"content":[{"type":"text","text":"Let me look"},{"type":"tool_use","id":"t","name":"Bash","input":{}}]}}'
result='{"type":"user","message":{"content":[{"type":"tool_result","content":"ok"}]}}'
status=busy
eq "an answer: no" "$(ends_with)" no
eq "a message without an answer: yes" "$(ends_with '{"type":"user","message":{"content":"next"}}')" yes
eq "a picture without an answer: yes" "$(ends_with '{"type":"user","message":{"content":[{"type":"image","source":{}}]}}')" yes
eq "a tool that was running: yes" "$(ends_with "$tool")" yes
eq "a tool's result without an answer: yes" "$(ends_with "$tool" "$result")" yes
eq "stopped by the user: no" "$(ends_with "$tool" "$result" '{"type":"user","message":{"content":[{"type":"text","text":"[Request interrupted by user for tool use]"}]}}')" no
eq "a sub-agent's message does not count" "$(ends_with '{"type":"user","isSidechain":true,"message":{"content":"look for it"}}')" no
eq "'! claudefullpool switch' does not count" "$(ends_with '{"type":"user","message":{"content":"<bash-input>claudefullpool switch</bash-input>"}}' '{"type":"user","message":{"content":"<bash-stdout>Moving</bash-stdout>"}}')" no
eq "a command like /review: yes" "$(ends_with '{"type":"user","message":{"content":"<command-message>review</command-message>"}}' '{"type":"user","isMeta":true,"message":{"content":[{"type":"text","text":"Review it"}]}}')" yes
status=idle; eq "Claude says it is idle (Esc): no" "$(ends_with '{"type":"user","message":{"content":"next"}}')" no
status=; eq "an older Claude that says nothing: yes" "$(ends_with '{"type":"user","message":{"content":"next"}}')" yes
sid=00000000-0000-4000-8000-000000000009; eq "an unknown conversation: no" "$( . "$POOL/lib/common.sh"; cut_off "$sid" busy && echo yes || echo no )" no
fi

# =====================================================================
if section "Manual switch (claudefullpool switch)"; then
reset_world
usage acct2 30; usage acct3 50
printf 'wait\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool") > "$T/out3" 2>&1 &
launcher=$!
for _ in $(seq 1 200); do compgen -G "$STATE/runs/*.json" >/dev/null && break; sleep 0.1; done
claudefullpool switch > "$T/out3b" 2>&1
eq "'claudefullpool switch' accepted" "$?" 0
wait "$launcher"
eq "claudefullpool finishes cleanly" "$?" 0
has "1st start: acct1" "$(call 1)" "1|DEFAULT|"
has "2nd start: another account (acct2), not acct1 again" "$(call 2)" "|$A2|"
has "2nd start: resumes the same conversation" "$(call 2)" "--resume sess-1"
hasnt "2nd start: no 'continue' message" "$(call 2)" "CONTINUE-NOW"

switch_from() { reset_world; usage acct2 30; usage acct3 50; printf 'work %s\nquit\n' "$1" > "$FAKE_DIR/plan"
  (cd "$WORK" && timeout 60 "$POOL/claudefullpool") > "$T/out3w" 2>&1 & launcher=$!
  for _ in $(seq 1 200); do compgen -G "$STATE/runs/*.json" >/dev/null && break; sleep 0.1; done
  claudefullpool switch >/dev/null 2>&1; wait "$launcher"; }
switch_from busy
has "switch in the middle of a turn: the work continues by itself" "$(call 2)" "|$A2||--dangerously-skip-permissions --resume 00000000-0000-4000-8000-000000000001 -- CONTINUE-NOW"
switch_from idle
hasnt "switch after a message was taken back with Esc: it is not sent again" "$(call 2)" "CONTINUE-NOW"

reset_world; usage acct2 30; usage acct3 50
printf 'wait\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool") > "$T/out3c" 2>&1 & launcher=$!
for _ in $(seq 1 200); do compgen -G "$STATE/runs/*.json" >/dev/null && break; sleep 0.1; done
has "switch to the account in use: nothing to do" "$(claudefullpool switch 1 2>&1)" "already uses acct1"
has "switch to an account that does not exist: says how to log it in" "$(claudefullpool switch 8 2>&1)" "claudefullpool login 8"
has "switch 3: accepted" "$(claudefullpool switch 3 2>&1)" "from acct1 to acct3"
wait "$launcher"
has "… and Claude opens on acct3 (acct2 has more quota)" "$(call 2)" "2|$A3|"

reset_world; limit acct2 900; printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1,2 hi) > "$T/out3d" 2>&1 & launcher=$!
for _ in $(seq 1 200); do grep -q '"waiting": true' "$STATE"/runs/*.json 2>/dev/null && break; sleep 0.1; done
has "status shows a session that stands by" "$(claudefullpool status)" "standing by for quota"
has "switch while standing by: no other account in the group" "$(claudefullpool switch 2>&1)" "No other account has quota left"
has "switch 3 while standing by: accepted" "$(claudefullpool switch 3 2>&1)" "from acct1 to acct3"
wait "$launcher"
has "… and the work that was cut off continues there" "$(call 2)" "2|$A3||--dangerously-skip-permissions --resume sess-1 -- CONTINUE-NOW"
fi

# =====================================================================
if section "Stay on one account (claudefullpool fix)"; then
reset_world; usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" fix acct3 hi) > "$T/out9" 2>&1
eq "fix: finishes cleanly" "$?" 0
has "fix: starts on the chosen account" "$(call 1)" "1|$A3|"
has "fix: at its limit it switches automatically (default)" "$(call 2)" "2|DEFAULT|"
has "… same conversation, with the continue message" "$(call 2)" "--resume sess-1 -- CONTINUE-NOW"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf '\n' | timeout 60 "$POOL/claudefullpool" fix acct3 switchoff hi) > "$T/out10" 2>&1
eq "switchoff: finishes cleanly" "$?" 0
has "switchoff: asks before switching" "$(cat "$T/out10")" "acct3 is used up. What do you want to do?"
has "Enter = yes: continues on the best other account" "$(call 2)" "2|DEFAULT|"
has "… same conversation" "$(call 2)" "--resume sess-1"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'q\n' | timeout 60 "$POOL/claudefullpool" fix acct3 switchoff hi) > "$T/out11" 2>&1
eq "q = stop: Claude is not started again" "$(calls)" 1
has "… and it says how to continue later" "$(cat "$T/out11")" "claudefullpool fix acct3 manual resume sess-1"

reset_world; usage acct2 30; usage acct3 50
printf 'limitnow\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'w\n' | timeout 60 "$POOL/claudefullpool" fix acct3 switchoff hi) > "$T/out12" 2>&1
has "w = wait, then continue on the same account" "$(call 2)" "2|$A3|"
has "… same conversation, with the continue message" "$(call 2)" "--resume sess-1 -- CONTINUE-NOW"
out=$(printf '{}' | CLAUDEFULLPOOL_RUN_ID=x CLAUDEFULLPOOL_MODE='manual' CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/statusline.sh")
has "the status bar shows the mode" "$out" "(manual)"
fi

# =====================================================================
if section "Ask before switching (claudefullpool manual)"; then
manual_run() { reset_world; usage acct2 30; usage acct3 50; printf '%s\nquit\n' "$1" > "$FAKE_DIR/plan"; (cd "$WORK" && printf "$2" | timeout 60 "$POOL/claudefullpool" "${@:3}") > "$T/man" 2>&1; }
manual_run limit '\n' manual hi
out=$(cat "$T/man")
has "asks at the limit" "$out" "acct1 is used up. What do you want to do?"
has "offers 1. Switch" "$out" "1. Switch  Continue on acct2 (70% left)."
has "offers 2. Wait" "$out" "2. Wait    Stand by until acct1 resets"
has "offers 3. Stop" "$out" "3. Stop"
has "Enter = Switch: the same conversation continues on acct2" "$(call 2)" "2|$A2||--dangerously-skip-permissions --resume sess-1 -- CONTINUE-NOW"
manual_run limit '3\n' 1,2 manual hi
eq "3 = Stop: Claude is not started again" "$(calls)" 1
has "… and it says how to go on later" "$(cat "$T/man")" "claudefullpool 1,2 manual resume sess-1"
manual_run limitnow '2\n' manual 1,2 hi
has "2 = Wait: continues on the same account" "$(call 2)" "2|DEFAULT||--dangerously-skip-permissions --resume sess-1 -- CONTINUE-NOW"
manual_run limit 'x\n9\n1\n' manual hi
has "a wrong key asks again" "$(call 2)" "2|$A2|"
manual_run limitnow '1\n' 1 manual hi
hasnt "only one account: Switch is not offered" "$(cat "$T/man")" "Switch"
has "… and 1 is Wait" "$(cat "$T/man")" "1. Wait"
manual_run login '\n' manual hi
has "a login that no longer works: asks too" "$(cat "$T/man")" "acct1 is logged out. What do you want to do?"
fi

# =====================================================================
if section "Resume / continue"; then
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" resume) > /dev/null 2>&1
has "claudefullpool resume → Claude's list of conversations" "$(call 1)" "--dangerously-skip-permissions --resume"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" resume abc-123) > /dev/null 2>&1
has "claudefullpool resume <id> → that conversation" "$(call 1)" "--resume abc-123"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" 1,2 resume startwith 2 abc-123 --model sonnet) > /dev/null 2>&1
has "resume startwith keeps the ID and flags" "$(call 1)" "1|$A2||--dangerously-skip-permissions --resume abc-123 --model sonnet"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" continue) > /dev/null 2>&1
has "claudefullpool continue → the last conversation" "$(call 1)" "--continue"
reset_world; usage acct1 50; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" fix acct2 switchoff resume abc-123) > /dev/null 2>&1
has "fix … switchoff resume <id> works together" "$(call 1)" "1|$A2||--dangerously-skip-permissions --resume abc-123"
reset_world; usage acct2 30; usage acct3 50; printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" resume abc-123) > /dev/null 2>&1
has "after a limit, the open conversation continues" "$(call 2)" "--resume sess-1"
hasnt "… not the one you first asked for again" "$(call 2)" "abc-123"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
id=12345678-1234-4123-8123-123456789abc
mkdir -p "$A1/projects/p" "$T/elsewhere"; printf '{"type":"x"}\n{"cwd":"%s"}\n{"cwd":"/tmp"}\n' "$WORK" > "$A1/projects/p/$id.jsonl"
out=$(cd "$T/elsewhere" && timeout 30 "$POOL/claudefullpool" resume $id 2>&1)
has "resume <id> from another folder opens it in its own folder" "$out" "This conversation belongs to $(sed "s|^$HOME|~|" <<<"$WORK")"
has "… and Claude was asked for it" "$(tail -n1 "$FAKE_DIR/calls.log")" "--resume $id"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
out=$(cd "$WORK" && CLAUDECODE=1 "$POOL/claudefullpool" resume 2>&1)
has "inside Claude: resume is refused with a clear message" "$out" "normal terminal"
fi

# =====================================================================
if section "Account groups (claudefullpool 1,2)"; then
reset_world; usage acct1 50; usage acct2 30
eq "picker: only the group's accounts (acct3 has the most quota but is left out)" "$(CLAUDEFULLPOOL_ONLY='acct1 acct2' picked)" acct2

reset_world; usage acct1 50; usage acct2 30
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1,2 hi) > "$T/out13" 2>&1
eq "group: finishes cleanly" "$?" 0
has "group: starts on the best account in the group (acct2), not acct3" "$(call 1)" "1|$A2|"
has "group: at the limit it stays in the group (acct1), not acct3" "$(call 2)" "2|DEFAULT|"
has "the log shows the group" "$(cat "$STATE/pool.log")" "(auto · acct1+acct2)"

reset_world; usage acct1 50; usage acct2 30
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1,2 startwith 1 resume abc-123) > "$T/startwith" 2>&1
has "startwith: resumes on acct1 even though acct2 has more quota" "$(call 1)" "1|DEFAULT||--dangerously-skip-permissions --resume abc-123"
has "startwith: switches within the group after a limit" "$(call 2)" "2|$A2||--dangerously-skip-permissions --resume sess-1"
has "startwith keeps automatic switching" "$(cat "$STATE/pool.log")" "(auto · acct1+acct2)"

reset_world; limit acct1 2; limit acct2 2
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1,2) > "$T/out14" 2>&1
eq "whole group limited: waits instead of using acct3" "$(calls)" 1
hasnt "… then starts inside the group" "$(call 1)" "|$A3|"

reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" fix 2 hi) > /dev/null 2>&1
has "fix 2 means fix acct2" "$(call 1)" "1|$A2|"

out=$(cd "$WORK" && "$POOL/claudefullpool" 1,2 fix 3 2>&1); rc=$?
eq "fix outside the group is refused" "$rc" 1
has "… with a clear message" "$out" "acct3 is not one of the accounts 1,2"
out=$(cd "$WORK" && "$POOL/claudefullpool" 1,9 2>&1); rc=$?
eq "an unknown account in a group is refused" "$rc" 1
has "… with a clear message" "$out" "claudefullpool login 9"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'q\n' | timeout 60 "$POOL/claudefullpool" 2,3 fix 3 switchoff hi) > "$T/out15" 2>&1
has "'continue later' keeps the group and the mode" "$(cat "$T/out15")" "claudefullpool 2,3 fix 3 manual resume sess-1"

reset_world; usage acct1 90; limit acct3 900
printf 'limitnow\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1 hi) > "$T/out16" 2>&1
has "claudefullpool 1: starts acct1 although others have more" "$(call 1)" "1|DEFAULT|"
has "… and continues on acct1 after its limit" "$(call 2)" "2|DEFAULT||--dangerously-skip-permissions --resume sess-1 -- CONTINUE-NOW"
reset_world; limit acct1 8; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool" 1 hi) > "$T/out16" 2>&1
has "… or stands by first when it is used up" "$(cat "$T/out16")" "acct1 is used up. Standing by until about"
has "… and then starts" "$(call 1)" "1|DEFAULT|"
reset_world; rm "$A2/.credentials.json"; printf 'quit\n' > "$FAKE_DIR/plan"
out=$(cd "$WORK" && timeout 30 "$POOL/claudefullpool" 1,2 hi 2>&1)
has "a chosen account that is not logged in: says so" "$out" "acct2: not logged in — log it in with: claudefullpool login 2"
has "… and starts on the other one" "$(call 1)" "1|DEFAULT|"
out=$(cd "$WORK" && "$POOL/claudefullpool" 2 2>&1); rc=$?
eq "only a logged-out account: refused" "$rc" 1
has "… and says what to do" "$out" "Log in with:  claudefullpool login 2"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" "fix the login page") > /dev/null 2>&1
has "a prompt is still a prompt" "$(call 1)" "--dangerously-skip-permissions fix the login page"
fi

# =====================================================================
if section "Changing an account's login (claudefullpool login)"; then
reset_world; usage acct2 30; limit acct2 900
mkdir -p "$T/bin"; ln -sf "$(command -v sleep)" "$T/bin/claude"
CLAUDE_CONFIG_DIR="$A2" "$T/bin/claude" 30 & dummy=$!
sleep 0.3
out=$(tty_run "$POOL/claudefullpool" login 2 2>&1); rc=$?
kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
eq "refused while that account has a Claude window open" "$rc" 1
has "… and says to close it first" "$out" "Close them first"
check "… and the old login is untouched" jq -e '.oauthAccount.emailAddress == "two@example.com"' "$A2/.claude.json"
out=$(FAKE_LOGIN_EMAIL=new2@example.com tty_run "$POOL/claudefullpool" login 2 --email new2@example.com 2>&1 | plain)
has "shows the old login" "$out" "Now: two@example.com"
has "shows the new login" "$out" "logged in as new2@example.com"
has "… and that it is ready" "$out" "acct2 is ready."
eq "logs out the old login, then logs in (passing --email on)" "$(tr '\n' ';' < "$FAKE_DIR/auth.log")" "auth logout;auth login --claudeai --email new2@example.com;"
check "the old login's quota numbers are cleared" test ! -f "$STATE/usage/acct2.json"
check "the old login's limit is cleared" test ! -f "$STATE/limited/acct2"
out=$(FAKE_LOGIN_EMAIL=one@example.com tty_run "$POOL/claudefullpool" login 2 2>&1 | plain)
has "warns when the new login is the same as another account" "$out" "acct1 has the same login"

out=$(FAKE_LOGIN_EMAIL=four@example.com tty_run "$POOL/claudefullpool" login 4 2>&1 | plain)
has "login 4 makes account 4" "$out" "acct4 is ready."
has "… in accounts.conf" "$(cat "$CLAUDEFULLPOOL_ACCOUNTS")" "acct4     ~/.claude-account4"
check "… with the status bar, hooks and yolo mode" jq -e '.skipDangerousModePermissionPrompt and .statusLine and .hooks.StopFailure' "$HOME/.claude-account4/settings.json"
check "… without Claude's first-time screens" jq -e '.hasCompletedOnboarding' "$HOME/.claude-account4/.claude.json"
check "… sharing the conversations" test -L "$HOME/.claude-account4/projects"
eq "… and Claude is not opened for it" "$(calls)" 0
has "a login refused by Claude is cleared by logging in again" "$(mkdir -p "$STATE/limited"; echo "9999999999 login" > "$STATE/limited/acct2"; FAKE_LOGIN_EMAIL=one@example.com tty_run "$POOL/claudefullpool" login 2 > /dev/null 2>&1; ls "$STATE/limited" | wc -l)" 0
has "cancelled login: says so" "$(FAKE_LOGIN_EMAIL=fail tty_run "$POOL/claudefullpool" login 2 2>&1)" "did not finish"
has "login without a number reuses the cancelled slot" "$(tty_run "$POOL/claudefullpool" login 2>&1 | plain)" "acct2 is logged in as new@example.com"
sed -i '/acct4/d' "$CLAUDEFULLPOOL_ACCOUNTS"
fi

# =====================================================================
if section "Account numbers, quota history and logout"; then
reset_world; usage acct1 75; usage acct2 15; limit acct3 600
make_account "$HOME/.claude-work" work@example.com
echo "work ~/.claude-work" >> "$CLAUDEFULLPOOL_ACCOUNTS"
cp "$CLAUDEFULLPOOL_ACCOUNTS" "$T/before"
out=$(claudefullpool move 3 1)
has "new number for the moved account" "$out" "acct1      three@example.com"
has "a custom name stays the same" "$out" "work       work@example.com"
has "the limit follows the profile" "$(claudefullpool status | grep 'acct1 ')" "used up"
has "… and the usage follows it too" "$(claudefullpool status | grep 'acct2 ')" "25%"
claudefullpool reset 2 >/dev/null 2>&1
check "reset uses the new number" test ! -f "$STATE/usage/acct1.json"
check "other numbers are untouched" test -f "$STATE/usage/acct2.json"
out=$(CLAUDEFULLPOOL_CLAUDE_BIN=/bin/false claudefullpool logout 1 --yes 2>&1)
has "does not claim a failed logout succeeded" "$out" "Logout did not finish"
has "no renumbering after failure" "$(claudefullpool accounts list)" "acct1      three@example.com"
check "still limited after failure" test -f "$STATE/limited/acct3"
out=$(claudefullpool logout 1 --yes)
has "numbers close up" "$out" "acct1      one@example.com"
check "only the selected profile signed out" test ! -e "$A3/.credentials.json"
check "its old limit was cleared" test ! -e "$STATE/limited/acct3"
check "custom settings are preserved" cmp "$T/before" "$CLAUDEFULLPOOL_ACCOUNTS"
has "named account can log out too" "$(claudefullpool logout work --yes)" "Logged out work"
has "an invalid move does nothing" "$(claudefullpool move 1 up 2>&1)" "No numbers changed"
has "login without a number fills the free slot" "$(tty_run "$POOL/claudefullpool" login 2>&1 | plain)" "acct3 is logged in"
check "a new login is in the right folder" test -f "$A3/.credentials.json"
fi

# =====================================================================
if section "A new PC"; then
rm -rf "$STATE" "$FAKE_DIR" "$HOME"; mkdir -p "$HOME" "$FAKE_DIR"; mv "$CLAUDEFULLPOOL_ACCOUNTS" "$T/accounts.keep"
out=$(cd "$WORK" && "$POOL/claudefullpool" 2>&1); rc=$?
eq "nothing set up: refused" "$rc" 1
has "… and says what to do first" "$out" "No account is logged in yet. Log in with:  claudefullpool login 1"
out=$(FAKE_LOGIN_EMAIL=one@example.com tty_run "$POOL/claudefullpool" login 1 2>&1 | plain)
has "login 1 sets everything up" "$out" "acct1 is ready."
check "… the claudefullpool command" test -L "$HOME/.local/bin/claudefullpool"
check "… yolo mode" jq -e '.skipDangerousModePermissionPrompt' "$HOME/.claude/settings.json"
has "… and doctor is happy" "$(claudefullpool doctor 2>&1)" "All good"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool" hello) > /dev/null 2>&1
has "claudefullpool starts" "$(tail -n1 "$FAKE_DIR/calls.log")" "|DEFAULT||--dangerously-skip-permissions hello"
mv "$T/accounts.keep" "$CLAUDEFULLPOOL_ACCOUNTS"
fi

# =====================================================================
if section "Every account limited → wait for the first reset, then start"; then
reset_world
limit acct1 8; limit acct2 8; limit acct3 8
read -r reset _ < "$STATE/limited/acct1"
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudefullpool") > "$T/out4" 2>&1
rc=$?; end=$(date +%s)
eq "claudefullpool finishes cleanly" "$rc" 0
eq "Claude started once" "$(calls)" 1
check "it waited for the reset" test "$end" -ge "$reset"
has "the event log shows the wait" "$(cat "$STATE/pool.log")" "WAIT"
fi

# =====================================================================
if section "Safety"; then
reset_world
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && ANTHROPIC_API_KEY=sk-test timeout 30 "$POOL/claudefullpool") > "$T/out5" 2>&1
hasnt "Claude never sees ANTHROPIC_API_KEY" "$(cat "$FAKE_DIR/calls.log")" "HAS_API_KEY"
has "you are told it was ignored" "$(cat "$T/out5")" "Ignoring ANTHROPIC_API_KEY"
reset_world
rm "$A1/.credentials.json" "$A2/.credentials.json" "$A3/.credentials.json"
(cd "$WORK" && timeout 30 "$POOL/claudefullpool") > "$T/out6" 2>&1
eq "no usable account → exits with an error" "$?" 1
eq "… and Claude is not started" "$(calls)" 0
reset_world
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && CLAUDECODE=1 timeout 30 "$POOL/claudefullpool") > "$T/out8" 2>&1
eq "inside Claude: starting claudefullpool is refused" "$?" 1
eq "… and Claude is not started" "$(calls)" 0
has "… with a clear message" "$(cat "$T/out8")" "normal terminal"
(cd "$WORK" && CLAUDECODE=1 timeout 30 "$POOL/claudefullpool" -p hi) > /dev/null 2>&1
eq "inside Claude: print mode (-p) is still allowed" "$(calls)" 1
out=$(CLAUDECODE=1 "$POOL/claudefullpool" switch 2>&1); rc=$?
eq "switch in a window claudefullpool did not start is refused" "$rc" 1
has "… and tells you what to do" "$out" "claudefullpool continue"
check "… and nothing is moved" no_handoff
out=$(CLAUDECODE=1 "$POOL/claudefullpool" add acct9 2>&1); rc=$?
eq "inside Claude: 'add' is refused (it needs a login screen)" "$rc" 1
hasnt "… and no account was created" "$(cat "$CLAUDEFULLPOOL_ACCOUNTS")" "acct9"
r=$( . "$POOL/claudefullpool"; filter_args -c --model opus "do x" --add-dir a b --resume 123 -p; printf '%s,' "${KEEP[@]}")
eq "resume keeps your options, drops the old prompt/session" "$r" "--model,opus,--add-dir,a,b,-p,"
fi

# =====================================================================
if section "Setup / doctor / uninstall"; then
reset_world
mkdir -p "$A1/projects/p1" "$A2/projects/p1" "$A2/file-history/s9"
echo one > "$A1/projects/p1/s0.jsonl"; echo two > "$A2/projects/p1/s1.jsonl"
jset "$A1/settings.json" '.hooks.PreToolUse = [{matcher: "Bash", hooks: [{type: "command", command: "my-own-hook"}]}]'
claudefullpool setup > "$T/out7" 2>&1
check "acct2 projects/ is now a link to the shared folder" test -L "$A2/projects"
check "acct2 file-history/ is now a link too" test -L "$A2/file-history"
check "acct2's conversation was merged into the shared folder" test -f "$A1/projects/p1/s1.jsonl"
check "acct1's conversation is still there" test -f "$A1/projects/p1/s0.jsonl"
check "acct3 (empty) is linked too" test -L "$A3/projects"
check "acct2's old folder is kept as a backup" compgen -G "$STATE/backups/acct2-projects-*"
eq "hooks installed" "$(jq -c '.hooks | keys, (map(length) | add)' "$A2/settings.json" | tr '\n' ' ')" '["PostToolBatch","SessionStart","Stop","StopFailure","SubagentStop","UserPromptSubmit"] 6 '
has "status bar installed" "$(jq -r .statusLine.command "$A2/settings.json")" "hooks/statusline.sh"
hook=$(jq -r '.hooks.PostToolBatch[0].hooks[0].command' "$A2/settings.json")
eq "the hook for every step runs" "$(sh -c "$hook" < /dev/null 2>&1; echo "code $?")" "code 0"
eq "… and is silent in an older version, which does not have it" "$(sh -c "${hook//tool-batch/not-there}" < /dev/null 2>&1; echo "code $?")" "code 0"
eq "your own hooks are kept" "$(jq -r '.hooks.PreToolUse[0].hooks[0].command' "$A1/settings.json")" "my-own-hook"
check "the claudefullpool command is linked" test -L "$HOME/.local/bin/claudefullpool"
claudefullpool setup > /dev/null 2>&1
eq "running setup again does not duplicate hooks" "$(jq '.hooks | map(length) | add' "$A2/settings.json")" 6
jset "$A1/settings.json" 'del(.hooks.UserPromptSubmit)'
out=$(cd "$WORK" && claudefullpool hi 2>&1)
eq "a hook that is new in an update: added at the next start, for every account" "$(jq '.hooks.UserPromptSubmit | length' "$A1/settings.json") $([[ "$out" == *"missing"* ]] && echo warned)" "1 "
jset "$A1/settings.json" '.statusLine.command = "my-own" | del(.hooks.UserPromptSubmit)'
out=$(cd "$WORK" && claudefullpool hi 2>&1)
eq "… but with a status bar of the user's own: left alone, with a warning" "$(jq -r .statusLine.command "$A1/settings.json") $([[ "$out" == *"run: claudefullpool setup"* ]] && echo warned)" "my-own warned"
claudefullpool setup >/dev/null 2>&1
out=$(claudefullpool doctor 2>&1)
has "doctor checks the API-key rule" "$out" "no API key"
has "doctor checks paid extra usage" "$out" "paid extra usage is off"
has "doctor is happy" "$out" "All good"
jset "$(gj_of "$A3")" '.oauthAccount.emailAddress = "two@example.com"'
has "doctor catches two accounts with the same login" "$(claudefullpool doctor 2>&1)" "same Claude login as acct2"
has "status lists the accounts" "$(claudefullpool status 2>&1)" "acct3"
old="$T/old/claudepool-folder"; mkdir -p "$old/hooks" "$old/state/usage" "$old/state/runs"
printf '# old words\nacct1 ~/.claude\n' > "$old/accounts.conf"; echo 'SWITCH_AT=88' > "$old/pool.conf"; echo '{}' > "$old/state/usage/acct1.json"; : > "$old/claudepool"
ln -sfn "$old/claudepool" "$HOME/.local/bin/claudepool"
jset "$A1/settings.json" --arg h "$old/hooks" '.hooks.Stop += [{hooks: [{type: "command", command: ("\"" + $h + "/stop.sh\"")}]}]'
mkdir -p "$T/new"; take() { CLAUDEFULLPOOL_STATE="$T/new/state" CLAUDEFULLPOOL_ACCOUNTS="$T/new/accounts.conf" CLAUDEFULLPOOL_CONF="$T/new/pool.conf" claudefullpool setup 2>&1; }
( exec -a bash bash -c 'sleep 20; :' "$old/claudepool" ) & dummy=$!
bash -c 'exec -a "$1" sleep 20' _ "$old/claudepool" & dummy2=$!
sleep 0.2
has "an older claudepool with an open window: setup asks to close it first" "$(take)" "1 claudepool window(s) are still open"
kill "$dummy" "$dummy2" 2>/dev/null; wait "$dummy" "$dummy2" 2>/dev/null
has "then it takes over the older claudepool" "$(take)" "Took over the accounts and settings"
eq "… its accounts" "$(grep -v '^#' "$T/new/accounts.conf")" "acct1 ~/.claude"
eq "… its settings" "$(cat "$T/new/pool.conf")" "SWITCH_AT=88"
check "… its quota numbers" test -f "$T/new/state/usage/acct1.json"
eq "… its hooks are replaced, not doubled" "$(jq '[.hooks.Stop[].hooks[]] | length' "$A1/settings.json")" 1
eq "… and the old command name starts the new program" "$(readlink "$HOME/.local/bin/claudepool")" "$POOL/claudefullpool"
claudefullpool uninstall > /dev/null 2>&1
hasnt "uninstall removes our hooks + status bar" "$(cat "$A1/settings.json" "$A2/settings.json" "$A3/settings.json")" "$POOL"
eq "… but keeps your own hooks" "$(jq -r '.hooks.PreToolUse[0].hooks[0].command' "$A1/settings.json")" "my-own-hook"
check "… and removes the command" test ! -e "$HOME/.local/bin/claudefullpool"
fi

# =====================================================================
if section "Automatic update (from a local stand-in for GitHub)"; then
reset_world
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --file "$T/gitconfig" user.name t; git config --file "$T/gitconfig" user.email t@example.com
UP="$T/upstream" CL="$T/clone"
mkdir -p "$UP/claudefullpool"
cp -r "$POOL/../common" "$POOL/../update.sh" "$UP/"
cp -r "$POOL/claudefullpool" "$POOL/lib" "$POOL/hooks" "$POOL/pool.conf.example" "$UP/claudefullpool/"
printf 'state/\naccounts.conf\npool.conf\n' > "$UP/.gitignore"
git -C "$UP" init -q; git -C "$UP" symbolic-ref HEAD refs/heads/main
release() { sed -i "s/^cmd_help() {.*/cmd_help() { echo \"$1\"/" "$UP/claudefullpool/claudefullpool"; git -C "$UP" add -A; git -C "$UP" commit -qm "$1"; }
start()   { (cd "$WORK" && env -u POOL_NO_UPDATE timeout 30 "$CL/claudefullpool/claudefullpool" "$@" 2>&1 < /dev/null); }
version() { start help | head -n1; }
release version-1
git clone -q "$UP" "$CL"
echo "# mine" > "$CL/claudefullpool/accounts.conf"; echo "# mine" > "$CL/claudefullpool/pool.conf"
out=$(start -p hello)
hasnt "already the latest: says nothing" "$out" "[update]"
eq "… and starts Claude" "$(calls)" 1
release version-2
out=$(start -p "two words")
has "a new version is installed at start" "$out" "Updated to the latest version"
eq "… and is the one in use" "$(version)" version-2
eq "… and Claude starts once" "$(calls)" 2
has "… with your options unchanged" "$(call 2)" "two words"
eq "… and your own accounts.conf / pool.conf are kept" "$(cat "$CL/claudefullpool/accounts.conf" "$CL/claudefullpool/pool.conf" | tr '\n' ' ')" "# mine # mine "
release version-3
has "'claudefullpool update' updates now" "$(start update)" "Updated to the latest version"
has "… and says when there is nothing new" "$(start update)" "Already the latest"
release version-4
echo "# my edit" >> "$CL/claudefullpool/claudefullpool"
out=$(start -p hello)
has "edited program files are not overwritten" "$out" "NOT installed"
eq "… and Claude still starts" "$(calls)" 3
git -C "$CL" checkout -q -- .
mv "$UP" "$UP.off"
out=$(start -p hello)
has "GitHub not reachable: says so" "$out" "Could not reach GitHub"
eq "… and Claude still starts" "$(calls)" 4
mv "$UP.off" "$UP"

replace_history() { git -C "$UP" checkout -q --orphan fresh; release "$1"; git -C "$UP" branch -qD main; git -C "$UP" branch -m main; }
replace_history version-5
has "the history on GitHub was replaced: still updates" "$(start update)" "Updated to the latest version"
eq "… to the new version" "$(version)" version-5
eq "… and your own files are kept" "$(cat "$CL/claudefullpool/accounts.conf")" "# mine"
replace_history version-6
echo "# my edit" >> "$CL/claudefullpool/claudefullpool"
has "… but not over an edited file" "$(start update)" "NOT installed"
eq "… which stays as it is" "$(tail -n1 "$CL/claudefullpool/claudefullpool")" "# my edit"
git -C "$CL" checkout -q -- .
has "… and it goes on when the edit is gone" "$(start update)" "Updated to the latest version"
git -C "$CL" commit -q --allow-empty -m "my own commit"
replace_history version-7
has "… nor over a commit made on this PC" "$(start update)" "NOT installed"
eq "… which stays as it is" "$(git -C "$CL" log -1 --format=%s)" "my own commit"
git -C "$CL" reset -q --hard origin/main

release version-8
for i in 1 2 3 4; do start update > "$T/same$i" & done; wait
eq "four windows at the same moment: all are fine" "$(cat "$T"/same? | grep -cE 'Updated to the latest|Already the latest')" 4
hasnt "… without a warning" "$(cat "$T"/same?)" "[update] A"
eq "… and the new version is there" "$(version)" version-8
fi

# =====================================================================
if section "A new version: asks before starting"; then
reset_world
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --file "$T/gitconfig" user.name t; git config --file "$T/gitconfig" user.email t@example.com
UP="$T/upstream" CL="$T/clone"
mkdir -p "$UP/claudefullpool"
cp -r "$POOL/../common" "$POOL/../update.sh" "$POOL/../codexfullpool" "$UP/"
cp -r "$POOL/claudefullpool" "$POOL/lib" "$POOL/hooks" "$POOL/pool.conf.example" "$UP/claudefullpool/"
printf 'state/\naccounts.conf\npool.conf\n__pycache__/\n' > "$UP/.gitignore"
git -C "$UP" init -q; git -C "$UP" symbolic-ref HEAD refs/heads/main
release() { echo "$1" > "$UP/VERSION"; git -C "$UP" add -A; git -C "$UP" commit -qm "$1"; }
version() { cat "$CL/VERSION"; }
answer()  {               # what the user types, tool, words… — in a real terminal
  (cd "$WORK" && printf "$1" | env -u POOL_NO_UPDATE timeout 40 script -qec "$CL/$2/$2 ${*:3}" /dev/null) 2>&1 | plain
}
question="Do you want to update before starting? [Y/n]"
release version-1; git clone -q "$UP" "$CL"
hasnt "nothing new: no question" "$(answer '' claudefullpool hello)" "$question"
release version-2
out=$(answer 'n\n' claudefullpool hello)
has "a new version: asks" "$out" "$question"
has "… and says what is new" "$out" "  - version-2"
eq "n: the installed version stays, and Claude starts" "$(version) $(calls)" "version-1 2"
out=$(answer 'what\ny\n' claudefullpool "'two words'")
eq "the next start asks again, and once more after an answer it does not know" "$(grep -oF "$question" <<<"$out" | wc -l)" 2
has "y: updates" "$out" "Updated to the latest version"
eq "… and Claude starts once, on the new version" "$(version) $(calls)" "version-2 3"
has "… with the words that were typed" "$(call 3)" "--dangerously-skip-permissions two words"
for i in 3 4 5 6 7 8 9; do release "version-$i"; done
out=$(answer '\n' claudefullpool hello)
has "Enter means yes" "$out" "Updated to the latest version"
eq "… of a long list only the newest five are shown" "$(grep -c '^  - version-' <<<"$out") $(grep -o 'and 2 more' <<<"$out")" "5 and 2 more"
release version-10
out=$(answer '' claudefullpool hello)
eq "the end of the input counts as no" "$(version) $(calls)" "version-9 5"
out=$(answer 'n\n' claudefullpool -p hello)
hasnt "with -p nobody is there to answer: no question" "$out" "$question"
eq "… and it is up to date" "$(version)" version-10
release version-11
hasnt "status does not ask" "$(answer '' claudefullpool status)" "$question"
hasnt "'claudefullpool update' does not ask" "$(answer '' claudefullpool update)" "$question"
eq "… it updates" "$(version)" version-11
release version-12; echo "# my edit" >> "$CL/VERSION"
out=$(answer '' claudefullpool hello)
hasnt "a changed file is in the way: no question that leads nowhere" "$out" "$question"
has "… it says so" "$out" "NOT installed"
git -C "$CL" checkout -q -- .
out=$(answer 'n\n' codexfullpool 7)
has "codexfullpool asks too" "$out" "$question"
eq "… n: the installed version stays" "$(version)" version-11
has "… and it goes on" "$out" "codexfullpool"
out=$(answer 'y\n' codexfullpool 7)
eq "… y: updates" "$(version) $(grep -c 'Updated to the latest' <<<"$out")" "version-12 1"
release version-13
( answer '' claudefullpool update > /dev/null ) & answer 'y\n' claudefullpool hello > "$T/both"; wait
eq "another window updates in the meantime: fine too" "$(version)" version-13
fi

# =====================================================================
if section "The old name: the install line moves an installed claudepool to claudefullpool"; then
OLD=69dae90               # the version that was published under the old name
if git -C "$POOL/.." cat-file -e "$OLD" 2>/dev/null; then
  reset_world
  export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
  git config --file "$T/gitconfig" user.name t; git config --file "$T/gitconfig" user.email t@example.com
  unset CLAUDEFULLPOOL_HOME CLAUDEFULLPOOL_STATE CLAUDEFULLPOOL_ACCOUNTS CLAUDEFULLPOOL_CONF CLAUDEFULLPOOL_CLAUDE_BIN POOL_NO_UPDATE
  UP="$T/upstream" CL="$T/clone"
  mkdir -p "$UP" "$HOME/.local/bin"; ln -s "$HERE/fake-claude" "$HOME/.local/bin/claude"
  git -C "$UP" init -q; git -C "$UP" symbolic-ref HEAD refs/heads/main
  git -C "$POOL/.." archive "$OLD" | tar -x -C "$UP"
  git -C "$UP" add -A; git -C "$UP" commit -qm old; git clone -q "$UP" "$CL"
  "$CL/claudepool/claudepool" setup > /dev/null 2>&1
  has "before: the old version is installed" "$(jq -r '.hooks.Stop[].hooks[].command' "$A2/settings.json")" "$CL/claudepool/hooks/stop.sh"
  sed -i 's/^SWITCH_AT=.*/SWITCH_AT=77/' "$CL/claudepool/pool.conf"; echo '{"five_hour":{"used":12}}' > "$CL/claudepool/state/usage/acct2.json"
  (cd "$UP" && git rm -rq . && cp -r "$POOL/../common" "$POOL/../codexfullpool" "$POOL/../update.sh" "$POOL/../install.sh" "$POOL/../.gitignore" . && mkdir claudefullpool \
    && cp -r "$POOL/claudefullpool" "$POOL/lib" "$POOL/hooks" "$POOL/pool.conf.example" claudefullpool/ && git add -A && git commit -qm "new name")
  (cd "$WORK" && timeout 60 claudepool "two words" > /dev/null 2>&1 < /dev/null)
  eq "after the update the old name does not start any more" "$(calls)" 0
  out=$(env SHELL=/bin/bash POOL_REPO="$UP" bash -s claude < "$POOL/../install.sh" 2>&1); rc=$?
  eq "the install line repairs it" "$rc" 0
  eq "… in the same folder" "$(readlink "$HOME/.local/bin/claudefullpool")" "$CL/claudefullpool/claudefullpool"
  has "… the accounts moved along" "$(cat "$CL/claudefullpool/accounts.conf")" "acct3"
  has "… the changed setting too" "$(cat "$CL/claudefullpool/pool.conf")" "SWITCH_AT=77"
  check "… and the quota numbers" test -f "$CL/claudefullpool/state/usage/acct2.json"
  eq "… no hook of the old folder is left" "$(cat "$A1/settings.json" "$A2/settings.json" "$A3/settings.json" | grep -c 'claudepool/hooks')" 0
  eq "… the new ones are there once" "$(jq '[.hooks[][].hooks[]] | length' "$A2/settings.json")" 6
  out=$(cd "$WORK" && timeout 60 claudepool again 2>&1 < /dev/null)
  eq "the old name works again" "$(calls)" 1
  out=$(cd "$WORK" && timeout 60 claudefullpool again 2>&1 < /dev/null)
  eq "the new name works" "$(calls)" 2
  has "doctor is happy" "$("$HOME/.local/bin/claudefullpool" doctor 2>&1)" "All good"
else
  echo "  skipped: this clone does not have the old version $OLD"
fi
fi

# =====================================================================
if section "install.sh (programs are there already; from a local stand-in for GitHub)"; then
rm -rf "$HOME" "$STATE"; mkdir -p "$HOME" "$T/bin" "$FAKE_DIR"
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --file "$T/gitconfig" user.name t; git config --file "$T/gitconfig" user.email t@example.com
unset CLAUDEFULLPOOL_HOME CLAUDEFULLPOOL_STATE CLAUDEFULLPOOL_ACCOUNTS CLAUDEFULLPOOL_CONF CLAUDEFULLPOOL_CLAUDE_BIN POOL_NO_UPDATE
ln -s "$HERE/fake-claude" "$T/bin/claude"; printf '#!/bin/sh\necho codex-cli 0.180.0\n' > "$T/bin/codex"; chmod +x "$T/bin/codex"
UP="$T/upstream"; mkdir "$UP"; git -C "$UP" init -q; git -C "$UP" symbolic-ref HEAD refs/heads/main
(cd "$POOL/.." && cp -r common codexfullpool update.sh install.sh .gitignore "$UP/" && mkdir "$UP/claudefullpool" \
  && cp -r claudefullpool/claudefullpool claudefullpool/lib claudefullpool/hooks claudefullpool/pool.conf.example "$UP/claudefullpool/")
git -C "$UP" add -A; git -C "$UP" commit -qm one
piped() { env SHELL=/bin/bash POOL_REPO="$UP" PATH="$T/bin:/usr/bin:/bin" bash -s -- "$@" < "$POOL/../install.sh" 2>&1; }     # as "curl … | bash" does it
dir="$HOME/.local/share/ai-cli-pool"
out=$(piped); rc=$?
eq "installs" "$rc" 0
check "… the tools from GitHub" test -x "$dir/update.sh"
eq "… the command claudefullpool" "$(readlink "$HOME/.local/bin/claudefullpool")" "$dir/claudefullpool/claudefullpool"
eq "… the command codexfullpool" "$(readlink "$HOME/.local/bin/codexfullpool")" "$dir/codexfullpool/codexfullpool"
check "… with yolo mode on" jq -e '.skipDangerousModePermissionPrompt' "$HOME/.claude/settings.json"
has "… checked at the end" "$out" "✓ yolo mode: full permission, no questions"
has "… says how to log in" "$out" "codexfullpool login"
has "… and to open a new terminal" "$out" "Open a new terminal first"
eq "… which then finds the commands" "$(env -i HOME="$HOME" PATH=/usr/bin:/bin bash -c '. ~/.bashrc; command -v claudefullpool')" "$HOME/.local/bin/claudefullpool"
sum=$(md5sum "$HOME/.bashrc" "$HOME/.claude/settings.json"); out=$(piped); rc=$?
eq "a second time: fine too" "$rc" 0
eq "… and nothing is added twice" "$(md5sum "$HOME/.bashrc" "$HOME/.claude/settings.json")" "$sum"
rm "$HOME/.local/bin/codexfullpool" "$HOME/.local/bin/claudefullpool"; out=$(piped codex)
check "only codexfullpool: installs it" test -L "$HOME/.local/bin/codexfullpool"
ln -s "$dir/codexfullpool/bin/codexfull1" "$HOME/.local/bin/codexfull1"; ln -s /bin/true "$HOME/.local/bin/codexfull2"
env PATH="$T/bin:/usr/bin:/bin" "$dir/codexfullpool/install.sh" > /dev/null 2>&1
eq "… the first version's installer still works and removes only links that lead nowhere" "$(cd "$HOME/.local/bin" && echo codexfull*)" "codexfull2 codexfullpool"
check "… and not the other one" test ! -e "$HOME/.local/bin/claudefullpool"
mv "$dir" "$T/my-clone"; ln -sfn "$T/my-clone/codexfullpool/codexfullpool" "$HOME/.local/bin/codexfullpool"
has "a clone in another place is used where it is" "$(piped)" "the tools are in $T/my-clone"
check "… and not cloned again" test ! -e "$dir"
has "started from a clone: uses that clone" "$(cd / && env PATH="$T/bin:/usr/bin:/bin" "$T/my-clone/install.sh" claude 2>&1)" "the tools are in $T/my-clone"
git -C "$UP" switch -qc develop
echo "2.3.4" > "$UP/common/VERSION"
git -C "$UP" add common/VERSION; git -C "$UP" commit -qm preview
out=$(piped); rc=$?
eq "install uses stable even when the remote default changes" "$rc $(git -C "$T/my-clone" branch --show-current)" "0 main"
out=$(piped --develop); rc=$?
eq "manual development install" "$rc $(git -C "$T/my-clone" branch --show-current)" "0 develop"
has "version reports develop" "$("$HOME/.local/bin/codexfullpool" version)" "2.3.4 (develop)"
echo "2.3.5" > "$UP/common/VERSION"; git -C "$UP" commit -qam preview2
eq "development build skips automatic updates" "$("$T/my-clone/update.sh" start 2>&1) $(cat "$T/my-clone/common/VERSION")" " 2.3.4"
has "update explains manual installs" "$("$HOME/.local/bin/claudefullpool" update 2>&1)" "--develop"
out=$(piped --develop); rc=$?
eq "manual reinstall updates development" "$rc $(cat "$T/my-clone/common/VERSION")" "0 2.3.5"
out=$(piped --stable); rc=$?
eq "back to stable" "$rc $(git -C "$T/my-clone" branch --show-current)" "0 main"
git -C "$UP" switch -q main
eq "a download that breaks off does nothing" "$(head -c -20 "$POOL/../install.sh" | env PATH="$T/bin:/usr/bin:/bin" bash 2>/dev/null | wc -c)" 0
out=$(piped both); rc=$?
eq "an unknown option is refused" "$rc" 1
fi
