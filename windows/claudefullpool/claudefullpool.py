"""claudefullpool - Claude Code on several subscription accounts, for Windows. "claudefullpool help" shows the commands.

It starts Claude on the account with the most 5-hour quota left. When that account hits its usage limit, the same
conversation continues on the next best account. It never uses an API key.
The Linux version of this file is ../../claudefullpool/claudefullpool.
"""
import errno
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "common"))
import pool_security  # noqa: E402
if __name__ == "__main__":
    GENERATION = pool_security.guard(sys.argv[1:], windows=True)
import pool  # noqa: E402
import accounts  # noqa: E402
import quota_limits  # noqa: E402
import update  # noqa: E402
import win  # noqa: E402
from pool import ACCOUNTS, HERE, Usage, clock, config_file, full_name, short, span, state  # noqa: E402
from win import CROSS, TICK, pretty, read_json, read_text  # noqa: E402

SCRIPT, HOOK = os.path.join(HERE, "claudefullpool.py"), os.path.join(HERE, "hook.py")
CLAUDE = os.environ.get("CLAUDEFULLPOOL_CLAUDE_BIN") or win.find_program("claude")
INSTALL = "irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex"
INSIDE = os.environ.get("CLAUDECODE")               # typed inside Claude, with "!" in front

COLOR = win.colors()
B, D, RED, GRN, YEL, CYN, N = (("\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m")
                               if COLOR else ("",) * 7)
OK, BAD, WRN = f"{GRN}{TICK}{N}", f"{RED}{CROSS}{N}", f"{YEL}!{N}"
LINE = f"{B}{'─' * 60}{N}"
LEASH = win.Leash()                                 # Claude's commands that went on when the account was changed


class Chosen:
    """What was typed before the command: "1,4", "startwith 4", "manual"."""
    group = start_arg = ""      # as it was typed
    start_account = ""          # first choice only, without narrowing the group
    start_option = ""           # "fix" also disables switching before the real limit
    accounts = []               # only these
    manual = False              # ask at a limit
    limits_menu = False         # "setlimitquota": show the menu with the quota limits before the start


def say(text=""):
    print(text, flush=True)


def tell(text=""):
    print(text, file=sys.stderr, flush=True)


def info(text):
    tell(f"{CYN}[claudefullpool]{N} {text}")


def warn(text):
    info(f"{YEL}{text}{N}")


def die(text):
    info(f"{RED}{text}{N}")
    raise SystemExit(1)


def need_claude():
    if not CLAUDE or not os.path.isfile(CLAUDE):
        die(f"Claude Code is not installed. Install everything with:  {INSTALL}")


def need_terminal(words):       # login screens need a real terminal, not Claude's "!" shell
    if INSIDE or not win.can_ask():
        die(f"Run this in a normal terminal window (not inside Claude):  claudefullpool {words}")


def known_account(name):
    if name not in ACCOUNTS:
        die(f"{name} is not set up yet. Log it in with:  claudefullpool login {short(name)}")


# ============================== running Claude ==============================

API = (*pool.PAID, "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL")
OTHER_SESSION = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
                 "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
                 "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "CLAUDE_CONFIG_DIR", "CLAUDEFULLPOOL_ACCOUNT")


def clean_env():
    """Subscription logins only, and no leftovers from another Claude session."""
    for name in API:
        if os.environ.pop(name, ""):
            warn(f"Ignoring {name} — claudefullpool only uses the accounts' subscription logins.")
    for name in OTHER_SESSION:
        os.environ.pop(name, None)


def has_flag(words, *flags):
    return any(word == flag or word.startswith(flag + "=") for word in words for flag in flags)


def kept_options(words):
    """The user's options, without the first prompt and the old choice of a conversation."""
    kept, words = [], list(words)
    while words:
        word = words.pop(0)
        if word == "--":
            break
        if word in ("-c", "--continue", "--fork-session") or word.startswith(("--resume=", "--session-id=", "--from-pr=")):
            continue
        if word in ("-r", "--resume", "--session-id", "--from-pr"):
            if words and not words[0].startswith("-"):
                words.pop(0)
        elif word in ("--add-dir", "--mcp-config", "--allowedTools", "--allowed-tools", "--disallowedTools", "--disallowed-tools",
                      "--betas", "--tools"):
            kept.append(word)
            while words and not words[0].startswith("-"):
                kept.append(words.pop(0))
        elif word in ("--model", "--effort", "--agent", "--agents", "--settings", "--append-system-prompt", "--system-prompt",
                      "--fallback-model", "--permission-mode", "--name", "-n", "--output-format", "--input-format", "--max-turns",
                      "--setting-sources", "--plugin-dir", "--debug-file"):
            kept.append(word)
            if words:
                kept.append(words.pop(0))
        elif word.startswith("-"):
            kept.append(word)
    return kept


MODES = {"bypass permissions": "bypassPermissions", "plan mode": "plan", "accept edits": "acceptEdits", "auto mode": "auto",
         "manual mode": "manual", "don't ask": "dontAsk"}


def mode_on_screen():
    """The permission mode, as Claude shows it below the input: "⏸ plan mode on". Claude saves it only with the next message,
    or at its exit, and here it is closed too hard for that."""
    for line in reversed(win.screen()):
        if found := re.match(rf"\W*({'|'.join(MODES)}) on\b", line):
            return MODES[found[1]]
    return ""


def as_it_was(session, options, mode):
    """The options for the next account, with the permission mode and the effort that were chosen in the window."""
    yolo = pool.YOLO == "1"
    mode = mode or next((entry["permissionMode"] for entry in pool.entries(session, backwards=True) if entry.get("permissionMode")), "")
    if mode in ("plan", "acceptEdits", "auto", "default", "manual", "dontAsk"):     # the user left yolo mode: don't go on in it
        yolo = yolo or "--dangerously-skip-permissions" in options
        options = [word for word in options if word != "--dangerously-skip-permissions"]
        if yolo:
            options.append("--allow-dangerously-skip-permissions")                  # still there with shift+tab
        options += ["--permission-mode", mode]
    elif mode == "bypassPermissions" and has_flag(options, "--permission-mode"):
        options = [*options, "--permission-mode", mode]
    effort = read_text(state("runs", f"{pool.RUN}.effort")).strip()
    if effort in ("low", "medium", "high", "xhigh", "max"):
        options = [*options, "--effort", effort]
    return options


def yolo_problem():
    """why Claude would refuse yolo mode on this PC ("" = it works)"""
    places = win.managed_settings() + [(os.path.join(folder, "settings.json"), read_json(os.path.join(folder, "settings.json")))
                                       for folder in ACCOUNTS.values()]
    for where, settings in places:
        if (settings.get("permissions") or {}).get("disableBypassPermissionsMode") == "disable":
            return f"forbidden in {pretty(where)}"
    return ""


def save_run(session, account, waiting):
    """ "claudefullpool status" and "switch" read this """
    win.write_json(state("runs", f"{pool.RUN}.json"), {
        "session_id": session, "account": account, "cwd": os.getcwd(), "mode": os.environ["CLAUDEFULLPOOL_MODE"],
        "only": os.environ.get("CLAUDEFULLPOOL_ONLY", ""), "launcher": os.getpid(), "launcher_started": win.started(os.getpid()),
        "waiting": waiting, "started": int(time.time())})


def live_runs():
    """Sessions that are open now: {run: data}"""
    found = {}
    names = sorted(os.listdir(state("runs"))) if os.path.isdir(state("runs")) else []
    for name in names:
        run, data = name[:-5], read_json(state("runs", name)) if name.endswith(".json") else None
        if not data:                            # another kind of file, or it was removed just now
            continue
        if data.get("launcher") and win.started(data["launcher"]) == data.get("launcher_started"):
            found[run] = data
        else:                                   # its window was closed with the X
            forget_run(run)
    return found


def forget_run(run):
    win.remove(*(state("runs", f"{run}.{kind}") for kind in ("json", "done", "effort", "claude", "commands")), state("handoff", f"{run}.json"),
               *glob.glob(glob.escape(state("runs", f"{run}.agent-")) + "*"))


def close_claude(claude):
    """End Claude for a change of the account, but not the commands that it runs, like a training of many hours: they go on, and
    hook.py tells the next Claude about them. They belong to this window now, and end with it."""
    commands = pool.running_commands(claude)
    win.stop_tree(claude, spare=[process for process, _ in commands])
    if not commands:
        return
    time.sleep(0.3)
    kept = pool.kept_commands(pool.RUN)
    for process, output in commands:
        if family := win.family(process):
            kept.append({"process": process, "started": family[process], "output": output, "text": pool.command_text(family)})
        for member in family:
            LEASH.hold(member)
    win.write_json(state("runs", f"{pool.RUN}.commands"), {"commands": kept})


def leave_commands(ask):
    """Claude is closed for good: what about its commands that went on when the account was changed?"""
    kept = pool.kept_commands(pool.RUN)
    if not kept:
        return
    if ask and win.can_ask() and not pool_security.stopped(GENERATION):
        warn("Claude started this, and it is still running:")
        for command in kept:
            tell(f"    {command['text']}")
        win.forget_keys()
        print("  Stop it now? [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            tell()
            answer = ""
        if answer not in ("y", "yes"):
            LEASH.let_go()
            for command in kept:
                info(f"It goes on. Stop it with:  {pool.STOP.format(command['process'])}")
                info(f"  Its output:  {command['output']}")
            return
    for command in kept:
        win.stop_tree(command["process"])


def run_claude(account, words):
    """Claude on this account, until it ends or a hook asks to move the conversation: (exit code, conversation)"""
    folder, run_file, handoff = ACCOUNTS[account], state("runs", f"{pool.RUN}.json"), state("handoff", f"{pool.RUN}.json")
    mode = os.environ["CLAUDEFULLPOOL_MODE"]
    info(f"Starting Claude on {B}{account}{N} — 5h left {Usage(account).left()}%  {D}[{mode}]{N}")
    pool.log(f"START  {account}  ({mode})  run={pool.RUN}  folder={pretty(os.getcwd())}")
    seed_trust(account, os.getcwd())
    save_run("", account, waiting=False)
    console = win.Console()
    interrupt, pause = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGBREAK)
    win.leave_ctrl_c_to_the_program()
    try:
        try:
            process = subprocess.Popen([CLAUDE, *words], env=env_for(folder, CLAUDEFULLPOOL_ACCOUNT=account))
        except OSError as error:                        # a damaged file, or a virus scanner blocks it
            die(f"Claude Code does not start: {error}\n  {CLAUDE}")
        win.write_text(state("runs", f"{pool.RUN}.claude"), str(process.pid))
        close_at = closed = asked = None

        def status():                                   # busy, idle, shell (idle, but a command runs) or waiting
            return read_json(os.path.join(folder, "sessions", f"{process.pid}.json")).get("status")
        while True:
            try:
                code = process.wait(0.1)
                break
            except subprocess.TimeoutExpired:
                pass
            if not closed and pool_security.stopped(GENERATION):
                win.stop_tree(process.pid)
                closed = True
            if close_at is None and os.path.exists(handoff):
                asked, delay = asked or time.time(), read_json(handoff).get("delay") or 0
                if delay == "idle":                     # as soon as Claude has ended its turn
                    if status() == "busy" and time.time() - asked < 5:
                        continue
                    delay = 0.5
                close_at = time.time() + delay
            if close_at is not None and not closed and time.time() >= close_at:
                win.write_json(handoff, {**read_json(handoff), "status": status(), "mode": mode_on_screen()})
                close_claude(process.pid)
                closed = True
    finally:
        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGBREAK, pause)
    if closed or code >= 0xC0000000:                    # Claude crashed
        console.repair()
    session = read_json(run_file).get("session_id") or ""
    win.remove(run_file)
    pool.log(f"EXIT   {account}  run={pool.RUN}  code={code}")
    return code, session


def env_for(folder, **more):
    """What Claude gets to know, to use this config folder."""
    env = {**os.environ, **more}
    env.pop("CLAUDE_CONFIG_DIR", None)
    if not pool.is_default(folder):
        env["CLAUDE_CONFIG_DIR"] = folder
    if win.BIN.lower() not in env.get("PATH", "").lower().split(os.pathsep):       # for "! claudefullpool status" inside Claude
        env["PATH"] = env.get("PATH", "") + os.pathsep + win.BIN
    return env


def problem_text(account, why):
    """what happened, for the user"""
    if why == "limit":
        until = pool.limited(account)[0]
        return f"{account} reached its usage limit" + (f" (free again about {clock(until)})" if until else "")
    return {"login": f"{account} is logged out. Log it in again later: claudefullpool login {short(account)}",
            "early": f"{account} is almost used up",
            "mylimit": f"{account} reached the limit you set ({Usage(account).reached(pool.limit_of(account))})".replace(" ()", ""),
            }.get(why, f"Leaving {account}, as you asked")


def announce_switch(leaving, why, to):
    to = to or pool.pick_account("" if why in ("limit", "login") else leaving)[0]
    tell()
    tell(LINE)
    tell(f" {problem_text(leaving, why)}.")
    if to:
        tell(f" Continuing the same conversation on {B}{to}{N} ({Usage(to).left()}% left).")
    tell(LINE)
    return to


def countdown(session):
    """False if the user pressed Ctrl+C"""
    with win.Wait() as wait:
        for left in range(pool.number(pool.SWITCH_COUNTDOWN, 5), 0, -1):
            print(f"\r Starting in {left}s — press Ctrl+C to stop here. ", end="", file=sys.stderr, flush=True)
            pool_security.check(GENERATION)
            if not wait(1):
                tell()
                stopped(session)
                return False
    print("\r" + " " * 64 + "\r", end="", file=sys.stderr, flush=True)
    return True


def stopped(session):
    info("Stopped." + (f" Open this conversation again:  {resume_hint(session)}" if session else ""))


def resume_hint(session):
    """the command that opens a conversation again in the same way"""
    words = ["claudefullpool", Chosen.group, Chosen.start_option, Chosen.start_arg, "manual" if Chosen.manual else "", "resume", session]
    return " ".join(filter(None, words))


def next_free(only="", exclude=""):
    """(an account that can be used now, or None; when the first one can be used, or None)"""
    if only:
        if pool.account_problem(only):
            return None, None
        until = pool.free_at(only)
        return (None, until) if until else (only, None)
    with win.lock(state("pick.lock")):          # two terminals that start together must not take the same account
        account, until = pool.pick_account(exclude)
        if account:
            pool.claim(account)
    return account, until


def stand_by(only, session, leaving):
    """Wait until an account (or only this one) can be used again. None if the user pressed Ctrl+C."""
    handoff, told = state("handoff", f"{pool.RUN}.json"), None
    then = "continues" if session else "starts"
    single = only or (Chosen.accounts[0] if len(Chosen.accounts) == 1 else "")
    with win.Wait() as wait:
        while True:
            limits = pool.LIMITS.stamp()        # new limits: look again at once
            account, until = next_free(only)
            if account:
                break
            if told != (until or "unknown"):
                told = until or "unknown"
                if session:
                    save_run(session, leaving, waiting=True)
                clear_line()
                if until:
                    own_limit = any(map(pool.at_limit, [only] if only else filter(pool.in_group, ACCOUNTS)))
                    info(f"{f'{single} is' if single else 'All accounts are'} used up{' or at the limit you set' if own_limit else ''}. "
                         f"Standing by until about {B}{clock(until)}{N}, then this {then} by itself — Ctrl+C to quit.")
                    if own_limit:
                        info("To go on sooner, change the limits in another terminal:  claudefullpool setlimitquota")
                    pool.log(f"WAIT   until about {clock(until)}  run={pool.RUN}")
                else:
                    info(f"No account can be used right now. Checking again and again; then this {then} by itself — Ctrl+C to quit.")
                    pool.log(f"WAIT   no account can be used right now  run={pool.RUN}")
                for name in [only] if only else filter(pool.in_group, ACCOUNTS):
                    if pool.limited(name)[1] == "login":
                        warn(f"{name} is logged out. Log it in again in another terminal: claudefullpool login {short(name)}")
            look_again = time.time() + pool.number(pool.WAIT_POLL, 30)
            while not os.path.exists(handoff) and time.time() < min(look_again, until or look_again) and pool.LIMITS.stamp() == limits:
                if COLOR and until:
                    print(f"\r  standing by… {span(until - time.time())} to go   ", end="", file=sys.stderr, flush=True)
                pool_security.check(GENERATION)
                if not wait(1):
                    clear_line()
                    win.remove(state("runs", f"{pool.RUN}.json"))
                    stopped(session)
                    return None
            if os.path.exists(handoff):         # "claudefullpool switch" while standing by
                account = read_json(handoff).get("to")
                win.remove(handoff)
                if account:
                    break
    clear_line()
    win.remove(state("runs", f"{pool.RUN}.json"))
    pool.log(f"RESET  {account} can be used again  run={pool.RUN}")
    info(f"{account} can be used again.")
    return account


def clear_line():
    if COLOR:
        print("\r" + " " * 50 + "\r", end="", file=sys.stderr, flush=True)


def ask_what_to_do(leaving, why, session):
    """ "claudefullpool manual" at a limit: Switch, Wait or Stop """
    until, _ = pool.limited(leaving)
    wait = f"until you have logged it in again (claudefullpool login {short(leaving)})" if why == "login" else \
        f"until {leaving} resets" + (f" (about {clock(until)})" if until else "")
    best, _ = pool.pick_account(leaving)
    choices = [("Switch", f"Continue on {best} ({Usage(best).left()}% left).")] if best else []
    choices += [("Wait", f"Stand by {wait}, then continue."), ("Stop", "Do nothing. You can open the conversation again later.")]
    tell()
    tell(LINE)
    tell(f" {RED}{leaving} {'is logged out' if why == 'login' else 'is used up'}{N}. What do you want to do?")
    for place, (word, meaning) in enumerate(choices, 1):
        tell(f"   {B}{place}. {word:<6}{N}  {meaning}" + (f"   {D}← Enter{N}" if place == 1 else ""))
    tell(LINE)
    win.forget_keys()
    letters = {"": choices[0][0], "s": "Switch", "switch": "Switch", "y": "Switch", "w": "Wait", "wait": "Wait",
               "q": "Stop", "n": "Stop", "stop": "Stop", **{str(place): word for place, (word, _) in enumerate(choices, 1)}}
    while True:
        print(f" Your choice [1-{len(choices)}]: ", end="", file=sys.stderr, flush=True)
        try:
            choice = letters.get(input().strip().lower())
        except (EOFError, KeyboardInterrupt):
            tell()
            choice = "Stop"
        if choice in dict(choices):
            pool.log(f"ASK    {leaving}: {why} — you chose: {choice}")
            return choice


def conversation_folder(session):
    """The folder a conversation belongs to. (Claude finds it only from there.)"""
    return next((entry["cwd"] for entry in pool.entries(session) if isinstance(entry.get("cwd"), str)), "")


def check_accounts():
    """Stop if none of the chosen accounts can be used; say which ones can't."""
    usable, login = 0, "" if ACCOUNTS else "acct1"
    for name in filter(pool.in_group, ACCOUNTS):
        problem = pool.account_problem(name)
        if not problem:
            usable += 1
        elif problem in ("not logged in", "folder missing"):
            login = login or name
            if Chosen.group:
                warn(f"{name}: not logged in — log it in with: claudefullpool login {short(name)}")
        else:
            warn(f"{name}: {problem}")
    if not usable and login:
        die(f"No account is logged in yet. Log in with:  claudefullpool login {short(login)}")
    if not usable:
        die("No account can be used. Check them with:  claudefullpool doctor")


@pool.ORDER.in_use("claudefullpool")
def run(words):
    script = has_flag(words, "-p", "--print")           # Claude answers once and ends: nobody is there
    if INSIDE and not script:
        die("Start claudefullpool from a normal terminal window, not inside Claude. "
            "(Inside Claude you can use:  ! claudefullpool status  /  log  /  switch)")
    need_claude()
    check_accounts()
    if Chosen.limits_menu and not quota_limits.command("claudefullpool", [], pool.ORDER, account_rows(), Chosen.accounts, starts=True):
        return 0
    if pool.YOLO == "1" and yolo_problem():
        warn(f"Yolo mode does not work here: {yolo_problem()}")
    clean_env()
    if not all(hooks_ok(folder) for folder in existing_folders()) and not add_new_hooks():
        warn("Some accounts are missing the claudefullpool hooks — run: claudefullpool setup")

    pool.RUN = f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
    mode = "manual" if Chosen.manual else "fixed" if Chosen.start_option == "fix" else "auto"
    early = mode == "auto" and not script               # move before the real limit is reached (hook.py)
    os.environ.update(CLAUDEFULLPOOL_RUN_ID=pool.RUN, CLAUDEFULLPOOL_EARLY="1" if early else "",
                      CLAUDEFULLPOOL_LIMITS="1" if mode == "auto" else "", CLAUDEFULLPOOL_NO_LIMIT="",         # see pool.limit_of()
                      CLAUDEFULLPOOL_MODE=mode + (" · " + "+".join(Chosen.accounts) if Chosen.accounts else ""),
                      CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG="1")      # else Claude asks "This session belongs to another account"
    if not Chosen.limits_menu:
        limits_note()
    folder = conversation_folder(words[1]) if words[:1] == ["--resume"] and len(words) > 1 else ""
    if folder and os.path.isdir(folder) and pool.full_path(folder) != pool.full_path(os.getcwd()):
        os.chdir(folder)
        info(f"This conversation belongs to {pretty(folder)}, so it opens there.")
    if pool.full_path(os.getcwd()) == pool.full_path(win.HOME) and not script:
        warn('This is your home folder. Claude asks "Trust this folder?" here at every start, so an automatic switch would wait '
             "for you. Better start in a project folder.")
    try:
        return play(words, script)
    finally:
        leave_commands(ask=not script)
        forget_run(pool.RUN)
        win.remove(*(state("claims", f"{pool.ORDER.profile(name)}.{os.getpid()}") for name in ACCOUNTS))


def limits_note():
    """One line at the start, if the user has set limits."""
    limits = {name: quota_limits.words(pool.LIMITS.of(pool.ORDER.profile(name))) for name in filter(pool.in_group, ACCOUNTS)}
    text = " · ".join(f"{name} {limit}" for name, limit in limits.items() if limit)
    if text and os.environ["CLAUDEFULLPOOL_LIMITS"]:
        info(f"Swaps when this much is left:  {text}   {D}(change it: claudefullpool setlimitquota){N}")
    elif text:
        info(f'Your quota limits ({text}) do not count here: "{Chosen.start_option or "manual"}" goes on until the quota is finished.')


def play(words, script):
    """Run Claude, on one account after the other. -> the exit code"""
    handoff = state("handoff", f"{pool.RUN}.json")
    to, session, exclude, message, account, mode = Chosen.start_account, "", "", "", "", ""
    while True:
        pool_security.check(GENERATION)
        # 1) choose the account
        os.environ["CLAUDEFULLPOOL_NO_LIMIT"] = ""
        if to:
            account, to = to, ""
            if problem := pool.account_problem(account):
                die(f"{account} can't be used: {problem}")
            if until := pool.free_at(account):
                reached = pool.at_limit(account)
                if not session and Chosen.start_option == "startwith":
                    warn(f"{account} is at the limit you set ({reached}), until about {clock(until)}." if reached else
                         f"{account} is used up until about {clock(until)}.")
                    continue                    # choose another account in the group, or stand by
                if not reached:
                    warn(f"{account} is used up until about {clock(until)} — starting it anyway, as you asked.")
            pool.claim(account)
        else:
            account = next_free(exclude=exclude)[0] or stand_by("", session, account)
            if not account:
                return 130
        exclude = ""
        if reached := pool.at_limit(account):   # only after "switch": it must not move away again at once
            info(f"{account} is at the limit you set ({reached}). You asked for it, so now it is used until its quota is finished.")
            os.environ["CLAUDEFULLPOOL_NO_LIMIT"] = account

        # 2) the options for Claude
        options = list(words)
        if session:
            options = [*as_it_was(session, kept_options(words), mode), "--resume", session, *(["--", message] if message else [])]
        if pool.YOLO == "1" and not has_flag(options, "--dangerously-skip-permissions", "--permission-mode"):
            options.insert(0, "--dangerously-skip-permissions")

        # 3) run Claude
        pool_security.check(GENERATION)
        code, last = run_claude(account, options)
        pool_security.check(GENERATION)

        # 4) did a hook, or "claudefullpool switch", ask to move the conversation? Then once more, otherwise this is the end
        move = read_json(handoff)
        win.remove(handoff)
        if not move:
            if not script and conversation_folder(last):
                info(f"Open this conversation again:  {B}{resume_hint(last)}{N}")
            return code
        session, why, leaving, to, message, mode = (move.get(key) or "" for key in ("session_id", "reason", "from", "to", "message", "mode"))
        if not session:
            warn("A switch was requested, but no conversation id was recorded.")
            return code
        if why in ("limit", "login"):
            message = pool.CONTINUE_PROMPT
            if Chosen.manual:
                choice = ask_what_to_do(leaving, why, session)
                if choice == "Stop":
                    stopped(session)
                    return 0
                if choice == "Wait":
                    to = stand_by(leaving, session, leaving)
                    if not to:
                        return 130
                continue
        else:
            exclude = leaving
            if not message and (why == "mylimit" or pool.was_cut_off(session, move.get("status"))):
                message = pool.CONTINUE_PROMPT
            elif not message and pool.kept_commands(pool.RUN):
                message = pool.WATCH_PROMPT
        if announce_switch(leaving, why, to) and why not in ("early", "mylimit") and not countdown(session):
            return 130


def cmd_switch(words):
    """[account] [session] — move a running conversation to another account now"""
    run = next((word for word in words if re.fullmatch(r"\d{8}-\d+-\d+", word)), "")
    to = next((full_name(word) for word in words if word != run), "")
    if to:
        known_account(to)
        problem = pool.account_problem(to)
        if problem == "not logged in":
            die(f"{to} is not logged in. Log it in with:  claudefullpool login {short(to)}")
        if problem:
            die(f"{to} can't be used: {problem}")
    inside = os.environ.get("CLAUDEFULLPOOL_RUN_ID", "")            # typed inside Claude:  ! claudefullpool switch
    run = run or inside
    if not run and INSIDE:
        die("This Claude window was not started with claudefullpool, so it can't switch accounts. Type /exit, then run:  "
            "claudefullpool continue   (same conversation, with auto-switch)")
    live = live_runs()
    if not run:
        if not live:
            die("No claudefullpool session is running.")
        if len(live) > 1:
            say("Several claudefullpool sessions are running:")
            for name, data in live.items():
                say(f"  {name}   on {data['account']} in {data['cwd']}")
            say(f"Choose one:  claudefullpool switch {short(to) + ' ' if to else ''}<session>     "
                "(or type  ! claudefullpool switch  inside that Claude)")
            return 1
        run = next(iter(live))
    if run not in live:
        die(f"No running claudefullpool session '{run}'.")
    data = live[run]
    account, waiting = data["account"], data.get("waiting")
    session = os.environ.get("CLAUDE_CODE_SESSION_ID") if run == inside else ""
    session = session or data.get("session_id")
    if not to:
        os.environ.update(CLAUDEFULLPOOL_ONLY=data.get("only") or "", CLAUDEFULLPOOL_NO_LIMIT="",
                          CLAUDEFULLPOOL_LIMITS="1" if data["mode"].startswith("auto") else "")
        to = pool.pick_account(account)[0]
        if not to and any(pool.at_limit(name) for name in filter(pool.in_group, ACCOUNTS) if name != account):
            die("The other accounts are used up or at the limit you set. Nothing changed. You can still choose one, e.g. claudefullpool switch 2")
        if not to:
            die("No other account has quota left right now. Nothing changed.")
    elif to == account and not waiting:
        info(f"This session already uses {to}.")
        return 0
    if not session:
        die("Claude is still starting there. Try again in a moment.")
    pool.write_handoff(run, session, "manual", account, data["cwd"], to, delay=0 if waiting else 1)
    pool.log(f"MANUAL moved from {account} to {to}  run={run}")
    info(f"Moving this conversation from {account} to {to}. Claude opens it there in a moment.")
    return 0


# ============================== information ==============================

def cmd_status():
    os.environ.update(CLAUDEFULLPOOL_LIMITS="1", CLAUDEFULLPOOL_NO_LIMIT="")
    running, (best, _) = win.processes(), pool.pick_account()
    say(f"{B}Claude account pool{N}  {D}{datetime.now():%a %H:%M}{N}\n")
    say(f"  {D}{'ACCOUNT':<9} {'5H LEFT':<8} {'5H RESETS':<10} {'WEEK USED':<10} {'WINDOWS':<8} {'UPDATED':<10} STATUS{N}")
    listed = list(pool.listed_accounts())
    if not listed:
        say("  No accounts logged in. Run claudefullpool login")
    for name, folder in listed:
        problem, usage, until = pool.account_problem(name), Usage(name), pool.free_at(name)
        left, week = f"{usage.left()}%", f"{usage.week_used()}%"
        if problem in ("not logged in", "folder missing"):
            left, week, status = "-", "-", f"{RED}not logged in{N} — claudefullpool login {short(name)}"
        elif problem:
            status = f"{RED}{problem}{N}"
        elif until and pool.limited(name)[1] == "login":
            status = f"{RED}logged out{N} — claudefullpool login {short(name)}"
        elif until and pool.at_limit(name):
            status = f"{YEL}at your limit until {clock(until)}{N}"
        elif until:
            status = f"{RED}used up until {clock(until)}{N}"
        else:
            status = f"{GRN}ready  ← next{N}" if name == best else "ready"
        if any(pool.limit_of(name)) and not problem:
            status += f"  {D}swap at {quota_limits.words(pool.limit_of(name))} left{N}"
        resets = clock(usage.reset) if usage.used is not None and (usage.reset or 0) > time.time() else "-"
        updated = f"{span(time.time() - usage.updated)} ago" if usage.updated else "never"
        say(f"  {name:<9} {left:<8} {resets:<10} {week:<10} {pool.open_windows(folder, running):<8} {updated:<10} {status}")
    runs = live_runs()
    if runs:
        say(f"\n  {D}claudefullpool sessions running now:{N}")
    for run, data in runs.items():
        waiting = f"  {YEL}standing by for quota{N}" if data.get("waiting") else ""
        say(f"    {run}   on {data['account']} ({data['mode']})   in {pretty(data['cwd'])}{waiting}")
    say(f"\n  {D}The numbers are updated while a Claude window of that account is open.{N}")
    return 0


def cmd_log(words):
    lines = read_text(state("pool.log")).splitlines()
    say("\n".join(lines[-int(words[0]) if words and words[0].isdecimal() else -30:]) if lines else "No events yet.")
    return 0


def cmd_reset(words):
    if not words:
        die("Usage: claudefullpool reset <account|all>")
    if words[0] != "all" and full_name(words[0]) not in ACCOUNTS:
        die(f"Unknown account '{full_name(words[0])}'.")
    for name in ACCOUNTS if words[0] == "all" else [full_name(words[0])]:
        clear_usage(name)
    info("Forgot all limits and quota numbers." if words[0] == "all" else f"Forgot {full_name(words[0])}'s limit and quota numbers.")
    return 0


def seen_ago(event):
    when = read_text(state("debug", f"seen-{event}")).strip()
    return f"{span(time.time() - int(when))} ago" if when.isdecimal() else "never"


def cmd_doctor():
    problems = 0

    def check(good, text, fix=""):
        nonlocal problems
        problems += not good
        say(f"  {OK if good else BAD} {text}{'' if good or not fix else ' — ' + fix}")

    say(f"{B}General{N}")
    if CLAUDE:
        try:
            version = subprocess.run([CLAUDE, "--version"], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
            check(version.returncode == 0, f"Claude Code {version.stdout.strip()}", "it does not start")
        except OSError as error:
            check(False, f"Claude Code does not start: {error}")
    else:
        check(False, "Claude Code is not installed", "run the install line again")
    for name in API:
        if os.environ.get(name):
            say(f"  {WRN} {name} is set in this terminal — claudefullpool removes it before starting Claude")
    check(win.is_our_command("claudefullpool", SCRIPT), "the 'claudefullpool' command", "run the install line again")
    if pool.YOLO != "1":
        say(f"  {WRN} yolo mode is switched off in {pretty(pool.SETTINGS_FILE)}")
    elif yolo_problem():
        check(False, f"yolo mode: {yolo_problem()}")
    else:
        check(True, "yolo mode: full permission, no questions")
    events = ("UserPromptSubmit", "Stop", "SessionStart", "StopFailure")
    say(f"  {D}hooks last ran: {' · '.join(f'{event} {seen_ago(event)}' for event in events)}{N}")

    emails, running = {}, win.processes()
    listed = list(pool.listed_accounts())
    if not listed:
        check(False, "No accounts logged in. Run claudefullpool login")
    for name, folder in listed:
        login = f"run: claudefullpool login {short(name)}"
        say(f"\n{B}{name}{N}  {pretty(folder)}")
        problem = pool.account_problem(name)
        if problem in ("not logged in", "folder missing"):
            check(False, "not logged in", login)
            continue
        plan = read_json(os.path.join(folder, ".credentials.json"))["claudeAiOauth"].get("subscriptionType") or "unknown"
        check(True, f"logged in with a subscription ({plan} plan)")
        if pool.limited(name)[1] == "login":
            check(False, "Claude refused this login a moment ago", login)
        config = read_json(config_file(folder))
        if pool.has_api_key(folder):
            check(False, "API key set in settings.json — not allowed, claudefullpool skips this account")
        elif config.get("primaryApiKey"):
            check(False, "logged in with an API key — not allowed, claudefullpool skips this account")
        else:
            check(True, "no API key")
        about = config.get("oauthAccount") or {}
        if about.get("hasExtraUsageEnabled") is True:
            check(False, "paid extra usage is ON, so claudefullpool skips this account. Turn it off on claude.ai (Settings → Usage)",
                  "then " + login)
        elif about.get("hasExtraUsageEnabled") is False:
            check(True, "paid extra usage is off")
        else:
            say(f"  {WRN} paid extra usage: unknown (open Claude once on this account)")
        if about and config.get("hasCompletedOnboarding") is not True:
            check(False, "first start not finished", "run: claudefullpool setup")
        email = about.get("emailAddress")
        if email and email in emails:
            check(False, f"same Claude login as {emails[email]} — log in with another account: claudefullpool login {short(name)}")
        elif email:
            emails[email] = name
        check(hooks_ok(folder), "status bar, hooks and yolo mode are set up", "not complete, run: claudefullpool setup")
        if pool.full_path(folder) == pool.full_path(pool.shared_home):
            check(True, "conversations: main folder")
        else:
            check(shared_ok(folder), f"conversations shared with {pretty(pool.shared_home)}",
                  "not yet: close this account's Claude windows, then run: claudefullpool setup")
        windows = pool.open_windows(folder, running)
        if windows:
            say(f"  {D}· {windows} Claude window(s) open on this account{N}")
    say()
    say(f"{YEL}{problems} thing(s) to fix — see {CROSS} above.{N}" if problems else f"{GRN}All good.{N} Start with: {B}claudefullpool{N}")
    return 0


# ============================== hooks and the status bar ==============================

EVENTS = {"StopFailure": "stop-failure", "Stop": "stop", "UserPromptSubmit": "prompt", "SessionStart": "session-start",
          "PostToolBatch": "tool-batch", "SubagentStop": "tool-batch"}


def our_hook(event):
    """Claude starts it directly, without a shell. So any folder name works."""
    return {"type": "command", "command": sys.executable, "args": ["-X", "utf8", "-I", HOOK, EVENTS[event]], "timeout": 10}


def statusline_command():
    """For this Claude always uses a shell: Git Bash if it is installed, else PowerShell. This line works in both."""
    program, script = win.simple_path(sys.executable), win.simple_path(HOOK)
    if program and script:
        return f"{program} -X utf8 -I {script} statusline"
    return "claudefullpool statusline"          # the folder has a special name: find it through the command (with .cmd, Git Bash fails at a &)


def is_ours(hook):
    """also of another copy of this tool on this PC, and with its short name (CLAUDE~1), see statusline_command()"""
    line = " ".join([str(hook.get("command") or ""), *map(str, hook.get("args") or [])])
    return bool(re.search(r"(claudefullpool|\bcla\w*~\w+)[\\/]+hook\.py|^claudefullpool statusline", line, re.I))


def existing_folders():
    return [folder for folder in ACCOUNTS.values() if os.path.isdir(folder)]


def hooks_ok(folder):
    """The status bar and all hooks start this claudefullpool, and yolo mode asks nothing."""
    settings = read_json(os.path.join(folder, "settings.json"))
    hooks = settings.get("hooks") or {}
    return (settings.get("statusLine") or {}).get("command") == statusline_command() \
        and all(any(our_hook(event) in (entry.get("hooks") or []) for entry in hooks.get(event) or []) for event in EVENTS) \
        and (pool.YOLO != "1" or settings.get("skipDangerousModePermissionPrompt") is True)


def add_new_hooks():
    """An update brought another hook: put it into the accounts that were set up before."""
    for folder in existing_folders():
        if hooks_ok(folder):
            continue
        settings = read_json(os.path.join(folder, "settings.json"))
        known = [hook for entry in (settings.get("hooks") or {}).get("StopFailure") or [] for hook in entry.get("hooks") or []]
        if not is_ours(settings.get("statusLine") or {}) or not any(map(is_ours, known)) or not install_hooks(folder):
            return False
    return True


def without_ours(hooks):
    """The user's own hooks: {event: entries}"""
    kept = {}
    for event, entries in (hooks or {}).items():
        entries = [{**entry, "hooks": [hook for hook in entry.get("hooks") or [] if not is_ours(hook)]} for entry in entries]
        entries = [entry for entry in entries if entry["hooks"]]
        if entries:
            kept[event] = entries
    return kept


def change_settings(folder, change):
    """Change settings.json of an account, with a backup. False if the file can't be read."""
    path = os.path.realpath(os.path.join(folder, "settings.json"))
    try:
        old = win.read_all(path)
        settings = json.loads(old or "{}")
        before = json.dumps(settings)
        change(settings)
        if json.dumps(settings) != before:
            if old:
                os.makedirs(state("backups"), exist_ok=True)
                shutil.copy2(path, state("backups", f"{os.path.basename(folder)}-settings.json.{datetime.now():%Y%m%d-%H%M%S}"))
            win.write_json(path, settings)
    except ValueError:
        say(f"  {BAD} {pretty(path)} is not valid JSON — skipped")
        return False
    except OSError as error:
        say(f"  {BAD} {pretty(path)} could not be changed — skipped ({error})")
        return False
    return True


def install_hooks(folder):
    def change(settings):
        line = settings.get("statusLine") or {}
        if line.get("command") and not is_ours(line):
            say(f"  {WRN} replacing your old status line (a backup is in {pretty(state('backups'))})")
        settings["statusLine"] = {"type": "command", "command": statusline_command(), "padding": 0}
        hooks = without_ours(settings.get("hooks"))
        for event in EVENTS:
            hooks[event] = [*hooks.get(event, []), {"hooks": [our_hook(event)]}]
        settings["hooks"] = hooks
        if pool.YOLO == "1":
            settings["skipDangerousModePermissionPrompt"] = True
    return change_settings(folder, change)


# ============================== setup ==============================

def edit_config(path, change):
    """Change Claude's own config file safely, also while Claude is open on that account: Claude locks it with a folder
    "<file>.lock", reads it again, and renames a new file over it. So do we."""
    held, end = path + ".lock", time.time() + 6
    while True:
        try:
            os.mkdir(held)
            break
        except OSError:
            try:
                if time.time() - os.path.getmtime(held) > 15:
                    os.rmdir(held)                      # left over from a crash
            except OSError:
                pass
        if time.time() > end:
            return False
        time.sleep(0.1)
    try:
        config = read_json(path)
        if not config:
            return False
        change(config)
        win.write_json(path, config)
        return True
    except OSError:
        return False
    finally:
        os.rmdir(held)


TRUST = ("hasTrustDialogAccepted", "hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown")


def seed_trust(account, folder):
    """What you accepted for a folder on one account counts on all of them. So no "Trust this folder?" stops a switch."""
    wanted, home = set(), pool.full_path(win.HOME)
    for at in (pool.full_path(folder), os.path.normcase(os.path.abspath(folder))):
        while os.path.dirname(at) != at:                # the folder and those above it, not the home folder
            wanted.add(at)
            at = os.path.dirname(at)
    wanted.discard(home)
    path = config_file(ACCOUNTS[account])
    own, missing = read_json(path).get("projects") or {}, []
    for name, other in ACCOUNTS.items():
        projects = read_json(config_file(other)).get("projects") or {} if name != account else {}
        for key, project in projects.items():           # Claude writes C:/Users/me/x, and also c:/Users/me/x: take it as it is
            if os.path.normcase(os.path.normpath(key)) in wanted:
                missing += [(key, answer) for answer in TRUST if project.get(answer) is True and (own.get(key) or {}).get(answer) is not True]
    if not missing:
        return

    def change(config):
        for key, answer in missing:
            config.setdefault("projects", {}).setdefault(key, {})[answer] = True
    if edit_config(path, change):
        pool.log(f"TRUST  {account} now trusts {pretty(folder)}, as your other accounts do")
    else:
        pool.log(f"WARN   could not tell {account} to trust {pretty(folder)} — Claude may ask")


def shared_ok(folder):
    """Every shared folder is a link into the main folder."""
    return all(win.is_link(os.path.join(folder, name)) and pool.full_path(os.path.join(folder, name)) == pool.full_path(os.path.join(pool.shared_home, name))
               for name in pool.SHARED_DIRS.split())


def copy_missing(source, target):
    """A file gets its name only when it is complete, so a copy that was broken off is done again the next time."""
    def stop(error):
        raise error
    source, target = win.long_path(source), win.long_path(target)
    for folder, _, files in os.walk(source, onerror=stop):
        there = os.path.normpath(os.path.join(target, os.path.relpath(folder, source)))
        os.makedirs(there, exist_ok=True)
        for name in files:
            new, half = os.path.join(there, name), os.path.join(there, f"{name}.{os.getpid()}.copying")
            if not os.path.exists(new):
                try:
                    shutil.copy2(os.path.join(folder, name), half)
                    win.patiently(lambda: os.replace(half, new))
                except OSError:
                    win.remove(half)
                    raise


def move_away(folder, backup):
    """In one step, or not at all. Only to another drive it has to be copied."""
    os.makedirs(os.path.dirname(backup), exist_ok=True)
    try:
        win.patiently(lambda: os.rename(folder, backup), 1)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        shutil.move(folder, backup)


def link_shared(account, folder):
    """Every account uses the conversations in the main folder."""
    if pool.full_path(folder) == pool.full_path(pool.shared_home):
        say(f"  {OK} conversations: main folder (the other accounts share it)")
        return
    pending = False
    for name in pool.SHARED_DIRS.split():
        source, link = os.path.join(pool.shared_home, name), os.path.join(folder, name)
        os.makedirs(source, exist_ok=True)
        if win.is_link(link):
            if pool.full_path(link) != pool.full_path(source):
                say(f"  {WRN} {name} is a link to somewhere else — left as it is")
                pending = True
            continue
        backup = ""
        try:
            if os.path.exists(link):
                if pool.open_windows(folder):
                    pending = True
                    continue
                copy_missing(link, source)
                old = state("backups", f"{account}-{name}-{datetime.now():%Y%m%d-%H%M%S}")
                move_away(link, old)
                backup = old
            win.link_folder(link, source)
        except OSError as error:
            if backup:
                move_away(backup, link)
            say(f"  {BAD} could not share {name} — left as it is ({error})")
            pending = True
    if pending:
        say(f"  {WRN} conversations not shared yet — Claude is open on this account. Close it, then run: claudefullpool setup")
    else:
        say(f"  {OK} conversations shared with {pretty(pool.shared_home)}")


def finish_first_start(folder):
    """An account that is logged in does not need Claude's first-time screens (theme, login)."""
    config = read_json(config_file(folder))
    if config.get("oauthAccount") and config.get("hasCompletedOnboarding") is not True:
        edit_config(config_file(folder), lambda config: config.update(hasCompletedOnboarding=True))


def setup_account(name):
    folder = ACCOUNTS[name]
    say(f"{B}{name}{N}  {pretty(folder)}")
    if pool.full_path(folder) == pool.full_path(pool.shared_home):
        os.makedirs(folder, exist_ok=True)
    if not os.path.isdir(folder):
        say(f"  {WRN} not logged in yet — claudefullpool login {short(name)}")
        return
    if install_hooks(folder):
        say(f"  {OK} status bar + hooks installed" + (", yolo mode on" if pool.YOLO == "1" else ""))
    finish_first_start(folder)
    link_shared(name, folder)


def add_line(name, folder):
    text = win.read_all(pool.ACCOUNTS_FILE) or "# One Claude account per line:   name   config-folder\n# Add one with:  claudefullpool login     See current numbers:  claudefullpool accounts\n"
    win.write_text(pool.ACCOUNTS_FILE, text + ("" if text.endswith("\n") else "\n") + f"{name:<9} {folder}\n")
    pool.reload_accounts()


def cmd_setup():
    need_claude()
    if not os.path.exists(pool.SETTINGS_FILE) and os.path.exists(os.path.join(HERE, "pool.conf.example")):
        shutil.copyfile(os.path.join(HERE, "pool.conf.example"), pool.SETTINGS_FILE)
    if not ACCOUNTS:
        add_line("acct1", "~/.claude")
        for name in sorted(os.listdir(win.HOME)):
            found = re.fullmatch(r"\.claude-account([1-9]\d*)", name)
            if found and os.path.isdir(os.path.join(win.HOME, name)):
                add_line(f"acct{found[1]}", f"~/{name}")
    for name in ACCOUNTS:
        setup_account(name)
    win.install_command("claudefullpool", SCRIPT)
    say(f"\n{OK} command ready: {B}claudefullpool{N}")
    return 0


def claude_as(folder, *words, **how):
    return subprocess.call([CLAUDE, *words], env=env_for(folder), **how)


def login_email(folder):
    return (read_json(config_file(folder)).get("oauthAccount") or {}).get("emailAddress") or ""


def profile_folder(profile):
    n = accounts.number(profile)
    return "~/.claude" if n == 1 else f"~/.claude-account{n}" if n else f"~/.claude-{profile}"


def new_account(name, folder=""):
    """A new line in accounts.conf, with the same settings as the main account."""
    profile = pool.ORDER.profile(name)
    folder = folder or profile_folder(profile)
    path = os.path.normpath(os.path.expanduser(folder))
    if other := pool.account_of(path):
        die(f"{pretty(path)} is already used by {other}.")
    os.makedirs(path, exist_ok=True)
    main = os.path.join(pool.shared_home, "settings.json")
    if not os.path.exists(os.path.join(path, "settings.json")) and os.path.exists(main):
        shutil.copyfile(main, os.path.join(path, "settings.json"))
    add_line(profile, folder)
    setup_account(name)


def account_name(words, usage):
    name = full_name(words[0]) if words else ""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", name):
        die(usage)
    return name


def clear_usage(name):
    profile = pool.ORDER.profile(name)
    win.remove(state("limited", profile), state("usage", f"{profile}.json"))


def first_free():
    n = 1
    while True:
        name = f"acct{n}"
        folder = ACCOUNTS.get(name) or os.path.expanduser(profile_folder(pool.ORDER.profile(name)))
        if (name in ACCOUNTS or not pool.account_of(folder)) and not os.path.exists(os.path.join(folder, ".credentials.json")):
            config = read_json(config_file(folder))
            if not config.get("oauthAccount") and not config.get("primaryApiKey"):
                return name
        n += 1


def cmd_login(words):
    """[account] [options of "claude auth login", e.g. --email you@example.com]"""
    need_terminal("login")
    need_claude()
    if not ACCOUNTS:
        cmd_setup()
    if not words or words[0].startswith("-"):
        words = [first_free(), *words]
    name = account_name(words, "Usage: claudefullpool login [NUMBER]")
    if re.fullmatch(r"acct0[0-9]*", name):
        die("Usage: claudefullpool login [NUMBER]")
    again = f"claudefullpool login {short(name)}"
    if name not in ACCOUNTS:
        new_account(name)
    folder = ACCOUNTS[name]
    clean_env()
    os.makedirs(folder, exist_ok=True)
    windows = pool.open_windows(folder)         # an open window would keep the old login, and save it back
    if windows:
        die(f"{name} has {windows} Claude window(s) open. Close them first (/exit), then run: {again}")

    old = login_email(folder)
    say(f"\n{B}Log in {name}{N}  {D}{pretty(folder)}{N}")
    if old:
        say(f"Now: {old} — the new login replaces it.")
        claude_as(folder, "auth", "logout", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say(f"A browser page opens (or a link is printed). Sign in with the Claude account you want for {name}.")
    say(f"{D}Tip: if the browser is signed in to another Claude account, open the link in a private window.{N}\n")
    try:
        failed = claude_as(folder, "auth", "login", "--claudeai", *words[1:])
    except KeyboardInterrupt:
        failed = True
    if failed:
        die(f"The login did not finish. Try again:  {again}")
    finish_first_start(folder)

    new = login_email(folder)
    if pool.limited(name)[1] == "login" or (new and new != old):
        win.remove(state("limited", pool.ORDER.profile(name)))
    if new and new != old:
        clear_usage(name)                           # those numbers were the old login's
    pool.log(f"LOGIN  {name} logged in")
    say()
    info(f"{name} is logged in as {B}{new or '?'}{N}")
    for other, its_folder in ACCOUNTS.items():
        if other != name and new and login_email(its_folder) == new:
            warn(f"{other} has the same login, so the two share one quota. Log in with another Claude account: {again}")
    problem = pool.account_problem(name)
    if not problem:
        info(f"{GRN}{name} is ready.{N} Start with: {B}claudefullpool{N}")
    elif "extra usage" in problem:
        warn(f"{name}: {problem}. Turn it off on claude.ai (Settings → Usage), then run: {again}")
    else:
        warn(f"{name}: {problem}")
    return 0


def account_rows():
    """The logged-in accounts, as ../../common/ needs them"""
    return [accounts.Account(name, login_email(folder), pool.is_default(folder)) for name, folder in ACCOUNTS.items()
            if pool.account_problem(name) not in ("folder missing", "not logged in")]


def cmd_accounts(words):
    def logout(name):
        need_claude()
        folder = ACCOUNTS[name]
        if pool.open_windows(folder):
            die(f"Close the Claude windows on {name} first (/exit).")
        clean_env()
        if claude_as(folder, "auth", "logout", stdin=subprocess.DEVNULL) or pool.account_problem(name) != "not logged in":
            return False
        clear_usage(name)
        pool.log(f"LOGOUT {name} logged out")
        return True

    return accounts.manage("claudefullpool", words, pool.ORDER, account_rows(), live_runs, logout)


def cmd_add(words):
    """name [config-folder] — like "login", for an account with its own name or folder"""
    name = account_name(words, "Usage: claudefullpool add <name> [config-folder]")
    need_terminal(f"login {short(name)}")
    if name in ACCOUNTS:
        die(f"{name} exists already. Log it in with:  claudefullpool login {short(name)}")
    if not ACCOUNTS:
        cmd_setup()
    new_account(name, " ".join(words[1:]))
    return cmd_login([name])


def cmd_uninstall():
    def change(settings):
        if is_ours(settings.get("statusLine") or {}):
            del settings["statusLine"]
        if settings.get("hooks"):
            settings["hooks"] = without_ours(settings["hooks"])
            if not settings["hooks"]:
                del settings["hooks"]
    for name, folder in ACCOUNTS.items():
        if os.path.exists(os.path.join(folder, "settings.json")) and change_settings(folder, change):
            say(f"{OK} {name}: hooks and status bar removed")
    if win.is_our_command("claudefullpool", SCRIPT):
        win.remove_command("claudefullpool")
        say(f"{OK} removed the claudefullpool command")
    say(f"Conversations stay shared — they are all in {pretty(os.path.join(pool.shared_home, 'projects'))}.")
    return 0


# ============================== main ==============================

QUIET = ("status", "s", "--status", "switch", "add", "login", "logout", "accounts", "move", "reset", "log", "logs", "setup", "doctor", "uninstall",
         "help", "-h", "--help", "statusline")      # these don't start Claude


def is_group(word):
    """ "1", "1,2", "work,2" — account numbers or names? """
    return bool(re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*|[\w-]+(,[\w-]+)+", word, re.A)) or word in ACCOUNTS


def set_group(word):
    """Only these accounts take part in this run."""
    Chosen.group = word
    for name in map(full_name, filter(None, word.split(","))):
        known_account(name)
        if name not in Chosen.accounts:
            Chosen.accounts = [*Chosen.accounts, name]
    os.environ["CLAUDEFULLPOOL_ONLY"] = " ".join(Chosen.accounts)


def main(words):
    first = words[0] if words else ""
    if first == "statusline":                       # see statusline_command()
        return subprocess.call([sys.executable, "-X", "utf8", "-I", HOOK, "statusline"])
    if first == "update":
        return update.now()
    only_limits = first == "setlimitquota" and quota_limits.direct(words[1:])           # without its menu
    if first not in QUIET and not only_limits and not INSIDE:       # everything that starts Claude first looks for a new version
        update.at_start(SCRIPT, words, ask=not has_flag(words, "-p", "--print"))
    while words:
        if words[0] == "resume":
            if not Chosen.group and len(words) > 1 and "," in words[1] and is_group(words[1]):
                set_group(words.pop(1))             # "resume 1,2"
            # Parse "resume startwith N" like "startwith N resume", keeping the ID and flags in place.
            if words[1:2] == ["startwith"]:
                words = ["startwith", words[2] if len(words) > 2 else "", "resume", *words[3:]]
            elif words[1:2] == ["setlimitquota"]:
                words = ["setlimitquota", "resume", *words[2:]]
            else:
                break
        elif words[:2] == ["continue", "setlimitquota"]:
            words = ["setlimitquota", "continue", *words[2:]]
        if words[0] in ("manual", "switchoff", "switch-off", "ask"):
            Chosen.manual = True
        elif words[0] == "setlimitquota":
            if quota_limits.direct(words[1:]):
                quota_limits.command("claudefullpool", words[1:], pool.ORDER, account_rows())
                return 0
            Chosen.limits_menu = True
        elif words[0] in ("startwith", "fix", "use"):
            if Chosen.start_account:
                die("Choose a starting account only once.")
            if words[0] == "startwith" and (len(words) < 2 or not re.fullmatch("[1-9][0-9]*", words[1]) and words[1] not in ACCOUNTS):
                die("Choose one account, e.g. claudefullpool 1,4 startwith 4 resume")
            if len(words) < 2:
                die("Which account? For example:  claudefullpool fix 1")
            Chosen.start_option = "startwith" if words[0] == "startwith" else "fix"
            words = words[1:]
            Chosen.start_arg, Chosen.start_account = words[0], full_name(words[0])
            known_account(Chosen.start_account)
        elif words[0] not in ("auto", "switchon", "switch-on"):
            if words[0] in pool_security.HELP or Chosen.group or not is_group(words[0]):
                break
            if len(words) > 1 and words[1] in ("login", "logout"):
                words = [words[1], words[0], *words[2:]]
                break
            set_group(words[0])
        words = words[1:]
    word, rest = (words[0], words[1:]) if words else ("", [])
    if Chosen.start_account and not pool.in_group(Chosen.start_account):
        die(f"{Chosen.start_account} is not one of the accounts {Chosen.group}.")
    if Chosen.limits_menu and (Chosen.manual or Chosen.start_option == "fix"):
        die('"setlimitquota" swaps the accounts by itself, so it does not go with "manual" or "fix". '
            "Use for example:  claudefullpool 1,2 startwith 1 setlimitquota")
    if word == "resume":
        return run(["--resume", *rest])             # no id = Claude's list of conversations
    if word == "continue":
        return run(["--continue", *rest])
    if word in ("help", "-h", "--help"):
        from cli_help import help_text
        say(help_text("claudefullpool", color=COLOR, windows=True, settings=pretty(pool.SETTINGS_FILE)))
        return 0
    commands = {"status": cmd_status, "s": cmd_status, "--status": cmd_status, "setup": cmd_setup, "doctor": cmd_doctor, "uninstall": cmd_uninstall}
    if word in commands:
        return commands[word]()
    if word in ("login", "add", "logout", "accounts", "move"):
        with pool.ORDER.editing():
            pool.reload_accounts()
            if word in ("login", "add"):
                return cmd_login(rest) if word == "login" else cmd_add(rest)
            return cmd_accounts(words)
    commands = {"switch": cmd_switch, "reset": cmd_reset, "log": cmd_log, "logs": cmd_log}
    if word in commands:
        return commands[word](rest)
    return run(rest if word == "--" else words)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        tell()
        info("Stopped.")
        sys.exit(130)
    except OSError as error:
        if sys.stderr:
            warn(f"Stopped: {error}")
        sys.exit(1)
