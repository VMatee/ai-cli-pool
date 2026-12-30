"""codexfullpool - Codex CLI on several ChatGPT accounts, for Windows. "codexfullpool help" shows the commands.

How it works: Codex's terminal screen talks to a Codex "app server" through this program. When a turn
fails because of a usage limit, this program signs the app server in to another account and continues
the same conversation. If every account is used up, it stands by until one resets, then continues.
Only ChatGPT subscription logins are used, never an API key.

The Linux version of this file is ../../codexfullpool/codexfullpool.py. Most of it is the same: compare the two when you
change one of them. The differences come from Windows; they are in common/win.py wherever that is possible.
"""
import asyncio
import base64
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "common"))
import pool_security  # noqa: E402
if __name__ == "__main__":
    GENERATION = pool_security.guard(sys.argv[1:], windows=True)
import accounts  # noqa: E402
import codex_accounts  # noqa: E402
import quota_limits  # noqa: E402
sys.path[:0] = [str(HERE.parent / "common"), str(HERE / "vendor" / "websockets-15.0.1-py3-none-any.whl")]
import update  # noqa: E402
import win  # noqa: E402
from websockets.asyncio.client import connect  # noqa: E402
from websockets.asyncio.server import serve  # noqa: E402
from websockets.exceptions import ConnectionClosed  # noqa: E402

CODEX = win.find_program("codex")
INSTALL = "irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex"

TESTED_CODEX = ("0.179.0", "0.180.0")     # the oldest and the newest Codex this was tested with
SWITCH_AT = 95          # % of the 5-hour quota used: move to another account when a turn ends
LONGEST_NAP = 300       # while standing by, check the quota again at least this often (seconds)
RETRY = 60              # the same, when it is not known when an account can be used again

HOME = Path.home()
POOL_HOME = HOME / ".codexfullpool"      # Codex keeps the pool's conversations here
OWN = POOL_HOME / "pool"                 # our own files: event log and running sessions
RUNS, LOG = OWN / "runs", OWN / "pool.log"
ORDER = accounts.Order(OWN)
LIMITS = quota_limits.Limits(OWN)       # "codexfullpool setlimitquota"
DEFAULT_HOME = HOME / ".codex"          # settings and terminal stay here even if its number changes
FILE_STORE = ["-c", 'cli_auth_credentials_store="file"']

YOLO = ["--dangerously-bypass-approvals-and-sandbox"]
YOLO_CONFIG = ["-c", 'approval_policy="never"', "-c", 'sandbox_mode="danger-full-access"']
# No questions that would block an automatic start: "update Codex?" and "switch to a cheaper model?"
QUIET = ["-c", "check_for_update_on_startup=false", "-c", "notice.hide_rate_limit_model_nudge=true"]
INIT = {"clientInfo": {"name": "codexfullpool", "version": "1"}, "capabilities": {"experimentalApi": True}}
CONTINUE = ("The last turn was cut off, because the account reached a limit or was changed. It can go on now. "
            "First check where the work stands (git status, the files you were editing, anything that was running), "
            "then continue from where you stopped. If it was already finished, just say so.")
LIMIT, LOGGED_OUT = "reached its usage limit", "is logged out"      # why another account has to go on
OWN_LIMIT = "reached the limit you set"
SOONER = "To go on sooner, change the limits in another terminal: codexfullpool setlimitquota"
MOVED = "network permission was revoked"        # Codex's own words when the account changes while it waits for an answer

COLOR = win.colors()
B, D, RED, GRN, YEL, CYN, N = (("\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m")
                               if COLOR else ("",) * 7)
OK, BAD, WRN = f"{GRN}{win.TICK}{N}", f"{RED}{win.CROSS}{N}", f"{YEL}!{N}"


# ============================== small helpers ==============================

def say(text=""):
    print(text, flush=True)


def info(text):
    print(f"{CYN}[codexfullpool]{N} {text}", file=sys.stderr, flush=True)


def die(text):
    print(f"{CYN}[codexfullpool]{N} {RED}{text}{N}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def plain(path):
    """Codex writes C:\\project as \\\\?\\C:\\project. Not every program understands that."""
    text = str(path)
    return text[4:] if re.match(r"\\\\\?\\[a-zA-Z]:", text) else text


def pretty(path):
    return win.pretty(plain(path))


def clock(when):
    """18:40 today, or "Tue 18:40" on another day."""
    at = datetime.fromtimestamp(when)
    return at.strftime("%H:%M") if at.date() == datetime.now().date() else at.strftime("%a %H:%M")


def span(seconds):
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h {seconds % 3600 // 60:02}m"
    return f"{seconds // 60}m" if seconds >= 60 else f"{seconds}s"


def log(event):
    try:
        OWN.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as out:
            out.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {event}\n")
        if LOG.stat().st_size > 1_000_000:
            LOG.write_text("".join(LOG.read_text().splitlines(True)[-3000:]))
    except OSError:
        pass


# ============================== accounts ==============================

def home_of(n):
    profile = accounts.number(ORDER.profile(acct(n)))
    return DEFAULT_HOME if profile == 1 else HOME / f".codex-account{profile}"


def acct(n):
    return f"acct{n}"


def known_accounts():
    """Current numbers of ~/.codex and every ~/.codex-account<N> folder on this PC."""
    found = {1}
    for path in HOME.glob(".codex-account*"):
        match = re.fullmatch(r"\.codex-account([1-9]\d*)", path.name)
        if match and int(match[1]) > 1 and path.is_dir():
            found.add(int(match[1]))
    return sorted(accounts.number(ORDER.name(acct(n))) for n in found)


def listed_accounts():
    """Keep signed-out folders for history and later login, without reporting them as broken."""
    numbers = [n for n in known_accounts() if ORDER.profile(acct(n)) not in ORDER.out or (home_of(n) / "auth.json").exists()]
    return numbers or [1]


class Login(NamedTuple):
    token: str
    account_id: str
    user: str
    email: str
    plan: str


def claims_of(token):
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def read_login(n):
    """The ChatGPT login saved for this account, or None. An API key does not count as a login."""
    try:
        saved = win.read_json(home_of(n) / "auth.json")["tokens"]
        token = saved["access_token"]
        claims = claims_of(token)
        about = claims.get("https://api.openai.com/auth") or {}
        email = (claims.get("https://api.openai.com/profile") or {}).get("email") or ""
        if not email and saved.get("id_token"):
            email = claims_of(saved["id_token"]).get("email") or ""
        account_id = saved.get("account_id") or about["chatgpt_account_id"]
        return Login(token, account_id, str(claims.get("sub")), email, about.get("chatgpt_plan_type") or "?")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def usable_logins(numbers, tell=True):
    """The logged-in accounts among these. Two accounts with the same login share one quota: keep the first."""
    seen, result = {}, []
    for n in numbers:
        login = read_login(n)
        if not login:
            if tell:
                info(f"{YEL}{acct(n)} is not logged in — log it in with: codexfullpool login {n}{N}")
            continue
        key = (login.account_id, login.user)
        if key in seen:
            if tell:
                info(f"{YEL}{acct(n)} has the same login as {acct(seen[key])}, so it is not used. "
                     f"Use another ChatGPT account: codexfullpool login {n}{N}")
            continue
        seen[key] = n
        result.append(n)
    return result


# ============================== talking to Codex ==============================

def clean_env(codex_home):
    """Codex must use the ChatGPT logins, not a key that happens to be set in this terminal."""
    env = {k: v for k, v in os.environ.items() if k not in ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN")}
    env["CODEX_HOME"] = str(codex_home)
    return env


@asynccontextmanager
async def app_server(codex_home, *options, extra_env=None, errors=asyncio.subprocess.DEVNULL):
    proc = await asyncio.create_subprocess_exec(
        CODEX, "app-server", *options, env={**clean_env(codex_home), **(extra_env or {})},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=errors, limit=64 << 20)
    try:
        yield proc
    finally:
        win.stop_tree(proc.pid)
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.communicate(), 5)       # until its pipes are closed too
        except asyncio.TimeoutError:
            await proc.wait()


class RPC:
    """Requests to an app server, one at a time."""

    def __init__(self, send, receive):
        self.send, self.receive, self.last = send, receive, 0
        self.lock = asyncio.Lock()

    async def call(self, method, params, timeout=25):
        async with self.lock:
            self.last += 1
            await self.send(json.dumps({"id": self.last, "method": method, "params": params}))
            return await asyncio.wait_for(self._answer(method), timeout)

    async def _answer(self, method):
        while True:
            raw = await self.receive()
            if not raw:
                raise RuntimeError("the Codex app server closed")
            msg = json.loads(raw)
            if msg.get("id") == self.last and "method" not in msg:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {(msg['error'] or {}).get('message', 'failed')}")
                return msg["result"]


@asynccontextmanager
async def ask_codex(codex_home, *options):
    """A short-lived app server, to read something from one Codex folder."""
    async with app_server(codex_home, *options) as proc:
        async def send(text):
            proc.stdin.write((text + "\n").encode())
            await proc.stdin.drain()
        rpc = RPC(send, proc.stdout.readline)
        await rpc.call("initialize", INIT)
        yield rpc


# ============================== quota ==============================

class Quota(NamedTuple):
    left: int                    # % of the 5-hour quota left
    reset: Optional[int]         # when the 5-hour quota resets
    week_used: Optional[int]
    free_at: Optional[int]       # used up until then; None = can be used now
    own_limit: str = ""          # "5h 4% left", if only the limit that the user set is in the way


def limit_of(n):
    """How much of the 5-hour and the weekly quota the user wants to keep, in %. (0, 0) = no limit"""
    return LIMITS.of(ORDER.profile(acct(n)))


def no_limit(n):
    return 0, 0


def parse_quota(usage, limit=(0, 0)):
    limits = usage["rateLimits"]
    now = int(time.time())
    windows = [w for w in (limits.get("primary"), limits.get("secondary")) if w]
    windows.sort(key=lambda w: w.get("windowDurationMins") or 0)
    short = next((w for w in windows if (w.get("windowDurationMins") or 0) <= 1440), None)
    week = next((w for w in windows if (w.get("windowDurationMins") or 0) > 1440), None)
    main = short or week
    left = 100 - round(main["usedPercent"]) if main else 100
    full = [w for w in windows if w["usedPercent"] >= 100]
    used_up = bool(full or limits.get("spendControlReached") or usage.get("ordinaryUsageAllowed") is False)
    low = {name: w for name, w, keep in (("5h", short, limit[0]), ("week", week, limit[1]))
           if w and keep and 100 - round(w["usedPercent"]) <= keep}
    free_at = None
    if used_up or low:
        over = full + list(low.values())
        resets = [w["resetsAt"] for w in (over or windows) if w.get("resetsAt")]
        free_at = max(max(resets) if over and resets else min(resets, default=now + 1800), now + 1)
    return Quota(0 if used_up else max(0, min(100, left)), main.get("resetsAt") if main else None,
                 round(week["usedPercent"]) if week else None, free_at,
                 "" if used_up else ", ".join(f"{name} {100 - round(w['usedPercent'])}% left" for name, w in low.items()))


async def read_quota(n, limit=(0, 0), *, check_login=False):
    async with AsyncExitStack() as stack:
        if check_login:
            await stack.enter_async_context(only_one_renewal(n))
        rpc = await stack.enter_async_context(ask_codex(home_of(n), *FILE_STORE))
        return parse_quota(await codex_accounts.usage(rpc, check_login), limit)


async def read_quotas(numbers, limits=no_limit, *, check_login=False):
    """{account: Quota, or the error}"""
    reads = (asyncio.wait_for(read_quota(n, limits(n), check_login=check_login), 40) for n in numbers)
    results = await asyncio.gather(*reads, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, Exception):
            raise result
    return dict(zip(numbers, results))


def best_account(quotas, not_before=None):
    """(the account with the most quota left or None, when the first used-up account is free again)"""
    now, choices, waits = time.time(), [], []
    for n, quota in quotas.items():
        if not isinstance(quota, Quota):
            continue
        until = max(quota.free_at or 0, (not_before or {}).get(n, 0))
        if until > now:
            waits.append(until)
        else:
            choices.append((quota.left, -(quota.week_used or 0), -n))
    return (-max(choices)[2] if choices else None), (min(waits) if waits else None)


def own_limits(quotas):
    """Is one of them only at the limit that the user set?"""
    return any(isinstance(quota, Quota) and quota.own_limit for quota in quotas.values())


def nap(until):
    """How long to sleep before looking at the quota again."""
    return min(LONGEST_NAP, max(5, until - time.time() + 3)) if until else RETRY


async def doze(until, tell=lambda: None):
    """Sleep that long, or until the user changes the limits."""
    end, limits = time.time() + nap(until), LIMITS.stamp()
    while time.time() < end and LIMITS.stamp() == limits:
        tell()
        await asyncio.sleep(1)


# ============================== saved conversations ==============================

def history_homes():
    return [h for h in [POOL_HOME, *map(home_of, known_accounts())] if h.is_dir()]


async def conversations(cwd):
    """Every saved conversation (in this folder, or in all folders), newest first: [(codex home, thread)]"""
    async def listing(codex_home):
        rows, cursor = [], None
        async with ask_codex(codex_home) as rpc:
            while True:
                page = await rpc.call("thread/list", {
                    "cwd": cwd, "cursor": cursor, "limit": 100, "sortKey": "updated_at",
                    "sourceKinds": ["cli", "vscode", "exec", "appServer", "unknown"]})
                rows += [(codex_home, t) for t in page["data"] if not t.get("parentThreadId")]
                cursor = page.get("nextCursor")
                if not cursor:
                    return rows
    homes = history_homes()
    found = []
    for codex_home, result in zip(homes, await asyncio.gather(*map(listing, homes), return_exceptions=True)):
        if isinstance(result, Exception):
            info(f"{YEL}Could not list the conversations in {pretty(codex_home)}: {result}{N}")
        else:
            found += result
    return sorted(found, key=lambda row: row[1]["updatedAt"], reverse=True)


def one_line(text, width):
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= width else text[:width - 1] + "…"


def choose_conversation(rows):
    shown = rows
    while True:
        for number, (_, thread) in reversed(list(enumerate(shown, 1))):
            title = one_line(thread.get("name") or thread.get("preview") or "(untitled)", 80)
            stamp = datetime.fromtimestamp(thread["updatedAt"]).strftime("%Y-%m-%d %H:%M")
            say(f"{B}{number:4}{N}  {D}{stamp}{N}  {title}  {D}{pretty(thread['cwd'])}{N}")
        try:
            answer = input("Number to open, a word to search, or q to quit: ").strip()
        except (EOFError, KeyboardInterrupt):
            raise SystemExit(0)
        if answer.lower() == "q":
            raise SystemExit(0)
        if answer.isdecimal():
            if 1 <= int(answer) <= len(shown):
                return shown[int(answer) - 1]
            say("That number is not in the list.")
            continue
        shown = [(h, t) for h, t in rows if answer.casefold() in
                 " ".join([t["id"], t["cwd"], t.get("name") or "", t.get("preview") or ""]).casefold()]
        if not shown:
            say("Nothing found. Search again, or press Enter to see all.")
            shown = []


async def find_conversation(wanted):
    async def look(codex_home):
        async with ask_codex(codex_home) as rpc:
            return codex_home, (await rpc.call("thread/read", {"threadId": wanted, "includeTurns": False}))["thread"]
    for result in await asyncio.gather(*map(look, history_homes()), return_exceptions=True):
        if not isinstance(result, Exception):
            return result
    die(f"No saved conversation with the id {wanted}. See the list with: codexfullpool resume --all")


# ============================== a running session ==============================

def turn_error(msg):
    """The error object, if this message says that a turn failed."""
    params = msg.get("params") or {}
    if msg.get("method") == "error" and not params.get("willRetry"):
        error = params.get("error")
    elif msg.get("method") == "turn/completed":
        error = params["turn"].get("error")
    else:
        return None
    return error if isinstance(error, dict) else None


@asynccontextmanager
async def only_one_renewal(n):
    """A login can be renewed only once with the same key, so sessions must not do it at the same time."""
    OWN.mkdir(parents=True, exist_ok=True)
    with (OWN / f"renew-{n}.lock").open("a+b") as lock:
        for _ in range(40):
            if win.try_lock(lock):
                break
            await asyncio.sleep(0.2)
        yield


class Link:
    """One connection of Codex's screen, and its connection to the app server."""

    def __init__(self, screen, server):
        self.screen, self.server = screen, server
        self.models = {}                        # conversation -> the model chosen in it
        self.current = None                     # the conversation on the screen
        self.opening = {}                       # request ID -> completion of thread startup

    async def tell(self, thread, text):
        """A quiet note: Codex counts it in its corner and shows it with F2."""
        await self.to_screen({"method": "warning", "params": {"threadId": thread, "message": "codexfullpool: " + text}})

    async def show(self, thread, turn, text):
        """A line in the conversation. Only for a turn that has ended: Codex shows it as an error of that turn."""
        await self.to_screen({"method": "error", "params": {"threadId": thread, "turnId": turn, "willRetry": False, "error": {
            "message": text, "codexErrorInfo": "other", "additionalDetails": None, "misalignment": None}}})

    async def to_screen(self, msg):
        try:
            await self.screen.send(json.dumps(msg))
        except ConnectionClosed:
            pass


class Stopped(NamedTuple):
    """A turn that another account has to continue."""
    link: Link
    turn: str
    problem: str                                # LIMIT, OWN_LIMIT, LOGGED_OUT or MOVED


class Session:
    def __init__(self, allowed, manual, start, auto, words):
        self.allowed, self.manual, self.active, self.auto, self.words = allowed, manual, start, auto, words
        self.early = auto and len(allowed) > 1
        self.run = f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
        self.used = None            # % of the 5-hour quota used, as last reported by the running session
        self.week_used = None       # the same for the weekly quota
        self.not_before = {}        # account -> it hit its limit; do not use it before this time
        self.changing = asyncio.Lock()
        self.target = start         # the account in use, or the one it is changing to
        self.turn_on = {}           # conversation -> the account its current turn started on
        self.working = {}           # conversation -> (Link, turn) that has not ended; None: only asked for
        self.tool_since = {}        # conversation -> since when it waits for a command
        self.step_done = 0          # when a turn last had its result and was about to ask the AI again
        self.children = set()       # conversations of sub-agents: the main conversation takes care of them
        self.typed_in = set()       # conversations the user wrote in, so never a sub-agent
        self.cut_off = {}           # conversation -> Stopped: to be continued as soon as an account can be used
        self.recovery = None        # the task that finds quota and continues them
        self.question = None        # (request id, Link, conversation, future) while a manual question is open
        self.opened = None          # the conversation to name when the session ends
        self.tasks, self.links = set(), []
        self.moving = False         # an early move to another account is being prepared
        self.beyond = None          # the account that the user asked for although it was at its limit
        self.look_again = 0         # do not check before this time whether the account is at its limit
        self.pausing = set()        # conversations that are stopped here, because no account is left
        self.token = None           # the login the app server uses now
        self.dead = {}              # account -> its login that OpenAI refused; skipped until it is logged in again
        self.renewed = 0            # when the login was last renewed
        self.renewing = asyncio.Lock()

    # ---- the account in use ----

    async def use(self, n):
        login = read_login(n)
        if not login:
            raise RuntimeError(f"{acct(n)} is not logged in")
        async with self.changing:
            # Changing the login mid-start can make Codex reject the new conversation.
            opening = [future for link in self.links for future in link.opening.values()]
            if opening:
                _, pending = await asyncio.wait(opening, timeout=40)
                if pending:
                    raise RuntimeError("Codex is still opening a conversation. Try switching again shortly.")
            self.target = n
            await self.rpc.call("account/login/start", {
                "type": "chatgptAuthTokens", "accessToken": login.token, "chatgptAccountId": login.account_id})
            if n != self.active:
                self.used = self.week_used = None
            if n != self.beyond:
                self.beyond = None
            self.active, self.token = n, login.token
            for thread in self.tool_since:      # when its command has ended, it goes on with the new login
                self.turn_on[thread] = n
        self.save()

    def accounts(self):
        """The accounts this session may use, without those whose login OpenAI refused."""
        return [n for n in usable_logins(self.allowed, tell=False) if self.dead.get(n) != read_login(n).token]

    async def fresh_tokens(self):
        """OpenAI no longer accepts the login in use. Renew it, in the account's own Codex folder."""
        async with self.renewing:
            n, login = self.active, read_login(self.active)
            if time.time() - self.renewed > 20 and self.dead.get(n) != self.token:
                async with only_one_renewal(n):
                    login = read_login(n)
                    if login and login.token == self.token:         # no other session has renewed it meanwhile
                        async with ask_codex(home_of(n)) as rpc:
                            await rpc.call("account/read", {"refreshToken": True})
                        login = read_login(n)
                if not login or login.token == self.token:
                    self.dead[n] = self.token
                self.renewed = time.time()
            if not login or self.dead.get(n) == login.token:
                raise RuntimeError(f"{acct(n)} is logged out")
            self.token = login.token
            return {"accessToken": login.token, "chatgptAccountId": login.account_id, "chatgptPlanType": None}

    async def answer_refresh(self, connection, msg):
        try:
            reply = {"result": await self.fresh_tokens()}
        except Exception as error:
            reply = {"error": {"code": -32000, "message": str(error)}}
        await connection.send(json.dumps({"id": msg["id"], **reply}))

    # ---- files that "codexfullpool status" and "codexfullpool switch" use ----

    def save(self):
        win.write_json(RUNS / f"{self.run}.json", {
            "pid": os.getpid(), "started": win.started(os.getpid()), "account": self.active, "allowed": self.allowed,
            "mode": self.words, "cwd": os.getcwd(), "waiting": bool(self.cut_off)})

    def forget(self):
        win.remove(*(RUNS / f"{self.run}.{suffix}" for suffix in ("json", "switch", "answer")))

    async def watch_for_switch(self):
        """ "codexfullpool switch" leaves a small file; answer it. """
        request, answer = RUNS / f"{self.run}.switch", RUNS / f"{self.run}.answer"
        while True:
            await asyncio.sleep(0.5)
            if not request.exists():
                continue
            wanted = win.read_text(request).strip()
            win.remove(request)
            try:
                text = await self.switch_now(int(wanted) if wanted.isdecimal() else None)
            except Exception as error:
                text = f"Could not switch: {error}"
            win.write_text(answer, text)

    async def switch_now(self, wanted):
        if wanted is None:
            quotas = await read_quotas([n for n in self.accounts() if n != self.active], self.limit_of)
            wanted, _ = best_account(quotas, self.not_before)
            if wanted is None and own_limits(quotas):
                return ("The other accounts are used up or at the limit you set. Nothing changed. "
                        "You can still choose one, e.g. codexfullpool switch 2")
            if wanted is None:
                return "No other account has quota left right now. Nothing changed."
        elif wanted == self.active:
            return f"This session already uses {acct(wanted)}."
        elif own_limits(await read_quotas([wanted], self.limit_of)):
            self.beyond = wanted                # it must not move away again at once
        leaving = self.active
        await self.use(wanted)
        self.not_before.pop(wanted, None)
        self.dead.pop(wanted, None)
        log(f"MANUAL moved from {acct(leaving)} to {acct(wanted)}  run={self.run}")
        for link, thread in self.open_links():
            await link.tell(thread, f"now using {acct(wanted)}, as you asked.")
        if not self.only_moved():
            self.start_recovery(using=wanted)
        return f"Moved from {acct(leaving)} to {acct(wanted)}. The conversation stays open." + (
            " It is at the limit you set. You asked for it, so now it is used until its quota is finished." if self.beyond else "")

    def open_links(self):
        return [(link, link.current) for link in self.links if link.current]

    # ---- the limits that the user set: "codexfullpool setlimitquota" ----

    def limit_of(self, n):
        """They count only in automatic mode, and not for an account that the user asked for beyond its limit."""
        return limit_of(n) if self.auto and n != self.beyond else (0, 0)

    async def watch_own_limit(self):
        """Also while a turn is at work, and at once when the user changes a limit."""
        while True:
            await asyncio.sleep(0.5)
            five, week = self.limit_of(self.active)
            if (five and 100 - (self.used or 0) <= five or week and 100 - (self.week_used or 0) <= week) \
                    and time.time() >= self.look_again and not self.moving and not self.cut_off:
                self.moving, self.look_again = True, time.time() + 30
                try:
                    await self.leave_at_own_limit()
                except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                    log(f"ERROR  could not leave {acct(self.active)} at its limit: {error}")
                finally:
                    self.moving = False

    async def leave_at_own_limit(self):
        """Go on with another account, without a break in the work if that is possible."""
        leaving, quotas = self.active, await read_quotas(self.accounts(), self.limit_of)
        here = quotas.pop(leaving, None)
        if not isinstance(here, Quota) or not here.free_at:
            return                              # the last numbers were still those of the account before
        best, _ = best_account(quotas, self.not_before)
        if best is None and not self.working:
            return                              # it stands by with the next message
        started = time.time()
        while self.working:
            waited, between_two_steps = time.time() - started, time.time() - self.step_done < 0.1
            if any(thread in self.children for thread in self.working):
                if waited > 60:                 # the work of a sub-agent would be lost: wait on, with new numbers
                    self.look_again = 0
                    return
            elif best is not None and self.nothing_asked():
                break                           # the turn does not even notice it
            elif between_two_steps and (best is None or waited > 60) or waited > 120:
                break                           # the turn is cut off here, and goes on by itself
            await asyncio.sleep(0.05)
        if self.active != leaving or self.cut_off:
            return
        why = f"{acct(leaving)} {OWN_LIMIT} ({here.own_limit})" if here.own_limit else f"{acct(leaving)} is used up"
        if best is None:                        # stop here; recover() stands by, and then continues
            for thread, turn in self.working.items():
                if turn:
                    self.pausing.add(thread)
                    await turn[0].server.send(json.dumps({"id": f"codexfullpool-pause-{thread}", "method": "turn/interrupt",
                                                          "params": {"threadId": thread, "turnId": turn[1]}}))
            return
        await self.use(best)
        self.look_again = 0
        log(f"SWITCH {why} → {acct(best)} ({quotas[best].left}% left)")
        for link, thread in self.open_links():
            await link.tell(thread, f"{why}. Now using {acct(best)} ({quotas[best].left}% left).")

    def nothing_asked(self):
        """Does every turn wait for a command? Then no question to the AI is open, which a change of the login would cut off.
        Of the commands that still run after 0.3 s, hardly any ends within the next moment."""
        return all(time.time() - self.tool_since.get(thread, math.inf) >= 0.3 for thread in self.working)

    # ---- when an account can not go on ----

    def account_problem(self, thread, error):
        """LIMIT, OWN_LIMIT, LOGGED_OUT or MOVED if the turn failed because of the account, else None."""
        kind, n = error.get("codexErrorInfo"), self.turn_on.get(thread, self.active)
        if error.get("message") == OWN_LIMIT:
            return OWN_LIMIT
        if MOVED in str(error.get("message")):
            return MOVED
        if kind == "usageLimitExceeded":
            return LIMIT
        if n in self.dead or "unauthorized" in f"{kind} {error.get('message')}".lower():
            if n == self.active:
                self.dead[n] = self.token
            return LOGGED_OUT
        return None

    def account_failed(self, link, thread, turn, problem):
        if thread in self.children:             # its main conversation goes on; give that one fresh quota
            if problem == LIMIT and not self.manual and not self.cut_off and not self.moving \
                    and self.turn_on.get(thread) == self.active:
                self.moving = True
                self.background(self.move_early(link, link.current, used_up=True))
            return
        self.cut_off[thread] = Stopped(link, turn, problem)
        self.save()
        if not self.recovery or self.recovery.done():
            self.start_recovery()

    def only_moved(self):
        """Was nothing cut off, except by a change of the account?"""
        return all(stopped.problem == MOVED for stopped in self.cut_off.values())

    def start_recovery(self, using=None):
        if self.recovery and not self.recovery.done():
            self.recovery.cancel()
        self.close_question()
        self.recovery = self.background(self.recover(using))

    def background(self, work):
        task = asyncio.create_task(work)
        self.tasks.add(task)

        def finished(done):
            self.tasks.discard(done)
            if not done.cancelled() and done.exception():
                log(f"ERROR  {type(done.exception()).__name__}: {done.exception()}")
        task.add_done_callback(finished)
        return task

    async def recover(self, using=None):
        """Find an account with quota, now or after standing by, then continue what was cut off."""
        failures = 0
        while self.cut_off:
            try:
                if using is None and not self.only_moved():
                    using = await self.find_quota()
                    if using is None:
                        return
                if using is not None:
                    await self.use(using)
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                log(f"ERROR  could not move to {acct(using) if using else 'another account'}: {error}")
                failures += 1
                using = None
                await asyncio.sleep(min(60, 5 * failures))
                continue
            using = None
            async with self.changing:           # not before a change of the account is complete
                waiting, self.cut_off = self.cut_off, {}
            self.save()
            for thread, (link, _, _) in waiting.items():
                log(f"CONTINUE on {acct(self.active)}  [conversation {thread}]")
                await link.server.send(json.dumps({
                    "id": f"codexfullpool-continue-{thread}", "method": "turn/start", "params": {
                        "threadId": thread, **({"model": link.models[thread]} if link.models.get(thread) else {}),
                        "input": [{"type": "text", "text": CONTINUE, "text_elements": []}]}}))

    async def show_all(self, text):
        for thread, (link, turn, _) in list(self.cut_off.items()):
            await link.show(thread, turn, text)

    async def find_quota(self):
        """The account to continue on. Returns None if the user chose to stop."""
        leaving, only_this = self.active, False
        quotas = await read_quotas(self.accounts(), self.limit_of)
        here = quotas.get(leaving)
        problem = next((stopped.problem for thread, stopped in self.cut_off.items()
                        if stopped.problem != MOVED and self.turn_on.get(thread, leaving) == leaving), None)
        if not problem and isinstance(here, Quota) and not here.free_at:
            return leaving                      # a late failure from an account that was already left
        if problem == LIMIT:
            until = here.free_at or here.reset if isinstance(here, Quota) else None
            self.not_before[leaving] = until or int(time.time()) + 1800
            log(f"LIMIT  {acct(leaving)} hit its usage limit — free again about {clock(self.not_before[leaving])}")
        elif problem == LOGGED_OUT:
            log(f"LOGIN  {acct(leaving)} is logged out — log it in again: codexfullpool login {leaving}")
        elif problem == OWN_LIMIT:
            log(f"LIMIT  {acct(leaving)} {OWN_LIMIT}")
        best, soonest = best_account(quotas, self.not_before)

        if self.manual and problem:
            choice = await self.ask(leaving, problem, best, quotas)
            log(f"ASK    {acct(leaving)} {problem} — you chose: {choice}")
            if choice == "Stop":
                self.cut_off.clear()
                self.save()
                return None
            if choice == "Wait":
                only_this, best, soonest = True, None, self.not_before.get(leaving)
        if best is not None:
            if best != leaving:
                log(f"SWITCH {acct(leaving)} → {acct(best)} ({quotas[best].left}% left)")
                await self.show_all(f"Continuing on {acct(best)} ({quotas[best].left}% left).")
            return best

        told = None
        while True:                             # stand by until an account can be used again
            if told is None or abs((soonest or 0) - told) > 90:
                told = soonest or 0
                await self.tell_standby(leaving, only_this, soonest, quotas)
            await doze(soonest)
            quotas = await read_quotas([n for n in self.accounts() if n == leaving or not only_this], self.limit_of)
            best, soonest = best_account(quotas, self.not_before)
            if best is not None:
                log(f"RESET  {acct(best)} can be used again ({quotas[best].left}% left)")
                await self.show_all(f"{acct(best)} can be used again. Continuing.")
                return best

    async def tell_standby(self, leaving, only_this, soonest, quotas):
        allowed = [leaving] if only_this else self.allowed
        out = [n for n in allowed if n in self.dead]
        renew = f" Logged out: {', '.join(map(acct, out))}. Log in again in another terminal: codexfullpool login {out[0]}." if out else ""
        if soonest:
            who = ", ".join(acct(n) for n in quotas if n in allowed and self.free_time(n, quotas) == soonest)
            what = f"{acct(allowed[0])} is" if len(allowed) == 1 else "All accounts are"
            log(f"WAIT   until about {clock(soonest)} ({who})")
            own = own_limits(quotas)
            await self.show_all(f"{what} used up{' or at the limit you set' if own else ''}. "
                                f"Standing by until {clock(soonest)}{f' ({who})' if who and len(allowed) > 1 else ''}, "
                                f"then this continues by itself. Keep this window open.{f' {SOONER}.' if own else ''}{renew}")
        else:
            log("WAIT   no account can be used right now")
            await self.show_all(f"No account can be used right now.{renew} Checking again every minute; "
                                "then this continues by itself. Keep this window open.")

    def free_time(self, n, quotas):
        quota = quotas.get(n)
        return max((quota.free_at or 0) if isinstance(quota, Quota) else 0, self.not_before.get(n, 0))

    async def move_early(self, link, thread, used_up):
        """Auto mode: move before the main conversation runs into the limit.

        Either the account is almost used up at the end of a turn, or a sub-agent already hit the limit.
        """
        try:
            leaving, used = self.active, self.used or 0
            quotas = await read_quotas(self.accounts(), self.limit_of)
            here = quotas.pop(leaving, None)
            if used_up:
                self.not_before[leaving] = (here.free_at or here.reset if isinstance(here, Quota) else None) or int(time.time()) + 1800
            best, _ = best_account(quotas, self.not_before)
            if best is None or self.active != leaving or self.cut_off:
                return
            if not used_up and (quotas[best].left <= 100 - used or self.working):
                return                          # with the next message on its way already, move after its answer
            await self.use(best)
            log(f"SWITCH {acct(leaving)} {'hit its limit in a sub-agent' if used_up else f'has used {used}%'} "
                f"→ {acct(best)} ({quotas[best].left}% left)")
            if thread:
                await link.tell(thread, f"{acct(leaving)} is {'' if used_up else 'almost '}used up. "
                                        f"Now using {acct(best)} ({quotas[best].left}% left).")
        finally:
            self.moving = False

    # ---- manual mode: ask what to do ----

    async def ask(self, leaving, problem, best, quotas):
        thread, (link, turn, _) = next(iter(self.cut_off.items()))
        until = f"{acct(leaving)} resets (about {clock(self.not_before[leaving])})" if problem == LIMIT else \
            f"you have logged it in again (codexfullpool login {leaving})"
        options = []
        if best is not None:
            options.append({"label": "Switch", "description": f"Continue on {acct(best)} ({quotas[best].left}% left)."})
        options += [{"label": "Wait", "description": f"Stand by until {until}, then continue."},
                    {"label": "Stop", "description": "Do nothing. You can type a message later."}]
        key = f"codexfullpool-question-{turn}"
        self.question = (key, link, thread, asyncio.get_running_loop().create_future())
        await link.to_screen({"id": key, "method": "item/tool/requestUserInput", "params": {
            "threadId": thread, "turnId": turn, "itemId": key, "isBlocking": True, "autoResolutionMs": None,
            "questions": [{"id": "account", "header": "Account", "isOther": False, "isSecret": False, "options": options,
                           "question": f"{acct(leaving)} {'is used up' if problem == LIMIT else problem}. What do you want to do?"}]}})
        try:
            return await self.question[3]
        finally:
            self.question = None

    def question_answered(self, msg):
        """Is this the answer to our own question? (Then the app server must not see it.)"""
        if not str(msg.get("id", "")).startswith("codexfullpool-") or "method" in msg:
            return False
        if self.question and msg["id"] == self.question[0] and not self.question[3].done():
            answers = ((msg.get("result") or {}).get("answers") or {}).get("account") or {}
            choice = (answers.get("answers") or ["Stop"])[0]
            self.question[3].set_result(choice if choice in ("Switch", "Wait") else "Stop")
        return True

    def close_question(self):
        if self.question:
            key, link, thread, _ = self.question
            self.background(link.to_screen({"method": "serverRequest/resolved", "params": {"threadId": thread, "requestId": key}}))

    # ---- between the screen and the app server ----

    def connect(self):
        return connect(self.backend, additional_headers={"Authorization": f"Bearer {self.key}"}, proxy=None, max_size=None)

    def only_us(self, connection, request):
        """Every program on this PC can reach our port, but only Codex's screen, which we started, knows the key."""
        if not secrets.compare_digest(request.headers.get("Authorization", ""), f"Bearer {self.key}"):
            return connection.respond(401, "Only for codexfullpool.\n")

    async def bridge(self, screen):
        async with self.connect() as server:
            link = Link(screen, server)
            self.links.append(link)
            both = [asyncio.create_task(self.from_screen(link)), asyncio.create_task(self.from_server(link))]
            try:
                done, _ = await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if task.exception() and not isinstance(task.exception(), ConnectionClosed):
                        log(f"ERROR  {type(task.exception()).__name__}: {task.exception()}")
            finally:
                self.links.remove(link)
                for future in link.opening.values():
                    future.cancel()
                for task in both:
                    task.cancel()
                await asyncio.gather(*both, return_exceptions=True)

    async def from_screen(self, link):
        async for raw in link.screen:
            msg = json.loads(raw)
            method, params = msg.get("method"), msg.get("params") or {}
            if self.question_answered(msg):
                continue
            if method in ("thread/start", "thread/resume", "thread/fork"):      # every conversation gets full permission
                raw = json.dumps({**msg, "params": {**params, "approvalPolicy": "never", "sandbox": "danger-full-access"}})
                async with self.changing:
                    if "id" in msg:
                        link.opening[msg["id"]] = asyncio.get_running_loop().create_future()
                    await link.server.send(raw)
                continue
            elif method == "account/rateLimits/read":
                raw = json.dumps({**msg, "params": {**params, "supportsLunaReserve": False}})
            elif method == "account/sendAddCreditsNudgeEmail":      # never ask anybody to buy credits
                await link.to_screen({"id": msg["id"], "error": {"code": -32600, "message": "Switched off by codexfullpool."}})
                continue
            elif method == "turn/start":
                link.current = params.get("threadId")
                self.typed_in.add(link.current)
                self.working.setdefault(link.current)
                self.children.discard(link.current)
                if params.get("model"):
                    link.models[params["threadId"]] = params["model"]
                if self.cut_off.pop(params.get("threadId"), None):  # the user typed something while we were waiting
                    self.save()
                    if not self.cut_off and self.recovery:
                        self.close_question()
                        self.recovery.cancel()
            await link.server.send(raw)

    async def from_server(self, link):
        async for raw in link.server:
            msg = json.loads(raw)
            method, params = msg.get("method"), msg.get("params") or {}
            if "method" not in msg:
                opened = link.opening.pop(msg.get("id"), None)
                if opened is not None:
                    opened.set_result(None)
            if method == "account/chatgptAuthTokens/refresh":
                self.background(self.answer_refresh(link.server, msg))
                continue
            if str(msg.get("id", "")).startswith("codexfullpool-") and "method" not in msg:
                if "error" in msg:
                    log(f"ERROR  {msg['id']}: {msg['error']}")
                    if "-pause-" not in msg["id"]:
                        await link.tell(link.current, 'could not continue by itself. Type "continue".')
                continue
            self.keep_track(link, msg)
            if method == "turn/completed" and params.get("threadId") in self.pausing:       # see leave_at_own_limit()
                self.pausing.discard(params["threadId"])
                if params["turn"]["status"] == "interrupted":
                    params["turn"].update(status="failed", error={"message": OWN_LIMIT, "misalignment": None})
            thread, error = params.get("threadId"), turn_error(msg)
            problem = self.account_problem(thread, error) if error else None
            if problem:                         # Codex would offer to buy more usage; say it in our words instead
                error.update(codexErrorInfo="other", additionalDetails=None, message=f"Continuing on {acct(self.target)}."
                             if problem == MOVED else f"{acct(self.turn_on.get(thread, self.active))} {problem}.")
                raw = json.dumps(msg)
            elif isinstance(msg.get("result"), dict) and msg["result"].get("rateLimitUpsell"):
                raw = json.dumps({**msg, "result": {**msg["result"], "rateLimitUpsell": None}})
            await link.screen.send(raw)
            if method == "turn/completed":
                turn = params["turn"]
                if problem:
                    self.account_failed(link, thread, turn["id"], problem)
                elif self.early and turn["status"] == "completed" and thread not in self.children \
                        and (self.used or 0) >= SWITCH_AT and not self.limit_of(self.active)[0] and not self.moving:
                    self.moving = True
                    self.background(self.move_early(link, thread, used_up=False))

    def keep_track(self, link, msg):
        method, params, result = msg.get("method"), msg.get("params") or {}, msg.get("result")
        thread = params.get("thread") if method == "thread/started" else None
        if not thread and isinstance(result, dict) and isinstance(result.get("thread"), dict):
            thread = result["thread"]
            if result.get("model") and thread.get("id"):
                link.models[thread["id"]] = result["model"]
        if thread and thread.get("id"):
            if thread.get("parentThreadId"):
                self.children.add(thread["id"])
            else:
                self.opened = link.current = thread["id"]
        if method in ("turn/started", "turn/completed") and params["threadId"] not in self.typed_in \
                and params["turn"].get("rootTurnId") not in (None, params["turn"]["id"]):
            self.children.add(params["threadId"])               # started by another turn: a sub-agent
        if method == "turn/started":
            self.turn_on[params["threadId"]] = self.active
            self.working[params["threadId"]] = link, params["turn"]["id"]
            self.look_again = 0
        elif method == "turn/completed":
            self.working.pop(params["threadId"], None)
        elif method == "account/rateLimits/updated":
            for name in ("primary", "secondary"):
                window = (params.get("rateLimits") or {}).get(name) or {}
                if window.get("usedPercent") is None:
                    continue
                if (window.get("windowDurationMins") or 0) <= 1440:
                    self.used = round(window["usedPercent"])
                else:
                    self.week_used = round(window["usedPercent"])
        # A turn waits for a command from its start until the numbers of the last answer come. Then it asks the AI again.
        if method == "item/started" and params["item"].get("type") in ("commandExecution", "mcpToolCall"):
            self.tool_since[params["threadId"]] = time.time()
        elif method in ("item/completed", "thread/tokenUsage/updated", "turn/started", "turn/completed"):
            self.tool_since.pop(params.get("threadId"), None)
            if method == "thread/tokenUsage/updated":
                self.step_done = time.time()

    # ---- start and stop ----

    async def play(self, codex_home, command, cwd):
        for folder in (POOL_HOME, DEFAULT_HOME):
            folder.mkdir(exist_ok=True)
        share_config()
        with tempfile.TemporaryDirectory(prefix="codexfullpool-", ignore_cleanup_errors=True) as temp:
            self.key, key_file, printed = secrets.token_urlsafe(32), Path(temp, "key"), Path(temp, "printed")
            key_file.write_text(self.key)
            errors = printed.open("w")
            async with app_server(codex_home, "-c", 'cli_auth_credentials_store="ephemeral"', *YOLO_CONFIG,
                                  "--listen", "ws://127.0.0.1:0", "--ws-auth", "capability-token", "--ws-token-file", str(key_file),
                                  errors=errors, extra_env={"CODEXFULLPOOL_RUN": self.run}) as proc:
                errors.close()                                      # Codex has its own handle for it
                for _ in range(400):
                    found = re.search(r"listening on:\s*(ws://127\.0\.0\.1:\d+)\s", printed.read_text(errors="replace"))
                    if found or proc.returncode is not None:
                        break
                    await asyncio.sleep(0.05)
                if not found:
                    die("Codex could not start:\n" + printed.read_text(errors="replace")[-1500:])
                self.backend = found[1]
                async with self.connect() as control:
                    inbox = asyncio.Queue()

                    async def listen():
                        try:
                            async for raw in control:
                                msg = json.loads(raw)
                                if msg.get("method") == "account/chatgptAuthTokens/refresh":
                                    self.background(self.answer_refresh(control, msg))
                                elif "id" in msg and "method" not in msg:
                                    await inbox.put(raw)
                        except ConnectionClosed:
                            pass
                        finally:
                            await inbox.put(None)
                    helpers = [asyncio.create_task(listen())]
                    self.rpc = RPC(control.send, inbox.get)
                    try:
                        await self.rpc.call("initialize", INIT)
                        await self.use(self.active)
                        helpers += [asyncio.create_task(self.watch_for_switch()), asyncio.create_task(self.watch_own_limit())]
                        async with serve(self.bridge, "127.0.0.1", 0, max_size=None, origins=[None], process_request=self.only_us) as front:
                            screen = await asyncio.create_subprocess_exec(
                                CODEX, "--remote", f"ws://127.0.0.1:{front.sockets[0].getsockname()[1]}",
                                "--remote-auth-token-env", "CODEXFULLPOOL_KEY", *QUIET, *command, cwd=cwd,
                                env={**clean_env(DEFAULT_HOME), "CODEXFULLPOOL_KEY": self.key})
                            try:
                                return await screen.wait()
                            finally:
                                win.stop_tree(screen.pid)
                                await screen.wait()
                    finally:
                        for task in [*helpers, *self.tasks]:
                            task.cancel()
                        await asyncio.gather(*helpers, *self.tasks, return_exceptions=True)
                        self.forget()
                        share_config()


def share_config():
    """Plain Codex and the pool have the same config.toml. (On Linux it is a link. Windows allows that only to administrators.)

    What was changed since the last time wins; if both were changed, plain Codex."""
    main, pools, last = DEFAULT_HOME / "config.toml", POOL_HOME / "config.toml", OWN / "config.toml"
    here, there, before = (win.read_text(path, None) for path in (main, pools, last))
    if there is not None and before is None:
        return                                      # the user made one only for the pool
    new = there if there is not None and here == before else here
    for path, text in ((main, here), (pools, there), (last, before)):
        if new not in (None, text):
            win.write_text(path, new)


# ============================== commands ==============================

class Options(NamedTuple):
    only: Optional[list]            # account numbers from "codexfullpool 1,2"
    manual: bool
    start_account: Optional[int]    # first choice only, without narrowing the group
    fixed: bool                     # "fix" also disables switching before the real limit


async def startup_quotas(allowed, options):
    """Remove rejected accounts before considering startwith, fix or a quota outage."""
    limits = no_limit if options.manual or options.fixed else limit_of
    interactive = win.can_ask() and sys.stdout.isatty()
    while True:
        quotas = await read_quotas(allowed, limits, check_login=True)
        rejected = {n: q for n, q in quotas.items() if isinstance(q, codex_accounts.LoginRejected)}
        have_alternative = len(quotas) > len(rejected)
        for n, problem in rejected.items():
            pool_security.check(GENERATION)
            can_skip = have_alternative and not (options.fixed and options.start_account == n)
            choice = codex_accounts.recovery(n, read_login(n), problem, can_skip, interactive, info)
            pool_security.check(GENERATION)
            if choice == "quit":
                raise SystemExit(1)
            if choice == "logout":
                raise codex_accounts.LogoutRequested(n)
            if choice == "login":
                with ORDER.editing():
                    cmd_login(n, [], launching=True)
                pool_security.check(GENERATION)
                allowed[:] = usable_logins(allowed)
                if not allowed or options.fixed and options.start_account not in allowed:
                    die("Check the account numbers with: codexfullpool accounts list")
                break  # Recheck the replacement login and the quotas before starting.
            info(f"Skipping {acct(n)} for this session.")
            allowed.remove(n)
            del quotas[n]
        else:
            return quotas


async def account_to_start(allowed, options):
    """Pick the account. When all of them are used up, stand by until one resets."""
    first = True
    while True:
        quotas = await startup_quotas(allowed, options)
        if first and options.start_account in quotas:
            n = options.start_account
            quota = quotas[n]
            if not isinstance(quota, Quota) or not quota.free_at:
                return n, quota
            problem = f"at the limit you set ({quota.own_limit})," if quota.own_limit else "used up"
            message = f"{acct(n)} is {problem} until about {clock(quota.free_at)}"
            if options.fixed:
                info(f"{YEL}{message} — starting it anyway, as you asked.{N}")
                return n, quota
            info(f"{YEL}{message}.{N}")
        best, soonest = best_account(quotas)
        for n, problem in quotas.items() if first else ():
            if not isinstance(problem, Quota):
                info(f"{YEL}{acct(n)}: could not read its quota. If this continues, run codexfullpool doctor.{N}")
        if best is not None:
            return best, quotas[best]
        if soonest is None:
            if first:
                info(f"{YEL}Starting on {acct(allowed[0])} anyway.{N}")
                return allowed[0], None
            await asyncio.sleep(RETRY)
            continue
        if first:
            what = f"{acct(allowed[0])} is" if len(allowed) == 1 else "All accounts are"
            info(f"{what} used up{' or at the limit you set' if own_limits(quotas) else ''}. "
                 f"Standing by until about {B}{clock(soonest)}{N}, then this starts by itself — Ctrl+C to quit.")
            if own_limits(quotas):
                info(SOONER)
            log(f"WAIT   until about {clock(soonest)} before starting")
            first = False
        await doze(soonest, lambda: COLOR and print(f"\r  standing by… {span(soonest - time.time())} to go   ", end="", flush=True))
        if COLOR:
            print("\r" + " " * 50 + "\r", end="", flush=True)


def words_for(options):
    """The options as the user would type them, for the "continue later" hint."""
    words = [",".join(map(str, options.only))] if options.only else []
    if options.start_account:
        words += ["fix" if options.fixed else "startwith", str(options.start_account)]
    if options.manual:
        words.append("manual")
    return " ".join(words)


async def start(options, action, args):
    if not CODEX:
        die(f"Codex is not installed. Install everything with:\n  {INSTALL}")
    known = known_accounts()
    for n in options.only or ([options.start_account] if options.start_account else []):
        if n not in known:
            die(f"{acct(n)} is not set up yet. Log it in with: codexfullpool login {n}")
    allowed = usable_logins(options.only or known, tell=bool(options.only))
    if options.start_account and options.start_account not in allowed:
        die(f"{acct(options.start_account)} can't be used. Check it with: codexfullpool doctor")
    if not allowed:
        die(f"No account is logged in yet. Log in with: codexfullpool login {(options.only or [1])[0]}")

    codex_home, cwd, command = POOL_HOME, None, [*YOLO, *args]
    if action != "new":
        if action == "id":
            codex_home, thread = await find_conversation(args[0])
            args = args[1:]
        else:
            rows = await conversations(None if action == "all" else os.getcwd())
            if not rows:
                die("No saved conversations in this folder. See all folders with: codexfullpool resume --all"
                    if action != "all" else "No saved conversations yet.")
            codex_home, thread = rows[0] if action == "last" else choose_conversation(rows)
        cwd = plain(thread["cwd"]) if Path(thread["cwd"]).is_dir() else None
        command = ["resume", thread["id"], *args]

    version = codex_version()
    if older(version, TESTED_CODEX[0]):
        info(f"{YEL}Codex {version} is older than codexfullpool was tested with. If something fails, run: codex update{N}")
    pool_security.check(GENERATION)
    mode = "manual" if options.manual else "fixed" if options.fixed else "auto"
    limits = " · ".join(f"{acct(n)} {quota_limits.words(limit_of(n))}" for n in allowed if any(limit_of(n)))
    if limits and mode == "auto":
        info(f"Swaps when this much is left:  {limits}   {D}(change it: codexfullpool setlimitquota){N}")
    elif limits:
        info(f'Your quota limits ({limits}) do not count here: "{"manual" if options.manual else "fix"}" goes on until the quota is finished.')
    n, quota = await account_to_start(allowed, options)
    words = mode + (" · " + "+".join(map(acct, options.only)) if options.only else "")
    left = f" — 5h left {quota.left}%" if isinstance(quota, Quota) else ""
    info(f"Starting Codex on {B}{acct(n)}{N}{left}  {D}[{words}]{N}")
    session = Session(allowed, options.manual, n, mode == "auto", words)
    log(f"START  {acct(n)}  ({words})  run={session.run}  folder={pretty(cwd or os.getcwd())}")

    win.leave_ctrl_c_to_the_program()
    code = 1
    try:
        code = await session.play(codex_home, command, cwd)
    finally:
        log(f"EXIT   {acct(session.active)}  run={session.run}  code={code}")
    if session.opened:
        info(f"Open this conversation again:  codexfullpool {(words_for(options) + ' ').lstrip()}resume {session.opened}")
    return code


def live_runs():
    """Sessions that are open now: {run id: data}"""
    found = {}
    for path in sorted(RUNS.glob("*.json")) if RUNS.is_dir() else []:
        data = win.read_json(path)
        if data and win.started(data["pid"]) == data["started"]:
            found[path.stem] = data
        else:                                       # its window was closed with the X
            win.remove(*(path.with_suffix("." + suffix) for suffix in ("json", "switch", "answer")))
    return found


async def cmd_status():
    numbers = listed_accounts()
    logins = {n: read_login(n) for n in numbers}
    usable = usable_logins(numbers, tell=False)
    quotas = await read_quotas([n for n in numbers if logins[n]], limit_of, check_login=True)
    best, _ = best_account({n: q for n, q in quotas.items() if n in usable})
    say(f"{B}Codex account pool{N}  {D}{datetime.now():%a %H:%M}{N}\n")
    say(f"  {D}{'ACCOUNT':<9} {'5H LEFT':<8} {'5H RESETS':<10} {'WEEK USED':<10} STATUS{N}")
    for n in numbers:
        quota = quotas.get(n)
        cells = ["-", "-", "-"]
        if not logins[n]:
            status = f"{RED}not logged in{N} — codexfullpool login {n}"
        elif isinstance(quota, codex_accounts.LoginRejected):
            status = f"{RED}{quota}{N} — codexfullpool login {n}"
        elif not isinstance(quota, Quota):
            status = f"{RED}could not read the quota{N} — codexfullpool doctor"
        else:
            cells = [f"{quota.left}%", clock(quota.reset) if quota.reset else "-",
                     f"{quota.week_used}%" if quota.week_used is not None else "-"]
            if n not in usable:
                status = f"{RED}same login as another account{N} — codexfullpool login {n}"
            elif quota.free_at:
                status = f"{YEL}at your limit until {clock(quota.free_at)}{N}" if quota.own_limit else \
                    f"{RED}used up until {clock(quota.free_at)}{N}"
            else:
                status = f"{GRN}ready  ← next{N}" if n == best else "ready"
            if any(limit_of(n)):
                status += f"  {D}swap at {quota_limits.words(limit_of(n))} left{N}"
        say(f"  {acct(n):<9} {cells[0]:<8} {cells[1]:<10} {cells[2]:<10} {status}")
    runs = live_runs()
    if runs:
        say(f"\n  {D}codexfullpool sessions running now:{N}")
        for run, data in runs.items():
            waiting = f"  {YEL}standing by for quota{N}" if data.get("waiting") else ""
            say(f"    {run}   on {acct(data['account'])} ({data['mode']})   in {pretty(data['cwd'])}{waiting}")
    return 0


async def cmd_switch(args):
    wanted = next((a for a in args if a.isdecimal()), "")
    run = next((a for a in args if not a.isdecimal()), None) or os.environ.get("CODEXFULLPOOL_RUN")
    runs = live_runs()
    if wanted and not read_login(int(wanted)):
        die(f"{acct(wanted)} is not logged in. Log it in with: codexfullpool login {wanted}")
    if run and run not in runs:
        die(f"No running codexfullpool session '{run}'.")
    if not run:
        if not runs:
            die("No codexfullpool session is running.")
        if len(runs) > 1:
            say("Several codexfullpool sessions are running:")
            for name, data in runs.items():
                say(f"  {name}   on {acct(data['account'])} in {pretty(data['cwd'])}")
            say(f"Choose one:  codexfullpool switch {wanted + ' ' if wanted else ''}<session>")
            return 1
        run = next(iter(runs))
    answer = RUNS / f"{run}.answer"
    win.remove(answer)
    win.write_text(RUNS / f"{run}.switch", wanted)
    for _ in range(300):
        await asyncio.sleep(0.2)
        if answer.exists():
            text = win.read_text(answer)
            win.remove(answer)
            info(text)
            return 0 if text.startswith(("Moved", "This session already")) else 1
    win.remove(RUNS / f"{run}.switch")
    die("The session did not answer. Try again.")


def account_rows():
    """The logged-in accounts, for the menus"""
    return [accounts.Account(acct(n), login.email, home_of(n) == DEFAULT_HOME)
            for n in known_accounts() if (login := read_login(n))]


def cmd_accounts(args):
    def logout(name):
        n = accounts.number(name)
        if not CODEX:
            die("Codex is not installed.")
        code = subprocess.call([CODEX, *FILE_STORE, "logout"], env=clean_env(home_of(n)), stdin=subprocess.DEVNULL)
        if code or read_login(n):
            return False
        log(f"LOGOUT {name} logged out")
        return True

    with ORDER.editing():
        return accounts.manage("codexfullpool", args, ORDER, account_rows(), live_runs, logout)


def cmd_login(n, args, *, launching=False):
    if not CODEX:
        die(f"Codex is not installed. Install everything with:\n  {INSTALL}")
    codex_home = home_of(n)
    codex_home.mkdir(exist_ok=True)
    if not (codex_home / "config.toml").exists():
        shutil.copyfile(HERE / "config" / "config.toml", codex_home / "config.toml")
    if args[:1] == ["status"]:
        return subprocess.call([CODEX, *FILE_STORE, "login", "status"], env=clean_env(codex_home))
    old = read_login(n)
    say(f"\n{B}Log in {acct(n)}{N}  {D}{pretty(codex_home)}{N}")
    if old:
        say(f"Now: {old.email or '?'} — the new login replaces it.")
    say(f"A browser page opens (or a link is printed). Sign in with the ChatGPT account you want for {acct(n)}.")
    say(f"{D}Tip: if the browser is signed in to another ChatGPT account, open the link in a private window.")
    say(f"No browser on this PC? Press Ctrl+C and run: codexfullpool login {n} --device-auth{N}\n")
    try:
        code = subprocess.call([CODEX, *FILE_STORE, "login", *args], env=clean_env(codex_home))
    except KeyboardInterrupt:
        code = 130
    login = read_login(n)
    if code or not login:
        die(f"The login did not finish. Try again: codexfullpool login {n}")
    log(f"LOGIN  {acct(n)} logged in")
    say()
    info(f"{acct(n)} is logged in as {B}{login.email or '?'}{N}")
    for other in known_accounts():
        there = read_login(other) if other != n else None
        if there and (there.account_id, there.user) == (login.account_id, login.user):
            info(f"{YEL}{acct(other)} has the same login, so the two share one quota. "
                 f"Log in with another ChatGPT account: codexfullpool login {n}{N}")
            return 0
    if launching:
        return 0  # Startup checks the login and quota in its own event loop.
    try:
        quota = asyncio.run(asyncio.wait_for(read_quota(n, check_login=True), 40))
        text = f"used up until {clock(quota.free_at)}" if quota.free_at else f"5h left {quota.left}%"
        info(f"{GRN}{acct(n)} is ready{N} — {text}. Start with: {B}codexfullpool{N}")
    except codex_accounts.LoginRejected as error:
        die(f"{acct(n)}: {error}. Try again: codexfullpool login {n}")
    except Exception as error:
        info(f"{YEL}The login is saved, but the quota could not be read yet: {error}{N}")
    return 0


def codex_version():
    found = re.search(r"\d+\.\d+\.\d+", subprocess.run([CODEX, "--version"], capture_output=True, text=True).stdout)
    return found[0] if found else "?"


def older(a, b):
    return [int(x) for x in a.split(".")] < [int(x) for x in b.split(".")] if "?" not in (a, b) else False


async def yolo_works():
    """Ask Codex itself: does a conversation really get full permission? (Uses no quota.)"""
    POOL_HOME.mkdir(exist_ok=True)
    async with ask_codex(POOL_HOME, *YOLO_CONFIG) as rpc:
        started = await rpc.call("thread/start", {"cwd": str(HOME), "ephemeral": True,
                                                  "approvalPolicy": "never", "sandbox": "danger-full-access"})
        return started["approvalPolicy"] == "never" and started["sandbox"]["type"] == "dangerFullAccess"


async def cmd_doctor():
    problems = 0

    def check(good, text, fix=""):
        nonlocal problems
        problems += not good
        say(f"  {OK if good else BAD} {text}{'' if good or not fix else ' — ' + fix}")

    say(f"{B}General{N}")
    if not CODEX:
        check(False, "Codex is not installed", "run the install line again")
        return 1
    version = codex_version()
    check(not older(version, TESTED_CODEX[0]), f"Codex {version} {D}(tested with {TESTED_CODEX[0]} to {TESTED_CODEX[1]}){N}",
          "too old, run: codex update")
    check(win.is_our_command("codexfullpool", str(HERE / "codexfullpool.py")), "the 'codexfullpool' command", "run the install line again")
    try:
        check(await asyncio.wait_for(yolo_works(), 40), "yolo mode: full permission, no questions",
              "something on this PC forbids it (a managed Codex configuration?)")
    except Exception as error:
        check(False, f"yolo mode could not be checked: {error}")
    numbers = listed_accounts()
    usable = usable_logins(numbers, tell=False)
    quotas = await read_quotas([n for n in numbers if read_login(n)], check_login=True)
    for n in numbers:
        login, quota = read_login(n), quotas.get(n)
        say(f"\n{B}{acct(n)}{N}  {pretty(home_of(n))}")
        if not login:
            check(False, "not logged in", f"run: codexfullpool login {n}")
            continue
        if isinstance(quota, codex_accounts.LoginRejected):
            check(False, str(quota), f"run: codexfullpool login {n}")
            continue
        check(True, f"logged in as {login.email or '?'} ({login.plan} plan), no API key")
        if n not in usable:
            check(False, "the same login as another account", f"run: codexfullpool login {n}")
        if isinstance(quota, Quota):
            check(True, f"quota: 5h left {quota.left}%" + (f", used up until {clock(quota.free_at)}" if quota.free_at else ""))
        else:
            check(False, f"could not read the quota: {quota or type(quota).__name__}", f"run: codexfullpool login {n}")
    say()
    say(f"{GRN}All good.{N} Start with: {B}codexfullpool{N}" if not problems else f"{YEL}{problems} thing(s) to fix — see {win.CROSS} above.{N}")
    return 1 if problems else 0


def cmd_log(args):
    if not LOG.exists():
        say("No events yet.")
        return 0
    count = int(args[0]) if args and args[0].isdecimal() else 30
    say("\n".join(LOG.read_text().splitlines()[-count:]))
    return 0


def cmd_uninstall():
    if win.is_our_command("codexfullpool", str(HERE / "codexfullpool.py")):
        win.remove_command("codexfullpool")
        say(f"{OK} removed the codexfullpool command")
    say(f"Your logins and conversations are kept in {', '.join(pretty(h) for h in history_homes()) or '~/.codex'}.")
    return 0


def numbers_in(word):
    """ "1,2" -> [1, 2]; None if it is not a list of account numbers """
    if not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", word):
        return None
    return sorted({int(part) for part in word.split(",")})


# These don't start Codex, so they don't look for a new version.
NO_START = ("login", "logout", "accounts", "move", "status", "s", "--status", "switch", "doctor", "log", "setup", "uninstall", "help", "-h", "--help")


def main(args):
    if args[:1] == ["update"]:
        return update.now()
    only_limits = args[:1] == ["setlimitquota"] and quota_limits.direct(args[1:])           # without its menu
    if not (args and args[0] in NO_START or only_limits) and not os.environ.get("CODEXFULLPOOL_RUN"):
        update.at_start(str(HERE / "codexfullpool.py"), args)
    only = start_account = None
    manual = fixed = limits_menu = False
    while args:
        if args[0] == "resume":
            if not only and len(args) > 1 and "," in args[1] and numbers_in(args[1]):
                only = numbers_in(args.pop(1))          # "resume 1,2"
            # Parse "resume startwith N" like "startwith N resume", keeping the ID and flags in place.
            if args[1:2] == ["startwith"]:
                args = [*args[1:3], "resume", *args[3:]]
            elif args[1:2] == ["setlimitquota"]:
                args = ["setlimitquota", "resume", *args[2:]]
            else:
                break
        elif args[:2] == ["continue", "setlimitquota"]:
            args = ["setlimitquota", "continue", *args[2:]]
        if numbers_in(args[0]) and only is None:
            only = numbers_in(args.pop(0))
        elif args[0] in ("manual", "switchoff"):
            manual = bool(args.pop(0))
        elif args[0] == "auto":
            args.pop(0)
        elif args[0] == "setlimitquota":
            if quota_limits.direct(args[1:]):
                quota_limits.command("codexfullpool", args[1:], ORDER, account_rows())
                return 0
            limits_menu = bool(args.pop(0))
        elif args[0] == "startwith" or (args[0] == "fix" and len(args) > 1 and args[1].isdecimal()):
            if start_account:
                die("Choose a starting account only once.")
            if len(args) < 2 or not re.fullmatch(r"[1-9][0-9]*", args[1]):
                die("Choose one account, e.g. codexfullpool 1,4 startwith 4 resume")
            fixed = args[0] == "fix"
            start_account, args = int(args[1]), args[2:]
        else:
            break
    word = args[0] if args else ""
    if start_account and only and start_account not in only:
        die(f"{acct(start_account)} is not one of the accounts {','.join(map(str, only))}.")
    if limits_menu and (manual or fixed):
        die('"setlimitquota" swaps the accounts by itself, so it does not go with "manual" or "fix". '
            "Use for example: codexfullpool 1,2 startwith 1 setlimitquota")
    options = Options(only, manual, start_account, fixed)

    if word in ("help", "-h", "--help"):
        from cli_help import help_text
        say(help_text("codexfullpool", color=COLOR, windows=True))
        return 0
    if word in ("accounts", "move", "logout"):
        if only:
            if len(only) != 1 or word != "logout":
                die("Use one account number with logout.")
            args.insert(1, str(only[0]))
        return cmd_accounts(args)
    if word == "login":
        rest = args[1:]
        with ORDER.editing():
            if rest and re.fullmatch("[1-9][0-9]*", rest[0]):
                return cmd_login(int(rest[0]), rest[1:])
            if only and len(only) == 1:                 # "codexfullpool 1 login"
                return cmd_login(only[0], rest)
            if only or rest and not rest[0].startswith("-"):
                die("Usage: codexfullpool login [NUMBER] [--device-auth]")
            if not win.can_ask():
                die("Run codexfullpool login in a terminal or specify a number, e.g. codexfullpool login 1")
            n = 1
            while (home_of(n) / "auth.json").exists():
                n += 1
            return cmd_login(n, rest)
    if word in ("status", "s", "--status"):
        return asyncio.run(cmd_status())
    if word == "switch":
        return asyncio.run(cmd_switch(args[1:]))
    if word == "doctor":
        return asyncio.run(cmd_doctor())
    if word == "log":
        return cmd_log(args[1:])
    if word == "setup":                                 # for install.ps1: make the command
        win.install_command("codexfullpool", str(HERE / "codexfullpool.py"))
        say(f"{OK} command ready: {B}codexfullpool{N}")
        return 0
    if word == "uninstall":
        return cmd_uninstall()
    if word == "auto-switch":
        die("This is simpler now: \"codexfullpool\" switches by itself, \"codexfullpool manual\" asks you first.")

    action, rest = "new", args
    if word == "continue":
        action, rest = "last", args[1:]
    elif word == "resume":
        rest = args[1:]
        if not rest:
            action = "choose"
        elif rest[0] in ("--all", "--last"):
            action = rest.pop(0)[2:]
        else:
            action = "id"
    try:
        with ORDER.in_use("codexfullpool"):
            if limits_menu and not quota_limits.command("codexfullpool", [], ORDER, account_rows(), list(map(acct, only or [])), starts=True):
                return 0
            return asyncio.run(pool_security.supervised(GENERATION, start(options, action, rest)))
    except codex_accounts.LogoutRequested as request:
        pool_security.check(GENERATION)
        return cmd_accounts(["logout", str(request.args[0])])


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print(file=sys.stderr)
        info("Stopped.")
        sys.exit(130)
    except OSError as error:
        die(f"Stopped: {error}")
