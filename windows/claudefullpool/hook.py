"""What Claude Code runs by itself on every account ("claudefullpool setup" tells it to):

    hook.py statusline       the line at the bottom; it also saves the quota numbers
    hook.py session-start    a conversation was opened: remember which one
    hook.py stop             an answer is complete
    hook.py prompt           the user has sent a message: answer it on another account, if this one is almost used up
    hook.py stop-failure     an answer failed: if the account is the problem, go on with another one

The Linux version of this file is ../../claudefullpool/hooks/.
"""
import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pool  # noqa: E402
import win  # noqa: E402
from pool import RUN, Usage, clock, state  # noqa: E402

EARLY = os.environ.get("CLAUDEFULLPOOL_EARLY")          # only "claudefullpool" in automatic mode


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
    best = pool.pick_account(account, fast=True)[0] if account else None
    if best:
        parts.append(f"{dim}next: {best} {Usage(best).left()}%{off}")
    model, context = (event.get("model") or {}).get("display_name"), whole((event.get("context_window") or {}).get("used_percentage"))
    if model:
        parts.append(f"{dim}{model}{'' if context is None else f' · ctx {context}%'}{off}")
    print(" │ ".join(parts))


def session_start(event):
    """So "claudefullpool switch" knows what to move. It must print nothing: Claude would read it."""
    seen("SessionStart")
    if not pool.our_claude():
        return
    path = state("runs", f"{RUN}.json")
    run = win.read_json(path)
    run.update(session_id=event.get("session_id"), account=pool.current_account(), cwd=event.get("cwd"), waiting=False)
    win.write_json(path, run)
    pool.log(f"OPEN   {run['account']}  conversation {run['session_id']}  run={RUN}")


def stop(event):
    """Leave a note for prompt(): with the next message, the conversation may move to another account. Not if Claude has
    something running in the background or planned for later, because closing Claude would end that."""
    seen("Stop")
    if EARLY and pool.our_claude():
        busy = event.get("background_tasks") or event.get("session_crons")
        win.write_text(state("runs", f"{RUN}.done"), "" if busy else event.get("session_id") or "")


def prompt(event):
    """If this account has used SWITCH_AT% (95) of its 5-hour quota and another one has more left, the message is
    answered there. Here the limit would cut off the work in the middle."""
    seen("UserPromptSubmit")
    note = state("runs", f"{RUN}.done")
    if not EARLY or not os.path.exists(note) or not pool.our_claude():
        return                                          # no note: Claude is still working on the last message
    finished = win.read_text(note)
    win.remove(note)
    account = pool.current_account()
    usage = Usage(account)
    if not account or usage.used is None or 100 - usage.left() < pool.number(pool.SWITCH_AT, 101):
        return
    session, message = event.get("session_id"), event.get("prompt") or ""
    if not session or session != finished:
        return                                          # another conversation (/clear), or something runs in the background
    if not message or message.startswith("<") or "[Image #" in message:
        return                                          # not from the user, or with a picture, which can't be taken along
    if len(message) + message.count('"') + message.count("\\") > 20000:
        return                                          # too long for a Windows command line
    best = pool.pick_account(account)[0]
    if not best or Usage(best).left() <= usage.left():
        return
    pool.log(f"SWITCH {account} has used {100 - usage.left()}% of its 5-hour quota — the next message goes to {best} "
             f"({Usage(best).left()}% left)  [conversation {session}]")
    pool.write_handoff(RUN, session, "early", account, event.get("cwd"), message=message)
    time.sleep(9)                                       # Claude is closed now. It must not take the message before that.
    print(json.dumps({"decision": "block", "reason": "This message goes to another account, because this one is almost used up."}))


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
    {"statusline": statusline, "session-start": session_start, "stop": stop, "prompt": prompt, "stop-failure": stop_failure}[sys.argv[1]](said)
