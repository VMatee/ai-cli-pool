"""Reset only files owned by the pool. Never traverse a profile or delete a directory."""
import os
import re
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

import accounts
import quota_limits

ROOT = Path(__file__).resolve().parent.parent


def plain(path, directory=False):
    try:
        status = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            not (stat.S_ISDIR if directory else stat.S_ISREG)(status.st_mode)):
        raise SystemExit(f"Refusing to reset a link or unexpected file: {path}")
    return True


def reset(windows):
    base = ROOT / "windows" if windows else ROOT
    if windows:
        sys.path.insert(0, str(base / "common"))  # Order.in_use needs win on Windows
    claude = base / "claudefullpool"
    codex = Path.home() / ".codexfullpool"
    for key, path in (("STATE", claude / "state"), ("ACCOUNTS", claude / "accounts.conf"), ("CONF", claude / "pool.conf")):
        custom = os.environ.get("CLAUDEFULLPOOL_" + key)
        if custom and Path(custom) != path:
            raise SystemExit("Factory reset requires the standard Claude pool paths. No files removed.")
    files = []
    with ExitStack() as stack:
        for tool, folder, state in (("claudefullpool", claude, claude / "state"),
                                    ("codexfullpool", codex, codex / "pool")):
            if not plain(folder, directory=True):
                continue
            if folder == claude:
                files.extend([folder / "pool.conf", folder / "accounts.conf"])
            if not plain(state, directory=True):
                continue
            order = accounts.Order(state)
            stack.enter_context(order.editing())
            stack.enter_context(order.in_use(tool, exclusive=True))
            files += [order.path, quota_limits.Limits(state).path]
            if folder == claude:
                for subdir, ending in (("usage", r"\.json"), ("limited", ""), ("claims", r"\.[0-9]+")):
                    cache = state / subdir
                    if plain(cache, directory=True):
                        files.extend(p for p in cache.iterdir() if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*" + ending, p.name))
        targets = [path for path in files if plain(path)]
        for path in targets:
            path.unlink()
    print("Pool settings, account mappings and quota caches reset. Password and recovery key kept.\n"
          "Profiles, logins and conversations are unchanged. Run claudefullpool setup to rebuild its list.\n"
          "Codex uses the original profile numbers. Check accounts list before using a number.")
