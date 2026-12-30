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

The default installation and automatic updates follow **stable** (`main`). The first stable
release is [v1.0.0](https://github.com/VMatee/ai-cli-pool/tree/v1.0.0). The manual lock and
`version` commands start with **1.0.1**, [quota limits](#quota-limits) with **1.0.2** and
[Codex login checks](codexfullpool/README.md#login-check-at-startup) with **1.0.3**.
To try a version before it is stable, see [Development builds](#development-builds).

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

Run the command for your tool once per account. Each time, sign in with a different
account in the browser. The pool chooses the first free number for you.

```bash
claudefullpool login
```

```bash
codexfullpool login
```

At a switch the next account gets the whole conversation, also what was read from your files. So use
only accounts together that may see the same work.

## 3. Manage accounts

Run `claudefullpool accounts` or `codexfullpool accounts` to see the numbers and emails.
The two tools keep separate lists. Close that tool's pool windows before saving changes or signing out.

```
  codexfullpool  /  Accounts      2 of 3

   acct1      home@example.com  [default profile]
 > acct2      work@example.com
   acct3      team@example.com

  ↑ ↓  select    u  move up    d  move down
  l  log out     Enter or q  done
```

- Use **↑** and **↓** to select a row. Press **u** or **d** to move it. **Enter** saves the new numbers and **q** discards the preview.
- Press **l** to log out, or run `logout` to open the picker directly. Check the email and type **y** to confirm. Enter cancels.
- **Numbers close up automatically.** If you log out of 2 in a list of 1, 2, 3, the old 3 becomes 2.
  Your next `login` gets 3. Use `login 2` only when you want that particular slot, since it can replace an existing login.
- Conversations, settings and profile folders stay in place. Signing out of the row marked
  `[default profile]` also signs out plain `claude` or `codex`, even if you moved it away from number 1.
- Use the new numbers in commands and scripts. Automatic selection still uses the account with the most quota left.

## 4. Start

In your project folder, type `claudefullpool` or `codexfullpool`.

If Codex rejects a saved login, `codexfullpool` shows the account before opening the chat.
Press **r** to log in again, **l** to review and confirm logout, or **Enter** to quit.
When another selected account is available, **s** skips the rejected account for this session.

## All commands

Run `codexfullpool help` or `claudefullpool help` for the full list of pool commands,
examples and aliases on your platform. Both tools also accept `-h` and `--help`.
Use `codex --help` or `claude --help` for the underlying program's options.

The commands below work with both tools.

| | What it does |
|---|---|
| *(nothing)* | start on the account with the most quota left; switch by itself at a limit |
| `1,2` | use only accounts 1 and 2 |
| `1,4 startwith 4` | start on account 4 and switch to account 1 when 4 runs low |
| `startwith 4` | start on account 4 and keep all accounts available |
| `fix 4` | start on account 4 and wait for the actual limit before switching |
| `1` | use only account 1 |
| `auto` | switch automatically (the default) |
| `manual` | ask me before switching |
| `resume` | choose an old conversation and go on with it |
| `resume ID` | open the conversation with the given ID |
| `continue` | open the last conversation in this folder |
| `login` | add an account at the first free number |
| `login 1` | log in account 1, or give it another login |
| `accounts` | show the menu for moving accounts and signing out |
| `accounts list` | print account numbers and emails without opening the menu |
| `move 3 up` | move account 3 up one place immediately. Also accepts `move 3 down` or `move 3 1` to put it first |
| `logout` | choose an account to sign out, or use `logout 2` to confirm a specific account |
| `logout 2 --yes` | sign out the current number 2 without a prompt. Check the number before using this in a script |
| `status` | quota of every account |
| `switch` | move the open conversation to another account now (`switch 2` = to account 2) |
| `1,2 startwith 1 setlimitquota` | set how much quota each account keeps, then start. See [quota limits](#quota-limits) |
| `setlimitquota 1 5 6` | the same for account 1 without the menu: 5H 5% and weekly 6% |
| `setlimitquota list` | show the limits |
| `setlimitquota reset` | put the limits of all accounts back to 0% |
| `lock` | protect both pools and stop sessions |
| `lock status` | show whether the pools are locked |
| `unlock` | unlock both pools with your pool password |
| `unlock --recover` | set a new password using the saved key |
| `unlock --owner` | recover with your computer password if you enabled that option |
| `passwd` | change your pool password |
| `recovery regenerate` | replace a lost key after verifying your pool password |
| `resetfactory` | reset pool settings and account mappings with owner confirmation |
| `version` | show the installed version and channel |
| `update` | update a stable installation now |
| `doctor` | check that everything works |
| `log`, `log 50` | show the last 30 events or choose how many to show |
| `uninstall` | remove the command; logins and conversations stay |
| `help` | show all pool commands and examples for your tool |

You can combine them: `claudefullpool 1,2 manual`, `codexfullpool 1,2 resume setlimitquota`.

You can put `startwith 4` and `setlimitquota` before or after `resume`. Both orders start on account 4 and
keep account 1 available for switching.

```bash
codexfullpool 1,4 startwith 4 resume
codexfullpool 1,4 resume startwith 4

claudefullpool 1,4 startwith 4 resume
claudefullpool 1,4 resume startwith 4
```

Choose a conversation from the list. If account 4 is already out of quota, the conversation
starts on account 1. If both are out, the pool waits for one to reset.

Use `startwith 4` on its own to keep all accounts available. With a list, the starting account
must be in that list. You can also use `startwith` before `continue`, or leave off `resume`
to start a new conversation.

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

## Quota limits

Normally an account works until its quota is finished. With `setlimitquota` it swaps earlier, so a part
of the quota stays unused. Add the word to your usual start:

```bash
claudefullpool 1,2 startwith 1 setlimitquota
codexfullpool 1,2 startwith 1 setlimitquota
```

```
  claudefullpool  /  Quota limits      1 of 2

  Swap to another account when this much quota is left.
  0% = use the account until its quota is finished (normal).

                 5H     WEEKLY
 > acct1      [  5%]      6%     home@example.com
   acct2         0%       0%     work@example.com

   Reset limits: all accounts back to 0%

  ↑ ↓  account    ← →  5H or weekly    0-9  type a number
  Enter  save and start    s  save only    q  cancel
```

Here account 1 works until only 5% of its 5-hour quota **or** 6% of its weekly quota is left. Then
account 2 goes on with the same conversation by itself, also in the middle of the work.

- The number is the quota that is **left**, not the quota that is used. **0%** is the normal way.
- **Reset limits** at the end of the list puts all accounts back to 0%.
- Without the menu: `setlimitquota 1 5 6` (account, 5H, weekly), `setlimitquota list`, `setlimitquota reset`.
- The limits are saved until you change them. Each tool has its own. A change also counts at once in
  windows that are open.
- An account at its limit rests until its quota resets. When every account is used up or at its limit, the
  pool stands by. To go on sooner, change the limits in another terminal.
- `switch 1` uses account 1 beyond its limit, because you asked for it.
- With `manual` and `fix` the limits do not count: they go on until the quota is finished.
- The quota is known only after each step of the AI. So a little less than your limit can be left.

## Long commands and training

A swap does not stop a command that the AI has started, such as a training of many hours. It keeps
running and keeps writing its output.

- **Codex** stays open at a swap, so its commands do not notice it.
- **Claude** closes and opens again. Its commands go on (since 1.0.2, before that they were stopped), and
  the next account is told what still runs, where the output is and how to wait for it.
- If you leave `claudefullpool` while such a command still runs, it asks whether to stop it. Enter lets it go on.
- Closing the terminal window, `lock` or a restart of the PC still ends it. Let a long training save checkpoints.

Two things of Claude can't be taken along. **Monitors** end. Claude is told so, and can start them again.
A **sub-agent** is part of Claude itself: at a limit that you set, the swap waits until it has finished. At the
real limit it is cut off, because the account can't go on.

## Manual lock

The lock is optional. There is **no automatic lock**. Without a manual lock, long-running jobs and
quota waits continue normally. One password covers both launchers for the same computer user.

1. Close any older pool windows first. Run `codexfullpool lock` or `claudefullpool lock` in a
   private terminal. On first use, verify your computer account and enter a new, unique pool
   password twice. Linux requires a password challenge through `su` for your own user. Windows
   needs your account password instead of your PIN. Setup stops if verification is unavailable.
2. Choose whether your computer password alone may recover the pool later. This option defaults
   to **no**. Enable it only if you alone know that password.
3. Move **`ai-cli-pool_recovery_key.txt`** from your Desktop to private storage, then confirm.
   Anyone with this file can set a new pool password. Check any cloud sync or backups of your
   Desktop. Existing files are kept and new exports get a numbered suffix if necessary.
   If you cancel, the new file is inactive and the previous settings still apply.
4. Later, `lock` immediately blocks new work, account access and updates. Sessions in this version
   stop, including quota waits. This can interrupt a turn. Saved conversations remain available.
   `help`, `version` and `lock status` still work.
5. Run either tool with `unlock`, then use `resume` to reopen a conversation. Lock state survives
   restarts and updates. Both launchers share a 30-second cooldown after 10 failed attempts.

**Forgot the password?** Run `codexfullpool unlock --recover` and enter the key at the hidden
prompt. You can also use `unlock --owner` if you opted in. Both methods issue a new recovery
file and invalidate the old key on success. Enter secrets only at the prompts. If you lose
every recovery method, the pools stay locked. Failed attempts never erase data.

**Reset settings.** Close both tools, unlock and run `claudefullpool resetfactory`. Enter the pool
password again, verify your computer account and type `RESET FACTORY`. This removes Claude pool
settings, its account list and quota caches, and the account order and quota limits of both tools. It keeps the lock setup,
native profiles, logins, conversation history, logs and projects. Run `claudefullpool setup` to
rebuild its default list. Re-add custom folders and check `accounts list` before using numbers.
For Claude quota data alone, use `claudefullpool reset 1` or `claudefullpool reset all`.

**Protection limits.** This guards the pool launchers. It cannot protect against someone controlling
your operating-system account or editing local files. Native Claude and Codex, old versions
(including 1.0.0) and already detached jobs operate independently. Use separate computer accounts
on shared machines. Keep `~/.ai-cli-pool/` private. It contains the lock state and hashed verifiers.
Deleting the security file can block access even with a recovery key.

## Development builds

Both commands share one installation. Close pool sessions before switching. Use the following
installer explicitly for development builds and run it again to update them. They skip automatic
updates and the ordinary `update` command leaves them alone.

**Linux**

```bash
curl -fsSL https://raw.githubusercontent.com/VMatee/ai-cli-pool/develop/install.sh | bash -s -- --develop
```

**Windows PowerShell**

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/develop/windows/install.ps1))) -Develop
```

Check with `codexfullpool version` or `claudefullpool version`. To return to stable, unlock first
and use the same installer above with `--stable` on Linux or `-Stable` on Windows in place of the
last argument. **Version 1.0.0 has no lock.** Close other terminals with old versions before relying
on the lock. Switching versions keeps local account folders.

## Updates

On stable, every start of `claudefullpool` or `codexfullpool` first looks for a new version in this repository.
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
| `common/pool_security.py`, `common/owner.py`, `common/pool_reset.py` | shared lock, computer verification and settings reset |
| `common/accounts.py` | account numbers and the terminal menu for both tools on both platforms |
| `common/quota_limits.py` | the quota limits and their menu, also for both |
| `common/cli_help.py` | the command reference shown by both launchers on both platforms |
| `tests/` | the tests of both with the real Claude Code and the real Codex |
| `install.sh`, `update.sh` | the installer and the update of both |
| `windows/` | the same two tools for Windows, with their own programs, installer and tests: [guide](windows/README.md) |

The commands on your PC run from another copy, `~/.local/share/ai-cli-pool`. Never change files there:
it is updated from GitHub. So a half-finished change here can't break the windows you work in.

**How to do it**

1. Work on `develop`. Keep `main` stable so existing installations can follow it safely.
2. Set the release number in `common/VERSION`. Run the tests in throwaway homes.
   - `python3 tests/security.py` checks lock setup, recovery, cooldown and reset safety.
   - `python3 tests/codex_startup.py` checks Codex login errors and account changes during startup.
   - `claudefullpool/tests/run-tests.sh` checks the Linux launcher, updates and installation.
   - `tests/run.sh` exercises both tools with the real programs and local stand-ins for the servers.
   - `windows/tests/run.sh` exercises the Windows code on Linux. Push to `windows-test` for
     native Windows checks in GitHub Actions.
3. Push tested work to `develop`. Publish a preview with an annotated tag such as
   `v1.0.1-dev.1`. Increment the final number for each preview. The tag workflow creates a
   GitHub prerelease. It never moves `main`.
4. After testing and approval, promote the exact tested commit. For example, for the first preview
   use the commands below from a clean checkout. This makes it available to stable users.

```bash
git fetch origin --tags
git switch main
git pull --ff-only origin main
git merge --ff-only v1.0.1-dev.1
git tag -a v1.0.1 -m "1.0.1 stable with manual lock and recovery"
git push --atomic origin main refs/tags/v1.0.1
```

**Rules**

- Everything pushed to `main` is offered to every user at their next start, and most will say yes. Push
  only when all tests pass, and never with `--force`.
- Both tools have the same commands and use the same words. A new feature belongs in both, and in both
  the Linux and the Windows version.
- Normal starts and switches are automatic. Prompts cover updates, rejected Codex logins,
  `manual` switches and commands still running when `claudefullpool` exits.
- Only subscription logins: never an API key, never paid extra usage.
- This repository is public. Never commit logins, `accounts.conf`, `pool.conf`, `state/` or anything private.
- The title of a commit is shown to every user at the update, so write it for them.
