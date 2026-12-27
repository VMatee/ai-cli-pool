"""Gets the latest version of both tools from GitHub. The Linux version of this file is ../../update.sh.

It never overwrites changes you made to the files: it says so and keeps your version.
"""
import os
import subprocess
import sys

import win

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))         # the clone of the repository
QUESTION = "Do you want to update before starting? [Y/n] "


def note(text):
    print(f"[update] {text}", file=sys.stderr, flush=True)


def command(*words):
    # never a window that asks for a login; and the folder may belong to the administrator, if that one installed it
    env = {name: value for name, value in os.environ.items() if name not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    return [win.find_program("git"), "--no-pager", "-C", ROOT, "-c", "safe.directory=*", "-c", "credential.helper=", *words], env


def git(*words):
    """(did it work?, what it printed)"""
    line, env = command(*words)
    done = subprocess.run(line, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding="utf-8", errors="replace")
    return done.returncode == 0, done.stdout.strip()


def works(*words):
    return git(*words)[0]


def text(*words):
    return git(*words)[1]


def fetch():
    line, env = command("-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=10", "fetch", "--quiet", "origin",
                        "+refs/heads/main:refs/remotes/origin/main")
    process = subprocess.Popen(line, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return process.wait(15) == 0
    except subprocess.TimeoutExpired:           # don't hang on a bad network
        win.stop_tree(process.pid)
        return False


def latest_is_here():
    return works("merge-base", "--is-ancestor", "origin/main", "HEAD")


def was_replaced():
    """The history on GitHub was replaced, and nothing was committed on this PC."""
    return not works("merge-base", "--is-ancestor", "HEAD", "origin/main") \
        and text("merge-base", "--fork-point", "origin/main", "HEAD") == text("rev-parse", "HEAD")


def can_install():
    """Not over something committed on this PC, nor over a changed file that is also new on GitHub."""
    if not works("merge-base", "--is-ancestor", "HEAD", "origin/main") and not was_replaced():
        return False
    changed, new = text("diff", "--name-only", "HEAD"), text("diff", "--name-only", "HEAD", "origin/main")
    return not set(changed.splitlines()) & set(new.splitlines())


def wanted():
    """Show what is new and ask."""
    count = int(text("rev-list", "--count", "HEAD..origin/main") or 0)
    note("A new version is available. What is new:")
    for title in text("log", "--format=%s", "-n", "5", "HEAD..origin/main").splitlines():
        print(f"  - {title}", file=sys.stderr)
    if count > 5:
        print(f"  - … and {count - 5} more", file=sys.stderr)
    win.forget_keys()
    while True:
        print(QUESTION, end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip().lower()
        except EOFError:
            print(file=sys.stderr)
            return False
        if answer in ("", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def install(ask=False, automatic=False):
    """ "updated", "same" (it is the latest already, or the answer was no) or "failed" (it says why) """
    if not win.find_program("git"):
        note("git is not installed, so this copy can't update itself.")
        return "failed"
    if not os.path.exists(os.path.join(ROOT, ".git")):
        note(f"{ROOT} is not a git clone, so it can't update itself. See the README to install it.")
        return "failed"
    branch = text("symbolic-ref", "--quiet", "--short", "HEAD")
    if branch == "develop":
        if automatic:
            return "same"
        note("Development builds are manual. Run the development installer again with -Develop.")
        return "failed"
    if branch != "main":
        note(f"Not on the main branch ({branch or 'no branch'}), so not updating.")
        return "failed"
    old = text("rev-parse", "HEAD")

    only_one = os.path.join(text("rev-parse", "--absolute-git-dir"), "pool-update.lock")
    with win.lock(only_one, 20):                # windows that start at the same moment update one after the other
        reached = fetch()
    if not reached:
        note(f"Could not reach GitHub. Using the installed version ({old[:7]}).")
        return "failed"
    if not latest_is_here() and can_install():
        if ask and not wanted():
            note("OK, not now. It asks again at the next start.")
            return "same"
        with win.lock(only_one, 20):
            if not latest_is_here() and not works("merge", "--quiet", "--ff-only", "origin/main") and was_replaced():
                works("reset", "--quiet", "--keep", "origin/main")      # (--keep refuses if that would overwrite a changed file)
    if not latest_is_here():
        note(f"A new version exists, but files in {ROOT} were changed on this PC, so it was NOT installed.")
        note(f'See the changes:  git -C "{ROOT}" status')
        return "failed"
    if text("rev-parse", "HEAD") == old:
        return "same"
    note(f"Updated to the latest version: {text('log', '-1', '--format=%h %s')}")
    return "updated"


def at_start(script, words, ask=True):
    """Both tools call this before they start. A new version is started instead of this one."""
    if os.environ.pop("POOL_UPDATED", None) or os.environ.get("POOL_NO_UPDATE"):
        return
    if install(ask and win.can_ask(), automatic=True) == "updated":
        win.leave_ctrl_c_to_the_program()
        sys.exit(subprocess.call([sys.executable, "-X", "utf8", "-I", script, *words], env={**os.environ, "POOL_UPDATED": "1"}))


def now():
    """ "claudefullpool update" and "codexfullpool update" """
    result = install()
    if result == "same":
        print(f"Already the latest version ({text('log', '-1', '--format=%h, %cs')})")
    return 1 if result == "failed" else 0
