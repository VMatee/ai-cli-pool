# codexfullpool

Run `codexfullpool` from the directory where you want Codex to work. It opens the interactive Codex terminal in `--yolo` mode, with unrestricted filesystem access and no approval prompts. Auto-switch is enabled by default.

## Terminal commands

| Command | What it does |
|---|---|
| `codexfullpool` | Starts with the eligible account that has the most five-hour quota available. |
| `codexfullpool "Review the changes in this directory"` | Starts a session with an initial prompt. |
| `codexfullpool 1`, `codexfullpool 2`, `codexfullpool 3` | Forces the starting account. The auto-switch preference still applies afterward. |
| `codexfullpool --status` | Checks quota and identifies profiles that share a login. |
| `codexfullpool resume` | Lists saved, unarchived sessions from the pool and configured profiles in the current directory, newest first. Type search text to filter, a row number to open, or `q` to quit. |
| `codexfullpool resume --all` | Lists sessions across all directories and configured profiles. |
| `codexfullpool 2 resume` | Opens the same combined picker and uses account 2 to continue the selected session. It can still switch to any account afterward. |
| `codexfullpool 1,2 resume` | Opens the combined picker and keeps the pool on accounts 1 and 2. It starts with whichever has more quota, switches only between them, and waits for one of them instead of using account 3. `codexfullpool resume 1,2` does the same. |
| `codexfullpool 1,2` | Starts a new session limited to accounts 1 and 2. Any list works, such as `1,3` or `2,3`, and with `resume --all`, `resume --last` or `--status`. |
| `codexfullpool resume --last` | Resumes the most recent matching session in the pool history for the current directory. |
| `codexfullpool resume SESSION_ID` | Opens a known session ID in pool history. For sessions stored under an individual account, use the combined picker. |
| `codexfullpool auto-switch` | Prints the saved preference. |
| `codexfullpool auto-switch true` | Enables automatic handoff for future launches. |
| `codexfullpool auto-switch false` | Asks what to do when quota is exhausted. |
| `codexfullpool update` | Gets the latest version now. This also happens at every start. |

## Account setup

Sign in to each profile with its intended ChatGPT account, then check the pool.

```bash
codexfullpool 1 login
codexfullpool 2 login
codexfullpool 3 login
codexfullpool --status
```

Use `codexfullpool 2 login status` or `codexfullpool 3 login status` to check a specific profile.

Profiles sharing a login count once during automatic selection.

## What happens at the limit

When Codex reports a usage-limit error, automatic mode selects another eligible account and sends a continuation prompt in the same thread. Automatic retries keep the selected model and do not request credits from an admin. If all accounts are exhausted during a session, the launcher checks every configured account once per minute and resumes when any eligible account has quota again. In manual mode, choose **Switch** when another account is available, **Wait** to check the current account every minute, or **Stop** to leave the session idle. Keep the terminal open while waiting.

With an account list such as `codexfullpool 1,2 resume`, the start, every switch and the once-per-minute check use only the listed accounts. The launcher prints `Pool limited to account 1, account 2` at start. The picker still shows sessions saved under account 3's history; opening one continues it with accounts 1 and 2. The `resume` command printed at exit keeps the list.

## How it is installed

To install, see [INSTALL.md](INSTALL.md). The command at `~/.local/bin/codexfullpool` links to [codexfullpool](./codexfullpool), which gets the latest version from GitHub ([details](../README.md#updates-are-automatic)) and starts [codexfullpool.py](./codexfullpool.py). Its Python environment is at `~/.local/share/codexfullpool-venv`. The pool uses `~/.codexfullpool` for new sessions and saves the switch preference in `~/.codexfullpool/auto-switch`. Sessions selected through the combined picker use their original profile's history.

Verified with Codex CLI 0.174.0: live quota lookup, duplicate-login detection, saved preferences, and opening the Codex terminal from an account 2 history entry. The remaining end-to-end check is to use two distinct signed-in accounts and verify that a real quota-limit event continues the interrupted task in the same thread. The manual switch-or-wait prompt also needs a live quota-limit test.

When the pool terminal closes, use the final `codexfullpool resume` command printed by the launcher. Its temporary socket exists only while the launcher is running.

Run the launcher as your normal user. New sessions use `--yolo`. Resume uses the saved task permissions because Codex rejects permission overrides when reconnecting to a remote task.
