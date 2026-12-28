"""A program in a terminal window of Windows (a "pseudo console", as Windows Terminal uses it), for play.py."""
import ctypes
import queue
import subprocess
import threading
import time
from ctypes import wintypes

import pyte

import bench

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
HANDLE = ctypes.c_void_p


class Startup(ctypes.Structure):                # STARTUPINFOEXW
    _fields_ = [("size", wintypes.DWORD), ("names", wintypes.LPWSTR * 3), ("numbers", wintypes.DWORD * 7), ("flags", wintypes.DWORD),
                ("show", wintypes.WORD), ("more_size", wintypes.WORD), ("more", ctypes.c_void_p), ("handles", HANDLE * 3), ("attributes", ctypes.c_void_p)]


class Process(ctypes.Structure):                # PROCESS_INFORMATION
    _fields_ = [("process", HANDLE), ("thread", HANDLE), ("id", wintypes.DWORD), ("thread_id", wintypes.DWORD)]


def must(good):
    if not good:
        raise ctypes.WinError(ctypes.get_last_error())


class Terminal(bench.Terminal):
    def __init__(self, command, env, folder):
        self.screen = pyte.HistoryScreen(145, 45, history=5000)
        self.stream, self.raw, self.code, self.output = pyte.ByteStream(self.screen), b"", None, queue.Queue()
        ends = [HANDLE() for _ in range(4)]     # two pipes: what is typed, and what is shown
        for pipe in (0, 2):
            must(kernel32.CreatePipe(ctypes.byref(ends[pipe]), ctypes.byref(ends[pipe + 1]), None, 0))
        typed, self.keyboard, self.shows, shown = ends
        self.console = HANDLE()
        if kernel32.CreatePseudoConsole(wintypes._COORD(145, 45), typed, shown, 0, ctypes.byref(self.console)):
            raise OSError("no pseudo console")
        kernel32.CloseHandle(typed), kernel32.CloseHandle(shown)

        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        must(kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)))
        must(kernel32.UpdateProcThreadAttribute(attributes, 0, ctypes.c_size_t(0x20016), self.console, ctypes.c_size_t(ctypes.sizeof(HANDLE)), None, None))
        startup, process = Startup(size=ctypes.sizeof(Startup), attributes=ctypes.addressof(attributes)), Process()
        startup.flags = 0x100                   # don't take over our own input and output
        block = "".join(f"{name}={value}\0" for name, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0"
        must(kernel32.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, False, 0x80400,
                                     ctypes.create_unicode_buffer(block), folder, ctypes.byref(startup), ctypes.byref(process)))
        self.pid, self.process = process.id, HANDLE(process.process)
        kernel32.CloseHandle(HANDLE(process.thread))
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        buffer, count = ctypes.create_string_buffer(65536), wintypes.DWORD()
        while kernel32.ReadFile(self.shows, buffer, 65536, ctypes.byref(count), None) and count.value:
            self.output.put(buffer.raw[:count.value])

    def wait(self, seconds):
        end = time.time() + seconds
        while self.code is None and time.time() < end:
            ended = kernel32.WaitForSingleObject(self.process, 0) == 0          # look first, then take what it still wrote
            try:
                while True:
                    data = self.output.get(timeout=0.3 if ended else 0.05)
                    self.raw += data
                    self.stream.feed(data)
                    self.answer(data)
            except queue.Empty:
                pass
            if ended:
                code = wintypes.DWORD()
                kernel32.GetExitCodeProcess(self.process, ctypes.byref(code))
                self.code = code.value
        return self.code is None

    def send(self, data):
        kernel32.WriteFile(self.keyboard, data, len(data), ctypes.byref(wintypes.DWORD()), None)

    def hang_up(self):
        self.close()

    def close(self):
        """As the X of the window does it: everything in it gets the message to end."""
        if self.console:
            console, self.console = self.console, None
            threading.Thread(target=kernel32.ClosePseudoConsole, args=(console,), daemon=True).start()
            self.ended(10)
