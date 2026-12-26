# AI CLI Pool

Use several subscription accounts with one command. When an account reaches its usage limit, the
same conversation continues on another account. When all are used up, it stands by until one
resets and then continues by itself.

| Command | For | Details |
|---|---|---|
| `claudefullpool` | Claude Code with several Claude accounts | [guide](claudefullpool/README.md) |
| `codexfullpool` | OpenAI Codex with several ChatGPT accounts | [guide](codexfullpool/README.md) |

Both work the same way and use the same words, on Linux and on Windows.

> **Warning: both run in yolo mode.** The AI has full permission. It runs commands and changes
> files without asking you. Use them only on a PC and in projects where that is OK.

## 1. Install

**Linux.** In a terminal, as your normal user (without sudo):

```bash
curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/install.sh | bash
```

**Windows 10 or 11.** In PowerShell, as your normal user (not as administrator):

```powershell
irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex
```

This installs everything that is missing, also Claude Code and Codex, turns yolo mode on and makes
the two commands. Then open a new terminal. You can run it again at any time.

- **"curl: command not found"** (new Ubuntu): run `sudo apt install curl` first.
- **Only one of the two:** on Linux end the line with `| bash -s claude` or `| bash -s codex`. For Windows
  see the [Windows guide](windows/README.md).
- **Mac:** only `codexfullpool`, and not tested yet.

## 2. Log in

Once for each account. A browser page opens; use a different account for each number.
You can have as many as you like: `login 3`, `login 4`, …

```bash
claudefullpool login 1
claudefullpool login 2
```

```bash
codexfullpool login 1
codexfullpool login 2
```

At a switch the next account gets the whole conversation, also what was read from your files. So use
only accounts together that may see the same work.

## 3. Start

In your project folder, type `claudefullpool` or `codexfullpool`. That's all.

## All commands

Type these after `claudefullpool` or `codexfullpool`:

| | What it does |
|---|---|
| *(nothing)* | start on the account with the most quota left; switch by itself at a limit |
| `1,2` | use only accounts 1 and 2 |
| `1` | use only account 1 |
| `manual` | ask me before switching |
| `resume` | choose an old conversation and go on with it |
| `continue` | open the last conversation in this folder |
| `login 1` | log in account 1, or give it another login |
| `status` | quota of every account |
| `switch` | move the open conversation to another account now (`switch 2` = to account 2) |
| `update` | get the latest version now, without a question |
| `doctor` | check that everything works |
| `log` | what happened: starts, limits, switches |
| `uninstall` | remove the command; logins and conversations stay |
| `help` | this list |

You can combine them: `claudefullpool 1,2 manual`, `codexfullpool 1,2 resume`.

While the AI is running, type `status`, `switch` and `log` in a second terminal.

## At a usage limit

**Automatic** (the normal way): the conversation moves to the account with the most quota left and
goes on where it stopped. You don't have to do anything.

**Manual** (`claudefullpool manual`, `codexfullpool manual`): it asks you.

```
acct1 is used up. What do you want to do?
  1. Switch  Continue on acct2 (70% left).
  2. Wait    Stand by until acct1 resets (about 18:40), then continue.
  3. Stop    Do nothing. You can open the conversation again later.
```

**All accounts are used up:** it stands by until the first one resets, then continues by itself.
Keep the window open and the PC awake. With `1,2` it waits for account 1 or 2 and never uses another one.

Only subscription logins are used, never an API key and never paid extra usage.

## Updates

Every start of `claudefullpool` or `codexfullpool` first looks for a new version in this repository.
If there is one, it shows what is new and asks:

```
[update] A new version is available. What is new:
  - Windows: both tools now also run there
Do you want to update before starting? [Y/n]
```

Press Enter to update; it then starts with the new version. With `n` the installed version starts, and it
asks again at the next start.

- Where nobody can answer (in a script, or with `claudefullpool -p`), it updates without the question.
- Windows that are open keep running. Start them again to use the new version.
- This is about the two tools here. Claude Code updates itself. Codex stays as it is until you update it.
- Your logins, accounts and settings are never changed by an update.
- If GitHub can't be reached, the installed version starts and tells you so.
- If you changed the program files yourself, the update is not installed and it tells you so.

## Improve the tools (for maintainers)

Both tools are in **one folder**: your clone of this repository, for example `~/Desktop/ai-cli-pool`.
Change things only there.

| In this folder | What it is |
|---|---|
| `claudefullpool/` | the program for Claude Code, its [guide](claudefullpool/README.md) and its quick tests |
| `codexfullpool/` | the program for Codex and its [guide](codexfullpool/README.md) |
| `tests/` | the tests of both with the real Claude Code and the real Codex |
| `install.sh`, `update.sh` | the installer and the update of both |
| `windows/` | the same two tools for Windows, with their own programs, installer and tests: [guide](windows/README.md) |

The commands on your PC run from another copy, `~/.local/share/ai-cli-pool`. Never change files there:
it is updated from GitHub. So a half-finished change here can't break the windows you work in.

**How to do it**

1. Open the folder and start one of the tools:
   ```bash
   cd ~/Desktop/ai-cli-pool
   git pull
   claudefullpool
   ```
2. Say what you want, for example: *Read README.md first. Then improve … in both tools, run all tests and push.*
3. Run the tests. They use no quota and don't touch your accounts.
   - `claudefullpool/tests/run-tests.sh` (half a minute): `claudefullpool`, the updates and the installer.
   - `tests/run.sh` (about a minute): both tools with the real Claude Code and the real Codex.
   - `windows/tests/run.sh`: the same for the Windows version, on Linux. GitHub tests it on a real Windows
     after a push to the branch `windows-test`.
4. Commit and `git push`. Every PC is offered the new version at its next start.

**Rules**

- Everything pushed to `main` is offered to every user at their next start, and most will say yes. Push
  only when all tests pass, and never with `--force`.
- Both tools have the same commands and use the same words. A new feature belongs in both, and in both
  the Linux and the Windows version.
- Everything goes on by itself. Only `manual` asks, and a start when there is a new version.
- Only subscription logins: never an API key, never paid extra usage.
- This repository is public. Never commit logins, `accounts.conf`, `pool.conf`, `state/` or anything private.
- The title of a commit is shown to every user at the update, so write it for them.
