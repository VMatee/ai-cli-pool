"""What both tools need from Windows: processes, the console, locks, files and commands. Only Python's own modules."""
import ctypes
import glob
import json
import msvcrt
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from ctypes import wintypes

HOME = os.path.expanduser("~")
BIN = os.path.join(HOME, ".local", "bin")           # the commands are here, and Claude Code's own installer uses it too
TICK, CROSS = "√", "×"                              # these are in every console font

kernel32, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
for name, result, arguments in (
        ("OpenProcess", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)),
        ("CloseHandle", wintypes.BOOL, (wintypes.HANDLE,)),
        ("GetExitCodeProcess", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("GetProcessTimes", wintypes.BOOL, (wintypes.HANDLE,) + (ctypes.c_void_p,) * 4),
        ("TerminateProcess", wintypes.BOOL, (wintypes.HANDLE, wintypes.UINT)),
        ("CreateToolhelp32Snapshot", wintypes.HANDLE, (wintypes.DWORD, wintypes.DWORD)),
        ("Process32FirstW", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("Process32NextW", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("GetStdHandle", wintypes.HANDLE, (wintypes.DWORD,)),
        ("GetConsoleMode", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("SetConsoleMode", wintypes.BOOL, (wintypes.HANDLE, wintypes.DWORD)),
        ("FlushConsoleInputBuffer", wintypes.BOOL, (wintypes.HANDLE,)),
        ("CreateFileW", wintypes.HANDLE, (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                          wintypes.DWORD, wintypes.HANDLE)),
        ("GetConsoleScreenBufferInfo", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("ReadConsoleOutputCharacterW", wintypes.BOOL, (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes._COORD, ctypes.c_void_p)),
        ("GetShortPathNameW", wintypes.DWORD, (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)),
        ("GetCurrentProcess", wintypes.HANDLE, ()),
        ("ReadProcessMemory", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)),
        ("DuplicateHandle", wintypes.BOOL, (wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                            wintypes.BOOL, wintypes.DWORD)),
        ("GetFileType", wintypes.DWORD, (wintypes.HANDLE,)),
        ("GetFinalPathNameByHandleW", wintypes.DWORD, (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)),
        ("CreateJobObjectW", wintypes.HANDLE, (ctypes.c_void_p, wintypes.LPCWSTR)),
        ("SetInformationJobObject", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)),
        ("AssignProcessToJobObject", wintypes.BOOL, (wintypes.HANDLE, wintypes.HANDLE)),
        ("NtQueryInformationProcess", wintypes.LONG, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p))):
    function = getattr(ntdll if name.startswith("Nt") else kernel32, name)
    function.restype, function.argtypes = result, arguments


# ============================== processes ==============================

class ProcessEntry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("process", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]


def processes():
    """Everything that runs now: {process: (its parent, "claude.exe")}"""
    found, entry = {}, ProcessEntry(size=ctypes.sizeof(ProcessEntry))
    snapshot = kernel32.CreateToolhelp32Snapshot(2, 0)
    more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        found[entry.process] = (entry.parent, entry.name.lower())
        more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    kernel32.CloseHandle(snapshot)
    return found


def started(process):
    """When this process was started, or None if it does not run. Windows uses the numbers of processes again;
    number and start together are unique. (Never use os.kill(process, 0) here: on Windows that is Ctrl+C.)"""
    handle = kernel32.OpenProcess(0x1000, False, process)           # only to ask something about it
    if not handle:
        return None
    try:
        code, times = wintypes.DWORD(), [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:       # 259 = it still runs
            return None
        if not kernel32.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return None
        return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


def family(process, without=()):
    """A process and everything it started, but not these and what they started: {process: when it was started}, the parents first"""
    table, found = processes(), {process: started(process)}
    if found[process] is None:
        return {}
    for parent in (waiting := [process]):
        for child, (its_parent, _) in table.items():
            since = started(child) if its_parent == parent and child not in found and child not in without else None
            if since and since >= found[parent]:                    # else its parent's number is a used one
                found[child] = since
                waiting.append(child)
    return found


def stop_tree(process, spare=()):
    """End a process and everything it started, but not these and what they started. Windows has no polite way to do that from outside."""
    for member, since in family(process, spare).items():
        handle = kernel32.OpenProcess(1, False, member) if started(member) == since else None
        if handle:
            kernel32.TerminateProcess(handle, 1)
            kernel32.CloseHandle(handle)


def about(process):
    """(its command line, the file that its output goes to), "" for what is not known or is no file.
    Windows keeps both in the memory of the process itself, at the same places since Windows Vista."""
    line, path = "", ""
    handle = kernel32.OpenProcess(0x0450, False, process)           # ask about it, read its memory, borrow its files
    if not handle:
        return line, path

    def read(address, kind):
        value = kind()
        if not kernel32.ReadProcessMemory(handle, address, ctypes.byref(value), ctypes.sizeof(value), None):
            raise OSError("it has ended, or it is protected")
        return value.value

    try:
        basic, ours = (ctypes.c_uint64 * 6)(), wintypes.HANDLE()
        if ntdll.NtQueryInformationProcess(handle, 0, basic, ctypes.sizeof(basic), None):
            return line, path
        settings = read(basic[1] + 0x20, ctypes.c_uint64)
        length = read(settings + 0x70, ctypes.c_uint16) // 2
        line = read(read(settings + 0x78, ctypes.c_uint64), ctypes.c_wchar * length) if length else ""
        output = read(settings + 0x28, ctypes.c_uint64)
        if output and kernel32.DuplicateHandle(handle, output, kernel32.GetCurrentProcess(), ctypes.byref(ours), 0, False, 2):
            if kernel32.GetFileType(ours) == 1:                     # a file on a disk, not a pipe or a console
                buffer = ctypes.create_unicode_buffer(32768)
                kernel32.GetFinalPathNameByHandleW(ours, buffer, 32768, 0)
                path = buffer.value.removeprefix("\\\\?\\")
            kernel32.CloseHandle(ours)
    except OSError:
        pass
    finally:
        kernel32.CloseHandle(handle)
    return line, path


class Leash:
    """Processes that end together with this program, also when its window is closed with the X: Windows closes its jobs then.
    Everything they start from now on belongs to them."""

    def __init__(self):
        self.jobs = []

    def limit(self, job, flags):
        settings = (ctypes.c_uint32 * 36)()                         # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        settings[4] = flags
        return kernel32.SetInformationJobObject(job, 9, settings, ctypes.sizeof(settings))

    def hold(self, process):
        """Every process gets its own job: two that are in different jobs already can't come into the same one."""
        handle, job = kernel32.OpenProcess(0x0101, False, process), kernel32.CreateJobObjectW(None, None)
        if handle and job and self.limit(job, 0x2000) and kernel32.AssignProcessToJobObject(job, handle):       # 0x2000: end them when it is closed
            self.jobs.append(job)
        elif job:
            kernel32.CloseHandle(job)
        if handle:
            kernel32.CloseHandle(handle)

    def let_go(self):
        """They go on when this program ends."""
        for job in self.jobs:
            self.limit(job, 0)
            kernel32.CloseHandle(job)
        self.jobs = []


def leave_ctrl_c_to_the_program():
    """Ctrl+C belongs to Claude or Codex while they run, not to us."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGBREAK, signal.SIG_IGN)


# ============================== the console ==============================

STDIN, STDOUT, STDERR = 0xFFFFFFF6, 0xFFFFFFF5, 0xFFFFFFF4


def console_mode(which):
    """How the console works now; None if this is not a console (a file or a pipe)."""
    mode = wintypes.DWORD()
    return mode.value if kernel32.GetConsoleMode(kernel32.GetStdHandle(which), ctypes.byref(mode)) else None


def set_console_mode(which, mode):
    return mode is not None and bool(kernel32.SetConsoleMode(kernel32.GetStdHandle(which), mode))


def colors():
    """Turn colours on. Is that possible here?"""
    mode = console_mode(STDOUT)
    return mode is not None and set_console_mode(STDOUT, mode | 4)


def can_ask():
    """Is a user there who can answer a question? (Python's isatty() also says yes to an empty input.)"""
    return console_mode(STDIN) is not None and console_mode(STDERR) is not None


class ScreenInfo(ctypes.Structure):
    _fields_ = [("size", wintypes._COORD), ("cursor", wintypes._COORD), ("colors", wintypes.WORD),
                ("window", wintypes.SMALL_RECT), ("largest", wintypes._COORD)]


def screen():
    """The lines that the console shows now."""
    handle = kernel32.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)       # the screen in use, to read and write
    info, lines = ScreenInfo(), []
    if kernel32.GetConsoleScreenBufferInfo(handle, ctypes.byref(info)):
        line, count = ctypes.create_unicode_buffer(info.size.X + 1), wintypes.DWORD()
        for y in range(info.window.Top, info.window.Bottom + 1):
            if kernel32.ReadConsoleOutputCharacterW(handle, line, info.size.X, wintypes._COORD(0, y), ctypes.byref(count)):
                lines.append(line[:count.value].rstrip())
    kernel32.CloseHandle(handle)
    return lines


def forget_keys():
    """Drop what was typed before now, so that it does not count as an answer."""
    if console_mode(STDIN) is not None:
        kernel32.FlushConsoleInputBuffer(kernel32.GetStdHandle(STDIN))


class Console:
    """Remembers how the console works, and repairs it after a program was closed hard."""

    def __init__(self):
        self.modes = {which: console_mode(which) for which in (STDIN, STDOUT)}

    def repair(self):
        for which, mode in self.modes.items():
            set_console_mode(which, mode)
        forget_keys()
        if colors():        # what the program does itself at a normal end, and its input box goes away
            print("\033[?2026l\0337\033[?1049l\033[?1004l\033[>4m\033[<u\033[?2031l\033[?2004l\033(B\033[0m\033[?1016l\033[?1006l\033[?1003l"
                  "\033[?1002l\033[?1000l\033[?7h\033[?25h\0337\033[r\0338\r\033[J", flush=True)


class Wait:
    """with Wait() as wait: … wait(1) sleeps a second; it is False as soon as the user presses Ctrl+C.

    Ctrl+C is an ordinary key meanwhile. Otherwise cmd.exe, which runs our command, would ask "Terminate batch job (Y/N)?".
    """

    def __enter__(self):
        self.mode = console_mode(STDIN)
        set_console_mode(STDIN, None if self.mode is None else self.mode & ~7)
        return self

    def __exit__(self, *_):
        set_console_mode(STDIN, self.mode)

    def __call__(self, seconds):
        end = time.monotonic() + seconds
        try:
            while True:
                while self.mode is not None and msvcrt.kbhit():
                    if msvcrt.getwch() == "\x03":
                        return False
                left = end - time.monotonic()
                if left <= 0:
                    return True
                time.sleep(min(0.1, left))
        except KeyboardInterrupt:
            return False


# ============================== files ==============================

def patiently(action, seconds=3):
    """Do it. Windows refuses while another program has the file open, so then try again for a moment."""
    end = time.monotonic() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.02)


def read_all(path):
    """The text of a file, "" if there is none. Any other problem is an error: use this before the file is written again."""
    def read():
        with open(path, encoding="utf-8-sig") as file:
            return file.read()
    try:
        return patiently(read)
    except FileNotFoundError:
        return ""


def read_text(path, default=""):
    def read():
        with open(path, encoding="utf-8-sig", errors="replace") as file:      # PowerShell 5 and Notepad can put a mark (BOM) first
            return file.read()
    try:
        return patiently(read, 1) if os.path.isfile(path) else default
    except OSError:
        return default


def write_text(path, text):
    """Replace the file in one step, so that nobody ever reads half of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f"{path}.{os.getpid()}.tmp"
    with open(temp, "w", encoding="utf-8", newline="") as file:
        file.write(text)
    try:
        patiently(lambda: os.replace(temp, path))
    except OSError:
        os.remove(temp)
        raise


def read_json(path):
    """The object in a JSON file; {} if there is none."""
    try:
        found = json.loads(read_text(path))
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def write_json(path, data):
    text = json.dumps(data, indent=2, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:                          # half of an emoji, cut off by somebody
        text = json.dumps(data, indent=2)
    write_text(path, text + "\n")


def remove(*paths):
    for path in paths:
        try:
            patiently(lambda: os.remove(path), 1)
        except OSError:
            pass


def try_lock(file):
    """Lock an open file, if nobody else has. The lock ends when the file is closed."""
    try:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


@contextmanager
def lock(path, seconds=10):
    """Only one program at a time. It does not wait longer than this many seconds."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+b") as file:
        end = time.monotonic() + seconds
        while not try_lock(file) and time.monotonic() < end:
            time.sleep(0.05)
        yield


def is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def link_folder(link, target):
    """A junction: like a symbolic link to a folder, but it needs no administrator."""
    try:
        import _winapi
        _winapi.CreateJunction(target, link)
    except (ImportError, OSError):
        if subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", link, target], stdout=subprocess.DEVNULL).returncode:
            raise OSError(f"no link to {target} is possible in this place") from None


def long_path(path):
    """Windows allows more than 260 characters only in this form."""
    path = os.path.abspath(path)
    return path if path.startswith("\\\\") else "\\\\?\\" + path


def pretty(path):
    r"""C:\Users\me\x -> ~\x"""
    path = os.path.normpath(path)
    return "~" + path[len(HOME):] if (path + os.sep).lower().startswith(HOME.lower() + os.sep) else path


# ============================== programs and commands ==============================

PLACES = {"claude": [BIN], "codex": [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OpenAI", "Codex", "bin")],
          "git": [os.path.join(os.environ.get(name, ""), *more) for name, *more in (
              ("ProgramFiles", "Git", "cmd"), ("LOCALAPPDATA", "Programs", "Git", "cmd"))]}
NPM = {"claude": "@anthropic-ai", "codex": "@openai"}


def find_program(name):
    """The .exe of claude, codex or git; also right after it was installed, when this terminal does not know its folder yet.

    npm installs a .cmd, and that can't take every message (cmd.exe reads some characters as commands): use the .exe behind it.
    """
    for folder in [*filter(None, os.environ.get("PATH", "").split(os.pathsep)), *PLACES[name]]:
        folder = folder.strip('"')
        exe = os.path.join(folder, name + ".exe")
        if os.path.isfile(exe):
            return exe
        if name in NPM and os.path.isfile(os.path.join(folder, name + ".cmd")):
            for exe in glob.iglob(os.path.join(glob.escape(folder), "node_modules", NPM[name], "**", name + ".exe"), recursive=True):
                return exe
    return None


def by_variable(path, form):
    """The path with %LOCALAPPDATA% or %USERPROFILE% in front. So a name like สมชาย is never written into a command file,
    which every console would read in another way."""
    for name in ("LOCALAPPDATA", "USERPROFILE"):
        start = os.environ.get(name)
        if start and path.lower().startswith(start.lower() + os.sep):
            return form.format(name) + path[len(start):]
    return path


def managed_settings():
    """What the administrator of this PC has set for Claude Code: [(where, settings), …]"""
    folder = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ClaudeCode")
    files = [os.path.join(folder, "managed-settings.json"), *glob.glob(os.path.join(glob.escape(folder), "managed-settings.d", "*.json"))]
    found = [(path, read_json(path)) for path in files]
    import winreg
    for place, root in (("HKLM", winreg.HKEY_LOCAL_MACHINE), ("HKCU", winreg.HKEY_CURRENT_USER)):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Policies\ClaudeCode") as key:
                settings = json.loads(winreg.QueryValueEx(key, "Settings")[0])
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(settings, dict):
            found.append((place + r"\SOFTWARE\Policies\ClaudeCode", settings))
    return found


def install_command(name, script):
    """Make the command: NAME.cmd for PowerShell and cmd.exe, and NAME for Git Bash, where Claude runs what you type after "!"."""
    program = [sys.executable, script]
    # goto to nowhere ends the batch file, and the rest of the line still runs. So Ctrl+C never asks "Terminate batch job (Y/N)?".
    # (The commands of npm do the same.)
    words = " -X utf8 -I ".join(f'"{by_variable(path, "%{}%")}"' for path in program)
    write_text(os.path.join(BIN, name + ".cmd"), f"@echo off\r\ngoto #_undefined_# 2>nul || {words} %*\r\n")
    words = " -X utf8 -I ".join('"' + by_variable(path, "${}").replace("\\", "/") + '"' for path in program)
    write_text(os.path.join(BIN, name), f'#!/bin/sh\nexec {words} "$@"\n')


def is_our_command(name, script):
    """Does the command start this copy of the tool?"""
    text = read_text(os.path.join(BIN, name + ".cmd"))
    return by_variable(script, "%{}%").lower() in text.lower()


def remove_command(name):
    remove(os.path.join(BIN, name + ".cmd"), os.path.join(BIN, name))


def simple_path(path):
    """This path without spaces and special characters, written so that Git Bash and PowerShell both understand it
    without quotes. None if there is none."""
    short = ctypes.create_unicode_buffer(1024)
    kernel32.GetShortPathNameW(path, short, 1024)
    for form in (path, short.value):
        form = form.replace("\\", "/")
        if form and all(c.isascii() and (c.isalnum() or c in "/:._~-") for c in form) and "/~" not in form:
            return form
    return None
