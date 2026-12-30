"""Quick tests for the details of claudefullpool on Windows: no Claude, no network, nothing outside a temporary folder.

    windows/tests/run.sh quick        on Linux
    python windows/tests/quick.py     on Windows
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
T = Path(os.path.realpath(tempfile.mkdtemp()))
HOME = T / "home"
for name in [name for name in os.environ if name.startswith(("CLAUDE", "CODEX", "ANTHROPIC", "POOL_"))]:
    del os.environ[name]
os.environ.update(HOME=str(HOME), USERPROFILE=str(HOME), LOCALAPPDATA=str(HOME / "AppData/Local"), CLAUDEFULLPOOL_STATE=str(T / "state"),
                  CLAUDEFULLPOOL_ACCOUNTS=str(T / "accounts.conf"), CLAUDEFULLPOOL_CONF=str(T / "pool.conf"), CLAUDEFULLPOOL_CLAUDE_BIN=sys.executable)
HOME.mkdir()
(T / "accounts.conf").write_text("# mine\nacct1  ~/.claude\nacct2  ~/.claude-account2\nacct3  ~/.claude-account3\n")
(T / "pool.conf").write_text('SWITCH_AT=95   # my number\nRESET_MARGIN=0\nCONTINUE_PROMPT="go # on"\n')
sys.path[:0] = [str(HERE.parent / "claudefullpool"), str(HERE.parent / "common")]
import claudefullpool as tool  # noqa: E402
import hook  # noqa: E402
import pool  # noqa: E402
import win  # noqa: E402

A = {n: HOME / (".claude" if n == 1 else f".claude-account{n}") for n in range(1, 5)}
SID = "00000000-0000-4000-8000-000000000001"
failed = passed = 0


def eq(what, got, expected):
    global failed, passed
    good = got == expected
    passed, failed = passed + good, failed + (not good)
    print(f"  {'PASS' if good else 'FAIL'} {what}" + ("" if good else f"\n       expected {expected!r}\n       got      {got!r}"), flush=True)


def check(what, good, more=""):
    eq(what + ("" if good or not more else f"\n{more}"), bool(good), True)


def section(title):
    print(f"\n{title}")
    for folder in [HOME, T / "state"]:
        shutil.rmtree(win.long_path(str(folder)), True)
    HOME.mkdir(exist_ok=True)
    pool.RUN = hook.RUN = ""
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    os.environ.pop("CLAUDEFULLPOOL_ONLY", None)
    for n, name in enumerate(("one", "two", "three"), 1):
        account(n, f"{name}@example.com")


def config(n):
    return HOME / ".claude.json" if n == 1 else A[n] / ".claude.json"


def account(n, email):
    A[n].mkdir(parents=True, exist_ok=True)
    (A[n] / ".credentials.json").write_text('{"claudeAiOauth": {"refreshToken": "r", "subscriptionType": "team"}}')
    (A[n] / "settings.json").write_text("{}")
    config(n).write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {},
                                     "oauthAccount": {"emailAddress": email, "hasExtraUsageEnabled": False}}))


def edit(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def usage(n, used, reset=3600, week=10):
    now = int(time.time())
    win.write_json(pool.state("usage", f"acct{n}.json"), {
        "five_hour": {"used": used, "resets_at": now + reset}, "seven_day": {"used": week, "resets_at": now + reset + 86400}, "updated_at": now})


def said(action, *words):
    """what a function prints"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            action(*words)
        except SystemExit:
            pass
    return out.getvalue()


def picked(*words):
    return pool.pick_account(*words)[0]


print("Settings (pool.conf)")
eq("numbers, with a comment behind them", (pool.SWITCH_AT, pool.RESET_MARGIN), ("95", "0"))
eq('text in "…"', pool.CONTINUE_PROMPT, "go # on")
eq("what is not there keeps its usual value", (pool.YOLO, pool.WAIT_POLL), ("1", "30"))

section("Choosing an account (most 5-hour quota left)")
usage(1, 60), usage(3, 10)
eq("an account with no data counts as full (100%)", picked(), "acct2")
usage(2, 95)
eq("the account with the most 5-hour quota left wins", picked(), "acct3")
usage(3, 95, -60)
eq("a window that already reset counts as 100% again", picked(), "acct3")
usage(1, 40, week=80), usage(2, 40, week=20), usage(3, 40, week=50)
eq("the same on 5h: the one with less weekly use wins", picked(), "acct2")
usage(1, 100, 600), usage(2, 30), usage(3, 20)
eq("an account at 100% is skipped", picked(), "acct3")
now = int(time.time())
pool.mark_limited("acct3", now + 900, "limit")
eq("an account marked limited is skipped", picked(), "acct2")
pool.mark_limited("acct2", now + 300, "limit")
eq("all limited: nothing picked, wait until the earliest reset", pool.pick_account(), (None, now + 300))
os.environ["CLAUDEFULLPOOL_ONLY"] = "acct2 acct3"
usage(1, 0)
eq("only the accounts of the group", picked(), None)
del os.environ["CLAUDEFULLPOOL_ONLY"]
eq("… or all of them", picked(), "acct1")
eq("exclude works (used by 'switch')", picked("acct1"), None)
pool.claim("acct1")
eq("a start in another window a moment ago counts", pool.claims("acct1"), 1)

section("No-API rule")
usage(1, 90), usage(3, 90)
for what, path, change in (
        ("an API key helper", A[2] / "settings.json", lambda data: data.update(apiKeyHelper="echo key")),
        ("an API key in the settings", A[2] / "settings.json", lambda data: data.update(env={"ANTHROPIC_API_KEY": "sk-x"})),
        ("a cloud account in the settings", A[2] / "settings.json", lambda data: data.update(env={"CLAUDE_CODE_USE_ANTHROPIC_AWS": "1"})),
        ("an API-key login", config(2), lambda data: data.update(primaryApiKey="sk-x")),
        ("paid extra usage", config(2), lambda data: data["oauthAccount"].update(hasExtraUsageEnabled=True)),
        ("a first start that is not finished", config(2), lambda data: data.update(hasCompletedOnboarding=False))):
    account(2, "two@example.com")
    eq("a normal account is used", picked(), "acct2")
    edit(path, change)
    eq(f"… with {what} never", picked(), "acct1")
account(2, "two@example.com")
edit(A[2] / "settings.json", lambda data: data.update(env={"CLAUDE_CODE_USE_BEDROCK": "0", "ANTHROPIC_API_KEY": "", "EDITOR": "vi"}))
eq("… but it is used if that is switched off there", picked(), "acct2")
(A[2] / "settings.json").write_text('{"apiKeyHelper": "echo key"}', encoding="utf-8-sig")
eq("a key in a file that PowerShell saved with a mark (BOM) is found too", picked(), "acct1")
account(2, "two@example.com")
(A[2] / ".credentials.json").unlink()
eq("not logged in: never", picked(), "acct1")
os.environ["ANTHROPIC_API_KEY"] = "sk-test"
text = said(tool.clean_env)
check("a key in this terminal: Claude does not get it, and you are told", "Ignoring ANTHROPIC_API_KEY" in text and "ANTHROPIC_API_KEY" not in os.environ, text)

section("When does a limit end?")
at = datetime.now().replace(second=0, microsecond=0)


def soonest(hour, minute):
    when = at.replace(hour=hour, minute=minute)
    return int((when if when > datetime.now() - timedelta(minutes=2) else when + timedelta(days=1)).timestamp())


eq("resets 6:40pm", pool.reset_in("You've hit your limit · resets 6:40pm (Asia/Bangkok)"), soonest(18, 40))
eq("resets 12am", pool.reset_in("resets 12am"), soonest(0, 0))
eq("resets at 18:40", pool.reset_in("resets at 18:40"), soonest(18, 40))
check("resets in 2h 15m", abs(pool.reset_in("limit reached, resets in 2h 15m") - time.time() - 8100) < 3)
check("resets in 45 minutes", abs(pool.reset_in("resets in 45 minutes") - time.time() - 2700) < 3)
eq("|1764412800", pool.reset_in("Claude AI usage limit reached|1764412800"), 1764412800)
eq("nothing about it", pool.reset_in("something else"), None)
eq("a time that does not exist", pool.reset_in("resets Feb 31, 11pm"), None)
eq("a weekly reset across New Year", pool.reset_in("weekly limit · resets Jan 2, 2027, 5:17pm (UTC)"),
   int(datetime(2027, 1, 2, 17, 17).timestamp()))
for days in 3, -2:                              # -2: the message has no year, so a day that is over means next year
    day = at + timedelta(days=days)
    month = pool.MONTHS[day.month - 1].capitalize()
    expected = datetime(day.year if days > 0 else day.year + 1, day.month, day.day, 23)
    eq(f"a weekly limit: the date counts ({days} days)", pool.reset_in(f"weekly limit · resets {month} {day.day}, 11pm (Asia/Bangkok)"), int(expected.timestamp()))
now = int(time.time())
usage(1, 100, 25)
reset = datetime.fromtimestamp(now + 25)
eq("a reset within this minute is not taken for tomorrow; the exact second counts",
   pool.limit_ends("acct1", f"resets {reset.hour % 12 or 12}:{reset.minute:02}{'pm' if reset.hour > 11 else 'am'}"), pool.Usage("acct1").reset)
usage(2, 40, 3600, 99)
eq("no time in the message, the week is used up", pool.limit_ends("acct2", ""), pool.Usage("acct2").week_reset)
check("nothing known: try again in half an hour", abs(pool.limit_ends("acct3", "") - now - 1800) < 3)

section("Hooks")


def run_hook(name, event, **env):
    done = subprocess.run([sys.executable, "-X", "utf8", "-I", str(HERE.parent / "claudefullpool/hook.py"), name],
                          input=event if isinstance(event, bytes) else json.dumps(event).encode(), capture_output=True, env={**os.environ, **env})
    return done.stdout.decode("utf-8") + done.stderr.decode("utf-8", "replace")


now = int(time.time())
line = run_hook("statusline", {"model": {"display_name": "Opus"}, "effort": {"level": "low"}, "context_window": {"used_percentage": 41.2}, "rate_limits": {
    "five_hour": {"used_percentage": 37.4, "resets_at": now + 7200}, "seven_day": {"used_percentage": 12, "resets_at": now + 90000}}},
    CLAUDE_CONFIG_DIR=str(A[2]), CLAUDEFULLPOOL_RUN_ID="r1", CLAUDEFULLPOOL_MODE="manual")
check("the status bar: account, mode, quota, the best other account", all(part in line for part in ("acct2", "(manual)", "63%", "week 12% used", "next: acct1 100%", "Opus · ctx 41%")), line)
eq("… and it saves the numbers", (pool.Usage("acct2").used, pool.Usage("acct2").reset, pool.Usage("acct2").week), (37, now + 7200, 12))
eq("… and the effort", win.read_text(pool.state("runs", "r1.effort")), "low")
iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now + 7200))
run_hook("statusline", {"rate_limits": {"five_hour": {"used_percentage": 50, "resets_at": iso}}})
eq("a reset time as text (and: no CLAUDE_CONFIG_DIR = acct1)", pool.Usage("acct1").reset, now + 7200)
run_hook("statusline", {"rate_limits": {"five_hour": {"used_percentage": 20, "resets_at": (now + 7200) * 1000}}}, CLAUDE_CONFIG_DIR=str(A[3]))
eq("a reset time in milliseconds", pool.Usage("acct3").reset, now + 7200)
line = run_hook("statusline", b"", CLAUDE_CONFIG_DIR=str(A[3]))
check("nothing on the input: no error", "acct3" in line and "Traceback" not in line, line)
line = run_hook("statusline", {}, CLAUDE_CONFIG_DIR=str(T / "elsewhere"))
check("a folder that is no account: no error", "account?" in line and "Traceback" not in line, line)
run_hook("stop-failure", {"error": "server_error", "session_id": SID}, CLAUDE_CONFIG_DIR=str(A[3]))
eq("another error is ignored", pool.limited("acct3"), (None, ""))
run_hook("stop-failure", {"error": "rate_limit", "session_id": SID, "last_assistant_message": "resets in 1h 0m"}, CLAUDE_CONFIG_DIR=str(A[3]))
eq("a limit marks the account", pool.limited("acct3")[1], "limit")
run_hook("stop-failure", {"error": "authentication_failed", "session_id": SID}, CLAUDE_CONFIG_DIR=str(A[2]))
eq("a login that no longer works too", pool.limited("acct2")[1], "login")
status = said(tool.cmd_status)
check("… and status says how to repair it", "logged out — claudefullpool login 2" in status.replace(tool.N, "").replace(tool.RED, ""), status)
run_hook("stop-failure", {"error": "rate_limit", "session_id": SID}, CLAUDEFULLPOOL_RUN_ID="r1")
check("no switch outside claudefullpool, or in a Claude that was started inside it", not os.path.exists(pool.state("handoff")))

section("Quota limits (claudefullpool setlimitquota)")


def limits(*lines):
    win.write_text(pool.state("quota-limits"), "".join(line + "\n" for line in lines))


def state_of(name):
    return pool.at_limit(name) and "at the limit: " + pool.at_limit(name) or ("used up" if pool.free_at(name) else "ready")


os.environ["CLAUDEFULLPOOL_LIMITS"] = "1"
limits("acct1 5 6", "acct3 0 20")
for used, week, expected in ((94, 10, "ready"), (95, 10, "at the limit: 5h 5% left"), (10, 93, "ready"), (10, 94, "at the limit: week 6% left"),
                             (97, 99, "at the limit: 5h 3% left, week 1% left"), (100, 10, "used up")):
    usage(1, used, week=week)
    eq(f"5H 5%, weekly 6%: {100 - used}% and {100 - week}% left", state_of("acct1"), expected)
usage(1, 95, reset=-60)
eq("… until its 5 hours are over", state_of("acct1"), "ready")
usage(1, 99), usage(2, 99)
eq("0% is the normal way: used until the quota is finished", state_of("acct2"), "ready")
os.environ["CLAUDEFULLPOOL_NO_LIMIT"] = "acct1"
eq("a limit does not count for the account the user asked for", state_of("acct1"), "ready")
os.environ.update(CLAUDEFULLPOOL_NO_LIMIT="", CLAUDEFULLPOOL_LIMITS="")
eq("… nor with manual and fix", state_of("acct1"), "ready")
os.environ["CLAUDEFULLPOOL_LIMITS"] = "1"
usage(1, 96), usage(2, 97), usage(3, 98)
eq("an account at its limit is not chosen, even if it has the most quota", picked(), "acct2")
for line in ("acct1 5", "acct1 x 6", "acct1 105 6", "acct1 -5 6", "acct10 5 6", "\x01\xff", ""):
    limits(line)
    eq(f"a damaged line is no limit: {line!r}", state_of("acct1"), "ready")
limits("acct1 08 09")
eq("08 is 8", state_of("acct1"), "at the limit: 5h 4% left")
os.remove(pool.state("quota-limits"))
os.environ["POOL_NO_UPDATE"] = "1"
text = said(tool.main, ["setlimitquota", "1", "5", "6"]) + said(tool.main, ["setlimitquota", "2", "7%", "0%"]) + said(tool.main, ["setlimitquota", "list"])
check("setlimitquota 1 5 6, and list", all(part in " ".join(text.split()) for part in (
    "acct1 swaps when this much is left: 5h 5%, week 6%", "acct1 5H 5% weekly 6% one@example.com", "acct2 5H 7% weekly 0% two@", "acct3 5H 0% weekly 0% three@")), text)
eq("it is saved", win.read_text(pool.state("quota-limits")).splitlines(), ["acct1 5 6", "acct2 7 0"])
status = " ".join(re.sub(r"\033\[\d+m", "", said(tool.cmd_status)).split())
check("status shows them", re.search(r"acct1 .*at your limit until \S+ swap at 5h 5%, week 6% left acct2 .*at your limit until \S+ swap at 5h 7% left acct3", status), status)
for words in (["manual", "setlimitquota"], ["fix", "1", "setlimitquota"]):
    tool.Chosen.manual, tool.Chosen.start_option, tool.Chosen.start_account, tool.Chosen.limits_menu = False, "", "", False
    check(f"refused: {' '.join(words)}", "does not go with" in said(tool.main, words))
tool.Chosen.manual, tool.Chosen.start_option, tool.Chosen.start_account, tool.Chosen.limits_menu = False, "", "", False

pool.RUN, inside = "r7", {"CLAUDEFULLPOOL_RUN_ID": "r7", "CLAUDEFULLPOOL_EARLY": "1", "CLAUDEFULLPOOL_LIMITS": "1"}
win.write_text(pool.state("runs", "r7.claude"), str(os.getpid()))
handoff, step = Path(pool.state("handoff", "r7.json")), {"hook_event_name": "PostToolBatch", "session_id": SID, "cwd": "x"}
usage(1, 94), usage(2, 30)
eq("a step of the work, 6% left: goes on", (run_hook("tool-batch", step, **inside), handoff.exists()), ("", False))
usage(1, 96)
eq("… 4% left, with fix: goes on too", (run_hook("tool-batch", step, **{**inside, "CLAUDEFULLPOOL_LIMITS": ""}), handoff.exists()), ("", False))
run_hook("tool-batch", {**step, "agent_id": "a1"}, **inside)
eq("… not while a sub-agent is at work", (run_hook("tool-batch", step, **inside), handoff.exists()), ("", False))
run_hook("tool-batch", {**step, "agent_id": "a1", "hook_event_name": "SubagentStop"}, **inside)
text = run_hook("tool-batch", step, **inside)
eq("… 4% left: Claude ends its turn", json.loads(text or "{}"), {"continue": False, "stopReason": "acct1 reached the limit you set (5h 4% left)."})
data = win.read_json(str(handoff))
eq("… and is closed as soon as it has done that", [data.get(key) for key in ("reason", "from", "session_id", "delay")], ["mylimit", "acct1", SID, "idle"])
check("… the log says why", "acct1 reached the limit you set (5h 4% left) — going on with acct2" in win.read_text(pool.state("pool.log")))
handoff.unlink()
hook.RUN, hook.EARLY, real_sleep, hook.time.sleep = "r7", "1", time.sleep, lambda seconds: None
real_claude, pool.our_claude = pool.our_claude, os.getpid


def next_message(tasks=()):
    """A turn has ended, with these things in the background, and the user sends a message: why does it go to another account?"""
    said(hook.stop, {"session_id": SID, "background_tasks": [{"type": kind} for kind in tasks]})
    said(hook.prompt, {"session_id": SID, "prompt": "next", "cwd": "x"})
    data = win.read_json(str(handoff))
    win.remove(str(handoff))
    return data.get("reason")


eq("the next message goes to another account", next_message(), "mylimit")
eq("… also while commands run", next_message(["shell", "monitor"]), "mylimit")
eq("… but not while a sub-agent works", next_message(["shell", "subagent"]), None)
limits("acct1 3 0")
eq("the user has set 3%: the 95% rule does not count for this account", next_message(), None)
limits("acct1 0 3")
eq("only a weekly limit: the 95% rule still counts", next_message(), "early")
eq("… but not while a command runs", next_message(["shell"]), None)
hook.time.sleep, hook.RUN, hook.EARLY, pool.our_claude = real_sleep, "", None, real_claude
for words in (["list"], ["2", "7", "0"], ["reset"]):
    codes = []
    said(lambda: codes.append(tool.main(["setlimitquota", *words])))
    eq(f"exit code 0: setlimitquota {' '.join(words)}", codes, [0])
check("setlimitquota reset", not os.path.exists(pool.state("quota-limits")))
del os.environ["CLAUDEFULLPOOL_LIMITS"], os.environ["CLAUDEFULLPOOL_NO_LIMIT"]

section("Commands that go on when the account is changed")
sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(99)"])
(T / "tasks").mkdir()
kept = {"process": sleeper.pid, "started": win.started(sleeper.pid), "output": r"C:\tasks\a.output", "text": "python train.py"}
win.write_json(pool.state("runs", "r8.commands"), {"commands": [kept, {**kept, "started": 5}]})
eq("kept: only the same process, not another one with its number", pool.kept_commands("r8"), [kept])
note = pool.commands_note("r8")
check("the note for the next Claude", all(part in note for part in (f"process {sleeper.pid}: python train.py", r"output: C:\tasks\a.output", f"Wait-Process -Id {sleeper.pid}", f"taskkill -PID {sleeper.pid} -T -F")), note)
eq("a family without one of its members", (sleeper.pid in win.family(os.getpid()), sleeper.pid in win.family(os.getpid(), [sleeper.pid])), (True, False))
win.stop_tree(sleeper.pid)
sleeper.wait()
eq("ended: no longer kept, no note", (pool.kept_commands("r8"), pool.commands_note("r8")), ([], ""))
real_about = win.about
BASH = r'''"C:\Program Files\Git\bin\bash.exe" -c "source /c/x.sh 2>/dev/null || true && export TEMP='C:\T' TMP='C:\T' && \builtin shopt -u extglob 2>/dev/null || true && {} && { case ${PWD-} in /?|/?/*) false;; esac && pwd -PW 2>/dev/null >| '/c/T/claude-1-cwd' || pwd -P >| '/c/T/claude-1-cwd'; }"'''
for line, expected in ((BASH.replace("{}", r"""{ eval 'echo '\"'\"'a b'\"'\"' && python \"t.py\"' < /dev/null; }""", 1), """echo 'a b' && python "t.py\""""),
                       (BASH.replace("{}", "{ eval 'python t.py < in.txt | tee '\\\"'\\\"'my log'\\\"'\\\"''; }", 1), "python t.py < in.txt | tee 'my log'"),
                       ("pwsh.exe -Command $__claudeCodeScript", "python.exe t.py")):
    win.about = lambda process: (line if process == 1 else r"\??\C:\Windows\system32\conhost.exe 0x4" if process == 2 else "python.exe t.py", "")
    eq(f"what a command runs: {expected}", pool.command_text([1, 2, 3]), expected)
win.about = real_about
own = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(9)"], stdout=open(T / "tasks/b.output", "w"))
time.sleep(0.3)
line, output = win.about(own.pid)
eq("the command line and the output file of a process", ("time.sleep(9)" in line, output.replace("\\", "/").endswith("tasks/b.output")), (True, True))
own.kill()

section("Was a turn cut off?")


def found(*above, window=0):
    """Which Claude does a hook find, if these programs are above it? claudefullpool started number 500."""
    numbers, real = [os.getpid(), *(number for number, _ in above), 1], win.processes
    win.processes = lambda: {number: (parent, name) for number, parent, name in zip(numbers, numbers[1:], ["python.exe", *(name for _, name in above)])}
    pool.RUN = "r5"
    win.write_text(pool.state("runs", "r5.claude"), "500")
    (HOME / ".claude/sessions").mkdir(exist_ok=True)
    (HOME / f".claude/sessions/{window}.json").write_text("{}")
    try:
        return pool.our_claude()
    finally:
        win.processes, pool.RUN = real, ""


eq("a hook finds its Claude", found((700, "bash.exe"), (500, "claude.exe")), 500)
eq("… also behind a small starter", found((700, "bash.exe"), (600, "claude.exe"), (500, "claude.exe"), window=600), 500)
eq("a Claude that was started by our Claude is not ours", found((600, "claude.exe"), (500, "claude.exe"), window=500), None)
eq("… nor one that was started in its terminal", found((600, "claude.exe"), (550, "bash.exe"), (500, "claude.exe"), window=1), None)
(A[1] / "projects/x").mkdir(parents=True)
DONE = {"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}]}}
NEXT = {"type": "user", "message": {"content": "next"}}
TOOL = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me look"}, {"type": "tool_use", "name": "Bash", "input": {}}]}}
RESULT = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}


def cut_off(*rows, status="busy", end="\n"):
    rows = [NEXT, DONE, *rows, {"type": "last-prompt", "lastPrompt": "hi"}]
    (A[1] / f"projects/x/{SID}.jsonl").write_text("\n".join(map(json.dumps, rows)) + end)
    return pool.was_cut_off(SID, status)


eq("an answer: no", cut_off(), False)
eq("a message without an answer: yes", cut_off(NEXT), True)
eq("… also when the last line is only half there", cut_off(NEXT, end='\n{"type": "assis'), True)
eq("a picture without an answer: yes", cut_off({"type": "user", "message": {"content": [{"type": "image", "source": {}}]}}), True)
eq("a tool that was running: yes", cut_off(TOOL), True)
eq("a tool's result without an answer: yes", cut_off(TOOL, RESULT), True)
eq("stopped by the user: no", cut_off(TOOL, RESULT, {"type": "user", "message": {"content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}}), False)
eq("a sub-agent's message does not count", cut_off({**NEXT, "isSidechain": True}), False)
eq("'! claudefullpool switch' does not count", cut_off({"type": "user", "message": {"content": "<bash-input>claudefullpool switch</bash-input>"}}), False)
eq("a command like /review: yes", cut_off({"type": "user", "message": {"content": "<command-message>review</command-message>"}}, {"type": "user", "isMeta": True, "message": {"content": "Review it"}}), True)
eq("Claude says it is idle (Esc): no", cut_off(NEXT, status="idle"), False)
eq("an unknown conversation: no", pool.was_cut_off("00000000-0000-4000-8000-000000000009", "busy"), False)
deep, long_id = HOME / ".claude/projects" / ("C--" + "x" * 230), "00000000-0000-4000-8000-000000000002"
os.makedirs(win.long_path(str(deep)))
Path(win.long_path(str(deep / f"{long_id}.jsonl"))).write_text(json.dumps(NEXT) + "\n")
eq("a conversation of a very deep project folder is found", pool.was_cut_off(long_id, "busy"), True)
eq("something that is no conversation: no", pool.was_cut_off("../../x", "busy"), False)

section("What was chosen in the window is kept")
eq("options stay, the old prompt and conversation go", tool.kept_options(["-c", "--model", "opus", "do x", "--add-dir", "a", "b", "--resume", "123", "-p", "--", "-c"]), ["--model", "opus", "--add-dir", "a", "b", "-p"])


def kept(mode, *options, screen=""):
    (A[1] / "projects/x").mkdir(parents=True, exist_ok=True)
    (A[1] / f"projects/x/{SID}.jsonl").write_text('{"type":"permission-mode","permissionMode":"bypassPermissions"}\n' + json.dumps({"type": "user", "permissionMode": mode}) + "\n")
    return " ".join(tool.as_it_was(SID, list(options), screen))


eq("yolo mode", kept("bypassPermissions"), "")
eq("plan mode: Claude must not go on in yolo mode", kept("plan"), "--allow-dangerously-skip-permissions --permission-mode plan")
eq("… also if yolo mode was an option of the user", kept("plan", "--dangerously-skip-permissions", "--model", "sonnet"), "--model sonnet --allow-dangerously-skip-permissions --permission-mode plan")
eq("what the screen shows is newer than the conversation", kept("bypassPermissions", screen="plan"), "--allow-dangerously-skip-permissions --permission-mode plan")
eq("a mode it does not know: as at the start", kept("something-new"), "")
pool.RUN = "r1"
win.write_text(pool.state("runs", "r1.effort"), "high\n")
eq("the effort", kept("bypassPermissions"), "--effort high")
real_screen = win.screen
for text, mode in (("  ⏸ plan mode on (shift+tab to cycle) · esc to interrupt", "plan"), ("  ⏸ manual mode on · ← for agents", "manual"),
                   ("  ⏵⏵ bypass permissions on (shift+tab to cycle)", "bypassPermissions"), ("  I turned plan mode on for you", ""), ("", "")):
    win.screen = lambda: ["❯ is auto mode on?", text, "", ""]
    eq(f"on the screen: {text.strip() or 'nothing'}", tool.mode_on_screen(), mode)
win.screen = real_screen

section("Folder trust (no question may stop an automatic switch)")
work = HOME / "project"
(work / "sub").mkdir(parents=True)
key = str(work).replace("\\", "/")
edit(config(1), lambda data: data["projects"].update({key: {"hasTrustDialogAccepted": True, "lastCost": 5}}))
edit(config(2), lambda data: data.update(keep="me", projects={"/other": {"hasTrustDialogAccepted": True}}))
tool.seed_trust("acct2", str(work / "sub"))
eq("acct2 trusts the folder too; only the answer is copied, the rest stays", {name: json.loads(config(2).read_text())[name] for name in ("keep", "projects")},
   {"keep": "me", "projects": {"/other": {"hasTrustDialogAccepted": True}, key: {"hasTrustDialogAccepted": True}}})
check("… and its lock is gone", not os.path.exists(f"{config(2)}.lock"))
before = config(2).stat().st_mtime_ns
tool.seed_trust("acct2", str(work))
eq("nothing new: the file is not written again", config(2).stat().st_mtime_ns, before)
tool.seed_trust("acct3", str(T))
eq("a folder you never trusted stays untrusted", json.loads(config(3).read_text())["projects"], {})
os.mkdir(f"{config(3)}.lock")
os.utime(f"{config(3)}.lock", (now - 60, now - 60))
tool.seed_trust("acct3", str(work))
check("a lock left over from a crash does not block", key in json.loads(config(3).read_text())["projects"])

section("Setup, doctor, uninstall")
(A[1] / "projects/p1").mkdir(parents=True), (A[2] / "projects/p1").mkdir(parents=True), (A[2] / "file-history/s9").mkdir(parents=True)
(A[1] / "projects/p1/s0.jsonl").write_text("one"), (A[2] / "projects/p1/s1.jsonl").write_text("two")
own = {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-hook"}]}
edit(A[1] / "settings.json", lambda data: data.update(hooks={"PreToolUse": [own]}, statusLine={"type": "command", "command": "my-own-line"}))
(A[2] / "projects/p1/s2.jsonl").write_text("three")
real_copy = shutil.copy2


def broken_off(source, target):
    Path(target).write_text("tw")
    raise OSError("the disk is full")


shutil.copy2 = broken_off
text = said(tool.cmd_setup)
shutil.copy2 = real_copy
check("a copy that breaks off: nothing was moved, no half conversation is left",
      "could not share projects" in text and not win.is_link(str(A[2] / "projects")) and len(list((A[2] / "projects/p1").iterdir())) == 2
      and [path.name for path in (A[1] / "projects/p1").iterdir()] == ["s0.jsonl"], text)
real_link = win.link_folder


def no_link(link, target):
    raise OSError("no link is possible")


win.link_folder = no_link
said(tool.cmd_setup)
win.link_folder = real_link
eq("no link is possible here: the folder is back in its place", sorted(path.name for path in (A[2] / "projects/p1").iterdir()), ["s1.jsonl", "s2.jsonl"])
shutil.rmtree(T / "state/backups", True)
edit(A[1] / "settings.json", lambda data: data.update(hooks={"PreToolUse": [own]}, statusLine={"type": "command", "command": "my-own-line"}))
text = said(tool.cmd_setup)
check("tells that it replaces a status line of your own", "replacing your old status line" in text, text)
check("acct2 shares the conversations now, also the empty acct3", all(win.is_link(str(A[n] / name)) for n in (2, 3) for name in ("projects", "file-history")))
eq("… nothing is lost", sorted(path.name for path in (A[1] / "projects/p1").iterdir()), ["s0.jsonl", "s1.jsonl", "s2.jsonl"])
eq("… the old folder is kept as a backup", len(list((T / "state/backups").glob("acct2-projects-*"))), 1)


def hooks(n):
    return json.loads((A[n] / "settings.json").read_text())["hooks"]


eq("the hooks are there, and your own too", (sorted(hooks(1)), hooks(1)["PreToolUse"]), (sorted([*tool.EVENTS, "PreToolUse"]), [own]))
said(tool.cmd_setup)
eq("setup again: nothing is doubled", [len(entries) for entries in hooks(2).values()], [1] * 6)
check("the command, for PowerShell and for Git Bash", all((HOME / ".local/bin" / name).exists() for name in ("claudefullpool.cmd", "claudefullpool")))
check("… belongs to this copy", win.is_our_command("claudefullpool", tool.SCRIPT) and not win.is_our_command("claudefullpool", tool.SCRIPT.replace("claudefullpool.py", "other.py")))
for line, ours in (("C:/P/python.exe -X utf8 -I C:/Users/J_RG~1/AI-CLI~1/windows/CLAUDE~1/hook.py statusline", True), ("claudefullpool statusline", True), ("my-own/hook.py statusline", False)):
    eq(f"is it our status line? {line[-40:]}", tool.is_ours({"command": line}), ours)
eq("everything is set up", (tool.hooks_ok(str(A[2])), tool.shared_ok(str(A[2]))), (True, True))
edit(A[1] / "settings.json", lambda data: data["hooks"].pop("UserPromptSubmit"))
eq("a hook that is new in an update is added at the next start", (tool.add_new_hooks(), len(hooks(1)["UserPromptSubmit"])), (True, 1))
edit(A[1] / "settings.json", lambda data: (data["hooks"].pop("UserPromptSubmit"), data.update(statusLine={"command": "my-own"})))
eq("… but not with a status bar of the user's own", (tool.add_new_hooks(), "UserPromptSubmit" in hooks(1)), (False, False))
said(tool.cmd_setup)
text = said(tool.cmd_doctor)
check("doctor", all(part in text for part in ("no API key", "paid extra usage is off", "All good" if os.path.exists(tool.CLAUDE) else "fix")), text)
edit(config(3), lambda data: data["oauthAccount"].update(emailAddress="two@example.com"))
text = said(tool.cmd_doctor)
check("… finds two accounts with the same login", "same Claude login as acct2" in text, text)
(A[3] / "settings.json").write_text("{broken")
text = said(tool.cmd_setup)
check("a settings file that can't be read is left alone", "not valid JSON" in text and (A[3] / "settings.json").read_text() == "{broken", text)
real_open = win.patiently


def in_use(action, seconds=3):
    raise PermissionError(13, "another program uses it")


edit(A[1] / "settings.json", lambda data: data.pop("statusLine"))
before = (A[1] / "settings.json").read_text()
win.patiently = in_use
text = said(lambda: tool.install_hooks(str(A[1])))
win.patiently = real_open
check("a settings file that another program holds is not taken for an empty one", "could not be changed" in text and (A[1] / "settings.json").read_text() == before, text)
broken = T / "broken.exe"
broken.write_bytes(b"")
tool.CLAUDE, good = str(broken), tool.CLAUDE
text = said(tool.cmd_doctor)
tool.CLAUDE = good
check("doctor: Claude can't be started", "Claude Code does not start" in text, text)
said(tool.cmd_uninstall)
settings = json.loads((A[1] / "settings.json").read_text())
eq("uninstall removes the hooks and the status bar, but not your own", ("statusLine" in settings, settings["hooks"]), (False, {"PreToolUse": [own]}))
eq("… and the command", list((HOME / ".local/bin").iterdir()), [])

section("Words before the command")


def chosen(*words):
    tool.Chosen.group = tool.Chosen.start_option = tool.Chosen.start_arg = tool.Chosen.start_account = ""
    tool.Chosen.accounts, tool.Chosen.manual = [], False
    os.environ.pop("CLAUDEFULLPOOL_ONLY", None)
    got = []
    real, tool.run = tool.run, lambda rest: got.append(rest) or 0
    os.environ["POOL_NO_UPDATE"] = "1"
    try:
        text = said(tool.main, list(words))
    finally:
        tool.run = real
    return got[0] if got else text.strip().splitlines()[-1], tool.Chosen.accounts, tool.Chosen.manual, tool.Chosen.start_account


eq("1,2 manual", chosen("1,2", "manual", "hi"), (["hi"], ["acct1", "acct2"], True, ""))
eq("manual 1", chosen("manual", "1"), ([], ["acct1"], True, ""))
eq("fix 3 resume <id>", chosen("fix", "3", "resume", "abc"), (["--resume", "abc"], [], False, "acct3"))
eq("1,2 startwith 2 resume", chosen("1,2", "startwith", "2", "resume"), (["--resume"], ["acct1", "acct2"], False, "acct2"))
eq("1,2 resume startwith 2", chosen("1,2", "resume", "startwith", "2"), (["--resume"], ["acct1", "acct2"], False, "acct2"))
eq("resume with an ID and flags", chosen("resume", "1,2", "startwith", "2", "abc", "--model", "sonnet"),
   (["--resume", "abc", "--model", "sonnet"], ["acct1", "acct2"], False, "acct2"))
for words, rest in ((("1,2", "startwith", "2", "resume", "setlimitquota"), ["--resume"]), (("setlimitquota", "1,2", "startwith", "2", "resume"), ["--resume"]),
                    (("resume", "1,2", "setlimitquota", "startwith", "2", "abc"), ["--resume", "abc"]), (("1,2", "startwith", "2", "continue", "setlimitquota"), ["--continue"])):
    tool.Chosen.limits_menu = False
    eq(" ".join(words), (chosen(*words), tool.Chosen.limits_menu), ((rest, ["acct1", "acct2"], False, "acct2"), True))
tool.Chosen.limits_menu = False
eq("leave the prompt after the ID alone", chosen("resume", "abc", "startwith", "2"), (["--resume", "abc", "startwith", "2"], [], False, ""))
eq("startwith keeps manual", chosen("manual", "startwith", "2", "continue"), (["--continue"], [], True, "acct2"))
eq("resume hint with startwith", tool.resume_hint(SID), f"claudefullpool startwith 2 manual resume {SID}")
eq("resume 1,2", chosen("resume", "1,2"), (["--resume"], ["acct1", "acct2"], False, ""))
eq("continue", chosen("continue"), (["--continue"], [], False, ""))
eq("a sentence is a message", chosen("fix the login page"), (["fix the login page"], [], False, ""))
check("an unknown account: says how to log it in", "claudefullpool login 9" in chosen("1,9")[0])
check("fix outside the group is refused", "acct3 is not one of the accounts 1,2" in chosen("1,2", "fix", "3")[0])
chosen("2,3", "fix", "3", "manual")
eq("'continue later' keeps the group and the mode", tool.resume_hint(SID), f"claudefullpool 2,3 fix 3 manual resume {SID}")

print(f"\n{passed} passed, {failed} failed")
shutil.rmtree(T, True)
sys.exit(failed > 0)
