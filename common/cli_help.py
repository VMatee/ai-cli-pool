"""User-facing commands for both pool launchers on Linux and Windows."""
import sys


def help_text(tool, *, color=False, windows=False, settings=None):
    claude = tool == "claudefullpool"
    program = "Claude Code" if claude else "Codex"
    bold, end = ("\033[1m", "\033[0m") if color else ("", "")
    lines = [f"{bold}{tool}{end} — {program} on several accounts",
             "  Starts in yolo mode by default (full permission, no questions).",
             "",
             f"  {tool} [LIST] [startwith N | fix N] [manual] [resume | continue]",
             "  Brackets mark optional parts. Try 1,4 for LIST and 4 for N."]

    def section(title):
        lines.extend(("", f"{bold}{title}{end}"))

    def command(args, description):
        example = f"{tool} {args}".rstrip()
        lines.append(f"  {example:<39}  {description}")

    section("Start in your project folder")
    command("", "Use the account with the most quota.")
    command("1", "Use only account 1.")
    command("1,4", "Use only accounts 1 and 4.")
    command("startwith 4", "Start on 4 and keep the whole pool.")
    command("1,4 startwith 4", "Start on 4 and switch to 1 as needed.")
    command("auto", "Switch automatically (default).")
    command("manual", "Ask before switching at a limit.")
    command("1,4 manual", "Ask when switching between 1 and 4.")
    command("fix 4", "Stay on 4 until its actual limit.")
    lines.extend((
        "",
        "  Choose a starting account from your list. If that account is already",
        "  out of quota, startwith tries another selected account. Automatic mode",
        "  can switch at 95% usage when another account has more quota left.",
        "  If all are out, keep the window open. The pool waits for the first reset",
        "  and continues automatically.",
    ))

    section("Quota limits — swap before the quota is finished")
    command("1,2 startwith 1 setlimitquota", "Set limits, then start.")
    command("setlimitquota", "The same for all accounts.")
    command("setlimitquota list", "Print the limits.")
    command("setlimitquota 1 5 6", "Account 1: 5H 5% and weekly 6%.")
    command("setlimitquota reset", "Put all limits back to 0%.")
    lines.extend((
        "  A limit is the part of the quota that stays unused. With 5H 5% and",
        "  weekly 6%, account 1 works until only 5% of its 5-hour quota or 6% of",
        "  its weekly quota is left. Then another account goes on by itself.",
        "  0% is normal: the account is used until its quota is finished.",
        "  Limits also count in windows that are open, but not with manual or fix.",
    ))

    section("Resume a conversation")
    command("resume", "Choose a conversation in this folder.")
    command("resume ID", "Open a conversation by its saved ID.")
    command("continue", "Open the last chat in this folder.")
    if not claude:
        command("resume --last", "Same as continue.")
        command("resume --all", "Choose a chat from any folder.")
    command("1,4 resume", "Choose a chat using only 1 and 4.")
    command("1,4 startwith 4 resume", "Choose a chat and start on 4.")
    command("1,4 resume startwith 4", "Same as the line above.")
    command("1,4 startwith 4 continue", "Open the last chat on 4.")
    command("1,4 manual resume", "Ask at a limit when using 1 and 4.")
    lines.append("  You can also write resume 1,4. Put manual before resume or continue.")

    section("Accounts")
    command("login", "Add a login at the first free number.")
    command("login 1", "Sign in or replace account 1.")
    if claude:
        command("login 1 --email EMAIL", "Fill in the email on the login page.")
        command("login 1 --sso", "Use single sign-on.")
        command("add work [FOLDER]", "Add a named account. Folder optional.")
        command("work,2 startwith work", "Use a name in place of a number.")
    else:
        command("login --device-auth", "Sign in without a local browser.")
        command("login 1 --device-auth", "Use a device code for account 1.")
        command("login 1 status", "Check whether account 1 is signed in.")
    command("accounts", "Open the move and sign-out menu.")
    command("accounts list", "Print account numbers and emails.")
    command("move 3 up", "Move account 3 up one place.")
    command("move 3 down", "Move account 3 down one place.")
    command("move 3 1", "Move account 3 to position 1.")
    command("logout", "Choose an account to sign out.")
    command("logout 2", "Confirm signing out account 2.")
    command("logout 2 --yes", "Sign out 2 without confirmation.")
    lines.append("  Moving or signing out can change account numbers. Check accounts list.")
    if not claude:
        lines.extend((
            "  If Codex rejects a login at startup, press r to log in again, l to",
            "  confirm logout, s to skip it when possible, or Enter to quit.",
        ))

    section("While running — use a second terminal")
    command("status", "Show quotas and running session IDs.")
    command("switch", "Switch to another selected account.")
    command("switch 2", "Switch to 2, even outside the list.")
    command("switch SESSION", "Switch one session shown by status.")
    command("switch 2 SESSION", "Move that session to account 2.")
    command("log", "Show the last 30 events.")
    command("log 50", "Choose how many events to show.")
    if claude:
        lines.append("  Inside Claude, prefix a command with ! as in ! claudefullpool status.")

    section(f"Prompts and {program} options")
    command('"Explain this project"', "Start with a message.")
    command('-- "resume"', "Send the word resume as a message.")
    if claude:
        command("--model sonnet", "Choose a model.")
        command('-p "Summarize this"', "Print the answer and exit.")
    else:
        command("-m MODEL", "Choose a model.")
    native = "claude" if claude else "codex"
    lines.append(f"  See {native} --help for other options passed through to {program}.")

    section("Manual lock — shared by both pools on this computer account")
    command("lock", "Lock both pools and stop sessions.")
    command("lock status", "Check whether the pools are locked.")
    command("unlock", "Unlock both with your pool password.")
    command("unlock --recover", "Use your saved key and replace it.")
    command("unlock --owner", "Use computer recovery if enabled.")
    command("passwd", "Change the pool password.")
    command("recovery regenerate", "Replace a lost recovery key.")
    command("resetfactory", "Reset pool settings after verification.")
    lines.extend((
        "  First lock verifies your computer account and saves a recovery file",
        "  on your Desktop. Move ai-cli-pool_recovery_key.txt to private storage.",
        "  Ten failed attempts require a 30-second wait. There is no automatic lock.",
        "  Unlock, then use resume to reopen a stopped conversation.",
        "  resetfactory keeps logins, conversations and the lock. It requires",
        "  both passwords and confirmation. Native CLI programs are separate.",
    ))

    section("Maintenance")
    command("version", "Show the pool version and channel.")
    command("update", "Update stable. Reinstall develop manually.")
    command("doctor", "Check the installation and accounts.")
    if claude:
        command("reset 1", "Clear cached quota for account 1.")
        command("reset all", "Clear cached quota for all accounts.")
        command("setup", "Repair settings, hooks and command.")
    elif windows:
        command("setup", "Recreate the Windows command.")
    command("uninstall", "Remove the command. Keep your data.")
    command("help", "Show this guide. Also -h or --help.")

    section("Other spellings")
    lines.append("  1 login = login 1     2 logout = logout 2     s or --status = status")
    if claude:
        lines.extend(("  ask, switchoff or switch-off = manual     switchon or switch-on = auto",
                      "  use 4 = fix 4     logs = log     --print = -p"))
        if windows:
            lines.append("  Claude runs statusline internally to draw the status bar.")
    else:
        lines.append("  switchoff = manual")
    lines.append("")
    if settings:
        lines.append(f"Settings  {settings}")
    lines.append("Guide     https://github.com/VMatee/ai-cli-pool")
    return "\n".join(lines)


if __name__ == "__main__":  # The Linux Claude launcher is a Bash script.
    print(help_text("claudefullpool", color=sys.stdout.isatty(), settings=sys.argv[1]))
