# claudepool — Claude Code on several accounts

`claudepool` runs Claude Code (yolo mode) across several Claude subscription accounts:

- It starts Claude on the account with the **most 5-hour quota left**.
- When that account hits its usage limit, the **same conversation continues on another
  account** — automatically, or after asking you (your choice).
- All accounts **share one conversation history**, so any account can open any conversation.
- It only uses subscription logins — **never an API key**.

## Quick start

```bash
claudepool                 # start Claude on the best account
claudepool status          # see the quota of every account
claudepool help            # all commands
```

To install it on a new PC:

```bash
git clone https://github.com/VMatee/ai-cli-pool.git
cd ai-cli-pool/claudepool
./claudepool setup         # hooks + status bar, shared conversations, installs the command
claudepool add 2           # log in each extra account (opens the browser)
claudepool doctor          # every line should be ✓
```

It updates itself from GitHub every time it starts
([details](../README.md#updates-are-automatic)).

Needs: Linux, bash 5, `git`, `jq`, `rsync`, Claude Code 2.1.332 or newer (tested on 2.1.332).

---

## Daily use

Run these in the project folder you want to work in — Claude keeps conversations per folder.

```bash
claudepool                  # new conversation on the best account
claudepool resume           # pick an old conversation from a list (from every account)
claudepool resume <id>      # open one conversation (ids are shown in: claudepool log)
claudepool continue         # open the last conversation in this folder
claudepool status           # quota of every account, and which one is next
```

### The status bar

Every Claude window shows this line at the bottom:

```
acct1 (auto) │ 5h left 89% resets Mon 01:00 │ week 2% used │ next: acct2 22% │ Opus 5.5 · ctx 29%
```

| Part | Meaning |
|---|---|
| `acct1` | the account this window uses |
| `(auto)` | the mode (see [Modes](#modes)), plus the account group if you used one, e.g. `(auto · acct1+acct2)`. Plain `claudefull` windows show no mode. |
| `5h left 89% resets Mon 01:00` | 5-hour quota left on this account, and when it resets |
| `week 2% used` | weekly quota used |
| `next: acct2 22%` | where the conversation would go next |
| `Opus 5.5 · ctx 29%` | the model, and how full the conversation's context is |

---

## Modes

| Command | Status bar | Early switch at 95% | At the real limit |
|---|---|---|---|
| `claudepool` | `(auto)` | yes | switches automatically (5 s countdown) |
| `claudepool fix acct1` | `(fixed)` | no — stays on acct1 | switches automatically |
| `claudepool fix acct1 switchoff` | `(fixed, ask)` | no — stays on acct1 | **asks you** first |

`resume` and `continue` work with every mode:

```bash
claudepool fix acct1 resume                 # pick a conversation, stay on acct1
claudepool fix acct1 switchoff continue     # last conversation, stay on acct1, ask at the limit
claudepool fix acct1 switchoff resume <id>  # one conversation, stay on acct1, ask at the limit
```

The mode stays the same after a switch (a `fixed` conversation stays `fixed` on the new account).

A number means that account everywhere: `1` = acct1, `2` = acct2 … so `claudepool fix 1` is
the same as `claudepool fix acct1`.

### Use only some accounts (account groups)

Put a group of account numbers first. Only those accounts take part in that run — for
starting, switching and waiting. The other accounts are left alone.

```bash
claudepool 1,2                      # only acct1 and acct2 (like claudefull + claudefull2)
claudepool 3,4 resume               # pick a conversation, use only acct3 and acct4
claudepool 1,2 fix 1 switchoff      # start on acct1, ask at its limit, the only other choice is acct2
```

If every account in the group is limited, claudepool waits for one of them to reset; it never
moves outside the group. The status bar shows the group: `(auto · acct1+acct2)`.

### Early switch (auto mode only)

When a turn **finishes** and the account has used **95%** of its 5-hour quota, claudepool
moves the conversation to an account with more quota left — between turns, so you are not
cut off in the middle of the next one. Nothing is sent to Claude; you just keep typing.
Change the point with `SWITCH_AT` in `pool.conf` (`off` = only switch at the real limit).

### At the real limit — auto (`claudepool`, `claudepool fix acct1`)

```
────────────────────────────────────────────────────────────
 acct1 hit its usage limit (usable again about 23:01)
 Continuing the same conversation on acct2 (5h left 70%).
 conversation 988e2f29-c908-43f1-a844-d9a4c2dabda7
────────────────────────────────────────────────────────────
 Starting in 5s — press Ctrl+C to stop here.
```

Claude restarts on the account with the most 5-hour quota left, with the same conversation,
and gets a message to check where the work stands and continue from where it stopped.

### At the real limit — ask (`claudepool fix acct1 switchoff`)

```
────────────────────────────────────────────────────────────
 acct1 hit its usage limit (usable again about 23:01)
 Switch this conversation to another account?
   y = yes, continue on acct2 (5h left 70%)   ← Enter
   w = no, wait for acct1 to reset, then continue here (about 23:01)
   q = no, stop now
────────────────────────────────────────────────────────────
 Your choice [Y/w/q]:
```

| Answer | What happens |
|---|---|
| **Enter** or `y` | the conversation continues on the account with the most 5-hour quota left |
| `w` | claudepool waits until acct1 resets, then continues on acct1 |
| `q` | stops, and prints the command to continue later |

### When every account is limited

claudepool shows a countdown to the first reset, waits, then continues. Ctrl+C stops it and
prints the command to continue later (`claudepool resume <id>`).

---

## While Claude is running

You don't need to `/exit` Claude to use claudepool:

| Where | What you can run |
|---|---|
| **Inside Claude** — type `!` first | `! claudepool status` · `! claudepool log` · `! claudepool switch` |
| **A second terminal tab** (Claude keeps running) | any command, e.g. `claudepool status` |
| **A normal terminal only** | starting Claude (`claudepool`, `resume`, `continue`, `fix`), `add`, `login` |

`claudepool switch` moves the conversation to another account right now (no question asked).
It works only in a window started with `claudepool`. In a `claudefull` window: type `/exit`,
then `claudepool continue` — the same conversation continues, now with auto-switch.

---

## Accounts

Accounts are listed in `accounts.conf` (one per line: `name  config-folder`):

```
acct1     ~/.claude
acct2     ~/.claude-account2
```

| Command | What it does |
|---|---|
| `claudepool add 3` | create `~/.claude-account3` (acct3), log it in, finish Claude's first start |
| `claudepool login 1` | change the Claude login of an account (see below) |
| `claudepool reset 1` | forget that an account was limited (`all` = every account) |
| `claudepool doctor` | check every account (login, no API key, hooks, shared conversations) |

A new account copies acct1's settings, shares the conversations and gets the hooks.
The login is always a subscription login (`claude auth login --claudeai`).
Each new account must be a **different** Claude login (another email) — `claudepool doctor`
warns if two accounts are the same login. Accounts 5 and 6 work the same way: `claudepool add 5`.

### Change the login of an account

To make acct1 use a different Claude account (another email):

1. Close every Claude window of acct1 (`/exit`) — that includes `claudefull` windows.
   claudepool refuses while one is open, because an open window would save the old login back.
2. In a normal terminal:

   ```bash
   claudepool login 1                            # browser opens: sign in with the new account
   claudepool login 1 --email new@example.com    # the same, with the email filled in
   ```

   If the browser is signed in to another Claude account, open the link in a private window.
3. claudepool shows the old and the new login, clears acct1's old quota numbers, and warns
   if the new login is the same as another account.

Conversations and settings are kept — only the login changes.

### Rules claudepool enforces

- **No API key, ever.** `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`,
  `ANTHROPIC_BASE_URL` and the Bedrock/Vertex/Foundry switches are removed before Claude starts.
- An account is **never picked** if it has an API key (`apiKeyHelper`, an API key in its
  settings, or an API-key login), has **paid extra usage turned on**, is not logged in, or
  never finished Claude's first start.
- `claudepool doctor` warns if two accounts are the same Claude login.
- Folder trust is copied from another account before Claude starts (when that account has no
  other window open), so no "trust this folder?" question stops an automatic switch.

---

## All commands

| Command | What it does |
|---|---|
| `claudepool` | start Claude on the best account |
| `claudepool resume [id]` | pick an old conversation from a list, or open one by id |
| `claudepool continue` | open the last conversation in this folder |
| `claudepool fix <account> [switchoff]` | stay on one account (see [Modes](#modes)); `fix 1` = `fix acct1` |
| `claudepool 1,2 <command>` | use only acct1 and acct2 in this run (see [account groups](#use-only-some-accounts-account-groups)) |
| `claudepool <claude options>` | pass any claude option, e.g. `claudepool --model sonnet` |
| `claudepool status` | quota table |
| `claudepool switch` | move the running conversation to another account now |
| `claudepool log [n]` | last n events: starts, limits, switches, conversation ids |
| `claudepool add <name>` | add an account |
| `claudepool login <name>` | change the Claude login of an account |
| `claudepool reset <name\|all>` | forget that an account was limited |
| `claudepool setup` | install hooks + status bar, share conversations (safe to re-run) |
| `claudepool doctor` | check everything |
| `claudepool update` | get the latest version now (also done at every start) |
| `claudepool uninstall` | remove hooks + status bar from all accounts |
| `claudepool help` | short help |

## Settings (`pool.conf`)

`claudepool setup` creates `pool.conf` from `pool.conf.example`. Updates never change your `pool.conf`.

| Setting | Default | What it does |
|---|---|---|
| `SWITCH_AT` | `95` | early switch: % of the 5-hour quota used, checked when a turn ends. `off` = never. Not used by `fix`. |
| `YOLO` | `1` | start Claude with `--dangerously-skip-permissions` |
| `SWITCH_COUNTDOWN` | `5` | seconds before an automatic switch (time to press Ctrl+C) |
| `WAIT_POLL` | `30` | when every account is limited, check again every this many seconds |
| `SHARED_HOME` | `~/.claude` | the folder whose conversations every account shares |
| `SHARED_DIRS` | `projects file-history` | the folders that are shared |
| `CONTINUE_PROMPT` | (text) | the message Claude gets after a limit cut a turn off |
| `RESET_MARGIN` | `60` | seconds added to a reset time, to be safe |

---

## How it works

1. **Pick.** `claudepool` picks the usable account with the most 5-hour quota left
   (ties: fewer Claude windows open on it, then less weekly use) and starts Claude with
   that account's config folder (`CLAUDE_CONFIG_DIR`).
2. **Watch.** The status bar script runs inside every Claude window and saves that account's
   quota numbers. Claude Code sends them to the status bar (`rate_limits`).
3. **Limit.** When a turn fails with a usage limit, Claude runs the `StopFailure` hook. It marks
   the account limited until its reset time, writes a handoff note with the conversation id,
   and stops Claude with SIGTERM (Claude's normal shutdown).
4. **Continue.** claudepool reads the handoff note, picks the next account (or asks you), and
   starts Claude again with `--resume <conversation id>`.
5. **Shared history.** Every account links `projects/` (conversations) and `file-history/`
   (rewind checkpoints) to `~/.claude`, so the new account sees the whole conversation.

### Files

| File | Role |
|---|---|
| `claudepool` | the command |
| `lib/common.sh` | shared code: picking accounts, quota numbers, the no-API checks |
| `hooks/statusline.sh` | status bar; saves each account's quota numbers |
| `hooks/stop-failure.sh` | at a usage limit: mark the account, hand the conversation over |
| `hooks/stop.sh` | early switch at 95% when a turn ends (auto mode) |
| `hooks/session-start.sh` | remembers the open conversation (for `claudepool switch`) |
| `accounts.conf` | your accounts (created by `setup`, stays on your PC) |
| `pool.conf` | your settings (created by `setup`, stays on your PC) |
| `../update.sh` | gets the latest version from GitHub |
| `tests/run-tests.sh` | offline tests |
| `tests/fake-claude` | a stand-in for Claude used by the tests |

### The `state/` folder (created automatically)

| Path | Contents |
|---|---|
| `state/usage/<account>.json` | last known quota numbers of each account |
| `state/limited/<account>` | "limited until" time of an account |
| `state/pool.log` | event log (`claudepool log`) |
| `state/backups/` | `settings.json` backups, and the old acct2 conversation folders |
| `state/debug/` | last status-bar input and last limit error, for troubleshooting |
| `state/handoff/`, `state/runs/`, `state/claims/` | short notes between the hooks and claudepool |

---

## Testing

- `tests/run-tests.sh` runs **137 offline tests** with a fake Claude in a temporary home
  folder. No network, real accounts untouched, no quota used.
- Checked with the **real Claude**: picking an account, the hooks finding the real Claude
  process, a conversation started on acct1 continued on acct2 with full memory, and folder
  trust copied to acct2 before it opened a new folder.
- **Real usage limits (Dec 2026):** the limit hook caught every real 5-hour limit and read the
  reset time from Claude's message ("You've hit your 5-hour limit · resets 1am"). These all
  happened in plain `claudefull` windows, so they were only recorded, as designed.
- **Not seen for real yet:** a limit inside a `claudepool` window (the automatic switch). The
  first time it happens, run `claudepool log` and check for a `LIMIT` line followed by a `START`
  line on another account.

## Good to know

- After a switch, the new account reads the whole conversation once without cache, so a long
  conversation uses more quota right after a switch. `/compact` helps.
- Chatting on claude.ai (web/desktop) uses the same quota, but the status bar can't see it.
  The limit hook still catches the real limit.
- Quota numbers update while a Claude window of that account is open. An account not used
  for a while counts as 100% once its reset time has passed.
- Claude windows that were already open load new hooks only after a restart (the status bar
  loads right away).
- `claudefull` / `claudefull2` still work as before, without auto-switch.

## Troubleshooting

| Problem | What to do |
|---|---|
| Something looks wrong | `claudepool doctor` — it shows the problem and the command to fix it |
| An account shows "limited" but works again | `claudepool reset 1` |
| "conversations not shared yet" | close that account's Claude windows, then `claudepool setup` |
| "first start not finished" | `claudepool login 3` |
| A switch did not happen | `claudepool log 50` and `state/debug/stop-failure-last.json` |
| "Start claudepool from a normal terminal" | you typed it inside Claude; open a terminal tab instead |
| Check that the code still works | `tests/run-tests.sh` (all tests should pass) |

## Uninstall

```bash
claudepool uninstall
```

Removes the hooks, the status bar and the `claudepool` command. The conversations stay shared
in `~/.claude/projects`, so nothing is lost. Settings backups are in `state/backups/`.
