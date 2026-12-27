#!/usr/bin/env bash
# Installs claudefullpool (Claude Code) and codexfullpool (Codex) for the current user. Safe to run again.
#
#   curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/install.sh | bash -s claude     (only claudefullpool)
#   curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/install.sh | bash -s codex      (only codexfullpool)
#   curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/develop/install.sh | bash -s -- --develop
#
# It installs what is missing (git, jq, …, Claude Code, Codex), gets the tools from GitHub and makes the two commands.

REPO="${POOL_REPO:-https://github.com/VMatee/ai-cli-pool.git}"
CLAUDE_OLDEST=2.1.332     # older versions of Claude Code are updated
CODEX_OLDEST=0.179.0      # older versions of Codex are replaced by …
CODEX_TESTED=0.180.0      # … this one, the newest that codexfullpool was tested with

if [ -t 1 ]; then B=$'\e[1m' D=$'\e[2m' RED=$'\e[31m' GRN=$'\e[32m' YEL=$'\e[33m' N=$'\e[0m'; else B="" D="" RED="" GRN="" YEL="" N=""; fi
step() { printf '\n%s%s%s\n' "$B" "$*" "$N"; }
ok()   { printf '  %s✓%s %s\n' "$GRN" "$N" "$*"; }
warn() { printf '  %s! %s%s\n' "$YEL" "$*" "$N"; }
die()  { printf '\n%sNot installed: %s%s\n' "$RED" "$*" "$N" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

older() {                 # is version $1 older than $2?
  local a b i
  IFS=. read -ra a <<<"$1"; IFS=. read -ra b <<<"$2"
  for i in 0 1 2; do [ "${a[i]:-0}" -eq "${b[i]:-0}" ] || { [ "${a[i]:-0}" -lt "${b[i]:-0}" ]; return; }; done
  return 1
}
version_of() { "$1" --version 2>/dev/null </dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n1; }

quietly() {               # run a command; show what it printed only if it fails
  local log rc=0
  log=$(mktemp)
  "$@" >"$log" 2>&1 </dev/null || rc=$?
  [ "$rc" -eq 0 ] || tail -n 25 "$log" >&2
  rm -f "$log"
  return "$rc"
}

install_packages() {      # the commands that are missing on this PC
  local need=(git curl python3) pack=() c
  [ "$CLAUDE" = 0 ] || need+=(jq rsync pgrep flock)
  for c in "${need[@]}"; do
    have "$c" && continue
    case "$c" in
      pgrep) if have apt-get || have zypper; then pack+=(procps); else pack+=(procps-ng); fi ;;
      flock) pack+=(util-linux) ;;
      python3) if have pacman; then pack+=(python); else pack+=(python3); fi ;;
      *) pack+=("$c") ;;
    esac
  done
  if [ "${#pack[@]}" -gt 0 ]; then
    [ "$(uname -s)" = Linux ] || die "these commands are missing: ${pack[*]}. Run: xcode-select --install"
    have sudo || die "these packages are missing: ${pack[*]}. Ask the administrator of this PC to install them."
    echo "  Installing ${pack[*]} ${D}(sudo may ask for your password)${N}"
    if have apt-get; then                  # a new Ubuntu is often busy with its own updates: wait for it
      quietly sudo apt-get -o DPkg::Lock::Timeout=600 update
      quietly sudo env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y "${pack[@]}"
    elif have dnf; then quietly sudo dnf install -y "${pack[@]}"
    elif have pacman; then quietly sudo pacman -S --needed --noconfirm "${pack[@]}"
    elif have zypper; then quietly sudo zypper --non-interactive install "${pack[@]}"
    else die "these packages are missing: ${pack[*]}. Install them, then run this again."; fi \
      || die "the packages could not be installed (see above)."
  fi
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' \
    || die "The account menu needs Python 3.9 or newer, this PC has $(python3 --version 2>&1)."
  ok "${need[*]}"
}

install_claude() {
  local v
  if ! have claude; then
    echo "  Installing Claude Code ${D}(about 200 MB)${N}"
    quietly bash -o pipefail -c 'curl -fsSL https://claude.ai/install.sh | bash' || die "Claude Code could not be installed (see above)."
    hash -r
  fi
  v=$(version_of claude)
  if [ -n "$v" ] && older "$v" "$CLAUDE_OLDEST"; then
    echo "  Updating Claude Code $v"
    quietly claude update; hash -r; v=$(version_of claude)
    if older "$v" "$CLAUDE_OLDEST"; then warn "Claude Code $v is old: claudefullpool needs $CLAUDE_OLDEST or newer. Update it."; fi
  fi
  [ -n "$v" ] || die "the claude command does not work. Try it yourself: claude --version"
  ok "Claude Code $v"
}

install_codex() {
  local v=""
  have codex && v=$(version_of codex)
  if [ -z "$v" ] || older "$v" "$CODEX_OLDEST"; then
    echo "  Installing Codex $CODEX_TESTED"
    quietly env CODEX_RELEASE="$CODEX_TESTED" CODEX_NON_INTERACTIVE=1 bash -o pipefail -c 'curl -fsSL https://chatgpt.com/codex/install.sh | sh' \
      || die "Codex could not be installed (see above)."
    hash -r; v=$(version_of codex)
  fi
  [ -n "$v" ] || die "the codex command does not work. Try it yourself: codex --version"
  ok "Codex $v"
}

find_clone() {            # where the tools are: this clone, the one that is installed already, or a new one
  local c d
  if [ -n "$SCRIPT" ] && [ -f "$SCRIPT" ]; then
    d=$(dirname "$(readlink -f "$SCRIPT")")
    if [ -x "$d/update.sh" ] && [ -e "$d/.git" ]; then echo "$d"; return; fi
  fi
  for c in claudefullpool codexfullpool claudepool; do
    d=$(readlink -f "$BIN/$c" 2>/dev/null) || continue
    d=$(dirname "$(dirname "$d")")
    if [ -x "$d/update.sh" ] && [ -e "$d/.git" ]; then echo "$d"; return; fi
  done
  echo "$HOME/.local/share/ai-cli-pool"
}

get_tools() {
  local branch
  if [ -e "$ROOT/.git" ]; then
    branch=$(git -C "$ROOT" symbolic-ref --quiet --short HEAD)
    if [ "$branch" = main ] && [ "$CHANNEL" = main ]; then
      "$ROOT/update.sh" || true  # The existing stable installation still works offline.
    else
      case "$branch" in main|develop) ;; *) die "leaving your ${branch:-detached} checkout unchanged." ;; esac
      [ "$EXPLICIT" = 1 ] || die "development copy found. Choose --stable or --develop explicitly."
      [ -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ] || die "save your changes in $ROOT first."
      if [ -e "$HOME/.ai-cli-pool/security.json" ] && [ -f "$ROOT/common/pool_security.py" ]; then
        python3 -I "$ROOT/common/pool_security.py" >/dev/null || die "unlock the pool before changing versions."
      fi
      quietly git -C "$ROOT" fetch --quiet origin "refs/heads/$CHANNEL:refs/remotes/origin/$CHANNEL" || die "could not fetch $CHANNEL."
      if git -C "$ROOT" show-ref --verify --quiet "refs/heads/$CHANNEL"; then
        git -C "$ROOT" merge-base --is-ancestor "$CHANNEL" "origin/$CHANNEL" || die "$CHANNEL has local commits. Nothing changed."
        quietly git -C "$ROOT" checkout --no-overwrite-ignore "$CHANNEL" || die "cannot check out $CHANNEL."
      else
        quietly git -C "$ROOT" checkout --no-overwrite-ignore --track -b "$CHANNEL" "origin/$CHANNEL" || die "cannot create $CHANNEL."
      fi
      quietly git -C "$ROOT" merge --ff-only "origin/$CHANNEL" || die "cannot fast-forward $CHANNEL."
    fi
  elif [ -e "$ROOT" ]; then die "$ROOT exists already, but is not a clone of $REPO. Move it away, then run this again."
  else
    mkdir -p "$(dirname "$ROOT")"
    quietly git clone --branch "$CHANNEL" "$REPO" "$ROOT" || die "$REPO could not be downloaded (see above)."
  fi
  ok "the tools are in $ROOT ${D}($CHANNEL, $(git -C "$ROOT" log -1 --format='version %h, %cs'))${N}"
}

add_to_path() {           # new terminals must find ~/.local/bin
  local rc line='export PATH="$HOME/.local/bin:$PATH"'
  case ":$OLD_PATH:" in *":$BIN:"*) return ;; esac
  case "${SHELL:-}" in
    */zsh)  rc="$HOME/.zshrc" ;;
    */fish) rc="$HOME/.config/fish/conf.d/ai-cli-pool.fish"; line='fish_add_path "$HOME/.local/bin"' ;;
    *)      rc="$HOME/.bashrc" ;;
  esac
  mkdir -p "$(dirname "$rc")"
  if ! grep -qs '\.local/bin' "$rc"; then printf '\n# added by ai-cli-pool\n%s\n' "$line" >> "$rc"; fi
  NEW_TERMINAL=1
}

main() {
  set -u
  unset ${!CLAUDEFULLPOOL_*} ${!CODEXFULLPOOL_*}      # when this is run inside a tool that is installed already
  local ROOT BIN="$HOME/.local/bin" OLD_PATH=$PATH SCRIPT=$1 CLAUDE=1 CODEX=1 NEW_TERMINAL=0 tools=() new=() no_yolo=() t n report
  local CHANNEL=main EXPLICIT=0
  shift
  case "${1:-}" in
    --develop) CHANNEL=develop; EXPLICIT=1; shift ;;
    --stable) EXPLICIT=1; shift ;;
  esac
  [ "$#" -le 1 ] || die "usage: install.sh [--stable|--develop] [claude|codex]"
  case "${1:-}" in
    "") ;;
    claude|claudefullpool) CODEX=0 ;;
    codex|codexfullpool) CLAUDE=0 ;;
    *) die "unknown option \"$1\". Use \"claude\" or \"codex\" to install only one, or nothing for both." ;;
  esac
  [ "$(id -u)" -ne 0 ] || die "run this as your normal user, without sudo. (As root, Claude Code refuses yolo mode.)"
  case "$(uname -s)" in
    Linux) [ "$CLAUDE" = 0 ] || [ "${BASH_VERSINFO[0]}" -ge 5 ] || die "claudefullpool needs bash 5 or newer, this PC has $BASH_VERSION." ;;
    Darwin) [ "$CODEX" = 1 ] || die "claudefullpool needs Linux."
            [ "$CLAUDE" = 0 ] || { warn "claudefullpool needs Linux, so only codexfullpool is installed on this Mac."; CLAUDE=0; } ;;
    *) die "this needs Linux. On Windows, run this in PowerShell:  irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex" ;;
  esac
  PATH="$BIN:$PATH"

  step "1. Programs"
  install_packages
  [ "$CLAUDE" = 0 ] || install_claude
  [ "$CODEX" = 0 ] || install_codex

  step "2. The tools"
  ROOT=$(find_clone)
  get_tools
  mkdir -p "$BIN"
  add_to_path
  if [ "$CLAUDE" = 1 ]; then
    "$ROOT/claudefullpool/claudefullpool" setup </dev/null | sed 's/^\(.\)/  \1/'
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "the setup of claudefullpool did not finish (see above)."
    tools+=(claudefullpool)
  fi
  if [ "$CODEX" = 1 ]; then
    ln -sfn "$ROOT/codexfullpool/codexfullpool" "$BIN/codexfullpool"
    for t in codexfull codexfull1 codexfull2 codexfull3; do      # commands of the first version, if they lead nowhere now
      if [ -L "$BIN/$t" ] && [ ! -e "$BIN/$t" ]; then rm -f "$BIN/$t"; fi
    done
    ok "command ready: ${B}codexfullpool${N}"
    tools+=(codexfullpool)
  fi

  step "3. Check"
  for t in "${tools[@]}"; do
    report=$("$BIN/$t" doctor </dev/null 2>&1)
    n=$(grep -c '✓ logged in' <<<"$report")
    printf '  %s\n%s\n' "$t" "$(grep -m1 'yolo mode' <<<"$report" | sed 's/^ */    /')"
    grep -q '✓ yolo mode' <<<"$report" || no_yolo+=("$t")
    if [ "$n" -gt 0 ]; then printf '    ✓ accounts logged in: %s\n' "$n"; else new+=("$t"); fi
  done

  step "Ready"
  if [ "${#no_yolo[@]}" -eq 0 ]; then echo "Yolo mode is on: the AI runs commands and changes files without asking you."
  else warn "Yolo mode is not confirmed for ${no_yolo[*]}, see step 3. Check it again later with: ${no_yolo[0]} doctor"; fi
  [ "$NEW_TERMINAL" = 0 ] || printf '\n%sOpen a new terminal first,%s so that it knows the new commands.\n' "$B" "$N"
  if [ "${#new[@]}" -gt 0 ]; then
    printf '\nRun login once for each account. A browser page opens.\n'
    for t in "${new[@]}"; do printf '  %s login\n  %s accounts\n' "$t" "$t"; done
  fi
  printf '\nStart in your project folder:\n'
  for t in "${tools[@]}"; do printf '  %s\n' "$t"; done
  printf '\nAll commands: %s help\n' "${tools[0]}"
}

main "${BASH_SOURCE[0]:-}" "$@"
