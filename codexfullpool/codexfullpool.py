#!/usr/bin/env python3
import argparse
import base64
import asyncio
import json
import os
import sys
import tempfile
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from datetime import datetime

from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import unix_serve

HOME = Path.home()
PROFILES = [HOME / name for name in (".codex", ".codex-account2", ".codex-account3")]
# Accounts the pool may use. An account list such as 1,2 on the command line
# narrows it, and every account choice (start, switch, wait) goes through select().
POOL = list(PROFILES)
INIT = {"clientInfo": {"name": "codexfullpool", "version": "1"}, "capabilities": {"experimentalApi": True}}


@asynccontextmanager
async def server(home, *options):
    proc = await asyncio.create_subprocess_exec(
        "codex", "app-server", *options, env={**os.environ, "CODEX_HOME": str(home)},
        stdin=-1, stdout=-1, stderr=asyncio.subprocess.DEVNULL, limit=32 << 20)
    try:
        yield proc
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()


class RPC:
    def __init__(self, send, recv):
        self.send, self.recv = send, recv
        self.seq = 0

    async def call(self, method, params):
        self.seq += 1
        await self.send(json.dumps(dict(method=method, params=params, id=self.seq)))
        async def receive():
            while True:
                raw = await self.recv()
                if not raw:
                    raise RuntimeError("app server closed")
                msg = json.loads(raw)
                if msg.get("id") == self.seq and "method" not in msg:
                    if "error" in msg:
                        raise RuntimeError(method + " failed")
                    return msg["result"]
        return await asyncio.wait_for(receive(), timeout=25)


@asynccontextmanager
async def local_rpc(home):
    async with server(home) as proc:
        async def send(msg):
            proc.stdin.write((msg + "\n").encode())
            await proc.stdin.drain()
        rpc = RPC(send, proc.stdout.readline)
        await rpc.call("initialize", INIT)
        yield rpc


async def probe(home, refresh=False):
    async with local_rpc(home) as rpc:
        if refresh:
            await rpc.call("account/read", {"refreshToken": True})
        usage = await rpc.call("account/rateLimits/read", {"supportsLunaReserve": False})
        limits = usage["rateLimits"]
        windows = [w for w in (limits["primary"], limits["secondary"]) if w]
        five = next(w for w in windows if w["windowDurationMins"] == 300)
        available = 100 - five["usedPercent"]
        if any(w["usedPercent"] >= 100 for w in windows) or limits.get("spendControlReached") or usage.get("ordinaryUsageAllowed") is False:
            available = 0
        return available


def tokens(home):
    auth = json.loads((home / "auth.json").read_text())["tokens"]
    return dict(accessToken=auth["access_token"], chatgptAccountId=auth["account_id"])


async def select(excluded=(), *, quiet=False, wait_if_exhausted=False):
    homes = [h for h in POOL if (h / "auth.json").is_file() and h not in excluded]
    def identity(home):
        auth = tokens(home)
        payload = auth["accessToken"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "==="))
        return auth["chatgptAccountId"], claims["sub"]

    seen = {identity(h): h for h in excluded}
    unique = []
    for home in homes:
        try:
            key = identity(home)
        except (KeyError, ValueError, IndexError, OSError):
            print(f"{home.name} requires a ChatGPT login", file=sys.stderr)
            continue
        if key in seen:
            print(f"{home.name} shares the login of {seen[key].name}", file=sys.stderr)
            continue
        seen[key] = home
        unique.append(home)
    homes = unique
    results = await asyncio.gather(*(probe(h) for h in homes), return_exceptions=True)
    choices = []
    for home, value in zip(homes, results):
        if isinstance(value, Exception):
            print(f"{home.name} quota unavailable ({type(value).__name__})", file=sys.stderr)
        else:
            if not quiet:
                print(f"{home.name} eligible 5h capacity {value}%", file=sys.stderr)
            if value:
                choices.append((value, home))
    if choices:
        return max(choices, key=lambda x: x[0])[1]
    if wait_if_exhausted and any(value == 0 for value in results):
        which = "all signed-in accounts" if POOL == PROFILES else ", ".join(label(h) for h in POOL)
        print(f"Quota exhausted. Checking {which} every minute. Press Ctrl-C to stop.", flush=True)
        return await recovered_account(None, True)
    return None


async def recovered_account(current, whole_pool):
    while True:
        await asyncio.sleep(60)
        if whole_pool:
            candidate = await select(quiet=True)
            if candidate:
                return candidate
        else:
            try:
                if await probe(current) > 0:
                    return current
            except (RuntimeError, ValueError, OSError, asyncio.TimeoutError):
                continue


def quota_error(error):
    return isinstance(error, dict) and error.get("codexErrorInfo") == "usageLimitExceeded"


def pool_message(raw, msg):
    # Keep the real failure for routing. Give the TUI the pool's recovery
    # message instead of triggering its native quota purchase workflow.
    method = msg.get("method")
    params = msg.get("params") or {}
    error = params.get("error") if method == "error" else None
    if method == "turn/completed":
        error = params["turn"].get("error")
    if quota_error(error):
        visible = json.loads(raw)
        body = visible["params"]
        target = body["turn"]["error"] if method == "turn/completed" else body["error"]
        target.update(codexErrorInfo="other", additionalDetails=None,
                      message="Account quota reached. The pool will check other accounts and wait for quota if necessary.")
        return json.dumps(visible)
    result = msg.get("result")
    if isinstance(result, dict) and "rateLimitUpsell" in result:
        return json.dumps({**msg, "result": {**result, "rateLimitUpsell": None}})
    return raw


async def history(home, cwd):
    rows = []
    async with local_rpc(home) as rpc:
        cursor = None
        while True:
            page = await rpc.call("thread/list", {
                "cwd": cwd, "cursor": cursor, "limit": 100, "sortKey": "updated_at",
                "sourceKinds": ["cli", "vscode", "exec", "appServer", "unknown"]})
            rows.extend((home, t) for t in page["data"])
            cursor = page.get("nextCursor")
            if not cursor:
                return rows


def label(home):
    return f"account {PROFILES.index(home) + 1}" if home in PROFILES else "pool"


def display(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


async def choose_history(pool, cwd):
    homes = [h for h in [pool, *PROFILES] if h.is_dir()]
    results = await asyncio.gather(*(history(h, cwd) for h in homes), return_exceptions=True)
    rows = []
    for home, result in zip(homes, results):
        if isinstance(result, Exception):
            print(f"Could not list {label(home)} sessions ({type(result).__name__}).", file=sys.stderr)
        else:
            rows.extend(result)
    rows.sort(key=lambda row: row[1]["updatedAt"], reverse=True)
    if not rows:
        if cwd:
            raise SystemExit(f"No saved sessions in {cwd}. Use codexfullpool resume --all to browse other folders.")
        raise SystemExit("No saved sessions found.")
    matches = rows
    while True:
        for number, (home, thread) in enumerate(matches, 1):
            title = display(thread.get("name") or thread.get("preview") or "(untitled)")[:90]
            stamp = datetime.fromtimestamp(thread["updatedAt"]).strftime("%Y-%m-%d %H:%M")
            print(f"{number:4}  {stamp}  {label(home):9}  {title}  {display(thread['cwd'])}")
        try:
            value = input("Session number, search text, or q to quit > ").strip()
        except EOFError:
            raise SystemExit(0)
        if value.lower() == "q":
            raise SystemExit(0)
        if value.isdecimal():
            index = int(value) - 1
            if 0 <= index < len(matches):
                return matches[index]
            print("Choose a number from the list.")
            continue
        matches = [(h, t) for h, t in rows if value.casefold() in
                   " ".join([label(h), t["id"], t["cwd"], t.get("name") or "", t.get("preview") or ""]).casefold()]
        if not matches:
            print("No matches. Enter another search or press Enter to show all.")


async def run(args):
    if args.status:
        await select()
        return
    pool = HOME / ".codexfullpool"
    session_home = pool
    session_cwd = None
    if args.cli_args in (["resume"], ["resume", "--all"]):
        cwd = None if "--all" in args.cli_args else os.getcwd()
        session_home, thread = await choose_history(pool, cwd)
        args.cli_args = ["resume", thread["id"]]
        if Path(thread["cwd"]).is_dir():
            session_cwd = thread["cwd"]
    active = PROFILES[args.account - 1] if args.account else await select(wait_if_exhausted=args.auto_switch)
    if active and not (active / "auth.json").is_file():
        raise SystemExit(f"Sign in first with: codexfullpool {args.account} login")
    if not active:
        raise SystemExit("No account with verified available quota.")
    pool = HOME / ".codexfullpool"
    pool.mkdir(mode=0o700, exist_ok=True)
    config = pool / "config.toml"
    if not config.exists() and (PROFILES[0] / config.name).exists():
        config.symlink_to(PROFILES[0] / config.name)
    with tempfile.TemporaryDirectory(prefix="codexpool-") as tmp:
        backend = tmp + "/backend"
        frontend = tmp + "/frontend"
        async with server(session_home, "-c", 'cli_auth_credentials_store="ephemeral"', "--listen", "unix://" + backend) as proc:
            for _ in range(200):
                if Path(backend).exists():
                    break
                if proc.returncode is not None:
                    raise SystemExit("Pool app server failed to start.")
                await asyncio.sleep(.05)
            async with unix_connect(backend, uri="ws://localhost/rpc", proxy=None, max_size=None) as control, AsyncExitStack() as cleanup:
                inbox = asyncio.Queue()
                async def monitor():
                    try:
                        async for raw in control:
                            msg = json.loads(raw)
                            if msg.get("method") == "account/chatgptAuthTokens/refresh":
                                try:
                                    await probe(active, refresh=True)
                                    reply = {"result": {**tokens(active), "chatgptPlanType": None}}
                                except Exception:
                                    reply = {"error": {"code": -32000, "message": "Profile refresh failed"}}
                                await control.send(json.dumps({"id": msg["id"], **reply}))
                            elif "id" in msg and "method" not in msg:
                                await inbox.put(raw)
                    finally:
                        await inbox.put(None)
                reader = asyncio.create_task(monitor())
                async def stop_monitor():
                    reader.cancel()
                    await asyncio.gather(reader, return_exceptions=True)
                cleanup.push_async_callback(stop_monitor)
                session_id = None
                rpc = RPC(control.send, inbox.get)
                await rpc.call("initialize", INIT)

                async def login(home):
                    await rpc.call("account/login/start", {"type": "chatgptAuthTokens", **tokens(home)})
                await login(active)
                print("Starting with", active.name, flush=True)
                if args.accounts:
                    print("Pool limited to", ", ".join(label(h) for h in POOL), flush=True)

                async def bridge(ui):
                    nonlocal active
                    async with unix_connect(backend, uri="ws://localhost/rpc", proxy=None, max_size=None) as upstream:
                        models = {}
                        failed = set()
                        pending = None
                        waiting = None

                        async def retry(thread):
                            await upstream.send(json.dumps({"id": "pool-continue", "method": "turn/start",
                                "params": {"threadId": thread, **({"model": models[thread]} if thread in models else {}), "input": [{"type": "text",
                                "text": "Continue the interrupted task. Check unfinished actions before retrying.",
                                "text_elements": []}]}}))

                        async def wait_for_quota(thread):
                            nonlocal active
                            candidate = await recovered_account(active, args.auto_switch)
                            if candidate != active:
                                await login(candidate)
                                active = candidate
                            failed.clear()
                            await retry(thread)

                        async def requests():
                            nonlocal active, pending, waiting
                            async for raw in ui:
                                msg = json.loads(raw)
                                method = msg.get("method")
                                params = msg.get("params") or {}
                                if method == "turn/start" and params.get("model"):
                                    models[params["threadId"]] = params["model"]
                                if args.auto_switch and method == "account/sendAddCreditsNudgeEmail":
                                    await ui.send(json.dumps({"id": msg["id"], "error": {"code": -32600,
                                        "message": "Admin requests are disabled while pool auto-switch is enabled."}}))
                                    continue
                                if args.auto_switch and method == "account/rateLimits/read":
                                    raw = json.dumps({**msg, "params": {**params, "supportsLunaReserve": False}})
                                if pending and msg.get("id") == pending[0] and "method" not in msg:
                                    _, thread, candidate = pending
                                    pending = None
                                    answer = msg.get("result", {}).get("answers", {}).get("quota", {}).get("answers", [])
                                    if answer == ["Switch"] and candidate:
                                        await login(candidate)
                                        active = candidate
                                        await retry(thread)
                                    elif answer == ["Wait"]:
                                        waiting = asyncio.create_task(wait_for_quota(thread))
                                    continue
                                if msg.get("method") in ("turn/start", "thread/resume", "thread/start"):
                                    if waiting:
                                        waiting.cancel()
                                        waiting = None
                                    pending = None
                                if str(msg.get("id", "")).startswith("pool-choice-"):
                                    continue
                                await upstream.send(raw)

                        async def responses():
                            nonlocal active, pending, waiting, session_id
                            async for raw in upstream:
                                msg = json.loads(raw)
                                method = msg.get("method")
                                thread = (msg.get("result") or {}).get("thread") if isinstance(msg.get("result"), dict) else None
                                if method == "thread/started":
                                    thread = msg["params"]["thread"]
                                if thread and thread.get("id") and not thread.get("parentThreadId"):
                                    session_id = thread["id"]
                                    result = msg.get("result") or {}
                                    if result.get("model"):
                                        models[session_id] = result["model"]
                                if msg.get("id") == "pool-continue" and "method" not in msg:
                                    if "error" in msg:
                                        print("Account switched. Enter continue to retry the turn.", file=sys.stderr)
                                    continue
                                if method == "account/chatgptAuthTokens/refresh":
                                    try:
                                        await probe(active, refresh=True)
                                        reply = {"result": {**tokens(active), "chatgptPlanType": None}}
                                    except Exception:
                                        reply = {"error": {"code": -32000, "message": "Profile refresh failed"}}
                                    await upstream.send(json.dumps({"id": msg["id"], **reply}))
                                    continue
                                await ui.send(pool_message(raw, msg) if args.auto_switch else raw)
                                if method != "turn/completed":
                                    continue
                                p = msg["params"]
                                error = p["turn"].get("error") or {}
                                if not quota_error(error):
                                    if p["turn"]["status"] == "completed":
                                        failed.clear()
                                    continue
                                failed.add(active)
                                candidate = await select(failed)
                                thread = p["threadId"]
                                if waiting:
                                    waiting.cancel()
                                if args.auto_switch and candidate:
                                    await login(candidate)
                                    active = candidate
                                    await retry(thread)
                                elif args.auto_switch:
                                    waiting = asyncio.create_task(wait_for_quota(thread))
                                else:
                                    turn = p["turn"]["id"]
                                    key = "pool-choice-" + turn
                                    pending = (key, thread, candidate)
                                    options = []
                                    if candidate:
                                        options.append({"label": "Switch", "description": f"Continue with {candidate.name}."})
                                    options.append({"label": "Wait", "description": f"Check {active.name} every minute and continue when quota returns."})
                                    options.append({"label": "Stop", "description": "Leave this session idle."})
                                    await ui.send(json.dumps({"id": key, "method": "item/tool/requestUserInput",
                                        "params": {"threadId": thread, "turnId": turn, "itemId": key,
                                        "isBlocking": True, "autoResolutionMs": None, "questions": [{"id": "quota",
                                        "header": "Quota", "question": f"{active.name} reached its usage limit. What next?",
                                        "isOther": False, "isSecret": False, "options": options}]}}))
                        tasks = [asyncio.create_task(f()) for f in (requests, responses)]
                        try:
                            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                            for task in done:
                                task.result()
                        finally:
                            if waiting:
                                tasks.append(waiting)
                            for task in tasks:
                                task.cancel()
                            await asyncio.gather(*tasks, return_exceptions=True)
                async with unix_serve(bridge, frontend, max_size=None):
                    command = ["codex", "--remote", "unix://" + frontend]
                    if args.auto_switch:
                        command.extend(["-c", "notice.hide_rate_limit_model_nudge=true"])
                    if args.cli_args[:1] != ["resume"]:
                        command.append("--yolo")
                    command.extend(args.cli_args)
                    cli = await asyncio.create_subprocess_exec(*command, cwd=session_cwd)
                    status = await cli.wait()
                    again = "codexfullpool " + (args.accounts + " " if args.accounts else "")
                    if session_home == pool and session_id:
                        print(f"Resume this saved session: {again}resume {session_id}")
                    else:
                        print(f"Open saved sessions: {again}resume")
                    raise SystemExit(status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="codexfullpool", usage="codexfullpool [1|2|3|LIST] [resume [LIST] [--all|--last|SESSION_ID] | PROMPT]\n       codexfullpool {1,2,3} login [status]\n       codexfullpool auto-switch [true|false]\n"
                                     "LIST is an account list such as 1,2: the pool uses only those accounts")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--resume", metavar="SESSION_ID")
    parser.add_argument("cli_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    words = args.cli_args
    settings = HOME / ".codexfullpool" / "auto-switch"
    try:
        saved = settings.read_text().strip()
    except FileNotFoundError:
        saved = "true"
    switch_args = [word.lower() for word in words]
    if switch_args[:2] == ["config", "auto-switch"]:
        switch_args = switch_args[1:]
    if switch_args[:1] == ["auto-switch"]:
        if len(switch_args) == 1:
            print(saved)
        elif len(switch_args) == 2 and switch_args[1] in ("true", "false"):
            settings.parent.mkdir(mode=0o700, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=settings.parent, delete=False) as f:
                f.write(switch_args[1] + "\n")
            os.replace(f.name, settings)
            print("auto-switch", switch_args[1])
        else:
            parser.error("use codexfullpool auto-switch true or codexfullpool auto-switch false")
        sys.exit()
    if saved not in ("true", "false"):
        parser.error("invalid saved auto-switch setting")
    args.auto_switch = saved == "true"
    args.account = int(words.pop(0)) if words and words[0] in ("1", "2", "3") else None

    def account_list(word):
        parts = word.split(",")
        if len(parts) > 1 and all(part in ("1", "2", "3") for part in parts):
            return ",".join(sorted(set(parts)))
        return None

    # An account list such as 1,2 keeps the pool on those accounts only. It can
    # come first (codexfullpool 1,2 resume) or after resume (codexfullpool resume 1,2).
    args.accounts = None
    if args.account is None and words and account_list(words[0]):
        args.accounts = account_list(words.pop(0))
    if words[:1] == ["resume"]:
        found = [word for word in words[1:] if account_list(word)]
        if len(found) + bool(args.accounts) > 1:
            parser.error("give one account list, such as 1,2")
        if found:
            words.remove(found[0])
            args.accounts = account_list(found[0])
    if args.accounts:
        allowed = [int(n) for n in args.accounts.split(",")]
        if args.account and args.account not in allowed:
            parser.error(f"account {args.account} is not in the account list {args.accounts}")
        POOL = [PROFILES[n - 1] for n in allowed]
        if words == ["--status"]:
            args.status = True
            words.clear()
    if words[:1] == ["login"]:
        if args.account is None:
            parser.error("choose the login profile with codexfullpool 1, 2, or 3 login")
        home = PROFILES[args.account - 1]
        home.mkdir(mode=0o700, exist_ok=True)
        os.execvpe("codex", ["codex", *words], {**os.environ, "CODEX_HOME": str(home)})
    if args.resume:
        words[:0] = ["resume", args.resume]
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
