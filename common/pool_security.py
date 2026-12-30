"""Optional manual lock shared by both launchers for one computer user."""
import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
import owner

ROOT = HERE.parent
FOLDER = Path.home() / ".ai-cli-pool"
STATE = FOLDER / "security.json"
LOCKED = "AI CLI Pool is locked. Run codexfullpool unlock or claudefullpool unlock."
LIMIT, DELAY = 10, 30
ITERATIONS = 600_000
COMMANDS = ("lock", "unlock", "passwd", "recovery", "resetfactory", "version")
HELP = ("help", "-h", "--help")


def version():
    number = (HERE / "VERSION").read_text(encoding="ascii").strip()
    branch = ""
    if (ROOT / ".git").exists():
        try:
            branch = subprocess.run(["git", "-C", str(ROOT), "symbolic-ref", "--short", "-q", "HEAD"],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    channel = "stable" if branch == "main" else "develop" if branch == "develop" else "source copy"
    return f"AI CLI Pool {number} ({channel})"


@contextmanager
def changing():
    """Serialize short read/compare/write operations, never time spent at prompts."""
    FOLDER.mkdir(mode=0o700, exist_ok=True)
    if FOLDER.is_symlink() or (os.name != "nt" and FOLDER.stat().st_uid != os.getuid()):
        raise SystemExit("Unsafe pool security directory.")
    if os.name != "nt":
        FOLDER.chmod(0o700)
    with (FOLDER / "security.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield
        if not os.fstat(lock.fileno()).st_size and STATE.is_file():
            lock.write(b"1")  # remember setup even if security.json is later lost
            lock.flush()


def read():
    try:
        if FOLDER.is_symlink() or STATE.is_symlink():
            raise ValueError
        data = json.loads(STATE.read_bytes())
        if not (isinstance(data, dict) and data["version"] == 1 and type(data["locked"]) is bool
                and type(data["owner_recovery"]) is bool and isinstance(data["owner"], str)
                and type(data["failures"]) is int and 0 <= data["failures"] < LIMIT
                and type(data["until"]) in (int, float) and 0 <= data["until"] < math.inf
                and all(re.fullmatch(f"[a-f0-9]{{{length}}}", data[key]) for key, length in (
                    ("salt", 32), ("password", 64), ("recovery", 64), ("generation", 32)))):
            raise ValueError
        return data
    except FileNotFoundError:
        try:
            if not (FOLDER / "security.lock").stat().st_size:
                return None
        except FileNotFoundError:
            return None
        raise SystemExit(f"Missing {STATE}. Access blocked. Restore your security file.")
    except (KeyError, TypeError, ValueError, OSError):
        raise SystemExit(f"Cannot verify the pool lock in {STATE}. Access blocked. Restore a valid security file.")


def save(data):
    temp = tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=FOLDER, delete=False)
    try:
        with temp as file:
            json.dump(data, file)
            file.flush()
            os.fsync(file.fileno())
        for attempt in range(50):
            try:
                os.replace(temp.name, STATE)
                return
            except PermissionError:  # A Windows reader may still have the old file open.
                if os.name != "nt" or attempt == 49:
                    raise
                time.sleep(0.02)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def current(previous):
    """Do not apply an earlier answer after another terminal changed the lock."""
    data = read()
    if data != previous:
        raise SystemExit("Pool security changed in another terminal. Please try again.")
    return data


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()


def new_password():
    password = owner.secret("Create pool password: ")
    if not password.strip():
        raise SystemExit("A password is required.")
    if password != owner.secret("Confirm pool password: "):
        raise SystemExit("Passwords do not match. No password was changed.")
    salt = secrets.token_hex(16)
    return {"salt": salt, "password": password_hash(password, salt)}


def recovery_hash(key):
    return hashlib.sha256(key.strip().replace("-", "").upper().encode()).hexdigest()


def export_key():
    desktop = owner.desktop()
    desktop.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = "-".join(secrets.token_hex(2).upper() for _ in range(10))
    # Never overwrite the previous working recovery key, even on a cancelled change.
    for n in range(1, 1001):
        suffix = "" if n == 1 else f"_{n}"
        path = desktop / f"ai-cli-pool_recovery_key{suffix}.txt"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            continue
    else:
        raise SystemExit("Make room for a new recovery key on your Desktop.")
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        owner.restrict_export(path)
        file.write("AI CLI POOL - RECOVERY KEY\n\n" + key + "\n\n"
                   "Run codexfullpool unlock --recover or claudefullpool unlock --recover.\n"
                   "Anyone with this key can reset your pool password. Keep it private.\n")
        file.flush()
        os.fsync(file.fileno())
    print(f"Recovery key saved to {path}\n"
          "Anyone with this file can reset your pool password. Move it off the Desktop to private storage.\n"
          "Check for cloud-synced copies. Keep the previous key until this change succeeds.")
    if input("Have you saved the new key safely? [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Cancelled. The new file is inactive. You can discard it.")
    return recovery_hash(key)


def cooldown(data):
    left = math.ceil(data["until"] - time.time())
    if left > 0:
        raise SystemExit(f"Too many incorrect attempts. Try again in {left} seconds.")


def authenticate(previous, method="password"):
    cooldown(previous)
    if method == "owner":
        if not previous["owner_recovery"]:
            raise SystemExit("Computer account recovery was not enabled. Use unlock --recover.")
        valid = owner.verify(previous["owner"])
    elif method == "recovery":
        key = owner.secret("Recovery key: ")
        valid = secrets.compare_digest(recovery_hash(key), previous["recovery"])
    else:
        password = owner.secret("Pool password: ")
        valid = secrets.compare_digest(password_hash(password, previous["salt"]), previous["password"])
    with changing():
        data = read()
        # Concurrent guesses must all count, even if the counter changed during input.
        if not data or any(data[k] != previous[k] for k in data if k not in ("failures", "until")):
            raise SystemExit("Pool security changed. Please try again.")
        cooldown(data)
        if valid:
            if data["failures"] or data["until"]:
                data.update(failures=0, until=0)
                save(data)
            return data
        data["failures"] += 1
        if data["failures"] == LIMIT:
            data.update(failures=0, until=time.time() + DELAY)
            save(data)
            raise SystemExit(f"Too many incorrect attempts. Wait {DELAY} seconds and try again.")
        save(data)
        raise SystemExit(f"Verification failed. Attempts remaining: {LIMIT - data['failures']}/{LIMIT}.")


def lock(previous):
    if previous and previous["locked"]:
        print("Both pools are already locked.")
        return
    if previous:
        data = previous.copy()
    else:
        name = owner.identity()
        if not owner.verify(name):
            raise SystemExit("Computer account verification failed. Lock not set up.")
        data = dict(version=1, owner=name, failures=0, until=0, **new_password())
        data["owner_recovery"] = input("Allow recovery with your computer account password? [y/N] ").strip().lower() in ("y", "yes")
        data["recovery"] = export_key()
    with changing():
        current(previous)
        data.update(locked=True, generation=secrets.token_hex(16))
        save(data)
    print("Claude and Codex pools locked. Active pool sessions will stop. Use resume after unlocking.")


def command(args, windows):
    if args == ["version"]:
        print(version())
        return
    data = read()
    if args == ["lock", "status"]:
        print("Both pools are " + ("locked." if data and data["locked"] else "unlocked." if data else "unlocked. No password set."))
        return
    if args == ["lock"]:
        return lock(data)
    if args not in (["unlock"], ["unlock", "--recover"], ["unlock", "--owner"],
                    ["passwd"], ["recovery", "regenerate"], ["resetfactory"]):
        raise SystemExit("Invalid command. See help. Enter passwords and keys only at the hidden prompt.")
    if not data:
        raise SystemExit("No password configured. Use lock to set one up first.")
    if args[0] != "unlock" and data["locked"]:
        raise SystemExit(LOCKED)
    if args == ["unlock"] and not data["locked"]:
        print("Both pools are already unlocked.")
        return
    method = {("--recover",): "recovery", ("--owner",): "owner"}.get(tuple(args[1:]), "password")
    if args == ["resetfactory"]:
        print("Reset both pools? Removes Claude pool.conf, accounts.conf, quota caches and both account orders.\n"
              "Preserves the pool password and key, native logins, conversations, logs and project files.\n"
              "Codex numbers return to their original profiles. Close both pools first.")
    data = authenticate(data, method)
    if args == ["resetfactory"]:
        from pool_reset import reset
        if not owner.verify(data["owner"]):
            raise SystemExit("Computer account verification failed. Nothing reset.")
        if input("Type RESET FACTORY to confirm: ") != "RESET FACTORY":
            raise SystemExit("Cancelled. Nothing reset.")
        with changing():
            current(data)
            return reset(windows)
    changed = data.copy()
    if args == ["passwd"] or method != "password":
        changed.update(new_password())
    if args[0] == "recovery" or method != "password":
        changed.update(recovery=export_key())
    changed["locked"] = False
    with changing():
        current(data)
        save(changed)
    if data["password"] != changed["password"]:
        print("Pool password changed.")
    if data["recovery"] != changed["recovery"]:
        print("New recovery key activated. The previous key is invalid.")
    if args[0] == "unlock":
        print("Claude and Codex pools unlocked.")


def guard(args, windows=False):
    """Run before loading account data, checking for updates or parsing passthrough arguments."""
    if args and args[0] in COMMANDS:
        try:
            command(args, windows)
        except (KeyboardInterrupt, EOFError):
            raise SystemExit("\nCancelled.")
        except OSError as exc:
            raise SystemExit(f"Pool security operation failed: {exc}")
        raise SystemExit(0)
    if args and args[0] in HELP:
        return None
    data = read()
    if data and data["locked"]:
        raise SystemExit(LOCKED)
    return data["generation"] if data else "-"


def stopped(generation):
    try:
        return guard([]) != generation
    except (SystemExit, OSError):
        return True


def check(generation):
    if stopped(generation):
        raise SystemExit(LOCKED)


async def supervised(generation, session):
    """Cancel through the existing client and app-server cleanup, including during quota standby."""
    import asyncio

    async def run():
        try:
            return await session
        except SystemExit as stop:
            # Let the launcher exit after asyncio.run. A SystemExit in a child
            # task would abort the event loop and print an unhandled traceback.
            return stop.code

    task = asyncio.create_task(run())
    try:
        while not task.done():
            if stopped(generation):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise SystemExit(LOCKED)
            await asyncio.wait([task], timeout=0.4)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":  # Linux Claude uses Bash.
    generation = guard(sys.argv[1:])
    print(generation or "-")
