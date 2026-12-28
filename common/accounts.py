"""Account numbers and terminal menu, shared by both tools on Linux and Windows.

The profile name is permanent. Only the numbers the user types change. The two
columns in account-order are the displayed name and the original profile name.
Missing entries mean identity, so an old installation needs no migration.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import pool_security


def number(name):
    match = re.fullmatch(r"acct([1-9][0-9]*)", name)
    return int(match[1]) if match else None


def sort_key(name):
    n = number(name)
    return (n is None, n or 0)


class Order:
    def __init__(self, state):
        self.path = Path(state) / "account-order"
        self.profiles = {}
        self.out = set()
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            row = line.split()
            if (len(row) not in (2, 3) or row[2:] not in ([], ["out"]) or row[0] in self.profiles
                    or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", row[0])
                    or row[0] != row[1] and not (number(row[0]) and number(row[1]))):
                self.invalid()
            self.profiles[row[0]] = row[1]
            if row[2:]:
                self.out.add(row[1])
        if set(self.profiles) != set(self.profiles.values()):
            self.invalid()
        self.display = {profile: name for name, profile in self.profiles.items()}

    def invalid(self):
        raise SystemExit(f"Invalid account order in {self.path}. Check the file before using account numbers.")

    def profile(self, name):
        return self.profiles.get(name, name)

    def name(self, profile):
        return self.display.get(profile, profile)

    @contextmanager
    def change(self, names, logout=None):
        """Move each original number into its new place, swapping with any occupant.
        This also works for sparse numbers, without allocating every gap in between.
        """
        profiles, display = self.profiles.copy(), self.display.copy()
        for n, name in enumerate(names, 1):
            dest, profile = f"acct{n}", self.profile(name)
            source, other = display.get(profile, profile), profiles.get(dest, dest)
            profiles[dest], profiles[source] = profile, other
            display[profile], display[other] = dest, source
        out = self.out.difference(map(self.profile, names))
        if logout:
            old = self.profile(logout)
            out.add(old)
            profiles.setdefault(logout, old)
        # Prepare the file before invoking the provider. Install it only on success.
        temp = tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", newline="\n", delete=False)
        try:
            with temp:
                for name in sorted(profiles, key=sort_key):
                    profile = profiles[name]
                    if name != profile or profile in out:
                        temp.write(f"{name} {profile}{' out' if profile in out else ''}\n")
            yield
            os.replace(temp.name, self.path)
        finally:
            Path(temp.name).unlink(missing_ok=True)

    def check_current(self):
        latest = Order(self.path.parent)
        if (latest.profiles, latest.out) != (self.profiles, self.out):
            raise SystemExit("Account numbers changed in another terminal. Check the list and try again.")

    @contextmanager
    def in_use(self, tool, exclusive=False):
        """Keep numbers stable from startup through shutdown, including standby before the first chat."""
        path = self.path.with_suffix(".in-use")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with ExitStack() as stack:
            try:
                if os.name == "nt":
                    import ctypes
                    import win
                    # Open for reading. Other launchers can read too, but an editor needs sole access.
                    handle = win.kernel32.CreateFileW(str(path), 0x80000000, 0 if exclusive else 1, None, 4, 0x80, None)
                    if handle == ctypes.c_void_p(-1).value:
                        raise ctypes.WinError()
                    stack.callback(win.kernel32.CloseHandle, handle)
                else:
                    import fcntl
                    file = stack.enter_context(path.open("a+b"))
                    fcntl.flock(file, fcntl.LOCK_NB | (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH))
            except OSError as error:
                if not isinstance(error, BlockingIOError) and getattr(error, "winerror", None) != 32:
                    raise
                if exclusive:
                    raise SystemExit(f"Close your {tool} windows before changing account numbers or logging out.")
                raise SystemExit("Account numbers are changing in another terminal. Try again in a moment.")
            self.check_current()
            yield

    @contextmanager
    def editing(self):
        """Serialize login and edits. Never act on a number changed by another terminal."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise SystemExit("Accounts are being edited in another terminal. Try again when it finishes.")
            self.check_current()
            yield


class Account(NamedTuple):
    name: str
    email: str
    default: bool


def shown_email(account):
    return "".join(c for c in str(account.email) if c.isprintable()) or "(email unavailable)"


def label(account, name=None):
    return f"{name or account.name:<10} {shown_email(account)}" + ("  [default profile]" if account.default else "")


def show(tool, rows):
    print(f"{tool} accounts")
    for account in rows:
        print(f"  {label(account)}")
    if not rows:
        print(f"  No accounts logged in. Run {tool} login")


def key():
    if os.name == "nt":
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(msvcrt.getwch(), "")
    else:
        import select
        ch = os.read(sys.stdin.fileno(), 1).decode(errors="replace")
        if ch == "\x1b" and select.select([sys.stdin], [], [], 0.1)[0]:
            if os.read(sys.stdin.fileno(), 1) in (b"[", b"O") and select.select([sys.stdin], [], [], 0.1)[0]:
                return {b"A": "up", b"B": "down", b"C": "right", b"D": "left"}.get(os.read(sys.stdin.fileno(), 1), "")
            return ""
    return ch.lower()


@contextmanager
def screen():
    if os.name != "nt":
        import termios
        import tty
        old = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin)
    try:
        print("\033[?1049h\033[?25l", end="")
        yield
    finally:
        print("\033[?25h\033[?1049l", end="", flush=True)
        if os.name != "nt":
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


def choose(tool, rows, logout_only, generation):
    """Return a proposed order or the account to log out. Edits stay in memory until Enter."""
    numbered = sum(number(row.name) is not None for row in rows)
    draft, i, hint = rows.copy(), 0, ""
    with screen():
        while True:
            pool_security.check(generation)
            width, height = shutil.get_terminal_size()
            size = max(1, height - 8)
            first = max(0, min(i - size // 2, len(rows) - size))
            changed = draft != rows
            title = "Log out" if logout_only else "Accounts"
            lines = [f"  {tool}  /  {title}      {i+1} of {len(rows)}", ""]
            for j in range(first, min(first + size, len(rows))):
                row = draft[j]
                name = f"acct{j+1}" if changed and j < numbered else row.name
                text = (" > " if i == j else "   ") + label(row, name)
                text = text[:max(1, width - 1)]
                lines.append(f"\033[7m{text}\033[0m" if i == j else text)
            lines += ["", "  ↑ ↓  select    " + ("Enter  log out    q  cancel" if logout_only else "u  move up    d  move down")]
            if not logout_only:
                lines.append("  Enter  save    q  discard" if changed else "  l  log out     Enter or q  done")
            lines.append("  " + (hint or ("Preview only. Press Enter to save." if changed else "")))
            print("\033[H\033[2J" + "\n".join(lines), end="", flush=True)
            ch, hint = key(), ""
            if ch in ("q", "\x1b", "\x03", "\x04"):
                return None
            if ch in ("up", "k", "down", "j"):
                i = min(len(rows) - 1, max(0, i + (-1 if ch in ("up", "k") else 1)))
            elif ch in ("\r", "\n"):
                if logout_only:
                    return rows[i]
                return draft if changed else None
            elif ch == "l" and not logout_only:
                if not changed:
                    return rows[i]
                hint = "Save or discard your moves first."
            elif ch in ("u", "d") and not logout_only:
                dest = i + (-1 if ch == "u" else 1)
                if i >= numbered:
                    hint = "Named accounts keep their names."
                elif 0 <= dest < numbered:
                    draft[i], draft[dest] = draft[dest], draft[i]
                    i = dest
                else:
                    hint = "Already at the top." if dest < 0 else "Already at the bottom."


def manage(tool, args, order, accounts, busy, logout):
    """Only the provider's own logout command signs an account out."""
    import quota_limits
    generation = pool_security.guard([])
    command, *words = args
    rows = sorted(accounts, key=lambda row: sort_key(row.name))
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    if command == "accounts" and (words == ["list"] or not words and not tty):
        show(tool, rows)
        return 0
    yes = command == "logout" and "--yes" in words
    if yes:
        words.remove("--yes")
    if command == "accounts" and words or command == "logout" and (len(words) > 1 or yes and not words):
        raise SystemExit(f"Usage: {tool} accounts [list]  |  {tool} logout [NUMBER] [--yes]")
    if command == "move" and len(words) != 2:
        raise SystemExit(f"Usage: {tool} move NUMBER up|down|POSITION")
    if not rows and not words:
        show(tool, rows)
        return 0
    if not words:
        if not tty:
            raise SystemExit(f"Run {tool} logout in a terminal to choose an account.")
        action = choose(tool, rows, command == "logout", generation)
        pool_security.check(generation)
        if action is None:
            return 0
    else:
        name = "acct" + words[0] if words[0].isdecimal() else words[0]
        action = next((row for row in rows if row.name == name), None)
        if action is None:
            raise SystemExit(f"No login for {name}. Check the numbers with {tool} accounts list")
        if command == "move":
            if not number(name):
                raise SystemExit("Only numbered accounts can move.")
            i, dest = rows.index(action), words[1]
            j = {"up": i - 1, "down": i + 1}.get(dest)
            if j is None:
                j = int(dest) - 1 if re.fullmatch("[1-9][0-9]*", dest) else -1
            count = sum(number(row.name) is not None for row in rows)
            if not 0 <= j < count:
                raise SystemExit(f"Choose a position from 1 to {count}. No numbers changed.")
            rows.insert(j, rows.pop(i))
            action = rows

    if busy():
        raise SystemExit(f"Close your {tool} windows before changing account numbers or logging out.")
    leaving = None
    if isinstance(action, Account):
        leaving = action.name
        if not yes:
            if not tty:
                raise SystemExit(f"Confirm in a terminal or use {tool} logout {leaving} --yes")
            print(f"  {label(action)}")
            if action.default:
                print(f"This also signs out plain {tool.removesuffix('fullpool')}.")
            print("Conversations and settings stay. Remaining accounts will be renumbered from 1.")
            try:
                confirm = input("Log out this account? [y/N] ").strip().lower()
            except EOFError:
                confirm = ""
            if confirm not in ("y", "yes"):
                print("Cancelled.")
                return 0
        rows.remove(action)
    else:
        rows = action
    names = [row.name for row in rows if number(row.name)]
    with order.in_use(tool, exclusive=True), order.change(names, leaving):
        pool_security.check(generation)
        if leaving:
            if not logout(leaving):
                raise SystemExit(f"Logout did not finish for {leaving}. Account numbers are unchanged.")
            quota_limits.Limits(order.path.parent).forget(order.profile(leaving))      # not for the next login there
            print(f"Logged out {leaving}.")
    print("Account numbers saved.")
    show(tool, [row._replace(name=f"acct{i}") if number(row.name) else row for i, row in enumerate(rows, 1)])
    return 0


def linux_run(script, function, *words, **options):
    """Use the same Bash functions, paths and process checks as the launcher and hooks."""
    return subprocess.run(["bash", "-c", '. "$1"; load_accounts; "$2" "${@:3}"', "_", script, function, *words],
                          stdin=subprocess.DEVNULL, **options)


def linux_rows(script):
    """The logged-in Claude accounts"""
    data = linux_run(script, "account_rows", stdout=subprocess.PIPE, check=True).stdout.decode(errors="replace")
    fields = iter(data.split("\0"))
    return [Account(name, email, default == "1") for name, default, email in zip(fields, fields, fields)]


def linux_claude(script, state, *args):
    def busy():
        return linux_run(script, "accounts_busy").returncode != 1

    def logout(name):
        return linux_run(script, "logout_account", name).returncode == 0

    order = Order(state)
    with order.editing():
        return manage("claudefullpool", args, order, linux_rows(script), busy, logout)


if __name__ == "__main__":
    try:
        sys.exit(linux_claude(*sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Stopped: {error}")
