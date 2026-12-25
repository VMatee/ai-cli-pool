#!/usr/bin/env bash
# Gets the latest version of claudefullpool and codexfullpool from GitHub. Both run this at every start.
#   Exit code:  0 = already the latest,  10 = updated,  1 = could not update (reason on stderr)
# It never overwrites changes you made to the files: it says so and keeps your version.

ROOT=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
note() { printf '[update] %s\n' "$*" >&2; }
g()    { git -C "$ROOT" "$@" 9>&-; }
latest_is_here() { g merge-base --is-ancestor origin/main HEAD; }

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_TERMINAL_PROMPT=0
command -v git >/dev/null || { note "git is not installed, so this copy can't update itself."; exit 1; }
[ -e "$ROOT/.git" ] || { note "$ROOT is not a git clone, so it can't update itself. See the README to install it."; exit 1; }
branch=$(g symbolic-ref --quiet --short HEAD)
[ "$branch" = main ] || { note "Not on the main branch (${branch:-no branch}), so not updating."; exit 1; }
old=$(g rev-parse HEAD)

# windows that start at the same moment update one after the other
if [ -d "$ROOT/.git" ] && command -v flock >/dev/null; then
  { exec 9>>"$ROOT/.git/pool-update.lock"; } 2>/dev/null && flock -w 20 9
fi

limit=()                  # don't hang on a bad network ('timeout' does not exist on every Mac)
command -v timeout >/dev/null && limit=(timeout 15)
if ! "${limit[@]}" git -C "$ROOT" -c http.lowSpeedLimit=1 -c http.lowSpeedTime=10 \
     fetch --quiet origin +refs/heads/main:refs/remotes/origin/main 2>/dev/null 9>&-; then
  note "Could not reach GitHub. Using the installed version ($(g rev-parse --short HEAD))."
  exit 1
fi

if ! latest_is_here && ! g merge --quiet --ff-only origin/main >/dev/null 2>&1; then
  # Was the history on GitHub replaced? Follow it, but only if nothing was committed on this PC.
  # (--keep refuses if that would overwrite a changed file.)
  if ! g merge-base --is-ancestor HEAD origin/main && [ "$(g merge-base --fork-point origin/main HEAD)" = "$(g rev-parse HEAD)" ]; then
    g reset --quiet --keep origin/main >/dev/null 2>&1
  fi
fi
if ! latest_is_here; then
  note "A new version exists, but files in $ROOT were changed on this PC, so it was NOT installed."
  note "See the changes:  git -C $ROOT status"
  exit 1
fi

[ "$(g rev-parse HEAD)" != "$old" ] || exit 0
note "Updated to the latest version: $(g log -1 --format='%h %s')"
exit 10
