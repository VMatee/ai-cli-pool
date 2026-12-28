# claudefullpool and codexfullpool on Windows

The same two tools as on Linux, with the same commands and the same words. This page has only what is
different on Windows. Everything else: [first page](../README.md), [Claude](../claudefullpool/README.md),
[Codex](../codexfullpool/README.md).

> **Warning: both run in yolo mode.** The AI has full permission. It runs commands and changes
> files without asking you. Use them only on a PC and in projects where that is OK.

## Install

In PowerShell, as your normal user (not as administrator):

```powershell
irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex
```

Only one of the two, `claude` or `codex` at the end:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1))) claude
```

It installs what is missing: Git, Claude Code, Codex, and a small Python that only these tools use. Then
open a new terminal. Run `claudefullpool login` or `codexfullpool login` once per account.
Use `accounts` for the [terminal menu](../README.md#3-manage-accounts) and `logout` to sign out.

The commands work in PowerShell, in the old command window (cmd) and in Git Bash.

Needs Windows 10 (version 1809 or newer) or Windows 11, 64-bit, Claude Code 2.1.332 or newer and Codex
0.179.0 or newer.

The default is stable. See [development builds](../README.md#development-builds) to opt in
manually and [manual lock](../README.md#manual-lock) to protect both launchers. First lock
uses your Windows account password and writes a recovery file on your Windows Desktop.
If OneDrive syncs that folder, move the file to private storage and check synced copies.

## What is where

| | |
|---|---|
| `%LOCALAPPDATA%\ai-cli-pool` | the tools. They are updated from GitHub: don't change files there |
| `%USERPROFILE%\.ai-cli-pool` | shared manual lock state and password verifiers |
| `%USERPROFILE%\.local\bin` | the two commands |
| `%USERPROFILE%\.claude`, `.claude-account2`, … | your Claude accounts |
| `%USERPROFILE%\.codex`, `.codex-account2`, … | your ChatGPT accounts |
| `windows\claudefullpool\pool.conf` | the settings of `claudefullpool`, in the folder of the tools |

## Good to know

- Windows and WSL are two separate installations, each with its own logins and conversations.
- Closing the window of the terminal also ends the AI in it and the commands that it runs. `resume` opens the conversation again.
- At "all accounts are used up" keep the PC awake: a sleeping PC can't continue.

## If something is wrong

| Problem | What to do |
|---|---|
| Anything | `claudefullpool doctor` or `codexfullpool doctor` shows the problem and the command that repairs it |
| "claudefullpool is not recognized" | open a new terminal |
| "Git is missing" | install it from [git-scm.com](https://git-scm.com/downloads/win), then run the install line again |

**Remove it:** `claudefullpool uninstall` and `codexfullpool uninstall`, then delete `%LOCALAPPDATA%\ai-cli-pool`.
Your logins and conversations stay.

## For maintainers

| In this folder | What it is |
|---|---|
| `install.ps1` | the installer |
| `common/win.py` | what Windows does differently: processes, console, files, commands |
| `common/update.py` | the update, like `../update.sh` |
| `claudefullpool/` | `claudefullpool.py` (the command), `pool.py` (accounts and quota), `hook.py` (what Claude runs) |
| `codexfullpool/` | `codexfullpool.py`, almost the same file as on Linux |
| `tests/` | the tests |
| `python/` | the small Python, only on PCs where it is installed |

Both platforms use [../common/accounts.py](../common/accounts.py) for account numbers and the terminal menu, and
[../common/quota_limits.py](../common/quota_limits.py) for the quota limits.

- `windows/tests/run.sh` tests this version on Linux, where a stand-in plays the part of Windows.
- `python windows/tests/quick.py` and `python windows/tests/run.py` test it on a real Windows.
- [GitHub does that](../.github/workflows/windows.yml) after every push to `windows-test` or `main` that
  changes something here. Push to `windows-test` first.
