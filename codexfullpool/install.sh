#!/usr/bin/env bash
# Installs codexfullpool plus codexfull, codexfull1, codexfull2 and codexfull3
# for the current user. Safe to run again.
#
#   cd ai-cli-pool/codexfullpool && ./install.sh
#
# Set CODEX_VERSION=latest to install the newest Codex CLI instead of the tested one.
set -euo pipefail

CODEX_VERSION="${CODEX_VERSION:-0.174.0}"   # Codex CLI version codexfullpool was tested with
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"
VENV="$HOME/.local/share/codexfullpool-venv"
PROFILES=(".codex" ".codex-account2" ".codex-account3")
COMMANDS=(codexfull codexfull1 codexfull2 codexfull3)

say()  { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Run ./install.sh as your normal user, not with sudo."
case "$(uname -s)" in
  Linux|Darwin) ;;
  *) die "codexfullpool needs Linux or macOS. On Windows, run this inside WSL." ;;
esac

# 1. Python 3.9+
say "Checking Python"
command -v python3 >/dev/null || die "python3 not found. Ubuntu/Debian: sudo apt install python3 python3-venv"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' \
  || die "Python 3.9 or newer is required (found $(python3 --version 2>&1))."
python3 --version

# 2. Codex CLI (Node.js package)
say "Checking Codex CLI"
if command -v codex >/dev/null; then
  have="$(codex --version 2>/dev/null | awk '{print $NF}')"
  echo "Found codex $have at $(command -v codex)"
  if [ "$CODEX_VERSION" != latest ] && [ "$have" != "$CODEX_VERSION" ]; then
    warn "codexfullpool was tested with Codex $CODEX_VERSION. If something fails, install that version:"
    warn "  npm install -g @openai/codex@$CODEX_VERSION   (add sudo if npm needs it)"
  fi
else
  command -v npm >/dev/null || die "Node.js is not installed. Install Node.js 18 or newer
  (https://nodejs.org, or nvm), then run ./install.sh again.
  Note: Ubuntu's own 'apt install nodejs' can be too old on 22.04 and earlier."
  node -e 'process.exit(+process.versions.node.split(".")[0] < 16)' \
    || die "Node.js $(node --version) is too old for Codex. Install Node.js 18 or newer, then rerun."
  prefix="$(npm prefix -g)"
  if [ -w "$prefix/lib/node_modules" ] || { [ ! -e "$prefix/lib/node_modules" ] && [ -w "$prefix" ]; }; then
    npm install -g "@openai/codex@$CODEX_VERSION"
  else
    echo "npm's global folder ($prefix) needs admin rights; installing with sudo."
    sudo npm install -g "@openai/codex@$CODEX_VERSION"
  fi
  hash -r
  command -v codex >/dev/null || die "Codex was installed but the 'codex' command is not on PATH."
  codex --version
fi

# 3. Python environment for the launcher
say "Setting up Python environment in $VENV"
if ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
  rm -rf "$VENV"
  mkdir -p "$(dirname "$VENV")"
  if ! python3 -m venv "$VENV"; then
    rm -rf "$VENV"
    die "Could not create the Python environment. Ubuntu/Debian: sudo apt install python3-venv, then rerun."
  fi
fi
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check "websockets==15.0.1"
echo "websockets installed"

# 4. Commands in ~/.local/bin (links to this folder)
say "Installing commands into $BIN"
mkdir -p "$BIN"
ln -sfn "$SRC/codexfullpool" "$BIN/codexfullpool"
echo "codexfullpool -> $SRC/codexfullpool"
for name in "${COMMANDS[@]}"; do
  ln -sfn "$SRC/bin/$name" "$BIN/$name"
  echo "$name -> $SRC/bin/$name"
done

# 5. Account profiles, with the default model settings where none exist yet
say "Preparing account profiles"
for dir in "${PROFILES[@]}"; do
  home="$HOME/$dir"
  [ -d "$home" ] || mkdir -m 700 "$home"
  if [ -e "$home/config.toml" ]; then
    echo "~/$dir/config.toml already exists, left unchanged"
  else
    cp "$SRC/config/config.toml" "$home/config.toml"
    chmod 600 "$home/config.toml"
    echo "~/$dir/config.toml created"
  fi
done

# 6. Make sure ~/.local/bin is on PATH in new terminals
say "Checking PATH"
case "${SHELL:-}" in
  */zsh) rc="$HOME/.zshrc" ;;
  *)     rc="$HOME/.bashrc" ;;
esac
touch "$rc"
if grep -q '\.local/bin' "$rc"; then
  echo "$rc already adds ~/.local/bin"
else
  printf '\n# Added by codexfullpool installer\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$rc"
  echo "Added ~/.local/bin to PATH in $rc"
fi

# Old aliases with the same names would hide the new commands.
for f in "$HOME/.bashrc" "$HOME/.bash_aliases" "$HOME/.zshrc"; do
  [ -f "$f" ] || continue
  if hits="$(grep -nE '^[[:space:]]*alias[[:space:]]+(codexfull[0-9]?|codexfullpool)=' "$f")"; then
    warn "These aliases in $f override the new commands. Delete those lines:"
    printf '  %s\n' "$hits" >&2
  fi
done

# 7. Self-check
say "Checking the installation"
"$BIN/codexfullpool" auto-switch >/dev/null || die "codexfullpool failed to start."
echo "codexfullpool starts correctly (auto-switch: $("$BIN/codexfullpool" auto-switch))"

cat <<EOF

Done. Open a NEW terminal (or run: source $rc), then sign in each account:

  codexfullpool 1 login
  codexfullpool 2 login
  codexfullpool 3 login
  codexfullpool --status

No web browser on this PC (for example over SSH)? Add --device-auth:
  codexfullpool 1 login --device-auth

Keep this folder ($SRC): the commands link to it.
EOF
