#!/usr/bin/env bash
# Offline tests for claudepool: fake accounts in a temporary HOME and a fake Claude.
# No network, your real accounts are not touched, no quota is used.
#   Run:  tests/run-tests.sh
HERE=$(cd "$(dirname "$0")" && pwd)
POOL=$(dirname "$HERE")
T=$(realpath "$(mktemp -d)")
trap 'rm -rf "$T"' EXIT

export HOME="$T/home" FAKE_DIR="$T/fake"
export CLAUDEPOOL_HOME="$POOL" CLAUDEPOOL_STATE="$T/state" CLAUDEPOOL_ACCOUNTS="$T/accounts.conf"
export CLAUDEPOOL_CONF="$T/pool.conf" CLAUDEPOOL_CLAUDE_BIN="$HERE/fake-claude"
export POOL_NO_UPDATE=1
unset CLAUDE_CONFIG_DIR CLAUDEPOOL_ONLY CLAUDEPOOL_MODE POOL_UPDATED CLAUDEPOOL_RUN_ID CLAUDEPOOL_LAUNCHER_PID CLAUDEPOOL_ACCOUNT CLAUDEPOOL_PRINT_MODE \
      CLAUDE_PID CLAUDE_CODE_SESSION_ID ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN CLAUDECODE
STATE=$CLAUDEPOOL_STATE
mkdir -p "$HOME" "$FAKE_DIR" "$T/work"
WORK="$T/work"

PASS=0 FAIL=0
ok()      { PASS=$((PASS + 1)); printf '  \e[32mPASS\e[0m %s\n' "$1"; }
bad()     { FAIL=$((FAIL + 1)); printf '  \e[31mFAIL\e[0m %s\n' "$1"; [ -n "$2" ] && printf '         %s\n' "$2"; return 0; }
check()   { local d=$1; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi; }
eq()      { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected [$3], got [$2]"; fi; }
has()     { if [[ "$2" == *"$3"* ]]; then ok "$1"; else bad "$1" "[$3] not found in: $2"; fi; }
hasnt()   { if [[ "$2" != *"$3"* ]]; then ok "$1"; else bad "$1" "[$3] should not be in: $2"; fi; }
section() { printf '\n\e[1m%s\e[0m\n' "$1"; }

cat > "$CLAUDEPOOL_CONF" <<'EOF'
SWITCH_AT=95
YOLO=1
SWITCH_COUNTDOWN=0
WAIT_POLL=1
RESET_MARGIN=0
SHARED_HOME="~/.claude"
SHARED_DIRS="projects file-history"
CONTINUE_PROMPT="CONTINUE-NOW"
EOF
cat > "$CLAUDEPOOL_ACCOUNTS" <<'EOF'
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
claudepool()  { "$POOL/claudepool" "$@"; }
no_handoff() { [ -z "$(ls -A "$STATE/handoff" 2>/dev/null)" ]; }

# =====================================================================
section "Choosing an account (most 5-hour quota left)"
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

# =====================================================================
section "No-API rule"
reset_world; usage acct1 90; usage acct3 90
jset "$A2/settings.json" '.apiKeyHelper = "echo key"'
eq "account with an API key helper is never picked" "$(picked)" acct1
reset_world; usage acct1 90; usage acct3 90
jset "$A2/settings.json" '.env.ANTHROPIC_API_KEY = "sk-x"'
eq "account with an API key in settings env is never picked" "$(picked)" acct1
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

# =====================================================================
section "Status bar"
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

# =====================================================================
section "Hooks outside claudepool (plain claudefull)"
reset_world
printf '{"error":"server_error","session_id":"s"}' | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/stop-failure.sh"
check "other errors are ignored" test ! -f "$STATE/limited/acct3"
printf '{"error":"rate_limit","session_id":"s","last_assistant_message":"You have hit your limit · resets 6:40pm (Asia/Bangkok)"}' \
  | CLAUDE_CONFIG_DIR="$A3" "$POOL/hooks/stop-failure.sh"
check "a usage limit marks the account limited" test -f "$STATE/limited/acct3"
exp=$(date -d 'today 6:40pm' +%s); [ "$exp" -le "$(date +%s)" ] && exp=$((exp + 86400))
eq "the reset time is read from the message" "$(cut -d' ' -f1 "$STATE/limited/acct3")" "$exp"
check "no switch happens outside claudepool" no_handoff
printf '{"error":"rate_limit","session_id":"s","error_details":"limit reached, resets in 2h 15m"}' \
  | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop-failure.sh"
got=$(cut -d' ' -f1 "$STATE/limited/acct2"); want=$(( $(date +%s) + 8100 ))
check "'resets in 2h 15m' is understood" test "$got" -ge $((want - 5)) -a "$got" -le $((want + 5))
printf '{"session_id":"s","stop_hook_active":false}' | CLAUDE_CONFIG_DIR="$A2" "$POOL/hooks/stop.sh"
check "the early-switch hook does nothing outside claudepool" no_handoff
printf '{"error":"rate_limit","session_id":"s"}' \
  | CLAUDEPOOL_RUN_ID=fake CLAUDEPOOL_LAUNCHER_PID=$$ CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/stop-failure.sh"
check "safety: never stops a process whose launcher is not claudepool" no_handoff

# =====================================================================
section "Full run: usage limit → the same conversation continues on the next account"
reset_world
jset "$HOME/.claude.json" --arg w "$WORK" '.projects[$w] = {hasTrustDialogAccepted: true}'
usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" "hello there") > "$T/out1" 2>&1
eq "claudepool finishes cleanly" "$?" 0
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
has "the screen explains the switch" "$(cat "$T/out1")" "acct1 hit its usage limit"

# =====================================================================
section "Full run: early switch at 95% (between turns)"
reset_world
usage acct2 30; usage acct3 50
printf 'stop\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" hi) > "$T/out2" 2>&1
eq "claudepool finishes cleanly" "$?" 0
has "1st start: acct1 (most quota), whose use then climbs to 96%" "$(call 1)" "1|DEFAULT|"
has "2nd start: moved to acct2" "$(call 2)" "|$A2|"
has "2nd start: resumes the same conversation" "$(call 2)" "--resume sess-1"
hasnt "2nd start: no 'continue' message (the turn had finished)" "$(call 2)" "CONTINUE-NOW"
check "acct1 is not marked limited" test ! -f "$STATE/limited/acct1"
reset_world
usage acct1 50
printf '{"session_id":"s","stop_hook_active":false}' \
  | CLAUDEPOOL_RUN_ID=t-1 CLAUDEPOOL_LAUNCHER_PID=999999 CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/stop.sh"
check "below 95%: no early switch" no_handoff

# =====================================================================
section "Manual switch (claudepool switch)"
reset_world
usage acct2 30; usage acct3 50
printf 'wait\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool") > "$T/out3" 2>&1 &
launcher=$!
for _ in $(seq 1 50); do compgen -G "$STATE/runs/*.json" >/dev/null && break; sleep 0.1; done
claudepool switch > "$T/out3b" 2>&1
eq "'claudepool switch' accepted" "$?" 0
wait "$launcher"
eq "claudepool finishes cleanly" "$?" 0
has "1st start: acct1" "$(call 1)" "1|DEFAULT|"
has "2nd start: another account (acct2), not acct1 again" "$(call 2)" "|$A2|"
has "2nd start: resumes the same conversation" "$(call 2)" "--resume sess-1"
hasnt "2nd start: no 'continue' message" "$(call 2)" "CONTINUE-NOW"

# =====================================================================
section "Stay on one account (claudepool fix)"
reset_world; usage acct1 96; usage acct2 30
printf '{"session_id":"s","stop_hook_active":false}' \
  | CLAUDEPOOL_RUN_ID=t-2 CLAUDEPOOL_LAUNCHER_PID=999999 CLAUDEPOOL_MODE=fixed CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/stop.sh"
hasnt "fix: no early switch, even at 96%" "$(cat "$STATE/pool.log" 2>/dev/null)" "SWITCH"
printf '{"session_id":"s","stop_hook_active":false}' \
  | CLAUDEPOOL_RUN_ID=t-2 CLAUDEPOOL_LAUNCHER_PID=999999 CLAUDEPOOL_MODE=auto CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/stop.sh"
has "(normal mode would switch early here)" "$(cat "$STATE/pool.log" 2>/dev/null)" "SWITCH"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" fix acct3 hi) > "$T/out9" 2>&1
eq "fix: finishes cleanly" "$?" 0
has "fix: starts on the chosen account" "$(call 1)" "1|$A3|"
has "fix: at its limit it switches automatically (default)" "$(call 2)" "2|DEFAULT|"
has "… same conversation, with the continue message" "$(call 2)" "--resume sess-1 CONTINUE-NOW"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf '\n' | timeout 60 "$POOL/claudepool" fix acct3 switchoff hi) > "$T/out10" 2>&1
eq "switchoff: finishes cleanly" "$?" 0
has "switchoff: asks before switching" "$(cat "$T/out10")" "Switch this conversation to another account?"
has "Enter = yes: continues on the best other account" "$(call 2)" "2|DEFAULT|"
has "… same conversation" "$(call 2)" "--resume sess-1"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'q\n' | timeout 60 "$POOL/claudepool" fix acct3 switchoff hi) > "$T/out11" 2>&1
eq "q = stop: Claude is not started again" "$(calls)" 1
has "… and it says how to continue later" "$(cat "$T/out11")" "claudepool fix acct3 switchoff resume sess-1"

reset_world; usage acct2 30; usage acct3 50
printf 'limitnow\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'w\n' | timeout 60 "$POOL/claudepool" fix acct3 switchoff hi) > "$T/out12" 2>&1
has "w = wait, then continue on the same account" "$(call 2)" "2|$A3|"
has "… same conversation, with the continue message" "$(call 2)" "--resume sess-1 CONTINUE-NOW"
out=$(printf '{}' | CLAUDEPOOL_RUN_ID=x CLAUDEPOOL_MODE='fixed, ask' CLAUDE_CONFIG_DIR="$A1" "$POOL/hooks/statusline.sh")
has "the status bar shows the mode" "$out" "(fixed, ask)"

# =====================================================================
section "Resume / continue"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudepool" resume) > /dev/null 2>&1
has "claudepool resume → Claude's list of conversations" "$(call 1)" "--dangerously-skip-permissions --resume"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudepool" resume abc-123) > /dev/null 2>&1
has "claudepool resume <id> → that conversation" "$(call 1)" "--resume abc-123"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudepool" continue) > /dev/null 2>&1
has "claudepool continue → the last conversation" "$(call 1)" "--continue"
reset_world; usage acct1 50; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudepool" fix acct2 switchoff resume abc-123) > /dev/null 2>&1
has "fix … switchoff resume <id> works together" "$(call 1)" "1|$A2||--dangerously-skip-permissions --resume abc-123"
reset_world; usage acct2 30; usage acct3 50; printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" resume abc-123) > /dev/null 2>&1
has "after a limit, the open conversation continues" "$(call 2)" "--resume sess-1"
hasnt "… not the one you first asked for again" "$(call 2)" "abc-123"
reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
out=$(cd "$WORK" && CLAUDECODE=1 "$POOL/claudepool" resume 2>&1)
has "inside Claude: resume is refused with a clear message" "$out" "normal terminal"

# =====================================================================
section "Account groups (claudepool 1,2)"
reset_world; usage acct1 50; usage acct2 30
eq "picker: only the group's accounts (acct3 has the most quota but is left out)" "$(CLAUDEPOOL_ONLY='acct1 acct2' picked)" acct2

reset_world; usage acct1 50; usage acct2 30
printf 'limit\nquit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" 1,2 hi) > "$T/out13" 2>&1
eq "group: finishes cleanly" "$?" 0
has "group: starts on the best account in the group (acct2), not acct3" "$(call 1)" "1|$A2|"
has "group: at the limit it stays in the group (acct1), not acct3" "$(call 2)" "2|DEFAULT|"
has "the log shows the group" "$(cat "$STATE/pool.log")" "(auto · acct1+acct2)"

reset_world; limit acct1 2; limit acct2 2
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 60 "$POOL/claudepool" 1,2) > "$T/out14" 2>&1
eq "whole group limited: waits instead of using acct3" "$(calls)" 1
hasnt "… then starts inside the group" "$(call 1)" "|$A3|"

reset_world; printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && timeout 30 "$POOL/claudepool" fix 2 hi) > /dev/null 2>&1
has "fix 2 means fix acct2" "$(call 1)" "1|$A2|"

out=$(cd "$WORK" && "$POOL/claudepool" 1,2 fix 3 2>&1); rc=$?
eq "fix outside the group is refused" "$rc" 1
has "… with a clear message" "$out" "not in the account group"
out=$(cd "$WORK" && "$POOL/claudepool" 1,9 2>&1); rc=$?
eq "an unknown account in a group is refused" "$rc" 1
has "… with a clear message" "$out" "Unknown account '9'"

reset_world; usage acct2 30; usage acct3 50
printf 'limit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && printf 'q\n' | timeout 60 "$POOL/claudepool" 2,3 fix 3 switchoff hi) > "$T/out15" 2>&1
has "'continue later' keeps the group and the mode" "$(cat "$T/out15")" "claudepool 2,3 fix acct3 switchoff resume sess-1"

# =====================================================================
section "Changing an account's login (claudepool login)"
tty_run() { script -qec "$*" /dev/null; }          # login needs a real terminal
plain()   { sed 's/\x1b\[[0-9;]*m//g; s/\r//g'; }   # drop colours and carriage returns
reset_world; usage acct2 30; limit acct2 900
mkdir -p "$T/bin"; ln -sf "$(command -v sleep)" "$T/bin/claude"
CLAUDE_CONFIG_DIR="$A2" "$T/bin/claude" 30 & dummy=$!
sleep 0.3
out=$(tty_run "$POOL/claudepool" login 2 2>&1); rc=$?
kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
eq "refused while that account has a Claude window open" "$rc" 1
has "… and says to close it first" "$out" "Close them first"
check "… and the old login is untouched" jq -e '.oauthAccount.emailAddress == "two@example.com"' "$A2/.claude.json"
out=$(FAKE_LOGIN_EMAIL=new2@example.com tty_run "$POOL/claudepool" login 2 --email new2@example.com 2>&1 | plain)
has "shows the old login" "$out" "Now: two@example.com"
has "shows the new login" "$out" "logged in as: new2@example.com"
eq "logs out the old login, then logs in (passing --email on)" "$(tr '\n' ';' < "$FAKE_DIR/auth.log")" "auth logout;auth login --claudeai --email new2@example.com;"
check "the old login's quota numbers are cleared" test ! -f "$STATE/usage/acct2.json"
check "the old login's limit is cleared" test ! -f "$STATE/limited/acct2"
out=$(FAKE_LOGIN_EMAIL=one@example.com tty_run "$POOL/claudepool" login 2 2>&1 | plain)
has "warns when the new login is the same as another account" "$out" "acct1 uses the same Claude login"

# =====================================================================
section "Every account limited → wait for the first reset, then start"
reset_world
limit acct1 2; limit acct2 2; limit acct3 2
printf 'quit\n' > "$FAKE_DIR/plan"
start=$(date +%s)
(cd "$WORK" && timeout 60 "$POOL/claudepool") > "$T/out4" 2>&1
rc=$?; end=$(date +%s)
eq "claudepool finishes cleanly" "$rc" 0
eq "Claude started once" "$(calls)" 1
check "it waited for the reset" test $((end - start)) -ge 2
has "the event log shows the wait" "$(cat "$STATE/pool.log")" "WAIT"

# =====================================================================
section "Safety"
reset_world
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && ANTHROPIC_API_KEY=sk-test timeout 30 "$POOL/claudepool") > "$T/out5" 2>&1
hasnt "Claude never sees ANTHROPIC_API_KEY" "$(cat "$FAKE_DIR/calls.log")" "HAS_API_KEY"
has "you are told it was ignored" "$(cat "$T/out5")" "Ignoring ANTHROPIC_API_KEY"
reset_world
rm "$A1/.credentials.json" "$A2/.credentials.json" "$A3/.credentials.json"
(cd "$WORK" && timeout 30 "$POOL/claudepool") > "$T/out6" 2>&1
eq "no usable account → exits with an error" "$?" 1
eq "… and Claude is not started" "$(calls)" 0
reset_world
printf 'quit\n' > "$FAKE_DIR/plan"
(cd "$WORK" && CLAUDECODE=1 timeout 30 "$POOL/claudepool") > "$T/out8" 2>&1
eq "inside Claude: starting claudepool is refused" "$?" 1
eq "… and Claude is not started" "$(calls)" 0
has "… with a clear message" "$(cat "$T/out8")" "normal terminal"
(cd "$WORK" && CLAUDECODE=1 timeout 30 "$POOL/claudepool" -p hi) > /dev/null 2>&1
eq "inside Claude: print mode (-p) is still allowed" "$(calls)" 1
out=$(CLAUDECODE=1 "$POOL/claudepool" switch 2>&1); rc=$?
eq "switch in a window claudepool did not start is refused" "$rc" 1
has "… and tells you what to do" "$out" "claudepool -c"
check "… and nothing is moved" no_handoff
out=$(CLAUDECODE=1 "$POOL/claudepool" add acct9 2>&1); rc=$?
eq "inside Claude: 'add' is refused (it needs a login screen)" "$rc" 1
hasnt "… and no account was created" "$(cat "$CLAUDEPOOL_ACCOUNTS")" "acct9"
r=$( . "$POOL/claudepool"; filter_args -c --model opus "do x" --add-dir a b --resume 123 -p; printf '%s,' "${KEEP[@]}")
eq "resume keeps your options, drops the old prompt/session" "$r" "--model,opus,--add-dir,a,b,-p,"

# =====================================================================
section "Setup / doctor / uninstall"
reset_world
mkdir -p "$A1/projects/p1" "$A2/projects/p1" "$A2/file-history/s9"
echo one > "$A1/projects/p1/s0.jsonl"; echo two > "$A2/projects/p1/s1.jsonl"
jset "$A1/settings.json" '.hooks.PreToolUse = [{matcher: "Bash", hooks: [{type: "command", command: "my-own-hook"}]}]'
claudepool setup > "$T/out7" 2>&1
check "acct2 projects/ is now a link to the shared folder" test -L "$A2/projects"
check "acct2 file-history/ is now a link too" test -L "$A2/file-history"
check "acct2's conversation was merged into the shared folder" test -f "$A1/projects/p1/s1.jsonl"
check "acct1's conversation is still there" test -f "$A1/projects/p1/s0.jsonl"
check "acct3 (empty) is linked too" test -L "$A3/projects"
check "acct2's old folder is kept as a backup" compgen -G "$STATE/backups/acct2-projects-*"
eq "hooks installed (Stop, StopFailure, SessionStart)" "$(jq '[.hooks.Stop[], .hooks.StopFailure[], .hooks.SessionStart[]] | length' "$A2/settings.json")" 3
has "status bar installed" "$(jq -r .statusLine.command "$A2/settings.json")" "hooks/statusline.sh"
eq "your own hooks are kept" "$(jq -r '.hooks.PreToolUse[0].hooks[0].command' "$A1/settings.json")" "my-own-hook"
check "the claudepool command is linked" test -L "$HOME/.local/bin/claudepool"
claudepool setup > /dev/null 2>&1
eq "running setup again does not duplicate hooks" "$(jq '[.hooks.Stop[], .hooks.StopFailure[], .hooks.SessionStart[]] | length' "$A2/settings.json")" 3
out=$(claudepool doctor 2>&1)
has "doctor checks the API-key rule" "$out" "no API key"
has "doctor checks paid extra usage" "$out" "paid extra usage is off"
has "doctor is happy" "$out" "All good"
jset "$(gj_of "$A3")" '.oauthAccount.emailAddress = "two@example.com"'
has "doctor catches two accounts with the same login" "$(claudepool doctor 2>&1)" "same Claude login as acct2"
has "status lists the accounts" "$(claudepool status 2>&1)" "acct3"
claudepool uninstall > /dev/null 2>&1
eq "uninstall removes our hooks + status bar" "$(jq '((.hooks.Stop // []) + (.hooks.StopFailure // []) | length) + (if .statusLine then 1 else 0 end)' "$A2/settings.json")" 0
eq "… but keeps your own hooks" "$(jq -r '.hooks.PreToolUse[0].hooks[0].command' "$A1/settings.json")" "my-own-hook"
check "… and removes the command" test ! -e "$HOME/.local/bin/claudepool"

# =====================================================================
section "Automatic update (from a local stand-in for GitHub)"
reset_world
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --file "$T/gitconfig" user.name t; git config --file "$T/gitconfig" user.email t@example.com
UP="$T/upstream" CL="$T/clone"
mkdir -p "$UP/claudepool"
cp "$POOL/../update.sh" "$UP/"
cp -r "$POOL/claudepool" "$POOL/lib" "$POOL/hooks" "$POOL/pool.conf.example" "$UP/claudepool/"
printf 'state/\naccounts.conf\npool.conf\n' > "$UP/.gitignore"
git -C "$UP" init -q; git -C "$UP" symbolic-ref HEAD refs/heads/main
release() { sed -i "s/^cmd_help() {.*/cmd_help() { echo \"$1\"/" "$UP/claudepool/claudepool"; git -C "$UP" add -A; git -C "$UP" commit -qm "$1"; }
start()   { (cd "$WORK" && env -u POOL_NO_UPDATE -u CLAUDECODE CLAUDEPOOL_HOME="$CL/claudepool" timeout 30 "$CL/claudepool/claudepool" "$@" 2>&1 < /dev/null); }
version() { start help | head -n1; }
release version-1
git clone -q "$UP" "$CL"
echo "# mine" > "$CL/claudepool/accounts.conf"; echo "# mine" > "$CL/claudepool/pool.conf"
out=$(start -p hello)
hasnt "already the latest: says nothing" "$out" "[update]"
eq "… and starts Claude" "$(calls)" 1
release version-2
out=$(start -p "two words")
has "a new version is installed at start" "$out" "Updated to the latest version"
eq "… and is the one in use" "$(version)" version-2
eq "… and Claude starts once" "$(calls)" 2
has "… with your options unchanged" "$(call 2)" "two words"
eq "… and your own accounts.conf / pool.conf are kept" "$(cat "$CL/claudepool/accounts.conf" "$CL/claudepool/pool.conf" | tr '\n' ' ')" "# mine # mine "
release version-3
has "'claudepool update' updates now" "$(start update)" "Updated to the latest version"
has "… and says when there is nothing new" "$(start update)" "already the latest"
release version-4
echo "# my edit" >> "$CL/claudepool/claudepool"
out=$(start -p hello)
has "edited program files are not overwritten" "$out" "NOT installed"
eq "… and Claude still starts" "$(calls)" 3
git -C "$CL" checkout -q -- .
mv "$UP" "$UP.off"
out=$(start -p hello)
has "GitHub not reachable: says so" "$out" "Could not reach GitHub"
eq "… and Claude still starts" "$(calls)" 4

printf '\n\e[1m%d passed, %d failed\e[0m\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
