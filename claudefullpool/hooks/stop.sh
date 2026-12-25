#!/usr/bin/env bash
# Stop hook: a turn finished normally. Leave a note for prompt.sh: with the next message, the conversation may
# move to another account. Not if Claude has something running in the background or planned for later (the note
# stays empty then), because closing Claude would end that.
. "$(dirname "$(readlink -f "$0")")/../lib/common.sh"

input=$(cat)
hook_seen Stop
[ -n "$CLAUDEFULLPOOL_EARLY" ] || exit 0
find_claude_pid >/dev/null || exit 0           # a claude started inside a claudefullpool session is not ours
mkdir -p "$STATE_DIR/runs"
jq -r 'select((.background_tasks // []) + (.session_crons // []) == []) | .session_id // empty' <<<"$input" \
  > "$STATE_DIR/runs/$CLAUDEFULLPOOL_RUN_ID.done" 2>/dev/null
exit 0
