# claudefullpool: Claude Code on several accounts

Install, login and all commands: see the [first page](../README.md). This page has the details.

## The line at the bottom of Claude

```
acct1 (auto) │ 5h left 89% resets 18:40 │ week 2% used │ next: acct2 100% │ Opus 5.6 · ctx 29%
```

| Part | Meaning |
|---|---|
| `acct1` | the account of this window |
| `(auto)` | how it switches: `auto`, `manual` or `fixed`; with `1,2` also the accounts: `(auto · acct1+acct2)` |
| `5h left 89% resets 18:40` | what is left of the 5-hour quota, and when it is full again |
| `week 2% used` | used of the weekly quota |
| `swap at 5h 5%, week 6% left` | only if you set it: the [quota limit](../README.md#quota-limits) of this account |
| `next: acct2 100%` | where the conversation would go next |
| `Opus 5.6 · ctx 29%` | the model, and how full the conversation is |

## Switching

| | Automatic | `startwith 4` | `manual` | `fix 1` |
|---|---|---|---|---|
| Starts on | the account with the most quota left | account 4 if it has quota | the account with the most quota left | account 1 |
| From 95% on, with your next message | moves to an account with more left | same as automatic | stays | stays |
| At your own limit (`setlimitquota`) | moves by itself, also in the middle of the work | same as automatic | does not count | does not count |
| At the real limit | moves by itself | moves by itself | asks you | moves by itself |

Both `claudefullpool 1,4 startwith 4 resume` and `claudefullpool 1,4 resume startwith 4`
let you choose a conversation and start it on account 4. Only accounts 1 and 4 take part.
Add `manual` before `resume` to decide when to switch.

At a limit Claude closes and opens again on the next account with the same conversation. You see:

```
────────────────────────────────────────────────────────────
 acct1 reached its usage limit (free again about 18:40).
 Continuing the same conversation on acct2 (70% left).
────────────────────────────────────────────────────────────
 Starting in 5s — press Ctrl+C to stop here.
```

Claude then gets a message to check where the work stands and to go on from there. The model, the
effort and plan mode stay as you chose them.

Commands that Claude has started keep running, also a training of many hours: see
[long commands and training](../README.md#long-commands-and-training). While one runs, `claudefullpool` can't
read a mode that you chose with shift+tab after your last message. Then `switch` starts Claude in plan mode, to be
safe, and tells you.

Claude Code itself asks "This session belongs to another account" before another account goes on with
a conversation. `claudefullpool` turns this question off, so a switch never waits for you.

If all accounts are used up, you see a countdown to the first reset. Then it goes on by itself.
To use another account earlier, log it in and type `claudefullpool switch 3` in a second terminal.
`switch` also works in the middle of an answer: the work goes on by itself.

An account whose login no longer works is skipped too, until you log it in again with its number, such as `claudefullpool login 2`.

## While Claude is running

Inside Claude, type `!` first: `! claudefullpool status`, `! claudefullpool switch`, `! claudefullpool log`.
Or use a second terminal. If several windows are open, `switch` shows them and you choose one.

## Conversations

All accounts share one list of conversations, so every account can go on with every conversation.

```bash
claudefullpool resume           # choose from the list
claudefullpool resume <id>      # open one, from any folder (the id is shown when you close Claude)
claudefullpool continue         # the last one in this folder
```

## Accounts

Use `claudefullpool login` to add an account. To renew or replace an existing login, check the email
with `claudefullpool accounts list` and specify its number, for example `claudefullpool login 2`.
If the browser uses another account, open the link in a private window.

Open `claudefullpool accounts` to [reorder accounts](../README.md#3-manage-accounts).
Use `claudefullpool logout` to pick one to sign out. The remaining accounts are renumbered automatically.
Named accounts such as `work` keep their names. Close the account's Claude windows before signing out or
replacing its login. Signing out of the default profile also signs out plain `claude`.

New profiles use the settings from the shared Claude folder. Moving accounts leaves the folders and
`accounts.conf` intact. The local `state/account-order` file maps your current numbers to the original profiles.

**Rules it always keeps:**

- Never an API key. `ANTHROPIC_API_KEY` and similar variables are removed before Claude starts.
- An account with an API key, or with *paid extra usage* turned on, is never used.
- Two accounts with the same login share one quota. `login` and `doctor` tell you.

## Good to know

- **"Trust this folder?"** Claude asks this once for each new folder, also in yolo mode. Choose
  *Yes*. The answer then counts for all accounts, so it can't stop a switch.
- **Don't start in your home folder.** There, Claude asks that question every time, and a switch would
  wait for your answer.
- Right after a switch the new account reads the whole conversation once. A long conversation costs
  more quota at that moment; `/compact` makes it shorter.
- The quota numbers are updated while a Claude window of that account is open. Claude.ai in the
  browser uses the same quota, but that is only seen at the real limit.

## Settings

The file `pool.conf` is made at the first setup and explains every line. The most useful ones:

| Setting | Normal value | What it does |
|---|---|---|
| `YOLO` | `1` | `1` = full permission, no questions. `0` = Claude asks. |
| `SWITCH_AT` | `95` | when this much (%) is used, your next message goes to another account. `off` = only at the real limit. An account with a 5H [quota limit](../README.md#quota-limits) uses that instead. |
| `SWITCH_COUNTDOWN` | `5` | seconds before an automatic switch |

## More commands

Both launchers share the [optional manual lock and recovery key](../README.md#manual-lock).
Use `claudefullpool lock` to set it up and `claudefullpool unlock` to regain access.
Use `claudefullpool version` to check the installed [channel](../README.md#development-builds).


| | |
|---|---|
| `claudefullpool fix 1` | start on account 1 and stay there until its real limit |
| `claudefullpool reset 1` | forget that account 1 was used up (`reset all` = all accounts) |
| `claudefullpool setup` | repair: puts the settings, hooks and the command back |
| `claudefullpool add work ~/.claude-work` | an account with its own name and folder |
| `claudefullpool --model sonnet` | options that it doesn't know go to Claude |

## If something is wrong

| Problem | What to do |
|---|---|
| Anything | `claudefullpool doctor` shows the problem and the command that repairs it |
| It did not switch | `claudefullpool log 50` shows what happened |
| "used up", but the account works again | `claudefullpool reset 1` |
| "logged out" | `claudefullpool login 1` |
| "Start claudefullpool from a normal terminal" | you typed it inside Claude; open a second terminal |

## How it works

1. It starts Claude with the config folder of the chosen account (`~/.claude`, `~/.claude-account2`, …).
2. The script for the line at the bottom saves the quota numbers that Claude Code gives it.
3. At a limit, Claude runs the hook `hooks/stop-failure.sh`. It notes when the account is free again,
   leaves the id of the conversation, and closes Claude.
4. `claudefullpool` chooses the next account and starts Claude with `--resume <id>`.
   A limit that you set is checked by the hook `hooks/tool-batch.sh` after every step, and with your next message.
   While a command runs, Claude is ended hard, because at a normal end it stops its commands.
5. `projects/` and `file-history/` of every account are links to `~/.claude`, so the conversation is there.

| File | What it is |
|---|---|
| `claudefullpool` | the command |
| `lib/common.sh` | shared code: choosing accounts, quota numbers, the no-API rule |
| `hooks/` | the line at the bottom, and what Claude runs at the start, with your message, after a step, after an answer and at a limit |
| `accounts.conf`, `pool.conf`, `state/` | your accounts, settings and quota numbers; they stay on your PC |
| `tests/run-tests.sh` | tests with a fake Claude: no network, no quota, your accounts are not touched |
| [`../tests/`](../tests/run.sh) | the same with the real Claude Code |

Needs Linux with bash 5 or newer, Python 3.9 or newer for account management, `git`, `jq`, `rsync` and Claude Code 2.1.332 or newer. The Windows
version has its own folder: see the [Windows guide](../windows/README.md).
