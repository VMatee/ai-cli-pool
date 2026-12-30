# codexfullpool: Codex on several accounts

Install, login and all commands: see the [first page](../README.md). This page has the details.

## Login check at startup

Since 1.0.3, `codexfullpool` asks Codex to check the selected ChatGPT logins before opening a
new or resumed chat. Codex can renew an expired login automatically. If it rejects the login,
for example with a workspace routing error (401 Unauthorized), the terminal shows the account
number and email.

- **r** opens the usual sign-in flow for that account. The pool checks the new login and continues
  your original command, including any first message or conversation you selected.
- **l** opens the normal logout confirmation. Check the email and type **y** to confirm.
  The command ends after logout because account numbers can change. Review the new list before starting again.
- **s** skips the rejected account for this session when another selected account is available.
  `fix 2` requires account 2, so you cannot skip it.
- **Enter** or **q** quits without changing the login.

Without an interactive terminal, the pool prints the commands to repair the login and skips the
rejected account when possible. It stops if no selected account remains or the fixed account failed.
A temporary quota outage alone does not trigger a login prompt.

## Switching

| | Automatic | `startwith 4` | `manual` | `fix 1` |
|---|---|---|---|---|
| Starts on | the account with the most quota left | account 4 if it has quota | the account with the most quota left | account 1 |
| From 95% on, with your next message | moves to an account with more left | same as automatic | stays | stays |
| At your own limit (`setlimitquota`) | moves by itself, also in the middle of the work | same as automatic | does not count | does not count |
| At the real limit | moves by itself | moves by itself | asks you | moves by itself |

Both `codexfullpool 1,4 startwith 4 resume` and `codexfullpool 1,4 resume startwith 4`
let you choose a conversation and start it on account 4. Only accounts 1 and 4 take part.
Add `manual` before `resume` to decide when to switch.

At a limit Codex stays open and only the account behind it changes. You see it in the conversation:

```
■ acct1 reached its usage limit.
■ Continuing on acct2 (70% left).
```

Codex then gets a message to check where the work stands and to go on from there.

Commands that Codex has started keep running, also a training of many hours. At a
[limit that you set](../README.md#quota-limits), the account usually changes while a command runs, so the
work goes on without a break.

If all accounts are used up:

```
■ All accounts are used up. Standing by until 18:40 (acct2), then this continues by itself. Keep this window open.
```

To use another account earlier, log it in and type `codexfullpool switch 3` in a second terminal.
`switch` also works in the middle of an answer: the work goes on by itself.

An account whose login no longer works is skipped too, until you log it in again with its number, such as `codexfullpool login 2`.

## While Codex is running

Use a second terminal for `codexfullpool status`, `codexfullpool switch` and `codexfullpool log`.
If several windows are open, `switch` shows them and you choose one.

## Conversations

New conversations are kept in `~/.codexfullpool`, so every account can go on with every conversation.
`resume` also shows the ones you made earlier with plain `codex`.

```bash
codexfullpool resume            # choose from the list of this folder; type a word to filter it
codexfullpool resume --all      # the same, from all folders
codexfullpool resume <id>       # open one, from any folder (the id is shown when you close Codex)
codexfullpool continue          # the last one in this folder
```

## Accounts

Use `codexfullpool login` to add an account. To renew or replace an existing login, check the email
with `codexfullpool accounts list` and specify its number, for example `codexfullpool login 2`.
If the browser uses another account, open the link in a private window.

Open `codexfullpool accounts` to [reorder accounts](../README.md#3-manage-accounts).
Use `codexfullpool logout` to pick one to sign out. The remaining accounts are renumbered automatically.
The profile folders (`~/.codex`, `~/.codex-account2`, …) keep their original names. The row marked
`[default profile]` shares its login with plain `codex`. The order is in `~/.codexfullpool/pool/account-order`.

For a PC without a browser, run `codexfullpool login --device-auth`.

**Rules it always keeps:**

- Never an API key, only ChatGPT logins.
- Two accounts with the same login share one quota, so only one of them is used. `login` and
  `doctor` tell you.

## Good to know

- It uses your normal Codex settings (`~/.codex/config.toml`), unless `~/.codexfullpool/config.toml` is a
  file of its own.
- Reading the quota with `status` costs no quota.
- `codexfullpool` was tested with Codex 0.179.0 to 0.180.0. It uses a part of Codex that can change in a
  newer version. If something stops working after `codex update`, run `codexfullpool doctor`.

## More commands

Both launchers share the [optional manual lock and recovery key](../README.md#manual-lock).
Use `codexfullpool lock` to set it up and `codexfullpool unlock` to regain access.
Use `codexfullpool version` to check the installed [channel](../README.md#development-builds).


| | |
|---|---|
| `codexfullpool fix 1` | start on account 1 and stay there until its real limit |
| `codexfullpool "fix the login page"` | start with a first message |
| `codexfullpool -m gpt-6.3-astra` | options that it doesn't know go to Codex |

## If something is wrong

| Problem | What to do |
|---|---|
| Anything | `codexfullpool doctor` shows the problem and the command that repairs it |
| It did not switch | `codexfullpool log 50` shows what happened |
| Login rejected for account 2 | `codexfullpool login 2` or `codexfullpool logout 2` |
| "could not read the quota" | Retry later or run `codexfullpool doctor` |

## How it works

1. It starts Codex's own server without a login of its own, and Codex's normal screen, and passes the messages
   between the two.
2. It gives the server the login of the chosen account. When a turn ends with a usage limit, it gives
   the server the login of the next account and sends "continue" to the same conversation.
3. The logins stay in the folders of the accounts. It renews them when they get old, as Codex does.

| File | What it is |
|---|---|
| `codexfullpool` | the command: looks for a new version, then starts the program |
| `codexfullpool.py` | the program |
| `vendor/` | the Python package `websockets`, so that nothing has to be installed |
| `config/config.toml` | the Codex settings for a new account |
| `install.sh` | only for PCs that have the first version |
| [`../tests/`](../tests/run.sh) | tests with the real Codex: no network, no quota, your accounts are not touched |

Needs Linux (or macOS, not tested), `git`, Python 3.9 or newer and Codex 0.179.0 or newer. The Windows
version has its own folder: see the [Windows guide](../windows/README.md).
