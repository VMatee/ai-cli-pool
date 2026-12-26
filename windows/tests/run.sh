#!/usr/bin/env bash
# Tests the Windows version here on Linux, with the real Claude Code and the real Codex for Linux. pretend_windows.py stands in
# for the few functions of Windows that the tools use. What only a real Windows can show is tested by ../../.github/workflows/windows.yml.
#
#   windows/tests/run.sh                               everything
#   windows/tests/run.sh quick                         only the quick tests of the details, some seconds
#   windows/tests/run.sh codex                         only codexfullpool
#   windows/tests/run.sh claude standby early_switch   only these scenarios
#
# It works like ../../tests/run.sh and needs the same programs.
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
quick() {                  # in a throwaway home, with a Python that pretends to run on Windows
  local home code; home=$(mktemp -d)
  python3 -m venv --without-pip "$home/python" &&
    printf 'import sys; sys.path.append("%s"); import pretend_windows\n' "$here" > "$(echo "$home"/python/lib/python3*/site-packages)/pretend.pth" &&
    env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$home" PYTHONDONTWRITEBYTECODE=1 "$home/python/bin/python" -X utf8 "$here/quick.py"
  code=$?; rm -rf "$home"; return $code
}
if [ "${1:-}" = quick ]; then quick; exit; fi
failed=0
[ $# -gt 0 ] || quick || failed=1
export SCENARIOS="$here/play.py"
"$here/../../tests/run.sh" "$@" || failed=1
exit $failed
