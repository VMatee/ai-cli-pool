"""Lets the Windows version run on Linux, so that it can be tested here with the real Claude Code and the real Codex.

It stands in for the few functions of Windows that ../common/win.py uses. The files of the tools stay unchanged.
run.sh makes a Python that loads this file at every start, so it works in the hooks too.
"""
import ctypes
import fcntl
import importlib.util
import os
import select
import signal
import subprocess  # noqa: F401 (it must be loaded first: it takes a PC with msvcrt for Windows)
import sys
import termios
import types

FD = {0xFFFFFFF6: 0, 0xFFFFFFF5: 1, 0xFFFFFFF4: 2}
FLAGS = ((1, termios.ISIG), (2, termios.ICANON), (4, termios.ECHO))
usual = {}                                      # how the terminal worked at first: {number of the file: settings}


def about(process):
    """(state, parent, start) of a process, or None"""
    try:
        with open(f"/proc/{process}/stat") as file:
            fields = file.read().rpartition(")")[2].split()
    except OSError:
        return None
    return fields[0], int(fields[1]), int(fields[19])


def alive(process):
    known = about(process)
    return known is not None and known[0] not in "ZX"


def OpenProcess(_access, _inherit, process):
    return process if about(process) else 0


def GetExitCodeProcess(process, code):
    code._obj.value = 259 if alive(process) else 0
    return 1


def GetProcessTimes(process, start, *_):
    known = about(process)
    if known:
        start._obj.dwLowDateTime, start._obj.dwHighDateTime = known[2] & 0xFFFFFFFF, known[2] >> 32
    return known is not None


def TerminateProcess(process, _code):
    os.kill(process, signal.SIGKILL)
    return 1


def CreateToolhelp32Snapshot(_what, _process):
    return iter([(int(name), about(name)) for name in os.listdir("/proc") if name.isdecimal()])


def Process32NextW(snapshot, entry):
    for process, known in snapshot:
        try:
            with open(f"/proc/{process}/comm") as file:
                name = file.read().strip()
        except OSError:                         # it has just ended
            continue
        if known and known[0] not in "ZX":
            entry._obj.process, entry._obj.parent, entry._obj.name = process, known[1], name
            return 1
    return 0


def GetConsoleMode(which, mode):
    fd = FD[which]
    if not os.isatty(fd):
        return 0
    settings = termios.tcgetattr(fd)
    usual.setdefault(fd, settings)
    mode._obj.value = sum(bit for bit, flag in FLAGS if settings[3] & flag) if fd == 0 else 3
    return 1


def SetConsoleMode(which, mode):
    fd = FD[which]
    if not os.isatty(fd):
        return 0
    if fd == 0:
        settings = list(usual.get(fd) or termios.tcgetattr(fd))
        for bit, flag in FLAGS:
            settings[3] = settings[3] | flag if mode & bit else settings[3] & ~flag
        termios.tcsetattr(fd, termios.TCSANOW, settings)
    return 1


def GetShortPathNameW(path, short, _size):
    short.value = os.environ.get("PRETEND_SHORT_PATH", path)
    return len(short.value)


def shown():
    """play.py writes down what its terminal shows"""
    try:
        with open(os.environ.get("PRETEND_SCREEN", ""), encoding="utf-8") as file:
            return file.read().split("\n")
    except OSError:
        return []


def GetConsoleScreenBufferInfo(_screen, info):
    lines = shown()
    info._obj.size.X, info._obj.window.Bottom = 145, len(lines) - 1
    return bool(lines)


def ReadConsoleOutputCharacterW(_screen, line, _size, at, count):
    line.value = shown()[at.Y]
    count._obj.value = len(line.value)
    return 1


def locking(fd, _how, _bytes):
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def no_key(*_):
    raise FileNotFoundError("nothing is set in the pretended registry")


def about_process(process):
    try:
        with open(f"/proc/{process}/cmdline", encoding="utf-8", errors="replace") as file:
            line = file.read().replace("\0", " ").strip()
        output = os.readlink(f"/proc/{process}/fd/1")
    except OSError:
        return "", ""
    return line, output if os.path.isfile(output) else ""


class Leash:
    """A job of Windows ends its processes when the program that made it has ended. Here a small shell waits for that."""

    def __init__(self):
        self.guards = []

    def hold(self, process):
        script = "while kill -0 $0; do sleep 0.1; done 2>/dev/null; kill -9 $1 2>/dev/null"
        self.guards.append(subprocess.Popen(["setsid", "sh", "-c", script, str(os.getpid()), str(process)],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    def let_go(self):
        for guard in self.guards:
            guard.kill()


class OnLinux:
    r"""When win.py is loaded, it learns to do without what only Windows knows: the form \\?\C:\... for long paths,
    the memory of another process, and jobs."""

    def find_spec(self, name, *_):
        if name != "win":
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        load = spec.loader.exec_module

        def load_and_change(module):
            load(module)
            module.long_path, module.about, module.Leash = str, about_process, Leash
        spec.loader.exec_module = load_and_change
        return spec


sys.meta_path.insert(0, OnLinux())
ctypes.WinDLL = lambda *_, **__: types.SimpleNamespace(
    OpenProcess=OpenProcess, CloseHandle=lambda handle: 1, GetExitCodeProcess=GetExitCodeProcess, GetProcessTimes=GetProcessTimes,
    TerminateProcess=TerminateProcess, CreateToolhelp32Snapshot=CreateToolhelp32Snapshot,
    Process32FirstW=lambda *words: Process32NextW(*words), Process32NextW=Process32NextW,
    GetStdHandle=lambda which: which, GetConsoleMode=GetConsoleMode, SetConsoleMode=SetConsoleMode,
    CreateFileW=lambda *_: 1, GetConsoleScreenBufferInfo=GetConsoleScreenBufferInfo, ReadConsoleOutputCharacterW=ReadConsoleOutputCharacterW,
    FlushConsoleInputBuffer=lambda which: termios.tcflush(FD[which], termios.TCIFLUSH) or 1, GetShortPathNameW=GetShortPathNameW,
    **{name: types.SimpleNamespace() for name in ("GetCurrentProcess", "ReadProcessMemory", "DuplicateHandle", "GetFileType",
       "GetFinalPathNameByHandleW", "CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject", "NtQueryInformationProcess")})
sys.modules["msvcrt"] = types.SimpleNamespace(
    LK_NBLCK=2, locking=locking, kbhit=lambda: bool(select.select([0], [], [], 0)[0]), getwch=lambda: os.read(0, 1).decode(errors="replace"))
sys.modules["_winapi"] = types.SimpleNamespace(CreateJunction=lambda target, link: os.symlink(target, link))
sys.modules["winreg"] = types.SimpleNamespace(HKEY_LOCAL_MACHINE=1, HKEY_CURRENT_USER=2, OpenKey=no_key, QueryValueEx=no_key)
signal.SIGBREAK = signal.SIGUSR2
if not hasattr(os.path, "isjunction"):          # before Python 3.12
    os.path.isjunction = lambda path: False
