#!/usr/bin/env bash
# Tests both tools with the real Claude Code and the real Codex. Every scenario gets a throwaway home in a sandbox
# without network, and a stand-in for the company's server. No quota is used, your accounts are not touched.
#
#   tests/run.sh                               everything, about a minute
#   tests/run.sh codex                         only codexfullpool
#   tests/run.sh claude standby early_switch   only these scenarios
#   PROGRAM=/path/to/codex tests/run.sh codex  another version of Codex (or Claude Code)
#
# Needs bwrap, openssl, python3 (with venv) and the program. The first run gets two Python packages from PyPI.
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" || exit 1
unset ${!CLAUDE*} ${!CODEX*} ${!ANTHROPIC*} ${!OPENAI*} ${!POOL_*}
if [ $# -eq 0 ]; then ./run.sh claude & ./run.sh codex; a=$?; wait $!; exit $((a + $?)); fi
tool=$1; shift
play=${SCENARIOS:-$PWD/scenarios.py}      # ../windows/tests/run.sh plays the same with the Windows version
export PROGRAM; PROGRAM=$(readlink -f "${PROGRAM:-$(command -v "$tool")}")
[ -x "$PROGRAM" ] || { echo "$tool is not installed." >&2; exit 1; }

cache="${XDG_CACHE_HOME:-$HOME/.cache}/ai-cli-pool-tests"
python="$cache/venv/bin/python"
mkdir -p "$cache"
( flock 9                  # both tools start at the same moment: only one of them installs it
  "$python" -c 'import pyte, zstandard' 2>/dev/null && exit
  python3 -m venv "$cache/venv" && "$python" -m pip install -q --disable-pip-version-check pyte zstandard
) 9> "$cache/lock" || exit 1

export WORK TLS; WORK=$(mktemp -d); TLS="$WORK/tls"; mkdir "$TLS" "$WORK/out"
trap 'rm -rf "$WORK"' EXIT
( cd "$TLS" || exit
  printf 'subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' > extensions
  openssl req -x509 -newkey rsa:2048 -nodes -days 9 -subj /CN=ai-cli-pool-test -keyout ca.key -out ca.pem
  openssl req -newkey rsa:2048 -nodes -subj /CN=localhost -keyout server.key -out server.csr
  openssl x509 -req -in server.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 9 -extfile extensions -out server.pem ) 2>/dev/null

if [ -n "${SCENARIOS:-}" ]; then         # a Python that pretends to run on Windows
  "$python" -m venv --without-pip "$WORK/python"
  printf 'import sys; sys.path.append("%s"); import pretend_windows\n' "$(dirname "$play")" > "$(echo "$WORK"/python/lib/python3*/site-packages)/pretend.pth"
  export POOL_PYTHON="$WORK/python/bin/python"
fi

seen=()                                  # the sandbox has an empty /tmp: a program from there needs its folder
case "$PROGRAM" in /tmp/*/*/*) seen=(--ro-bind "$(dirname "$(dirname "$PROGRAM")")" "$(dirname "$(dirname "$PROGRAM")")") ;; esac

[ $# -gt 0 ] || set -- $("$python" -B "$play" "$tool")
for name in "$@"; do
  while [ "$(jobs -rp | wc -l)" -ge "${MAX:-10}" ]; do sleep 0.1; done
  timeout -k 5 100 bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp "${seen[@]}" --ro-bind "$PWD/.." "$PWD/.." --bind "$WORK" "$WORK" \
    --unshare-net --unshare-pid --die-with-parent --setenv HOME "$WORK" \
    "$python" -B -u "$play" "$tool" "$name" > "$WORK/out/$name" 2>&1 || echo "  FAIL $name ended with code $?" >> "$WORK/out/$name" &
done
wait
failed=0
for name in "$@"; do
  if grep -q '  FAIL' "$WORK/out/$name" || ! grep -q '  PASS' "$WORK/out/$name"; then failed=$((failed + 1)); echo "✗ $name"; sed 's/^/    /' "$WORK/out/$name"
  else echo "✓ $name ($(grep -c '  PASS' "$WORK/out/$name") checks)"; fi
done
echo "$tool: $(($# - failed)) of $# scenarios fine, $(cat "$WORK"/out/* | grep -c '  PASS') checks passed ($("$PROGRAM" --version 2>/dev/null | head -n1))"
exit "$failed"
