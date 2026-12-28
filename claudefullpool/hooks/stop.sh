#!/usr/bin/env bash
# Stop hook: a turn finished normally. Leave a note for prompt.sh: with the next message, the conversation may
# move to another account. The note has the conversation in
#   line 1  if Claude has nothing running in the background and nothing planned for later
#   line 2  if there are at most commands and monitors: a sub-agent would be stopped in the middle of its work
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen Stop
save_mode "$input"
[ -n "$CLAUDEFULLPOOL_EARLY" ] || exit 0
find_claude_pid >/dev/null || exit 0           # a claude started inside a claudefullpool session is not ours
mkdir -p "$STATE_DIR/runs"
jq -r '(.session_id // "") as $conversation | (.background_tasks // []) as $tasks
  | (if $tasks + (.session_crons // []) == [] then $conversation else "" end),
    (if all($tasks[]; .type == "shell" or .type == "monitor") then $conversation else "" end)' <<<"$input" \
  > "$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.done" 2>/dev/null
exit 0
