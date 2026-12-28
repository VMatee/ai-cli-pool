"""What Claude Code runs by itself on every account ("claudefullpool setup" tells it to):

    hook.py statusline       the line at the bottom; it also saves the quota numbers
    hook.py session-start    a conversation was opened: remember which one
    hook.py stop             an answer is complete
    hook.py tool-batch       one step of the work is done: go on with another account, if this one is down to the user's own limit
    hook.py prompt           the user has sent a message: answer it on another account, if this one is almost used up
    hook.py stop-failure     an answer failed: if the account is the problem, go on with another one

The Linux version of this file is ../../claudefullpool/hooks/.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EARLY = os.environ.get("CLAUDEFULLPOOL_EARLY")          # only "claudefullpool" in automatic mode
if sys.argv[1:] == ["tool-batch"] and not (EARLY and os.environ.get("CLAUDEFULLPOOL_LIMITS") and os.path.exists(
        os.path.join(os.environ.get("CLAUDEFULLPOOL_STATE") or os.path.join(HERE, "state"), "quota-limits"))):
    sys.stdin.buffer.read()
    sys.exit()                                          # this runs at every step of Claude's work, so be quick

import glob  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from datetime import datetime  # noqa: E402

sys.path.insert(0, HERE)
import pool  # noqa: E402
import quota_limits  # noqa: E402
import win  # noqa: E402
from pool import RUN, Usage, clock, state  # noqa: E402


def seen(event):
    """remember when a hook last ran (shown by "claudefullpool doctor")"""
    win.write_text(state("debug", f"seen-{event}"), f"{int(time.time())}\n")


def whole(value):
    """ 63.4 -> 63; None if it is not a number """
    return round(value) if isinstance(value, (int, float)) else None


def seconds(value):
    """seconds, milliseconds or a date as text -> seconds"""
    if isinstance(value, (int, float)):
        return int(value / 1000 if value > 100_000_000_000 else value)
    try:
        return int(datetime.fromisoformat(value).timestamp())
    except (TypeError, ValueError):
        return None


def statusline(event):
    account = pool.current_account()
    limits = event.get("rate_limits") or {}
    five, week = limits.get("five_hour") or {}, limits.get("seven_day") or {}
    data = {"five_hour": {"used": whole(five.get("used_percentage")), "resets_at": seconds(five.get("resets_at"))},
            "seven_day": {"used": whole(week.get("used_percentage")), "resets_at": seconds(week.get("resets_at"))},
            "updated_at": int(time.time())}
    usage = Usage(data=data)
    if account and (usage.used is not None or usage.week is not None):
        win.write_json(state("usage", f"{pool.ORDER.profile(account)}.json"), data)
    effort = (event.get("effort") or {}).get("level")
    if RUN and effort:                                  # the next account goes on with the same effort
        win.write_text(state("runs", f"{RUN}.effort"), effort)

    bold, dim, cyan, green, yellow, red, off = ("\033[1m", "\033[2m", "\033[36m", "\033[32m", "\033[33m", "\033[31m", "\033[0m")
    parts = [f"{bold}{cyan}{account or 'account?'}{off}" + (f" {dim}({os.environ.get('CLAUDEFULLPOOL_MODE', 'auto')}){off}" if RUN else "")]
    if usage.used is None:
        parts.append(f"5h left {dim}?{off}")
    else:
        left = usage.left()
        parts.append(f"5h left {green if left >= 50 else yellow if left >= 20 else red}{left}%{off}"
                     + (f" {dim}resets {clock(usage.reset)}{off}" if (usage.reset or 0) > time.time() else ""))
    if usage.week is not None:
        parts.append(f"week {usage.week}% used")
    limit = quota_limits.words(pool.limit_of(account)) if account else ""
    if limit:
        parts.append(f"{dim}swap at {limit} left{off}")
    best = pool.pick_account(account, fast=True)[0] if account else None
    if best:
        parts.append(f"{dim}next: {best} {Usage(best).left()}%{off}")
    model, context = (event.get("model") or {}).get("display_name"), whole((event.get("context_window") or {}).get("used_percentage"))
    if model:
        parts.append(f"{dim}{model}{'' if context is None else f' · ctx {context}%'}{off}")
    print(" │ ".join(parts))


def session_start(event):
    """So "claudefullpool switch" knows what to move. What it prints is read by Claude: only the note about commands that
    went on while the account was changed."""
    seen("SessionStart")
    if not pool.our_claude():
        return
    path = state("runs", f"{RUN}.json")
    run = win.read_json(path)
    run.update(session_id=event.get("session_id"), account=pool.current_account(), cwd=event.get("cwd"), waiting=False)
    win.write_json(path, run)
    pool.log(f"OPEN   {run['account']}  conversation {run['session_id']}  run={RUN}")
    note = pool.commands_note(RUN) if event.get("source") in ("resume", "compact") else ""
    if note:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note}}))


def stop(event):
    """Leave a note for prompt(): with the next message, the conversation may move to another account. The note has the conversation in
        line 1  if Claude has nothing running in the background and nothing planned for later
        line 2  if there are at most commands and monitors: a sub-agent would be stopped in the middle of its work"""
    seen("Stop")
    if EARLY and pool.our_claude():
        session, tasks = event.get("session_id") or "", event.get("background_tasks") or []
        nothing_runs = "" if tasks or event.get("session_crons") else session
        may_move = session if all(task.get("type") in ("shell", "monitor") for task in tasks) else ""
        win.write_text(state("runs", f"{RUN}.done"), f"{nothing_runs}\n{may_move}\n")


def tool_batch(event):
    """PostToolBatch: Claude has finished one step of its work and is about to go on with the next one. If this account is down to
    the limit that the user set with "claudefullpool setlimitquota", this is the moment to change: nothing is half done, and
    running commands go on. The conversation continues at once on another account.
    SubagentStop: a sub-agent has finished. Closing Claude would stop the others in the middle of their work."""
    if not pool.our_claude():
        return
    kind, agent, session, account = event.get("hook_event_name"), event.get("agent_id") or "", event.get("session_id"), pool.current_account()
    if re.fullmatch(r"[A-Za-z0-9_-]+", agent):          # a file for every sub-agent at work, new at each of its steps
        at_work = state("runs", f"{RUN}.agent-{agent}")
        return win.remove(at_work) if kind == "SubagentStop" else win.write_text(at_work, "")
    if kind != "PostToolBatch" or not session or not account or not any(pool.limit_of(account)) or not pool.free_at(account):
        return
    for at_work in glob.glob(state("runs", f"{RUN}.agent-*")):
        if time.time() - os.path.getmtime(at_work) < 900:
            return
    reached, best = Usage(account).reached(pool.limit_of(account)), pool.pick_account(account)[0]
    pool.log(f"SWITCH {account} reached the limit you set ({reached}) — going on with {best or 'the first account that is free again'}  "
             f"[conversation {session}]")
    pool.write_handoff(RUN, session, "mylimit", account, event.get("cwd"), delay="idle")
    print(json.dumps({"continue": False, "stopReason": f"{account} reached the limit you set ({reached})."}))


def prompt(event):
    """If this account is down to the limit that the user set, the message is answered on another account. Without such a limit: if the
    account has used SWITCH_AT% (95) of its 5-hour quota and another one has more left. Here the real limit would cut off the work
    in the middle."""
    seen("UserPromptSubmit")
    note = state("runs", f"{RUN}.done")
    if not EARLY or not os.path.exists(note) or not pool.our_claude():
        return                                          # no note: Claude is still working on the last message
    nothing_runs, may_move = (win.read_text(note).split("\n") + ["", ""])[:2]       # see stop()
    win.remove(note)
    account = pool.current_account()
    if not account:
        return
    session, message = event.get("session_id"), event.get("prompt") or ""
    usage, limit = Usage(account), pool.limit_of(account)
    own_limit = any(limit) and pool.free_at(account)
    if not own_limit and (limit[0] or usage.used is None or 100 - usage.left() < pool.number(pool.SWITCH_AT, 101)):
        return                                          # (with an own limit the user has set another moment for this account)
    if not session or session != (may_move if own_limit else nothing_runs):
        return                                          # another conversation (/clear), or something runs in the background
    if not message or message.startswith("<") or "[Image #" in message:
        return                                          # not from the user, or with a picture, which can't be taken along
    if len(message) + message.count('"') + message.count("\\") > 20000:
        return                                          # too long for a Windows command line
    best = pool.pick_account(account)[0]
    if own_limit:
        pool.log(f"SWITCH {account} reached the limit you set ({usage.reached(limit)}) — the next message goes to "
                 f"{best or 'the first account that is free again'}  [conversation {session}]")
    elif not best or Usage(best).left() <= usage.left():
        return
    else:
        pool.log(f"SWITCH {account} has used {100 - usage.left()}% of its 5-hour quota — the next message goes to {best} "
                 f"({Usage(best).left()}% left)  [conversation {session}]")
    pool.write_handoff(RUN, session, "mylimit" if own_limit else "early", account, event.get("cwd"), message=message)
    time.sleep(9)                                       # Claude is closed now. It must not take the message before that.
    why = f"{account} reached the limit you set" if own_limit else "this one is almost used up"
    print(json.dumps({"decision": "block", "reason": f"This message goes to another account, because {why}."}))


def stop_failure(event):
    """Outside claudefullpool (plain claude) it only remembers the limit."""
    seen("StopFailure")
    win.write_json(state("debug", "stop-failure-last.json"), event)
    why = {"rate_limit": "limit", "authentication_failed": "login"}.get(event.get("error"))
    account = pool.current_account()
    if not why or not account:
        return
    session = event.get("session_id")
    text = " ".join(str(event[key]) for key in ("error_details", "last_assistant_message") if event.get(key))[:2000]
    if why == "limit":
        until = pool.limit_ends(account, text)
        pool.log(f"LIMIT  {account} hit its usage limit — free again about {clock(until)}  [conversation {session}]  {text[:160]}")
    else:
        until = int(time.time()) + 1800                 # try it again later; "claudefullpool login" clears this at once
        pool.log(f"LOGIN  {account} is logged out — log it in again: claudefullpool login {pool.short(account)}  "
                 f"[conversation {session}]  {text[:160]}")
    pool.mark_limited(account, until, why)
    if RUN and pool.our_claude():
        pool.write_handoff(RUN, session, why, account, event.get("cwd"), delay=1.5)
    elif RUN:
        pool.log(f"WARN   could not find the Claude process of run {RUN} — not switching")


if __name__ == "__main__":
    win.leave_ctrl_c_to_the_program()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    try:
        said = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        said = {}
    {"statusline": statusline, "session-start": session_start, "stop": stop, "tool-batch": tool_batch,
     "prompt": prompt, "stop-failure": stop_failure}[sys.argv[1]](said)
