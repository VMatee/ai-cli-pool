#!/usr/bin/env bash
# Gets the latest version of these tools from GitHub.
# claudepool and codexfullpool run this every time they start.
#   Exit code:  0 = already the latest,  10 = updated,  1 = could not update (reason on stderr)
# It never overwrites changes you made to the files: it says so and keeps your version.

ROOT=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
note() { printf '[update] %s\n' "$*" >&2; }
g()    { git -C "$ROOT" "$@"; }

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_TERMINAL_PROMPT=0
command -v git >/dev/null || { note "git is not installed, so this copy can't update itself."; exit 1; }
[ -e "$ROOT/.git" ] || { note "$ROOT is not a git clone, so it can't update itself. See the README to install it."; exit 1; }
branch=$(g symbolic-ref --quiet --short HEAD)
[ "$branch" = main ] || { note "Not on the main branch (${branch:-no branch}), so not updating."; exit 1; }

limit=()                  # don't hang on a bad network ('timeout' does not exist on every Mac)
command -v timeout >/dev/null && limit=(timeout 15)
if ! "${limit[@]}" git -C "$ROOT" -c http.lowSpeedLimit=1 -c http.lowSpeedTime=10 \
     fetch --quiet origin +refs/heads/main:refs/remotes/origin/main 2>/dev/null; then
  note "Could not reach GitHub. Using the installed version ($(g rev-parse --short HEAD))."
  exit 1
fi

old=$(g rev-parse HEAD)
g merge-base --is-ancestor origin/main HEAD && exit 0

if ! g merge --quiet --ff-only origin/main >/dev/null 2>&1; then
  sleep 1                 # another window may be updating at the same moment
  if ! g merge-base --is-ancestor origin/main HEAD; then
    note "A new version exists, but files in $ROOT were changed on this PC, so it was NOT installed."
    note "See the changes:  git -C $ROOT status"
    exit 1
  fi
fi

note "Updated to the latest version: $(g log -1 --format='%h %s')"
if [ -x "$HOME/.local/share/codexfullpool-venv/bin/python" ] && ! g diff --quiet "$old" HEAD -- codexfullpool/install.sh; then
  note "The codexfullpool installer changed. Run it again:  $ROOT/codexfullpool/install.sh"
fi
exit 10
