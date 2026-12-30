"""What both tools have to do, played with the real programs. Started by run.sh.

    scenarios.py claude              the names of the scenarios for claudefullpool
    scenarios.py claude standby      play one

RUNSHELL, RUNSTEPS and RUNAGENT in a message tell the stand-in for the server what to answer (see stand_in_*.py).
"""
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from bench import Claude, Codex, soon

SCENARIOS = {"claude": {}, "codex": {}}


def scenario(accounts=2, only=("claude", "codex")):
    def add(play):
        for tool in [only] if isinstance(only, str) else only:
            SCENARIOS[tool][play.__name__] = (accounts, play)
        return play
    return add


# ============================== both tools ==============================

@scenario(accounts=0)
def command_help(pc):
    text = pc.run("help")
    pc.check("help works before login", "in yolo mode" in text, text)
    pc.check("all help spellings match", pc.run("-h") == pc.run("--help") == text)
    common = ("1,4", "startwith 4", "auto", "manual", "fix 4", "resume", "resume ID", "continue",
              "1,4 startwith 4 resume", "1,4 resume startwith 4", "1,4 startwith 4 continue",
              "1,2 startwith 1 setlimitquota", "setlimitquota", "setlimitquota list", "setlimitquota 1 5 6", "setlimitquota reset",
              "login", "login 1", "accounts", "accounts list", "move 3 up", "move 3 down", "move 3 1",
              "logout", "logout 2", "logout 2 --yes", "status", "switch", "switch 2", "switch SESSION",
              "switch 2 SESSION", "log", "log 50", "update", "doctor", "uninstall", "help", "version",
              "lock", "lock status", "unlock", "unlock --recover", "unlock --owner", "passwd",
              "recovery regenerate", "resetfactory")
    claude = ("add work [FOLDER]", "reset 1", "reset all", "setup", "login 1 --email EMAIL")
    codex = ("resume --last", "resume --all", "login --device-auth", "login 1 --device-auth", "login 1 status")
    commands = {line.strip().split("  ", 1)[0] for line in text.splitlines()}
    expected = common + (claude if pc.program == "claude" else codex)
    missing = [args for args in expected if f"{pc.tool} {args}" not in commands]
    pc.check("help lists the pool commands and both resume orders", not missing, missing)
    other = codex if pc.program == "claude" else ("reset all", "add work [FOLDER]")
    pc.check("only shows options for this tool", not any(f"{pc.tool} {args}" in commands for args in other))
    pc.check("explains waiting and native options", "first reset" in text and f"{pc.program} --help" in text)


def prepared_lock(pc):
    folder = pc.home / ".ai-cli-pool"
    folder.mkdir()
    test_hash = hashlib.pbkdf2_hmac("sha256", b"temporary-test-password", bytes.fromhex("1" * 32), 600_000).hex()
    state = dict(version=1, owner="tester", owner_recovery=False, locked=False, failures=0, until=0,
                 salt="1" * 32, password=test_hash, recovery="3" * 64, generation="4" * 32)
    (folder / "security.json").write_text(json.dumps(state))


@scenario()
def manual_lock(pc):
    """Use a prepared lock in a throwaway home. Never ask for a real OS password."""
    prepared_lock(pc)
    window = pc.open()
    window.type("first")
    pc.check("chat is usable before first lock", window.see("ANSWER-FROM-acct-1"))
    menu = pc.window("accounts")
    pc.check("account menu is open", menu.see("move up"))
    pc.check("manual lock succeeds", "pools locked" in pc.run("lock"))
    menu.key("down")
    pc.check("old menu cannot edit accounts after lock", menu.ended() and "is locked" in menu.printed())
    pc.check("active pool session closes", soon(lambda: not window.wait(0.2), 20, window))
    pc.check("next start and account details are blocked", all("is locked" in pc.run(*args)
             for args in [(), ("1,2", "resume", "startwith", "2"), ("accounts", "list"), ("status",), ("switch",)]))
    pc.check("help works while locked", "unlock --recover" in pc.run("help"))
    if pc.program == "claude":
        with (pc.files / "accounts.conf").open("a") as file:
            file.write("help ~/.claude-account3\n")
        pc.check("an account named help cannot turn help into status", "unlock --recover" in pc.run("help", "status"))
    unlock = pc.window("unlock")
    pc.check("hidden password prompt", unlock.see("Pool password:"))
    unlock.send(b"temporary-test-password")
    unlock.key("enter")
    pc.check("unlocks without echoing the password", unlock.ended() and "pools unlocked" in unlock.printed()
             and "temporary-test-password" not in unlock.printed())
    pc.check("access restored", "user1@example.com" in pc.run("accounts", "list"))


@scenario()
def lock_during_standby(pc):
    prepared_lock(pc)
    for n in (1, 2):
        pc.used_up(n, reset=1200)
    window = pc.window()
    pc.check("waiting for quota", window.see("Standing by until"))
    pc.check("manual lock succeeds", "pools locked" in pc.run("lock"))
    pc.check("standby stops on lock", soon(lambda: not window.wait(0.2), 20, window))
    pc.check("no chat started", "START " not in pc.log())


@scenario()
def yolo_and_switch(pc):
    window = pc.open()
    pc.check("starts on the account with the most quota", pc.starts_on(1, window))
    outside = pc.root / "outside-the-project"
    window.type(f"RUNSHELL: echo yes > '{outside.as_posix()}'")
    pc.check("answers", window.see("ANSWER-FROM-acct-1"))
    pc.check("yolo: a command outside the project ran without a question", outside.exists())
    pc.quota(1, used=100)
    window.type("second message")
    pc.check("at the limit it continues on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("acct2 sees the whole conversation",
             all(text in pc.last_request() for text in ("second message", "ANSWER-FROM-acct-1")))
    status = pc.run("status")
    pc.check("status: this window is on acct2", "on acct2 (auto)" in status, status)
    pc.check("status: acct1 is used up", re.search(r"acct1 +0% .*used up until", status), status)


@scenario()
def limit_in_the_middle_of_work(pc):
    window = pc.open()
    window.type("RUNSHELL: sleep 3; echo RESULT-OF-THE-TOOL")
    soon(lambda: pc.requests(1, "tool") == 1, 20, window)
    pc.quota(1, used=100)
    pc.check("continues on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("with what the tool had found, and why it was cut off",
             all(text in pc.last_request() for text in ("RESULT-OF-THE-TOOL", "The last turn was cut off")))
    pc.check("acct1 hit its limit once", pc.requests(1, "limit") == 1, pc.requests(1, "limit"))


@scenario()
def standby(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    pc.used_up(2, reset=22)
    reset = time.time() + 21
    pc.quota(1, used=100, reset=9000)
    window.type("work on it")
    pc.check("all used up: stands by", window.see("All accounts are used up. Standing by until"))
    status = pc.run("status")
    pc.check("status shows it", "standing by for quota" in status, status)
    pc.check("continues by itself on the account that resets first", window.see("ANSWER-FROM-acct-2", seconds=50))
    pc.check("and not too early", time.time() >= reset)


@scenario()
def only_1(pc):
    pc.quota(1, used=20, reset=17)
    pc.quota(2, used=0)
    window = pc.open("1")
    pc.check("starts on acct1 although acct2 has more left", pc.starts_on(1, window))
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.quota(1, used=100)
    window.type("second")
    pc.check("waits for acct1", window.see("acct1 is used up. Standing by until"))
    pc.check("continues on acct1", soon(lambda: pc.requests(1) == 2, 40, window))
    pc.check("acct2 was never used", pc.requests(2) == 0)


@scenario(accounts=3)
def only_1_2(pc):
    pc.quota(2, used=60, reset=25)
    pc.quota(3, used=0)
    window = pc.open("1,2")
    pc.quota(1, used=100, reset=9000)
    window.type("first")
    pc.check("moves to acct2, not to acct3, which has more left", window.see("ANSWER-FROM-acct-2"))
    window.wait(2)
    pc.quota(2, used=100)
    window.type("second")
    pc.check("both used up: waits", window.see("Standing by until"))
    pc.check("continues on acct2", soon(lambda: pc.requests(2) == 2, 45, window))
    pc.check("acct3 was never used", pc.requests(3) == 0)


@scenario(accounts=3)
def startwith_errors(pc):
    for args in (("startwith",), ("startwith", "0"), ("startwith", "1,2"), ("startwith", "resume"),
                 ("resume", "startwith"), ("resume", "startwith", "0")):
        said = pc.run(*args)
        pc.check(f"{' '.join(args)} needs a single account", f"{pc.tool} 1,4 startwith 4" in said, said)
    for args in (("1,3", "startwith", "2"), ("startwith", "2", "resume", "1,3"), ("1,3", "resume", "startwith", "2")):
        said = pc.run(*args)
        pc.check("the starting account must be in the group", "acct2 is not one of the accounts 1,3" in said, said)
    said = pc.run("startwith", "9")
    pc.check("unknown starting account", f"{pc.tool} login 9" in said, said)
    said = pc.run("fix", "1", "startwith", "2")
    pc.check("conflicting starting accounts are refused", "only once" in said, said)
    said = pc.run("startwith", "1", "resume", "startwith", "2")
    pc.check("cannot choose twice across resume", "only once" in said, said)


@scenario(accounts=4)
def startwith_resume(pc):
    def resume_on_four(*args):
        window = pc.window("1,4", *args)
        pc.check(f"{' '.join(args)} opens the list", window.see("enter to resume", "Number to open"))
        if pc.program == "claude":
            window.key("enter")
        else:
            window.type("1")
        pc.check("opens the saved conversation on acct4", window.see(*pc.ready) and pc.starts_on(4, window))
        return window

    window = pc.open("1", "remember this conversation")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    again = pc.leave(window)
    pc.quota(2, used=0)
    window = resume_on_four("startwith", "4", "resume")
    window.type("carry on")
    pc.check("acct4 answers with the earlier conversation", window.see("ANSWER-FROM-acct-4")
             and "remember this conversation" in pc.last_request())
    window.wait(1)
    hint = pc.leave(window)
    pc.check("the hint keeps the group and starting account", hint == ["1,4", "startwith", "4", *again[1:]], hint)
    window = resume_on_four("resume", "startwith", "4")
    pc.check("both orders resume the same chat", window.see("ANSWER-FROM-acct-4"))
    pc.quota(4, used=100)
    window.type("finish this")
    pc.check("at the limit acct1 takes over", soon(lambda: pc.requests(1) == 2, 30, window))
    pc.check("the conversation stays intact", all(text in pc.last_request() for text in ("ANSWER-FROM-acct-4", "finish this")))
    pc.check("no other account was used", pc.requests(2) == pc.requests(3) == 0)
    window.wait(1)
    pc.check("both orders give the same resume command", pc.leave(window) == hint)


@scenario()
def startwith_early_switch(pc):
    pc.quota(2, used=96)
    window = pc.open("startwith", "2")
    window.type("first")
    pc.check("starts on the requested account even with little quota", window.see("ANSWER-FROM-acct-2"))
    window.wait(4)
    window.type("second")
    pc.check("startwith keeps the usual early switch", window.see("ANSWER-FROM-acct-1"))


@scenario()
def startwith_used_up(pc):
    pc.used_up(2, reset=9000)
    window = pc.open("startwith", "2")
    pc.check("when the requested account is already used up, starts on acct1", pc.starts_on(1, window))


@scenario()
def manual_switch(pc):
    window = pc.open("manual")
    pc.quota(1, used=100)
    window.type("do it")
    pc.check("asks", window.see("acct1 is used up. What do you want to do?"))
    window.wait(1)
    pc.check("offers three choices", all(f"{n}. {word}" in window.shown() for n, word in ((1, "Switch"), (2, "Wait"), (3, "Stop"))))
    pc.check("does nothing before the answer", pc.requests(2) == 0)
    pc.choose(window, 1)
    pc.check("Switch: continues on acct2", window.see("ANSWER-FROM-acct-2"))
    status = pc.run("status")
    pc.check("stays in manual mode", "on acct2 (manual)" in status, status)


@scenario()
def manual_wait(pc):
    pc.quota(1, used=10, reset=18)
    window = pc.open("1,2", "manual")
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.quota(1, used=100)
    window.type("second")
    window.see("What do you want to do?")
    pc.choose(window, 2)
    pc.check("Wait: stands by for acct1", window.see("acct1 is used up. Standing by until"))
    pc.check("continues on acct1", soon(lambda: pc.requests(1) == 2, 45, window))
    pc.check("acct2 was not used", pc.requests(2) == 0)


@scenario()
def manual_stop(pc):
    window = pc.open("manual", "1,2")
    pc.quota(1, used=100)
    window.type("do it")
    window.see("What do you want to do?")
    pc.choose(window, 3)
    window.wait(4)
    pc.check("Stop: nothing is sent", pc.requests(1) + pc.requests(2) == 0)
    pc.quota(1, used=0)
    if window.code is None:                     # Codex stays open, Claude has ended
        again = pc.leave(window)
    else:
        again = re.search(rf"again:\s+{pc.tool} (.+)", window.printed())[1].split()
    pc.check("says how to go on later", again[:3] == ["1,2", "manual", "resume"], again)
    window = pc.open(*again)
    pc.check("that opens the conversation again", window.see("do it"))
    window.type("go on")
    pc.check("and it goes on", window.see("ANSWER-FROM-acct-"))


@scenario(accounts=3)
def switch_command(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    said = pc.run("switch", "3")
    pc.check("switch 3", "from acct1 to acct3" in said, said)
    pc.check("the window is on acct3", soon(lambda: "on acct3 (auto)" in pc.run("status"), 20, window))
    window.see(*pc.ready)
    window.wait(3)
    window.type("second")
    pc.check("the next message uses acct3", window.see("ANSWER-FROM-acct-3"))
    said = pc.run("switch", "3")
    pc.check("switch to the same account says so", "already uses acct3" in said, said)
    said = pc.run("switch", "7")
    pc.check("an unknown account: says how to log in", f"{pc.tool} login 7" in said, said)
    said = pc.run("switch")
    pc.check("switch without a number takes another account", re.search("from acct3 to acct[12]", said), said)


@scenario(accounts=3)
def switch_while_standing_by(pc):
    window = pc.open("1,2")
    pc.used_up(2, reset=9000)
    pc.quota(1, used=100, reset=9000)
    window.type("work")
    pc.check("stands by", window.see("Standing by until"))
    said = pc.run("switch")
    pc.check("switch: no other account in this group", "No other account" in said, said)
    said = pc.run("switch", "3")
    pc.check("switch 3", "from acct1 to acct3" in said, said)
    pc.check("the work continues on acct3", window.see("ANSWER-FROM-acct-3"))


@scenario()
def switch_while_it_works(pc):
    window = pc.open()
    pc.quota(1, delay=5)
    window.type("long work")
    # The input box can appear while Codex is still opening the conversation.
    pc.check("work reached the server before switching", soon(
        lambda: (pc.server / "last-request.json").exists() and "long work" in pc.last_request(), 20, window))
    said = pc.run("switch", "2")
    pc.check("switch 2", "from acct1 to acct2" in said, said)
    pc.check("the work goes on by itself", window.see("ANSWER-FROM-acct-"))
    window.wait(3)
    before = pc.requests(2)
    window.type("next")
    pc.check("the next message uses acct2", soon(lambda: pc.requests(2) == before + 1, 20, window))


@scenario()
def switch_after_esc(pc):
    window = pc.open()
    pc.quota(1, delay=8)
    window.type("do not do this")
    window.see("esc to interrupt")
    window.wait(0.5)
    window.key("esc")
    pc.check("Esc stops it", soon(lambda: "esc to interrupt" not in window.shown(), 5, window))
    window.wait(1)
    pc.run("switch", "2")
    pc.check("switch 2", soon(lambda: "on acct2 (auto)" in pc.run("status"), 20, window))
    window.wait(9)
    pc.check("a message that was taken back is not sent again", pc.requests(2) == 0)


@scenario()
def early_switch(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.quota(1, used=96)
    window.type("second")
    soon(lambda: pc.requests(1) == 2, 20, window)
    window.type("MESSAGE-THREE", enter=False)
    window.wait(4)
    pc.check("at 96% nothing disturbs the user, who is typing", "MESSAGE-THREE" in window.shown())
    window.key("enter")
    pc.check("the next message goes to acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("once, and with the whole conversation", pc.last_request().count("MESSAGE-THREE") == 1 and "second" in pc.last_request())
    pc.check("acct1 did not get it", pc.requests(1) == 2 and pc.requests(1, "limit") == 0)
    status = pc.run("status")
    pc.check("status: this window is on acct2", "on acct2 (auto)" in status, status)


@scenario()
def early_switch_with_a_waiting_message(pc):
    """At 96% the user has sent the next message before the answer was there."""
    window = pc.open()
    pc.quota(1, used=96, delay=4)
    window.type("first")
    window.wait(1)
    window.type("second")
    pc.check("both messages get an answer", soon(lambda: pc.requests(1) + pc.requests(2) == 2, 40, window))
    window.wait(2)
    window.type("third")
    pc.check("the next one is answered on acct2", window.see("ANSWER-FROM-acct-2"))
    window.wait(3)
    pc.check("nothing is sent twice", pc.requests(1) + pc.requests(2) == 3)


@scenario()
def limit_right_after_an_answer(pc):
    window = pc.open()
    pc.quota(1, used=96, slow_usage=2)
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    pc.quota(1, used=100)
    window.type("second")
    pc.check("it continues on acct2", window.see("ANSWER-FROM-acct-2"))
    window.wait(3)
    pc.check("once", pc.requests(2) == 1, pc.requests(2))


@scenario()
def start_when_used_up(pc):
    pc.used_up(1, reset=10)
    pc.used_up(2, reset=9000)
    window = pc.window()
    pc.check("stands by", window.see("All accounts are used up. Standing by until"))
    window.wait(1.5)
    pc.check("with a countdown", "to go" in window.shown())
    pc.check("starts by itself", window.see(*pc.ready, seconds=40))
    window.type("hello")
    pc.check("on acct1", window.see("ANSWER-FROM-acct-1"))


@scenario()
def weekly_limit(pc):
    pc.quota(1, used=30, week=60)
    pc.quota(2, used=50)
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    three_days = 3 * 86400
    pc.quota(1, week=100, week_reset=three_days)
    window.type("second")
    pc.check("continues on acct2", window.see("ANSWER-FROM-acct-2"))
    status, day = pc.run("status"), time.strftime("%a", time.localtime(time.time() + three_days))
    pc.check(f"acct1 is used up until {day}, not until the 5-hour reset", re.search(f"acct1 .*used up until {day}", status), status)


@scenario()
def resume_and_continue(pc):
    window = pc.open("remember me")
    pc.check("a first message is sent at start", window.see("ANSWER-FROM-acct-1"))
    window.wait(1)
    again = pc.leave(window)
    pc.check("says how to open the conversation again", again[:1] == ["resume"], again)
    elsewhere = pc.home / "elsewhere"
    elsewhere.mkdir()
    window = pc.open("2", *again, folder=elsewhere)
    pc.check("resume <id> works from another folder", window.see("remember me"))
    outside = pc.root / "outside-the-project"
    window.type(f"RUNSHELL: echo yes > '{outside.as_posix()}'")
    pc.check("on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("in yolo mode", outside.exists())
    window.wait(1)
    pc.check("the hint keeps the account", pc.leave(window) == ["2", *again])
    window = pc.open("continue")
    pc.check("continue opens the last conversation", window.see("remember me"))
    pc.leave(window)
    window = pc.window("resume")
    pc.check("resume shows a list", window.see("Resume session", "Number to open"))


@scenario()
def own_options(pc):
    window = pc.open("--model", pc.small_model)
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    pc.check("an option for the program is passed on", json.loads(pc.last_request())["model"] == pc.small_model)
    pc.quota(1, used=100)
    window.type("second")
    window.see("ANSWER-FROM-acct-2")
    pc.check("and kept after a switch", json.loads(pc.last_request())["model"] == pc.small_model)


@scenario()
def plan_mode(pc):
    """After a switch, the program must not do more than the user allowed."""
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.plan_mode(window)
    pc.check("plan mode is on", soon(lambda: pc.in_plan_mode(window), 10, window))
    pc.quota(1, used=100)
    window.type("make a plan")
    pc.check("continues on acct2", window.see("ANSWER-FROM-acct-2"))
    window.wait(1)
    pc.check("still in plan mode", pc.in_plan_mode(window))


@scenario()
def effort(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    before = pc.effort()
    pc.choose_effort(window)
    window.wait(1.5)
    window.type("second")
    soon(lambda: pc.requests(1) == 2, 20, window)
    window.wait(1)
    chosen = pc.effort()
    pc.check("another effort is chosen", chosen != before, (before, chosen))
    pc.quota(1, used=100)
    window.type("third")
    pc.check("continues on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("with that effort", pc.effort() == chosen, pc.effort())


@scenario(accounts=3, only="claude")
def no_question_about_the_other_account(pc):
    """Claude Code asks "This session belongs to another account". An automatic switch would wait there for hours."""
    pc.quota(3, used=70)
    window = pc.open()
    window.type("first message")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    again = pc.leave(window)
    conversations = list(pc.home.glob(".claude/projects/*/*.jsonl"))
    plain = pc.terminal([pc.program_file, "--resume", conversations[0].stem], {**pc.env, "CLAUDE_CONFIG_DIR": str(pc.folder(2))})
    pc.check("Claude alone does ask (if not, this test shows nothing)", plain.see("belongs to another account", seconds=15))
    plain.key("esc")
    plain.ended()

    window = pc.open(*again)
    for old, new in ((1, 2), (2, 3)):
        pc.quota(old, used=100)
        window.type(f"message at the limit of acct{old}")
        pc.check(f"goes on with acct{new} by itself", window.see(f"ANSWER-FROM-acct-{new}", seconds=15))
        window.wait(1)
        before = pc.requests(new)
        window.type("one more message")
        pc.check("… and answers the next message too", soon(lambda: pc.requests(new) > before, 10, window))
        window.wait(1)
    pc.check("it is still the same conversation, not a copy for each account",
             list(pc.home.glob(".claude/projects/*/*.jsonl")) == conversations)


@scenario(accounts=0)
def only_account_2(pc):
    pc.login(2)
    pc.setup()
    window = pc.open()
    window.type("hello")
    pc.check("works when only account 2 is logged in", window.see("ANSWER-FROM-acct-2"))
    for n in "1", "5":
        said = pc.run(n)
        pc.check(f"{n}: says how to log in", f"{pc.tool} login {n}" in said, said)


@scenario(accounts=0)
def login(pc):
    pc.pretend_browser()
    said = pc.run()
    pc.check("a new PC: says what to do first", f"{pc.tool} login 1" in said, said)
    if pc.tool == "codexfullpool":
        pc.setup()

    def log_in(number, who):
        pc.env["FAKE_LOGIN"] = str(who)
        window = pc.window("login", str(number)) if number else pc.window("login")
        window.ended(40)
        return window.printed()

    said = log_in(None, 1)
    pc.check("login with no number starts at 1", "acct1 is logged in as user1@example.com" in said and "acct1 is ready" in said, said)
    window = pc.window()
    if pc.tool == "claudefullpool":
        pc.check("Claude asks once if the folder is trusted", window.see("Trust this folder"))
        window.wait(1)
        window.key("down")
        window.key("enter")
    pc.check("no other question before the chat", window.see(*pc.ready))
    window.type("hello")
    pc.check("it answers", window.see("ANSWER-FROM-acct-1"))
    window.wait(1)
    again = pc.leave(window)
    said = log_in(2, 1)
    pc.check("the same login twice: warns", "acct1 has the same login" in said, said)
    said = log_in(2, 2)
    pc.check("a new login replaces it", "the new login replaces it" in said and "logged in as user2@example.com" in said, said)
    said = log_in(3, "cancel")
    pc.check("a login that is not finished: says so", "did not finish" in said, said)
    said = pc.run("login")
    pc.check("a browser login needs a terminal", "terminal" in said, said)
    window = pc.open(*again)
    pc.quota(1, used=100)
    window.type("go on")
    pc.check("at a limit the new account goes on, without any question", window.see("ANSWER-FROM-acct-2"))


@scenario(accounts=3)
def accounts(pc):
    def order(*expected):
        listing = pc.run("accounts", "list")
        seen = re.findall(r"acct(\d+) +user(\d+)@example.com", listing)
        pc.check(f"numbers now belong to {expected}", seen == [(str(i), str(n)) for i, n in enumerate(expected, 1)], listing)

    order(1, 2, 3)
    window = pc.window("accounts")
    pc.check("the menu shows the logins", window.see("user3@example.com"))
    window.key("down")
    window.send(b"u")
    pc.check("a move shows the new numbers before saving", window.see("Preview only"))
    window.send(b"q")
    pc.check("q discards the change", window.ended())
    order(1, 2, 3)
    window = pc.window("accounts")
    window.see("user3@example.com")
    window.send(b"d")
    window.see("Preview only")
    window.key("enter")
    pc.check("Enter saves the change", window.ended())
    order(2, 1, 3)
    pc.run("move", "3", "1")
    order(3, 2, 1)
    window = pc.open("1")
    window.type("hello")
    pc.check("the displayed number starts the right account", window.see("ANSWER-FROM-acct-3"))
    for args in [("move", "2", "up"), ("logout", "1", "--yes")]:
        said = pc.run(*args)
        pc.check("no renumbering or logout while running", "Close your" in said, said)
    pc.leave(window)
    pc.run("move", "2", "up")
    order(2, 3, 1)
    pc.run("move", "2", "down")
    order(2, 1, 3)
    window = pc.window("logout")
    window.see("user2@example.com")
    window.key("down")
    window.key("enter")
    pc.check("warns about the plain command after its account moved", window.see("also signs out plain"))
    window.key("enter")
    pc.check("Enter cancels logout by default", window.ended())
    order(2, 1, 3)
    said = pc.run("logout", "2")
    pc.check("no logout from a script without explicit confirmation", "--yes" in said, said)
    window = pc.window("logout", "2")
    pc.check("confirms the right login", window.see("Log out this account?") and "user1@example.com" in window.shown())
    window.type("y")
    pc.check("native logout succeeds", window.ended(40) and "Logged out acct2" in window.printed(), window.printed())
    order(2, 3)
    pc.check("the numbered profiles and saved settings stay in place", all(pc.folder(n).is_dir() for n in (1, 2, 3)))
    pc.check("signed-out profile is hidden from status", "acct3" not in pc.run("status"))
    pc.pretend_browser()
    pc.env["FAKE_LOGIN"] = "1"
    add = pc.window("login")
    pc.check("login reuses the free profile with its new number", add.ended(40) and "acct3 is logged in as user1@example.com" in add.printed(), add.printed())
    order(2, 3, 1)


@scenario(only="codex")
def startup_login_again(pc):
    pc.pretend_browser()
    pc.env["FAKE_LOGIN"] = "3"
    pc.break_login(2)
    pc.quota(3, used=33)
    window = pc.window("2", "first message")
    pc.check("asks about the rejected login before opening Codex", window.see("[r] Log in again")
             and "user2@example.com" in window.shown() and not pc.starts_on(2, window))
    window.type("r")
    pc.check("rechecks account 2 and keeps the original message", window.see("ANSWER-FROM-acct-3")
             and pc.starts_on(2, window) and "first message" in pc.last_request())
    pc.check("the other profile is untouched", "user1@example.com" in pc.run("accounts", "list"))


@scenario(only="codex")
def startup_logout(pc):
    pc.run("move", "1", "down")
    pc.break_login(1)
    for confirm in (False, True):
        window = pc.window("2")
        pc.check("offers logout for the moved profile", window.see("[l] Log out") and "acct2" in window.shown())
        window.type("l")
        pc.check("warns before signing out plain Codex", window.see("Log out this account?")
                 and "also signs out plain codex" in window.shown())
        if confirm:
            window.type("y")
        else:
            window.key("enter")
        pc.check("stops without starting on a different account", window.ended() and "START " not in pc.log())
        listing = pc.run("accounts", "list")
        pc.check("only y removes the login", ("user1@example.com" in listing) != confirm
                 and "user2@example.com" in listing and ("acct2" in listing) != confirm, listing)


@scenario(only="codex")
def startup_skip(pc):
    pc.break_login(1)
    window = pc.window("startwith", "1")
    pc.check("a rejected preference can be skipped", window.see("[s] Skip this time"))
    window.type("s")
    pc.check("starts with a usable account", window.see(*pc.ready) and pc.starts_on(2, window))
    pc.leave(window)
    said = pc.run("fix", "1")
    pc.check("fix without a terminal stops with both repair commands", "codexfullpool login 1" in said
             and "codexfullpool logout 1" in said and "Starting" not in said and "Traceback" not in said, said)
    pc.check("skipping preserves the login", "user1@example.com" in pc.run("accounts", "list"))


@scenario(only="codex")
def startup_quota_outage(pc):
    pc.quota(1, down=True)
    window = pc.open("1")
    pc.check("a quota outage alone keeps the login", pc.starts_on(1, window) and "Log in again" not in window.printed())
    pc.check("healthy logins are not forcibly refreshed", not pc.requests(1, "renewal"))


@scenario()
def login_refused(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1.2)
    pc.break_login(1)
    window.type("second")
    pc.check("a login that no longer works: continues on acct2", window.see("ANSWER-FROM-acct-2", seconds=60))
    pc.check("says why", "acct1 is logged out" in window.printed())
    status = pc.run("status")
    pc.check("status says how to repair it", re.search(f"acct1 .*{pc.tool} login 1", status), status)


@scenario()
def login_refused_without_another_account(pc):
    pc.pretend_browser()
    window = pc.open("1")
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1.2)
    pc.break_login(1)
    window.type("second")
    pc.check("says what to do", window.see(f"{pc.tool} login 1", seconds=60))
    pc.break_login(1, broken=False)
    pc.env["FAKE_LOGIN"] = "1"
    repair = pc.window("login", "1")
    pc.check("login 1 in a second terminal", repair.ended(40) and "acct1 is ready" in repair.printed())
    pc.check("the first one continues by itself", soon(lambda: pc.requests(1) == 2, 40, window))
    pc.check("acct2 was never used", pc.requests(2) == 0)


@scenario()
def login_refused_manual(pc):
    window = pc.open("manual")
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1.2)
    pc.break_login(1)
    window.type("second")
    pc.check("asks", window.see("acct1 is logged out. What do you want to do?", seconds=60))
    pc.choose(window, 1)
    pc.check("Switch: continues on acct2", window.see("ANSWER-FROM-acct-2"))


@scenario()
def close_the_terminal(pc):
    window = pc.open()
    window.type("hello")
    window.see("ANSWER-FROM-acct-")
    children = subprocess.run(["pgrep", "-P", str(window.pid)], capture_output=True, text=True).stdout.split()
    pc.check(f"{pc.program} runs under it", children)
    os.kill(window.pid, signal.SIGHUP)
    pc.check("it ends when the terminal is closed", window.ended())
    time.sleep(2)
    left = [pid for pid in children if Path(f"/proc/{pid}").exists() and ") Z " not in Path(f"/proc/{pid}/stat").read_text()]
    pc.check("and leaves nothing running", not left, left)
    status = pc.run("status")
    pc.check("and nothing in status", "running now" not in status, status)


@scenario(accounts=3)
def three_windows(pc):
    windows = [pc.window() for _ in range(3)]
    pc.check("three windows open at once", all(window.see(*pc.ready, seconds=45) for window in windows))
    pc.quota(1, used=100)
    for window in windows:
        window.type("work")
    pc.check("all get an answer", all(window.see("ANSWER-FROM-acct-", seconds=45) for window in windows))
    pc.check("none from the used up account", pc.requests(1) == 0)


# ============================== quota limits: setlimitquota ==============================

def program(pc, name, text):
    """A small program for the AI to run. In Python, because Bash and PowerShell start it in the same way."""
    path = pc.home / f"{name}.py"
    path.write_text(f"import time\nlog = open({str(pc.home / name) + '.txt'!r}, 'a', buffering=1)\n{text}\n")
    return f"{Path(sys.executable).as_posix()} {path.as_posix()}"


def steps(pc, number, who="steps"):
    """Work of several steps in one turn. Every step is written down, to see that none is lost or done twice."""
    return f"RUNSTEPS {number}: " + program(pc, who, "time.sleep(0.5)\nprint('done', file=log)")


def steps_done(pc, who="steps"):
    written = pc.home / f"{who}.txt"
    return written.read_text().count("done") if written.exists() else 0


@scenario()
def own_limit_in_the_middle_of_work(pc):
    said = pc.run("setlimitquota", "1", "20", "0")
    pc.check("setlimitquota 1 20 0", "Saved: acct1" in said and "5h 20%" in said, said)
    window = pc.open("1,2", "startwith", "1")
    window.type(steps(pc, 14))
    soon(lambda: steps_done(pc) >= 3, 20, window)
    pc.quota(1, used=79)
    seen = steps_done(pc)
    soon(lambda: steps_done(pc) >= seen + 3, 20, window)
    pc.check("21% left: stays on acct1", not pc.requests(2, "tool"))
    pc.quota(1, used=80)
    pc.check("20% left: the work goes on on acct2", window.see("ANSWER-FROM-acct-2", seconds=40))
    pc.check("every step was done, and none twice", steps_done(pc) == 14, steps_done(pc))
    pc.check("acct1 never came to its real limit", pc.requests(1, "limit") == 0)
    pc.check("the log says why", "acct1 reached the limit you set (5h 20% left)" in pc.log())
    window.wait(2)
    before = pc.requests(1), pc.requests(1, "tool")
    window.type("next")
    pc.check("the next message stays on acct2", soon(lambda: pc.requests(2) == 2, 20, window))
    pc.check("and acct1 rests", (pc.requests(1), pc.requests(1, "tool")) == before)


@scenario()
def own_limit_with_the_next_message(pc):
    window = pc.open("1,2", "startwith", "1")
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.quota(1, used=90)
    window.type("second")
    soon(lambda: pc.requests(1) == 2, 20, window)
    pc.run("setlimitquota", "1", "10%", "0%")
    window.wait(2)
    pc.check("set while the window is open: it disturbs nobody", window.wait(0.1) and not pc.requests(2))
    window.type("MESSAGE-THREE")
    pc.check("the next message goes to acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("once, and with the whole conversation", pc.last_request().count("MESSAGE-THREE") == 1 and "second" in pc.last_request())
    pc.check("acct1 did not get it", pc.requests(1) == 2 and pc.requests(1, "limit") == 0)
    said = pc.run("status")
    pc.check("status shows the limit", re.search(r"acct1 .*at your limit until", said) and "swap at 5h 10% left" in said, said)


@scenario()
def own_weekly_limit(pc):
    pc.run("setlimitquota", "1", "0", "6")
    window = pc.open("1,2", "startwith", "1")
    window.type(steps(pc, 8))
    soon(lambda: steps_done(pc), 20, window)
    pc.quota(1, week=94, week_reset=90000)
    pc.check("6% of the week left: the work goes on on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("every step was done, and none twice", steps_done(pc) == 8, steps_done(pc))
    pc.check("the log says why", "acct1 reached the limit you set (week 6% left)" in pc.log())
    window.wait(1)
    pc.leave(window)
    again = pc.open("1,2", "startwith", "1")
    pc.check("startwith 1: not before its week is over", pc.starts_on(2, again) and "at the limit you set" in again.printed(), again.printed())


@scenario()
def own_limit_everywhere(pc):
    pc.run("setlimitquota", "1", "20", "0")
    pc.run("setlimitquota", "2", "30", "0")
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.quota(1, used=85, reset=9000)
    window.type("second")
    soon(lambda: pc.requests(1) == 2, 20, window)
    window.type("third")
    soon(lambda: pc.requests(2) == 1, 30, window)
    window.wait(1)
    pc.quota(2, used=75, reset=9900)
    window.type(steps(pc, 5))
    pc.check("both at their limits: stands by", window.see("at the limit you set. Standing by until", seconds=40))
    pc.check("and says what to do", window.see("setlimitquota"))
    done = steps_done(pc)
    window.wait(3)
    pc.check("nothing is used in the meantime", steps_done(pc) == done and pc.requests(2, "limit") == 0)
    said = pc.run("setlimitquota", "reset")
    pc.check("setlimitquota reset", "back to 0%" in said, said)
    pc.check("then it goes on by itself, soon", window.see("ANSWER-FROM-acct-2", "ANSWER-FROM-acct-1\n", seconds=45)
             and soon(lambda: steps_done(pc) == 5, 30, window), steps_done(pc))


@scenario()
def own_limit_and_switch(pc):
    window = pc.open("2")                               # so its numbers are known: 50% left
    window.type("hello")
    window.see("ANSWER-FROM-acct-2")
    window.wait(1)
    pc.leave(window)
    pc.run("setlimitquota", "2", "60", "0")
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    said = pc.run("switch")
    pc.check("switch does not choose an account at its limit", "at the limit you set" in said, said)
    said = pc.run("switch", "2")
    pc.check("switch 2 does what the user says", "from acct1 to acct2" in said, said)
    soon(lambda: "on acct2 (auto)" in pc.run("status"), 20, window)
    window.see(*pc.ready)
    window.wait(3)
    window.type(steps(pc, 4))
    pc.check("and it stays there", window.see("ANSWER-FROM-acct-2", seconds=40) and pc.requests(1) == 1)
    window.wait(1)
    pc.quota(2, used=100)
    window.type("next")
    pc.check("until its quota is finished", soon(lambda: pc.requests(1) == 2, 40, window) and pc.requests(2, "limit") == 1)


@scenario()
def own_limit_does_not_count(pc):
    pc.run("setlimitquota", "1", "95", "95")
    for words in (("manual",), ("fix", "1")):
        window = pc.open(*words)
        pc.check(f"{words[0]}: says that it does not count here", "do not count" in window.printed(), window.printed())
        pc.check("… and starts on acct1", pc.starts_on(1, window))
        before = pc.requests(1)
        window.type("hello")
        pc.check("… and stays there", soon(lambda: pc.requests(1) == before + 1, 20, window))
        pc.leave(window)
        said = pc.run(*words, "setlimitquota")
        pc.check(f"{words[0]} setlimitquota: refused, with the reason", "does not go with" in said, said)


@scenario(accounts=3)
def own_limit_menu(pc):
    menu = pc.window("1,2", "startwith", "1", "setlimitquota")
    pc.check("the menu opens before the start", menu.see("Quota limits") and menu.see("save and start"))
    rows = [line.split() for line in menu.shown().splitlines() if "acct" in line]
    pc.check("both accounts, at 0%", [row[-1] for row in rows] == ["user1@example.com", "user2@example.com"]
             and all(row.count("0%") + row.count("0%]") == 2 for row in rows), menu.shown())
    pc.check("at the end: reset", "Reset limits: all accounts back to 0%" in menu.shown())
    menu.type("5", enter=False)
    menu.key("right")
    menu.type("6", enter=False)
    menu.key("down")
    menu.type("12", enter=False)
    pc.check("shows the new numbers", re.search(r"acct1 +5% +6%.*\n.*acct2 +0% +\[ 12%\]", menu.shown()), menu.shown())
    pc.check("nothing is saved yet", "5H 0%    weekly 0%" in pc.run("setlimitquota", "list"))
    menu.key("enter")
    pc.check("Enter: starts", menu.see(*pc.ready))
    pc.check("… on acct1", pc.starts_on(1, menu))
    said = pc.run("setlimitquota", "list")
    pc.check("… and it is saved", re.search(r"acct1 +5H 5% +weekly 6%", said) and re.search(r"acct2 +5H 0% +weekly 12%", said), said)
    pc.leave(menu)

    menu = pc.window("3", "setlimitquota")
    pc.check("opened for acct3: the others with a limit are there too", menu.see("acct3") and "acct1" in menu.shown(), menu.shown())
    for _ in range(3):
        menu.key("down")
    menu.key("enter")
    pc.check("Reset limits: all at 0%", menu.see("All limits are 0% now") and " 5%" not in menu.shown(), menu.shown())
    menu.type("s", enter=False)
    pc.check("s: saves without a start", menu.ended() and not pc.starts_on(3, menu), menu.printed())
    said = pc.run("setlimitquota", "list")
    pc.check("everything is back to 0%", said.count("5H 0%    weekly 0%") == 3, said)

    pc.run("setlimitquota", "2", "7", "8")
    menu = pc.window("setlimitquota")
    menu.see("save and start")
    menu.type("44", enter=False)
    menu.type("q", enter=False)
    pc.check("q: changes and starts nothing", menu.see("Nothing was changed") and menu.ended() and pc.log().count("START ") == 1, menu.printed()[-600:])
    said = pc.run("setlimitquota", "list")
    pc.check("… and the old limits stay", re.search(r"acct2 +5H 7% +weekly 8%", said) and "44%" not in said, said)
    for words in (("resume", "setlimitquota"), ("1,2", "startwith", "1", "continue", "setlimitquota")):
        menu = pc.window(*words)
        pc.check(f"{' '.join(words)}: the menu too", menu.see("save and start"), menu.text())
        menu.type("q", enter=False)
        menu.ended()
    for words, answer in ((("9", "5", "6"), "No login for acct9"), (("1", "5"), "for example:"), (("1", "100", "0"), "for example:")):
        said = pc.run("setlimitquota", *words)
        pc.check(f"setlimitquota {' '.join(words)}: refused", answer in said, said)
    pc.run("move", "3", "1")
    said = pc.run("setlimitquota", "list")
    pc.check("a limit moves with its account", re.search(r"acct3 +5H 7% +weekly 8% +user2@", said), said)


# ============================== running commands go on when the account is changed ==============================

def start_training(pc, window):
    """A long command that writes down again and again that it is alive"""
    command = program(pc, "train", "for epoch in range(1, 900):\n    print('epoch', epoch, flush=True)\n    print(epoch, file=log)\n    time.sleep(0.2)")
    window.type(("RUNBACKGROUND: " if pc.program == "claude" else "RUNSHELL: ") + command)
    pc.check("a long command runs", soon(lambda: trains(pc), 20, window))
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)


def talk(request):
    """The conversation in a request to the AI"""
    request = json.loads(request)
    return request.get("messages") or request.get("input")


def trains(pc):
    """Is it still running, and still the same one? Then new epochs come, and every one is there once."""
    def epochs():
        log = pc.home / "train.txt"
        return [int(line) for line in log.read_text().split()] if log.exists() else []
    before = epochs()
    time.sleep(1)
    now = epochs()
    return len(now) > len(before) and now == list(range(1, len(now) + 1))


@scenario()
def running_command_at_a_limit(pc):
    window = pc.open()
    start_training(pc, window)
    pc.quota(1, used=100)
    window.type("how is it going?")
    pc.check("goes on on acct2", window.see("ANSWER-FROM-acct-2", seconds=40))
    window.wait(2)
    pc.check("the command was not stopped", trains(pc))
    told = pc.last_request()
    pc.check("and the AI knows that it still runs", re.search(r"STILL RUNNING.*process \d+: .*train\.py.*output: .*\.output", told)
             if pc.program == "claude" else "running" in told, "\n".join(str(message)[-1500:] for message in talk(told)[-4:]))


@scenario()
def running_command_at_an_own_limit(pc):
    pc.run("setlimitquota", "1", "20", "0")
    window = pc.open()
    start_training(pc, window)
    pc.quota(1, used=85)
    window.type(steps(pc, 8))
    pc.check("goes on on acct2", window.see("ANSWER-FROM-acct-2", seconds=40))
    pc.check("every step was done, and none twice", steps_done(pc) == 8, steps_done(pc))
    pc.check("the command was not stopped", trains(pc))
    pc.run("switch", "1")
    soon(lambda: "on acct1 (auto)" in pc.run("status"), 20, window)
    window.wait(4)
    pc.check("also not by a second change", trains(pc))


# ============================== only claudefullpool ==============================

@scenario(only="claude")
def early_switch_with_background_work(pc):
    window = pc.open()
    pc.quota(1, used=96)
    window.type("RUNBACKGROUND: sleep 8")
    window.see("ANSWER-FROM-acct-1")
    window.wait(2)
    window.type("second")
    pc.check("something runs in the background: stays on acct1", soon(lambda: pc.requests(1) == 2, 20, window))
    pc.check("so Claude hears when it is finished", soon(lambda: pc.requests(1) == 3, 20, window))
    window.wait(2)
    window.type("third")
    pc.check("after that, the next message goes to acct2", window.see("ANSWER-FROM-acct-2"))


@scenario(only="claude")
def early_switch_with_a_command(pc):
    commands = pc.project / ".claude/commands"
    commands.mkdir(parents=True)
    (commands / "check.md").write_text("Check this: $ARGUMENTS")
    window = pc.open()
    pc.quota(1, used=96)
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    window.type("/check the login page")
    pc.check("a command goes to acct2 too", window.see("ANSWER-FROM-acct-2"))
    pc.check("and works there", "Check this: the login page" in pc.last_request())


@scenario(only="claude")
def trust_while_the_other_account_is_open(pc):
    """acct2 is open in another window and never saw this folder: its question must not stop the switch."""
    other = pc.home / "other-project"
    other.mkdir()
    config = json.loads(pc.config(2).read_text())
    config["projects"] = {pc.key(other): {"hasTrustDialogAccepted": True}}
    pc.config(2).write_text(json.dumps(config))
    second = pc.open("2", folder=other)
    second.type("other work")
    second.see("ANSWER-FROM-acct-2")
    first = pc.open("1,2")
    pc.quota(1, used=100)
    first.type("long work")
    pc.check("continues on acct2", soon(lambda: pc.requests(2) == 2, 40, first, second))
    pc.check("without the question", "Trust this folder" not in first.printed())
    second.type("still there?")
    pc.check("the other window still works", soon(lambda: pc.requests(2) == 3, 20, first, second))
    pc.leave(second)
    config = json.loads(pc.config(2).read_text())
    trusted = [path for path, project in config["projects"].items() if project.get("hasTrustDialogAccepted")]
    pc.check("acct2 trusts both folders", {pc.key(other), pc.key(pc.project)} <= set(trusted) and "oauthAccount" in config, trusted)
    pc.check("no lock is left", not list(pc.folder(2).glob("*.lock")))


@scenario(only="claude")
def home_folder(pc):
    window = pc.window(folder=pc.home)
    pc.check("warns in the home folder", window.see("This is your home folder"))


def training_on_acct2(pc):
    """The command was started on acct1 and went on when the account was changed."""
    window = pc.open("1,2", "startwith", "1")
    start_training(pc, window)
    pc.run("switch", "2")
    pc.check("switched: Claude is told to watch it again", window.see("Your commands are still running"))
    window.see("ANSWER-FROM-acct-2")
    pc.check("it still runs", trains(pc))
    pc.check("nothing ugly is on the screen", "Killed" not in window.printed(), window.printed()[-2000:])
    window.wait(1)
    return window


@scenario(only="claude")
def running_command_and_plan_mode(pc):
    """While a command runs, Claude is closed too hard to save the mode by itself."""
    window = pc.open("1,2", "startwith", "1")
    pc.plan_mode(window)
    start_training(pc, window)
    window.wait(1)
    pc.run("switch", "2")
    window.see("ANSWER-FROM-acct-2")
    window.wait(2)
    pc.check("goes on on acct2 in plan mode", trains(pc) and pc.in_plan_mode(window))
    pc.check("which it knew", "It can't be read" not in window.printed())


def new_mode(pc, window):
    """The user turns on plan mode after the last message. No hook tells it, and Claude must not go on in yolo mode."""
    pc.plan_mode(window)
    window.wait(1)
    pc.run("switch", "2")
    window.see("ANSWER-FROM-acct-2")
    window.wait(2)
    pc.check("goes on on acct2 in plan mode", trains(pc) and pc.in_plan_mode(window))


@scenario(only="claude")
def running_command_and_a_new_mode(pc):
    window = pc.open("1,2", "startwith", "1")
    start_training(pc, window)
    window.wait(1)
    new_mode(pc, window)


@scenario(only="claude")
def running_command_and_a_new_mode_after_esc(pc):
    window = pc.open("1,2", "startwith", "1")
    start_training(pc, window)
    window.type("RUNSHELL: sleep 60")
    window.wait(4)
    window.key("esc")
    window.wait(1)
    new_mode(pc, window)


@scenario(only="claude")
def running_command_goes_on_at_the_end(pc):
    window = training_on_acct2(pc)
    window.type("/exit")
    pc.check("/exit: asks about it", window.see("Stop it now? [y/N]") and "train.py" in window.printed())
    window.key("enter")
    pc.check("Enter: the window closes, the command goes on", window.ended() and trains(pc))
    stop = re.search(r"Stop it with: +([\w -]+\w)", window.printed())
    pc.check("and it says how to stop it", stop, window.printed()[-600:])
    subprocess.run(stop[1], shell=True, env=pc.env)
    pc.check("which works", not trains(pc), stop[1])


@scenario(only="claude")
def running_command_ends_at_the_end(pc):
    window = training_on_acct2(pc)
    window.type("/exit")
    window.see("Stop it now? [y/N]")
    window.type("y")
    pc.check("y: the window closes, the command ends", window.ended() and not trains(pc))


@scenario(only="claude")
def running_command_and_a_closed_terminal(pc):
    window = training_on_acct2(pc)
    window.hang_up()
    pc.check("it ends too, as always with Claude", window.ended() and soon(lambda: not trains(pc), 10))


@scenario(only="claude")
def own_limit_with_a_sub_agent(pc):
    """Closing Claude would stop a sub-agent in the middle of its work, so the change waits for it."""
    pc.run("setlimitquota", "1", "20", "0")
    window = pc.open()
    window.type("RUNTOOL Agent " + json.dumps({"description": "helper", "prompt": steps(pc, 9, "agent"),
                                               "subagent_type": "general-purpose", "run_in_background": True}))
    soon(lambda: steps_done(pc, "agent"), 20, window)
    pc.quota(1, used=85)
    window.type(steps(pc, 16))
    pc.check("goes on on acct2", window.see("ANSWER-FROM-acct-2"))
    pc.check("after the sub-agent has done all of its work", steps_done(pc, "agent") == 9, steps_done(pc, "agent"))
    pc.check("and Claude its own", steps_done(pc) == 16 and 0 < pc.requests(2, "tool") < 12, (steps_done(pc), pc.requests(2, "tool")))


# ============================== only codexfullpool ==============================

@scenario(only="codex")
def message_during_an_early_switch(pc):
    """Changing the account would end the request, so it has to wait for the answer."""
    window = pc.open()
    pc.quota(1, used=96, slow_usage=2)
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    pc.quota(1, delay=5)
    window.type("second")
    pc.check("the message gets its answer on acct1", soon(lambda: pc.requests(1) == 2, 20, window))
    pc.check("then it moves to acct2", soon(lambda: "on acct2 (auto)" in pc.run("status"), 20, window))
    window.wait(3)
    pc.check("nothing is sent twice", pc.requests(2) == 0)


@scenario(only="codex")
def old_conversation(pc):
    """A conversation made with plain codex, not in yolo mode."""
    plain = pc.terminal([pc.program_file, "--no-daemon", "-c", "check_for_update_on_startup=false", "-s", "read-only",
                         "-a", "on-request"], {**pc.env, "CODEX_HOME": str(pc.folder(2))})
    plain.see(*pc.ready, "trust")
    if "trust" in plain.shown().lower():
        plain.key("enter")
        plain.see(*pc.ready)
    plain.type("made with plain codex")
    plain.see("ANSWER-FROM-acct-2")
    plain.close()
    window = pc.window("resume")
    pc.check("the list shows it", window.see("Number to open") and "made with plain codex" in window.text())
    window.type("1")
    pc.check("it opens", window.see("ANSWER-FROM-acct-2") and window.see(*pc.ready))
    for name, first in (("the old conversation", ""), ("a new one in the same window", "/new")):
        if first:
            window.type(first)
            window.wait(2)
        outside = pc.root / f"proof-{len(first)}"
        window.type(f"RUNSHELL: echo yes > '{outside.as_posix()}'")
        pc.check(f"{name} is in yolo mode", soon(outside.exists, 20, window))


@scenario(only="codex")
def renewal(pc):
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    time.sleep(1.2)
    pc.quota(1, refuse_before=int(time.time()))
    window.type("second")
    pc.check("an old login is renewed by itself", soon(lambda: pc.requests(1) == 2, 30, window))
    pc.check("with a new key", pc.requests(1, "renewal") and not pc.requests(1, "renewal-with-a-used-key"))
    pc.check("and the user sees nothing of it", pc.requests(2) == 0 and "logged out" not in window.text())


@scenario(only="codex")
def renewal_in_three_windows(pc):
    windows = [pc.open("1") for _ in range(3)]
    for window in windows:
        window.type("first")
    soon(lambda: pc.requests(1) == 3, 30, *windows)
    time.sleep(1.2)
    pc.quota(1, refuse_before=int(time.time()))
    for window in windows:
        window.type("second", enter=False)
    for window in windows:
        window.key("enter")
    pc.check("three windows need the same new login at once", soon(lambda: pc.requests(1) == 6, 40, *windows))
    pc.check("no key is used twice", not pc.requests(1, "renewal-with-a-used-key"))
    pc.check("nobody is logged out", "LOGIN" not in pc.log())


@scenario(only="codex")
def sub_agent(pc):
    pc.quota(1, used=10, limit_sub_agent=True)
    pc.quota(2, used=50)
    window = pc.open()
    window.type("RUNAGENT please")
    pc.check("a limit in a sub-agent: the conversation finishes on acct2", window.see("ANSWER-FROM-acct-2", seconds=45))
    window.wait(1)
    pc.check("only the conversation of the user is continued", pc.log().count("CONTINUE") == 1 and "ERROR" not in pc.log())


@scenario(only="codex")
def sub_agent_manual(pc):
    pc.quota(1, limit_sub_agent=True)
    window = pc.open("manual")
    window.type("RUNAGENT please")
    pc.check("one question, for the conversation of the user", window.see("What do you want to do?", seconds=45))
    window.wait(1)
    pc.choose(window, 1)
    pc.check("Switch: continues on acct2", window.see("ANSWER-FROM-acct-2"))
    window.wait(1)
    pc.check("no second question", pc.log().count("ASK") == 1 and "ERROR" not in pc.log())


@scenario(only="codex")
def typed_while_standing_by(pc):
    window = pc.open()
    pc.used_up(2, reset=9000)
    pc.quota(1, used=100, reset=15)
    window.type("work")
    window.see("Standing by until")
    window.type("also this")
    pc.check("a message while standing by: goes on standing by", soon(lambda: window.text().count("Standing by until") >= 2, 5, window))
    pc.check("continues", window.see("ANSWER-FROM-acct-1", seconds=40))
    window.wait(4)
    pc.check("only once", pc.requests(1) == 1)


@scenario(only="codex")
def esc_at_the_question(pc):
    window = pc.open("manual")
    pc.quota(1, used=100)
    window.type("do it")
    window.see("What do you want to do?")
    window.key("esc")
    window.wait(3)
    pc.check("Esc: nothing is sent", pc.requests(1) + pc.requests(2) == 0)
    pc.quota(1, used=0)
    window.type("go on")
    pc.check("the user can go on", window.see("ANSWER-FROM-acct-1"))


@scenario(only="codex")
def server_down_while_standing_by(pc):
    window = pc.open()
    pc.used_up(2, reset=9000)
    pc.quota(1, used=100, reset=8)
    window.type("work")
    window.see("Standing by until")
    pc.quota(1, down=True)
    pc.quota(2, down=True)
    window.wait(12)
    pc.check("keeps standing by", pc.requests(1) + pc.requests(2) == 0 and window.code is None)
    pc.quota(1, down=False)
    pc.quota(2, down=False)
    pc.check("continues when the server is back", window.see("ANSWER-FROM-acct-1"))


@scenario(only="codex")
def doctor(pc):
    pc.login(3, who=2)
    said = pc.run("doctor")
    pc.check("Codex confirms yolo mode", "yolo mode: full permission" in said, said)
    pc.check("only one thing is wrong", "1 thing(s) to fix" in said and "Traceback" not in said, said)
    pc.check("finds two accounts with the same login", "the same login as another account" in said, said)


def main(**kinds):
    chosen = SCENARIOS[sys.argv[1]]
    if len(sys.argv) < 3:
        print(*chosen)
    else:
        number, play = chosen[sys.argv[2]]
        pc = kinds[sys.argv[1]](number)
        try:
            play(pc)
        except Exception:
            traceback.print_exc()
            print("  FAIL stopped")
        finally:
            pc.close()


if __name__ == "__main__":
    main(claude=Claude, codex=Codex)
