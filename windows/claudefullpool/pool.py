"""What claudefullpool and hook.py share: settings, accounts, quota numbers, choosing an account.
The Linux version of this file is ../../claudefullpool/lib/common.sh."""
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(HERE), "common"), os.path.join(os.path.dirname(os.path.dirname(HERE)), "common")]
import accounts  # noqa: E402
import quota_limits  # noqa: E402
import win  # noqa: E402
from win import HOME, read_json, read_text  # noqa: E402

STATE = os.environ.get("CLAUDEFULLPOOL_STATE") or os.path.join(HERE, "state")
ACCOUNTS_FILE = os.environ.get("CLAUDEFULLPOOL_ACCOUNTS") or os.path.join(HERE, "accounts.conf")
SETTINGS_FILE = os.environ.get("CLAUDEFULLPOOL_CONF") or os.path.join(HERE, "pool.conf")
RUN = os.environ.get("CLAUDEFULLPOOL_RUN_ID", "")


def state(*names):
    return os.path.join(STATE, *names)


def log(event):
    path = state("pool.log")
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(path, "a", encoding="utf-8") as file:
            file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {event}\n")
        if os.path.getsize(path) > 1_000_000:
            win.write_text(path, "".join(read_text(path).splitlines(True)[-3000:]))
    except OSError:
        pass


def clock(when):
    """18:40 today, or "Tue 18:40" on another day."""
    at = datetime.fromtimestamp(when)
    return at.strftime("%H:%M") if at.date() == datetime.now().date() else at.strftime("%a %H:%M")


def span(seconds):
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h {seconds % 3600 // 60:02}m"
    return f"{seconds // 60}m" if seconds >= 60 else f"{seconds}s"


# ============================== settings (change them in pool.conf, not here) ==============================

SWITCH_AT = "95"
YOLO = "1"
SWITCH_COUNTDOWN = "5"
WAIT_POLL = "30"
RESET_MARGIN = "60"             # seconds added to a reset time, to be safe
SHARED_HOME = "~/.claude"
SHARED_DIRS = "projects file-history"
WATCH_PROMPT = ("The account was changed. Your commands are still running. Watch them again, as the note about them says, so that you get a "
                "message when they end. Do nothing else until then, if you were only waiting for them.")
CONTINUE_PROMPT = ("The last turn was cut off, because the account reached a limit or was changed. It can go on now. First check "
                   "where the work stands (git status, the files you were editing, anything that was running), then continue "
                   "from where you stopped. If it was already finished, just say so.")
for line in read_text(SETTINGS_FILE).splitlines():
    found = re.match(r"""\s*(SWITCH_AT|YOLO|SWITCH_COUNTDOWN|WAIT_POLL|RESET_MARGIN|SHARED_HOME|SHARED_DIRS|CONTINUE_PROMPT)=
                         (?:"([^"]*)"|'([^']*)'|([^\s#]*))""", line, re.X)
    if found:
        globals()[found[1]] = next(value for value in found.groups()[1:] if value is not None)


def number(text, otherwise):
    return int(text) if text.isdecimal() else otherwise


# ============================== accounts ==============================

def full_path(path):
    """The path as it can be compared: "~" and links resolved, small letters."""
    return os.path.normcase(os.path.realpath(os.path.expanduser(path)))


ORDER = accounts.Order(STATE)
LIMITS = quota_limits.Limits(STATE)             # "claudefullpool setlimitquota"


def load_accounts():
    """accounts.conf -> {"acct1": its config folder, …}"""
    folders = {}
    for row in read_text(ACCOUNTS_FILE).splitlines():
        words = row.split(None, 1)
        if len(words) == 2 and not words[0].startswith("#"):
            folders[ORDER.name(words[0])] = os.path.normpath(os.path.expanduser(words[1].strip()))
    if ORDER.path.exists():
        return {key: folders[key] for key in sorted(folders, key=accounts.sort_key)}
    return folders


ACCOUNTS = load_accounts()
shared_home = os.path.normpath(os.path.expanduser(SHARED_HOME))


def reload_accounts():
    ACCOUNTS.clear()
    ACCOUNTS.update(load_accounts())


def listed_accounts():
    for name, folder in ACCOUNTS.items():
        if ORDER.profile(name) not in ORDER.out or os.path.isfile(os.path.join(folder, ".credentials.json")):
            yield name, folder


def account_of(folder):
    """config folder -> account"""
    wanted = full_path(folder)
    return next((name for name, its_folder in ACCOUNTS.items() if full_path(its_folder) == wanted), None)


def full_name(word):
    """ "3" -> "acct3"; names stay as they are """
    return f"acct{word}" if word.isdecimal() else word


def short(name):
    """ "acct2" -> "2", as the user types it """
    return name.removeprefix("acct")


def in_group(name):
    """May this account be used in this run? ("claudefullpool 1,2")"""
    only = os.environ.get("CLAUDEFULLPOOL_ONLY", "").split()
    return not only or name in only


def current_account():
    """the account this Claude runs on"""
    return account_of(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")) or os.environ.get("CLAUDEFULLPOOL_ACCOUNT")


def is_default(folder):
    return full_path(folder) == full_path(os.path.join(HOME, ".claude"))


def config_file(folder):
    """Claude keeps the login's name and the trusted folders here."""
    return os.path.join(HOME if is_default(folder) else folder, ".claude.json")


def open_windows(folder, running=None):
    """How many Claude windows use this config folder now. Claude keeps a small file for each of them."""
    running = win.processes() if running is None else running
    numbers = [re.fullmatch(r"(\d+)\.json", os.path.basename(path)) for path in glob.glob(os.path.join(glob.escape(folder), "sessions", "*.json"))]
    return sum(running.get(int(found[1]), (0, ""))[1].startswith("claude") for found in numbers if found)


# ============================== quota numbers (saved by the status bar) ==============================

class Usage:
    def __init__(self, account=None, data=None):
        data = data or read_json(state("usage", f"{ORDER.profile(account)}.json"))
        five, week = data.get("five_hour") or {}, data.get("seven_day") or {}
        self.used, self.reset = five.get("used"), five.get("resets_at")
        self.week, self.week_reset = week.get("used"), week.get("resets_at")
        self.updated = data.get("updated_at")

    def left(self):
        """% of the 5-hour quota left"""
        now = time.time()
        if self.used is None or (self.reset and self.reset <= now):         # nothing known, or it is full again
            return 100
        if not self.reset and self.updated and now - self.updated > 18000:
            return 100
        return min(100, max(0, 100 - self.used))

    def week_used(self):
        return 0 if self.week is None or (self.week_reset and self.week_reset <= time.time()) else self.week

    def full_until(self, limit=(0, 0)):
        """When a used up 5-hour or weekly quota is free again; None if neither is used up. Down to the limit counts as used up."""
        full = [reset for used, reset, kept in ((self.used, self.reset, limit[0]), (self.week, self.week_reset, limit[1]))
                if (used or 0) >= 100 - kept and (reset or 0) > time.time()]
        return max(full, default=None)

    def reached(self, limit):
        """ "5h 4% left": what is down to the limit """
        return ", ".join(f"{name} {left}% left" for name, left, kept in zip(("5h", "week"), (self.left(), 100 - self.week_used()), limit)
                         if kept and left <= kept)


def limited(account):
    """(until when, why) if this account hit its limit ("limit") or its login no longer works ("login"), else (None, "")"""
    path = state("limited", ORDER.profile(account))
    words = read_text(path).split()
    if not words:
        return None, ""
    if words[0].isdecimal() and int(words[0]) > time.time():
        return int(words[0]), words[1] if len(words) > 1 else ""
    win.remove(path)
    return None, ""


def mark_limited(account, until, why):
    win.write_text(state("limited", ORDER.profile(account)), f"{until} {why}\n")


def limit_of(account):
    """What the user wants to keep of the 5-hour and weekly quota of this account, in %. It is read again every time, because it
    can be changed while Claude is open. It does not count with "manual" and "fix" (then CLAUDEFULLPOOL_LIMITS is empty), nor
    for the account that the user asked for although it was at its limit (CLAUDEFULLPOOL_NO_LIMIT)."""
    if not os.environ.get("CLAUDEFULLPOOL_LIMITS") or account == os.environ.get("CLAUDEFULLPOOL_NO_LIMIT"):
        return 0, 0
    return LIMITS.of(ORDER.profile(account))


def free_at(account):
    """When this account can be used again; None = now."""
    return max(filter(None, (limited(account)[0], Usage(account).full_until(limit_of(account)))), default=None)


def at_limit(account):
    """ "5h 4% left", if only the limit of the user is in the way: there is still some quota. Otherwise "" """
    usage, limit = Usage(account), limit_of(account)
    if limited(account)[0] or usage.full_until() or not usage.full_until(limit):
        return ""
    return usage.reached(limit)


# ============================== the no-API rule ==============================

def account_problem(account):
    """why this account must not be used; "" if it is fine"""
    folder = ACCOUNTS.get(account)
    if not folder:
        return "not in accounts.conf"
    if not os.path.isdir(folder):
        return "folder missing"
    login = read_json(os.path.join(folder, ".credentials.json")).get("claudeAiOauth") or {}
    if not (login.get("refreshToken") or login.get("accessToken")):
        return "not logged in"
    if has_api_key(folder):
        return "API key in settings.json (not allowed)"
    config = read_json(config_file(folder))
    if config:
        if config.get("primaryApiKey"):
            return "API-key login (not allowed)"
        if (config.get("oauthAccount") or {}).get("hasExtraUsageEnabled") is True:
            return "paid extra usage is on (not allowed)"
        if config.get("hasCompletedOnboarding") is not True:
            return "first start not finished"
    return ""


# With one of these Claude uses an API key or a cloud account, which costs money per use
PAID = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_IDENTITY_TOKEN_FILE", "CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD", "CLAUDE_CODE_USE_MANTLE", "CLAUDE_CODE_USE_GATEWAY")


def has_api_key(folder):
    settings = read_json(os.path.join(folder, "settings.json"))
    env = settings.get("env") or {}
    return bool(settings.get("apiKeyHelper")) or any(str(env.get(name) or "").lower() not in ("", "0", "false") for name in PAID)


# ============================== choosing an account ==============================

def claims(account):
    """starts in the last 20 seconds, so that two terminals don't take the same account"""
    recent = 0
    for path in glob.glob(state("claims", f"{ORDER.profile(account)}.*")):
        try:
            recent += time.time() - os.path.getmtime(path) < 20
        except OSError:
            pass
    return recent


def claim(account):
    os.makedirs(state("claims"), exist_ok=True)
    for path in glob.glob(state("claims", "*")):
        try:
            if time.time() - os.path.getmtime(path) > 300:
                win.remove(path)
        except OSError:
            pass
    open(state("claims", f"{ORDER.profile(account)}.{os.getpid()}"), "w").close()


def pick_account(exclude=None, fast=False):
    """(the account with the most 5-hour quota left, or None; when the first used up account is free again, or None)

    The same quota: the one with fewer windows open, then the one with less weekly use. fast = without the slow checks."""
    running = {} if fast else win.processes()
    choices, waits = [], []
    for place, (name, folder) in enumerate(ACCOUNTS.items()):
        if name == exclude or not in_group(name):
            continue
        if not os.path.isfile(os.path.join(folder, ".credentials.json")) if fast else account_problem(name):
            continue
        until = free_at(name)
        if until:
            waits.append(until)
            continue
        usage = Usage(name)
        windows = 0 if fast else open_windows(folder, running) + claims(name)
        choices.append((-usage.left(), windows, usage.week_used(), place, name))
    return min(choices)[-1] if choices else None, min(waits, default=None)


# ============================== moving a conversation to another account ==============================

def our_claude():
    """The Claude that claudefullpool started, if this hook runs in it (and not in a Claude that was started inside it)."""
    ours = read_text(state("runs", f"{RUN}.claude")).strip()
    if not RUN or not ours.isdecimal():
        return None
    running, at = win.processes(), os.getpid()
    for _ in range(30):
        at = running.get(at, (0, ""))[0]        # one step up: who started it
        if at == int(ours):
            return at
        starter, name = running.get(at, (0, ""))
        if name.startswith("claude"):           # Scoop puts a small starter between us and Claude. It is no Claude: it has no such file
            folder = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
            return starter if starter == int(ours) and not os.path.exists(os.path.join(folder, "sessions", f"{starter}.json")) else None
        if not at:
            return None
    return None


def write_handoff(run, session, why, account, folder, to="", message="", delay=0.0):
    """claudefullpool waits for this file. Then it closes Claude after `delay` seconds ("idle" = as soon as Claude has ended its
    turn) and opens the conversation on another account."""
    win.write_json(state("handoff", f"{run}.json"), {"session_id": session, "reason": why, "from": account, "to": to,
                                                     "cwd": folder, "message": message, "delay": delay, "at": int(time.time())})


# ============================== Claude's commands go on when the account is changed ==============================

SHELLS = ("bash", "sh", "pwsh", "powershell", "cmd")
WAIT_FOR = 'powershell -NoProfile -Command "Wait-Process -Id {}"'      # these two work in Git Bash and in PowerShell
STOP = "taskkill -PID {} -T -F"


def running_commands(claude):
    """The commands that Claude runs now: [(their first process, the file with their output), …]"""
    table, found = win.processes(), []
    for process in win.family(claude):                  # not only its children: Scoop puts a small starter in front of Claude
        parent, name = table.get(process, (0, ""))
        if name.removesuffix(".exe") not in SHELLS or not table.get(parent, (0, ""))[1].startswith("claude"):
            continue
        line, output = win.about(process)               # hooks, MCP servers and monitors write to Claude itself
        if re.search(r"[\\/]tasks[\\/][^\\/]+\.output$", output) and "Wait-Process -Id" not in line:
            found.append((process, output))
    return found


def command_text(family):
    """What a command runs. Git Bash gets it as … eval 'THE COMMAND' …, with '"'"' for a ' in it. PowerShell gets it in another
    way, so then what it has started has to do."""
    lines = [win.about(process)[0] for process in family]
    for line in lines:
        if found := re.search(r"""\beval '((?:[^']|'"'"')*)'""", line.replace('\\"', '"')):
            return found[1].replace("'\"'\"'", "'")[:300]
    usual = [line for line in lines if line and "conhost.exe" not in line and "__claudeCode" not in line]
    return (usual or lines or [""])[0][:300]


def kept_commands(run):
    """Those that went on when the account was changed, and still run: [{process, started, output, text}, …]"""
    return [command for command in win.read_json(state("runs", f"{run}.commands")).get("commands") or []
            if win.started(command["process"]) == command["started"]]


def commands_note(run):
    """What the next Claude has to know about them; "" if there are none."""
    kept = kept_commands(run)
    if not kept:
        return ""
    return "\n".join([
        "The account was changed. These commands, which you had started before, are STILL RUNNING. The change did not stop them, also if "
        "a message in this conversation says that they were stopped or did not finish. Do not start them a second time.",
        *(f"- process {command['process']}: {command['text']}\n  output: {command['output']}\n  to get a message when it ends, run this in "
          f"the background: {WAIT_FOR.format(command['process'])}\n  to stop it: {STOP.format(command['process'])}" for command in kept)])


def transcript(session):
    """conversation -> its file"""
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", session or ""):
        return None
    return next(glob.iglob(os.path.join(glob.escape(win.long_path(shared_home)), "projects", "*", session + ".jsonl")), None)


def entries(session, backwards=False):
    """What Claude saved of a conversation, line by line (the last line can be half, when Claude was closed)"""
    path = transcript(session)
    rows = read_text(path).split("\n") if path else []
    for row in reversed(rows) if backwards else rows:
        try:
            entry = json.loads(row)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def was_cut_off(session, status):
    """Was Claude still working on the conversation when it was stopped? status = what Claude said last: busy, idle, …"""
    if status in ("idle", "shell"):             # it had finished, or the user had stopped it with Esc ("shell": a command still runs)
        return False
    for entry in entries(session, backwards=True):      # then it ends with a message or a tool, not with an answer
        if entry.get("type") not in ("user", "assistant") or entry.get("isSidechain"):
            continue
        content = (entry.get("message") or {}).get("content") or []
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else [p for p in content if isinstance(p, dict)]
        words = " ".join(part.get("text") or "" for part in parts)
        if re.match(r"<(bash|command|local-command)-|Caveat:", words):          # "!" and local commands don't count
            continue
        if entry["type"] == "user":
            return not words.startswith("[Request interrupted")
        return any(part.get("type") == "tool_use" for part in parts)
    return False


# ============================== when does a limit end? ==============================

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def reset_in(text):
    """From "…resets 6:40pm…", "…resets Dec 3, 11pm…", "…resets in 2h 5m…" or "…|1764412800"; None if it does not say."""
    now = datetime.now()

    def hour(clock_hour, half):
        return int(clock_hour) % 12 + (12 if half.lower() == "pm" else 0) if half else int(clock_hour)

    try:
        if found := re.search(r"\|(\d{10})\b", text):
            return int(found[1])
        if (found := re.search(r"resets in (?:(\d+) ?h[a-z]*)? ?(?:(\d+) ?m[a-z]*)?", text, re.I)) and (found[1] or found[2]):
            return int(now.timestamp()) + int(found[1] or 0) * 3600 + int(found[2] or 0) * 60
        time_of_day = r"(\d{1,2})(?::(\d\d))? ?([ap]m)"
        if found := re.search(r"resets(?: at| on)? ([a-z]{3,9}) (\d{1,2}),?(?: (\d{4}),?)?(?: at)? " + time_of_day, text, re.I):
            month = MONTHS.index(found[1][:3].lower()) + 1
            when = datetime(int(found[3] or now.year), month, int(found[2]), hour(found[4], found[6]), int(found[5] or 0))
            if not found[3] and when <= now - timedelta(minutes=2):
                when = when.replace(year=now.year + 1)
            return int(when.timestamp())
        if found := re.search(r"resets(?: at)? " + time_of_day + "?", text, re.I):
            when = now.replace(hour=hour(found[1], found[3]), minute=int(found[2] or 0), second=0, microsecond=0)
            # "6:40pm" at 18:40:20 means now, not tomorrow
            return int((when if when > now - timedelta(minutes=2) else when + timedelta(days=1)).timestamp())
    except ValueError:
        pass
    return None


def limit_ends(account, text):
    """when this account should work again, from Claude's message and the numbers of the status bar"""
    until, usage, now = reset_in(text), Usage(account), time.time()
    if until:                                   # the message knows the minute, the status bar the second
        until = next((exact for exact in (usage.reset, usage.week_reset) if exact and abs(exact - until) <= 90), until)
    elif (usage.week or 0) >= 99 and (usage.week_reset or 0) > now:
        until = usage.week_reset
    else:
        until = usage.reset if (usage.reset or 0) > now else int(now) + 1800
    return until + number(RESET_MARGIN, 60)
