# AI CLI Pool

Use several subscription accounts with one command. When an account reaches its usage
limit, the same conversation continues on another account.

| Tool | For | Guide |
|---|---|---|
| `claudepool` | Claude Code | [claudepool/README.md](claudepool/README.md) |
| `codexfullpool` | OpenAI Codex CLI | [codexfullpool/README.md](codexfullpool/README.md) |

> **Warning:** both tools start in yolo mode: the AI can run commands and change files
> without asking first. Use them only on a PC and in projects where that is OK.

## Install

Clone this repository to a place where it can stay. The commands link to it.

```bash
git clone https://github.com/VMatee/ai-cli-pool.git
cd ai-cli-pool
```

**claudepool** needs Linux, bash 5, `git`, `jq`, `rsync` and Claude Code 2.1.332 or newer:

```bash
./claudepool/claudepool setup
claudepool add 2           # log in each extra account (opens the browser)
claudepool doctor          # check everything
```

**codexfullpool** needs Linux or macOS, `git` and Python 3.9 or newer:

```bash
./codexfullpool/install.sh
codexfullpool 1 login      # then 2 login, 3 login
codexfullpool --status
```

## Updates are automatic

Every time you start `claudepool` or `codexfullpool`, it first gets the latest version from
the `main` branch of this repository, then starts on that version. You don't need to do anything.

- To update without starting: `claudepool update` or `codexfullpool update`. Both update both tools.
- Windows that are already open keep running. Restart them to use the new version.
- If GitHub can't be reached, the installed version starts and a message tells you.
- Your accounts, logins and settings are never changed by an update.
- If you edited the program files, the update is not installed and a message tells you.
- Only a `git clone` can update itself. A zip or a copied folder can't.

### Moving from an older copy

For claudepool, remove the old copy's hooks first:

```bash
claudepool uninstall                                  # the old copy; conversations are kept
git clone https://github.com/VMatee/ai-cli-pool.git
cp OLD-FOLDER/accounts.conf OLD-FOLDER/pool.conf ai-cli-pool/claudepool/
./ai-cli-pool/claudepool/claudepool setup
```

For codexfullpool, run `./codexfullpool/install.sh` from the clone. It replaces the old links and keeps your logins.

## For maintainers

Everything pushed to `main` reaches every user the next time they start a tool, and it runs
without approval prompts. Run `claudepool/tests/run-tests.sh` before you push, and never commit logins.
