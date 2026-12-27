#!/usr/bin/env bash
# Gets the latest version of claudefullpool and codexfullpool from GitHub.
#   update.sh          install it now
#   update.sh start    check stable before starting, asking when interactive
#   update.sh script   check stable before starting without asking
#                      (without a terminal nobody can answer: then it is installed without the question)
#   Exit code:  0 = already the latest, or the answer was no,  10 = updated,  1 = could not update (reason on stderr)
# It never overwrites changes you made to the files: it says so and keeps your version.
# The Windows version of this file is windows/common/update.py.

ROOT=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
note() { printf '[update] %s\n' "$*" >&2; }
g()    { git --no-pager -C "$ROOT" "$@" 9>&-; }
latest_is_here() { g merge-base --is-ancestor origin/main HEAD; }
was_replaced() {          # the history on GitHub was replaced, and nothing was committed on this PC
  ! g merge-base --is-ancestor HEAD origin/main && [ "$(g merge-base --fork-point origin/main HEAD)" = "$(g rev-parse HEAD)" ]
}
can_install() {           # not over something committed on this PC, nor over a changed file that is also new on GitHub
  g merge-base --is-ancestor HEAD origin/main || was_replaced || return 1
  [ -z "$(comm -12 <(g diff --name-only HEAD | sort) <(g diff --name-only HEAD origin/main | sort))" ]
}
one_at_a_time() {         # windows that start at the same moment update one after the other
  if [ -d "$ROOT/.git" ] && command -v flock >/dev/null; then
    { exec 9>>"$ROOT/.git/pool-update.lock"; } 2>/dev/null && flock -w 20 9
  fi
}
wanted() {                # show what is new and ask
  local answer count
  count=$(g rev-list --count HEAD..origin/main)
  note "A new version is available. What is new:"
  g log --format='  - %s' -n 5 HEAD..origin/main >&2
  [ "$count" -le 5 ] || printf '  - … and %s more\n' $((count - 5)) >&2
  while :; do
    printf 'Do you want to update before starting? [Y/n] ' >&2
    read -r answer || { echo >&2; return 1; }
    case "$answer" in ""|[Yy]|[Yy][Ee][Ss]) return 0 ;; [Nn]|[Nn][Oo]) return 1 ;; esac
  done
}

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_TERMINAL_PROMPT=0
command -v git >/dev/null || { note "git is not installed, so this copy can't update itself."; exit 1; }
[ -e "$ROOT/.git" ] || { note "$ROOT is not a git clone, so it can't update itself. See the README to install it."; exit 1; }
branch=$(g symbolic-ref --quiet --short HEAD)
if [ "$branch" = develop ]; then
  [ -n "${1:-}" ] && exit 0
  note "Development builds are manual. Run the development installer again with --develop."
  exit 1
fi
[ "$branch" = main ] || { note "Not on the main branch (${branch:-no branch}), so not updating."; exit 1; }
old=$(g rev-parse HEAD)

one_at_a_time
limit=()                  # don't hang on a bad network ('timeout' does not exist on every Mac)
command -v timeout >/dev/null && limit=(timeout 15)
if ! "${limit[@]}" git -C "$ROOT" -c http.lowSpeedLimit=1 -c http.lowSpeedTime=10 \
     fetch --quiet origin +refs/heads/main:refs/remotes/origin/main 2>/dev/null 9>&-; then
  note "Could not reach GitHub. Using the installed version ($(g rev-parse --short HEAD))."
  exit 1
fi

if ! latest_is_here && can_install; then
  if [ "${1:-}" = start ] && [ -t 0 ] && [ -t 2 ]; then
    exec 9>&-             # other windows must not wait for this answer
    if ! wanted; then note "OK, not now. It asks again at the next start."; exit 0; fi
    one_at_a_time
  fi
  if ! latest_is_here && ! g merge --quiet --ff-only origin/main >/dev/null 2>&1 && was_replaced; then
    g reset --quiet --keep origin/main >/dev/null 2>&1      # (--keep refuses if that would overwrite a changed file)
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
