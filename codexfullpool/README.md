# codexfullpool: Codex on several accounts

Install, login and all commands: see the [first page](../README.md). This page has the details.

## Switching

| | Automatic | `manual` | `fix 1` |
|---|---|---|---|
| Starts on | the account with the most quota left | the same | account 1 |
| From 95% on, with your next message | moves to an account with more left | stays | stays |
| At the real limit | moves by itself | asks you | moves by itself |

At a limit Codex stays open and only the account behind it changes. You see it in the conversation:

```
■ acct1 reached its usage limit.
■ Continuing on acct2 (70% left).
```

Codex then gets a message to check where the work stands and to go on from there.

If all accounts are used up:

```
■ All accounts are used up. Standing by until 18:40 (acct2), then this continues by itself. Keep this window open.
```

To use another account earlier, log it in and type `codexfullpool switch 3` in a second terminal.
`switch` also works in the middle of an answer: the work goes on by itself.

An account whose login no longer works is skipped too, until you run `codexfullpool login` for it.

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

`codexfullpool login 3` makes account 3 if it is new and logs it in. Account 1 is the login of plain
`codex` (`~/.codex`), the others are in `~/.codex-account2`, `~/.codex-account3`, …

**Another login for an account:** `codexfullpool login 1` again. Your conversations stay. If the
browser is signed in to another ChatGPT account, open the link in a private window.

**No browser on this PC** (for example over SSH): `codexfullpool login 1 --device-auth`.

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
| "logged out" or "could not read the quota" | `codexfullpool login 1` |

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
