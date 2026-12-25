# Install codexfullpool on another PC

This folder installs these commands:

| Command | What it does |
|---|---|
| `codexfullpool` | Codex pool: picks the account with the most quota and switches when one runs out. See README.md. |
| `codexfull1` (or `codexfull`) | Codex `--yolo` with account 1 (`~/.codex`) |
| `codexfull2` | Codex `--yolo` with account 2 (`~/.codex-account2`) |
| `codexfull3` | Codex `--yolo` with account 3 (`~/.codex-account3`) |

Works on Linux or macOS. On Windows, use WSL.

## You need

- `git`, which is also used for automatic updates
- Python 3.9 or newer, with venv (Ubuntu/Debian: `sudo apt install python3 python3-venv`)
- Node.js 18 or newer, only if Codex CLI is not installed yet (https://nodejs.org or nvm)

The installer installs Codex CLI 0.174.0 (the tested version) if `codex` is missing.

## Steps

1. Clone the repository to a place where it can stay, for example the Desktop:

   ```bash
   cd ~/Desktop
   git clone https://github.com/VMatee/ai-cli-pool.git
   cd ai-cli-pool/codexfullpool
   ```

2. Run the installer as your normal user (not with sudo):

   ```bash
   ./install.sh
   ```

3. Open a new terminal, then sign in to each ChatGPT account:

   ```bash
   codexfullpool 1 login
   codexfullpool 2 login
   codexfullpool 3 login
   codexfullpool --status
   ```

   If the PC has no web browser (for example over SSH), add `--device-auth`, such as `codexfullpool 1 login --device-auth`.

   `--status` should list three accounts with quota. If it says one profile "shares the login" of another, you signed in to the same ChatGPT account twice: run that number's login again with a different account.

4. Use it:

   ```bash
   cd ~/your-project
   codexfullpool          # pool, auto-switch between accounts
   codexfull2             # account 2 only
   ```

## Good to know

- Logins are not in this repository. Sign in on each PC separately.
- Saved Codex sessions stay on the PC where you made them.
- If both PCs use the same ChatGPT accounts, they share the same quota.
- The installer copies the default model settings (`config/config.toml`) into each profile that has no `config.toml` yet. Edit `~/.codex/config.toml` to change the model. The pool uses account 1's settings.
- Keep this folder after installing. The commands in `~/.local/bin` link to it. If you move it, run `./install.sh` again from the new place.
- Running `./install.sh` again is safe. It does not touch logins or existing settings.

## Remove

```bash
rm ~/.local/bin/codexfullpool ~/.local/bin/codexfull ~/.local/bin/codexfull1 ~/.local/bin/codexfull2 ~/.local/bin/codexfull3
rm -rf ~/.local/share/codexfullpool-venv
```

This keeps your logins and sessions in `~/.codex`, `~/.codex-account2`, `~/.codex-account3` and `~/.codexfullpool`.
