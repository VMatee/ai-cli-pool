"""setlimitquota: how much quota every account keeps back. Shared by both tools on Linux and Windows.

The file quota-limits has a line "profile 5-hour% weekly%" for every account with a limit. When only that much of one of
the two quotas is left, the account counts as used up and another one goes on. 0% is the normal way: the account is used
until its quota is finished. A limit belongs to the permanent profile, so it stays with its account when numbers change.
Open windows read the file again and again, so a change counts at once.
"""
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts
import pool_security

SAVED_ONLY = 3          # exit code for the Bash launcher: do not start Claude


class Limits:
    def __init__(self, state):
        self.path = Path(state) / "quota-limits"

    def read(self):
        """{profile: (5-hour %, weekly %)}. A damaged line counts as no limit, so it can never stop the work."""
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return {}
        rows = (re.fullmatch(r"([A-Za-z0-9_][A-Za-z0-9_-]*) (\d{1,2}) (\d{1,2})", line, re.ASCII) for line in lines)
        return {row[1]: (int(row[2]), int(row[3])) for row in rows if row}

    def of(self, profile):
        return self.read().get(profile, (0, 0))

    def stamp(self):
        """Another value after every change: whoever stands by looks again at once."""
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def save(self, changes):
        """Set the limits of these profiles; the others stay."""
        lines = [f"{profile} {five} {week}\n" for profile, (five, week) in sorted({**self.read(), **changes}.items()) if five or week]
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", newline="\n", delete=False) as temp:
            temp.writelines(lines)
        for attempt in range(100):
            try:
                os.replace(temp.name, self.path)
                break
            except PermissionError:             # Windows refuses while a window reads the old file
                if attempt == 99:
                    os.unlink(temp.name)
                    raise
                time.sleep(0.02)
        if not lines:
            self.path.unlink(missing_ok=True)

    def forget(self, profile):
        if profile in self.read():
            self.save({profile: (0, 0)})


def words(limit):
    """ "5h 5%, week 6%"; empty without a limit """
    return ", ".join(f"{name} {left}%" for name, left in zip(("5h", "week"), limit) if left)


def direct(args):
    """Do the words after "setlimitquota" say it all, without the menu and without a start? ("list", "reset", "1 5 6")"""
    return args[:1] in (["list"], ["reset"]) or len(args) > 1 and bool(re.fullmatch("[0-9]+%?", args[1]))


def show(tool, rows, limits):
    print(f"{tool} quota limits: swap to another account when this much is left (0% = when the quota is finished)")
    for row in rows:
        five, week = limits[row.name]
        print(f"  {row.name:<10} 5H {f'{five}%':<5} weekly {f'{week}%':<5} {accounts.shown_email(row)}")
    if not rows:
        print(f"  No accounts logged in. Run {tool} login")


def edit(tool, rows, limits, starts, generation):
    """The screen. Returns the new limits and whether to start, or None. Nothing is saved before Enter."""
    draft = {name: list(limit) for name, limit in limits.items()}
    i, column, typing, hint = 0, 0, False, ""           # row len(rows) is "Reset limits"
    with accounts.screen():
        while True:
            pool_security.check(generation)
            width, height = shutil.get_terminal_size()
            size = max(1, height - 15)
            first = max(0, min(i - size // 2, len(rows) - size))
            lines = [f"  {tool}  /  Quota limits" + (f"      {i+1} of {len(rows)}" if i < len(rows) else ""), "",
                     "  Swap to another account when this much quota is left.",
                     "  0% = use the account until its quota is finished (normal).", "",
                     "                 5H     WEEKLY"]
            for n in range(first, min(first + size, len(rows))):
                cells = []
                for k in (0, 1):
                    cell = f"{draft[rows[n].name][k]:>3}%"
                    cells.append(f"\033[7m[{cell}]\033[0m" if (n, k) == (i, column) else f" {cell} ")
                email = accounts.shown_email(rows[n])[:max(0, width - 36)]
                lines.append(f"{' > ' if n == i else '   '}{rows[n].name[:10]:<11}{cells[0]}   {cells[1]}    {email}")
            reset = "Reset limits: all accounts back to 0%"[:max(1, width - 4)]
            lines += ["", f"\033[7m > {reset}\033[0m" if i == len(rows) else f"   {reset}", ""]
            if i == len(rows):
                lines += ["  ↑ ↓  go back    Enter  reset", "  q  cancel"]
            else:
                lines += ["  ↑ ↓  account    ← →  5H or weekly    0-9  type a number",
                          "  Enter  save and start    s  save only    q  cancel" if starts else "  Enter  save    q  cancel"]
            changed = any(tuple(draft[name]) != limits[name] for name in draft)
            lines.append("  " + (hint or ("Not saved yet." if changed else "")))
            print("\033[H\033[2J" + "\n".join(lines), end="", flush=True)
            key, hint = accounts.key(), ""
            if key in ("q", "\x1b", "\x03", "\x04"):
                return None
            if key in ("up", "k", "down", "j"):
                i, typing = min(len(rows), max(0, i + (-1 if key in ("up", "k") else 1))), False
            elif key in ("left", "right", "\t"):
                column, typing = 1 - column if key == "\t" else int(key == "right"), False
            elif i == len(rows):
                if key in ("\r", "\n"):
                    draft = {name: [0, 0] for name in draft}
                    i, column, hint = 0, 0, "All limits are 0% now. Press Enter to save."
            elif key in ("\r", "\n") or key == "s" and starts:
                return {name: tuple(limit) for name, limit in draft.items()}, starts and key != "s"
            elif key in ("\x7f", "\b"):
                draft[rows[i].name][column] //= 10
                typing = True
            elif len(key) == 1 and key in "0123456789":     # the first digit replaces the old number
                old = draft[rows[i].name][column] if typing else 0
                draft[rows[i].name][column] = (old * 10 + int(key)) % 100
                typing = True


def command(tool, args, order, rows, only=(), starts=False):
    """Everything after "setlimitquota". True = go on and start with the other words."""
    generation = pool_security.guard([])
    store = Limits(order.path.parent)
    rows = sorted(rows, key=lambda row: accounts.sort_key(row.name))
    saved = store.read()
    limits = {row.name: saved.get(order.profile(row.name), (0, 0)) for row in rows}
    if args == ["reset"]:
        store.save({profile: (0, 0) for profile in saved})
        print("All quota limits are back to 0%.")
        return False
    if args and args != ["list"]:
        numbers = [word.removesuffix("%") for word in args[1:]]
        if len(numbers) != 2 or not all(re.fullmatch("[0-9]{1,2}", number) for number in numbers):
            raise SystemExit(f"Usage: {tool} setlimitquota [list | reset | NUMBER 5H% WEEKLY%]     "
                             f"for example: {tool} setlimitquota 1 5 6")
        name = "acct" + args[0] if args[0].isdecimal() else args[0]
        if name not in limits:
            raise SystemExit(f"No login for {name}. Check the numbers with {tool} accounts list")
        limits[name] = int(numbers[0]), int(numbers[1])
        store.save({order.profile(name): limits[name]})
        print(f"Saved: {name} swaps when this much is left: {words(limits[name])}" if any(limits[name])
              else f"Saved: {name} has no limit. It is used until its quota is finished.")
        return False
    if only:                                    # and every other account with a limit: "Reset limits" is for all of them
        rows = [row for row in rows if row.name in only or any(limits[row.name])]
    if args or not (sys.stdin.isatty() and sys.stdout.isatty()):
        show(tool, rows, limits)
        if not args:
            print(f"Open the menu in a terminal, or set a limit like this: {tool} setlimitquota 1 5 6")
            if starts:
                raise SystemExit(1)
        return False
    if not rows:
        show(tool, rows, limits)
        return starts
    answer = edit(tool, rows, {row.name: limits[row.name] for row in rows}, starts, generation)
    pool_security.check(generation)
    if answer is None:
        print("Cancelled. Nothing was changed.")
        raise SystemExit(130)
    limits, go_on = answer
    if any(limits[row.name] != saved.get(order.profile(row.name), (0, 0)) for row in rows):
        store.save({order.profile(name): limit for name, limit in limits.items()})
    show(tool, rows, limits)
    return go_on


def linux_claude(script, state, starts, only, *args):
    """For the Bash launcher of claudefullpool"""
    go_on = command("claudefullpool", args and list(args), accounts.Order(state), accounts.linux_rows(script), only.split(), starts == "1")
    return 0 if go_on or starts != "1" else SAVED_ONLY


if __name__ == "__main__":
    try:
        sys.exit(linux_claude(*sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except OSError as error:
        sys.exit(f"Stopped: {error}")
