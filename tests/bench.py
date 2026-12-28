"""The bench for scenarios.py: a terminal to type in, and a throwaway PC with one of the two tools. Started by run.sh."""
import json
import os
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pyte

from stand_in_openai import login_token

try:
    import fcntl
    import pty
    import termios
except ImportError:
    pass                                        # on Windows; ../windows/tests/conpty.py is the terminal there

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
SLOW = 1                                        # how much more time everything gets; the machines of GitHub need it
KEYS = {"enter": b"\r", "down": b"\x1b[B", "right": b"\x1b[C", "esc": b"\x1b", "shift+tab": b"\x1b[Z"}


def soon(condition, seconds=30, *terminals):
    """Wait until the condition is true; the terminals go on in the meantime."""
    end = time.time() + seconds * SLOW
    while time.time() < end:
        if condition():
            return True
        for terminal in terminals:
            terminal.wait(0.05)
        time.sleep(0.1)
    return False


class Terminal:
    """A program in a window of 45 x 145 characters."""

    def __init__(self, command, env, folder):
        self.screen = pyte.HistoryScreen(145, 45, history=5000)
        self.stream, self.raw, self.code = pyte.ByteStream(self.screen), b"", None
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(folder)
            os.execvpe(command[0], command, env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 45, 145, 0, 0))

    def wait(self, seconds):
        """Let the program go on for a while; False when it has ended."""
        end = time.time() + seconds
        while self.code is None and time.time() < end:
            if not select.select([self.fd], [], [], 0.05)[0]:
                continue
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                data = b""
            if not data:
                self.code = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
                break
            self.raw += data
            self.stream.feed(data)
            self.answer(data)
        return self.code is None

    def answer(self, data):
        """Questions of the program to the terminal: cursor position, type, colours"""
        for question, answer in ((b"\x1b[6n", b"\x1b[1;1R"), (b"\x1b[c", b"\x1b[?62c"),
                                 (b"\x1b]10;?", b"\x1b]10;rgb:ffff/ffff/ffff\x1b\\"),
                                 (b"\x1b]11;?", b"\x1b]11;rgb:0000/0000/0000\x1b\\")):
            if question in data:
                self.send(answer)

    def shown(self):
        """what is on the screen now"""
        return "\n".join(line.rstrip() for line in self.screen.display if line.strip() and not re.search("[\u2801-\u28ff]", line))

    def text(self):
        """the screen and what was scrolled away"""
        above = ["".join(line[x].data for x in range(self.screen.columns)).rstrip() for line in self.screen.history.top]
        return "\n".join(above + [line.rstrip() for line in self.screen.display])

    def printed(self):
        """everything the program ever wrote, without colours"""
        return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", self.raw.decode(errors="replace"))

    def see(self, *texts, seconds=30):
        """Wait until one of the texts is there."""
        end = time.time() + seconds * SLOW
        while time.time() < end:
            alive, text = self.wait(0.2), self.text()
            if any(wanted in text for wanted in texts):
                return True
            if not alive:
                return False
        return False

    def send(self, data):
        os.write(self.fd, data)

    def key(self, name):
        self.send(KEYS[name])
        self.wait(0.4)

    def type(self, text, enter=True):
        self.send(text.encode())
        end = time.time() + 6                   # Enter too early would count as part of a paste
        while time.time() < end and text[-12:] not in self.text().replace("\n  ", "").replace("\n", ""):
            self.wait(0.1)
        self.wait(0.4)
        if enter:
            self.key("enter")
            if not soon(lambda: not self.in_box(text), 3, self):
                self.key("enter")               # a busy PC: Codex can lose a key while it starts

    def in_box(self, text):
        """Is it still in the input box of Codex?"""
        lines = [line for line in self.shown().splitlines() if line.startswith("›")]
        return bool(lines) and text[:12] in lines[-1]

    def hang_up(self):
        """The X of the window"""
        os.kill(self.pid, signal.SIGHUP)

    def ended(self, seconds=15):
        return soon(lambda: not self.wait(0.1), seconds)

    def close(self):
        if self.code is None:
            os.kill(self.pid, signal.SIGTERM)
            if not self.ended(5):
                os.kill(self.pid, signal.SIGKILL)


class PC:
    """A throwaway home folder with the tool, fake logins, and a stand-in for the company's server."""

    tool = program = stand_in = exit = small_model = ""
    ready = ()                                  # texts that are there when the chat is open
    Terminal = Terminal

    def __init__(self, accounts=2):
        self.root = Path(tempfile.mkdtemp(dir=os.environ["WORK"]))
        self.home, self.server = self.root / "home", self.root / "server"
        self.project, self.bin = self.home / "project", self.home / ".local/bin"
        for folder in (self.project, self.bin, self.server):
            folder.mkdir(parents=True)
        if not os.access(os.environ["PROGRAM"], os.X_OK):     # else another version, from the PATH, would be tested
            sys.exit(f"{os.environ['PROGRAM']} can't be seen in the sandbox")
        self.install()
        self.windows, self.state, self.env = [], {}, {}
        for n in range(1, max(accounts, 2) + 1):    # acct1 has the most quota left, if a scenario says nothing else
            self.quota(n, used=10 if n == 1 else 50)
        self.company = subprocess.Popen([sys.executable, "-B", TESTS / self.stand_in, self.server], stdin=subprocess.DEVNULL)
        port = self.server / "port"
        soon(lambda: port.exists() and port.read_text(), 10)
        self.connect(port.read_text())
        for n in range(1, accounts + 1):
            self.login(n)

    def install(self):
        """Put the tool and the program on this PC."""
        command = self.home / f".local/share/ai-cli-pool/{self.tool}/{self.tool}"
        self.start, self.files, self.program_file = [str(command)], command.parent, self.bin / self.program
        shutil.copytree(REPO / "common", self.files.parent / "common", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / self.tool, self.files, ignore=shutil.ignore_patterns("state", "accounts.conf", "pool.conf", "tests"))
        self.program_file.symlink_to(os.environ["PROGRAM"])
        (self.bin / self.tool).symlink_to(command)

    def connect(self, port):
        self.port = port
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "TERM": "xterm-256color",
                    "LANG": "C.UTF-8", "SHELL": "/bin/bash", "USER": "tester", "POOL_NO_UPDATE": "1"}

    def folder(self, n):
        return self.home / (f".{self.program}" if n == 1 else f".{self.program}-account{n}")

    def quota(self, n, used=None, reset=None, week=None, week_reset=None, **more):
        """What the server says about account n from now on: % used, seconds until the reset."""
        now, new = int(time.time()), dict(more)
        for name, value in (("used5", used), ("used7", week)):
            if value is not None:
                new[name] = value
        for name, value in (("reset5", reset), ("reset7", week_reset)):
            if value is not None:
                new[name] = now + int(value * SLOW if value < 100 else value)
        self.state.setdefault(f"acct-{n}", {}).update(new)
        temp = self.server / "state.new"
        temp.write_text(json.dumps(self.state))
        for _ in range(100):                    # Windows refuses while the server reads the old one
            try:
                return temp.replace(self.server / "state.json")
            except PermissionError:
                time.sleep(0.02)

    def used_up(self, n, reset):
        """Account n is used up, and the tool knows it already."""
        self.quota(n, used=100, reset=reset)

    def requests(self, n, what="answer"):
        """how often account n got an answer, a limit, ..."""
        log = self.server / "requests.log"
        return log.read_text().splitlines().count(f"acct-{n} {what}") if log.exists() else 0

    def last_request(self):
        return (self.server / "last-request.json").read_text()

    def window(self, *args, folder=None):
        return self.terminal([*self.start, *args], self.env, folder)

    def terminal(self, command, env, folder=None):
        terminal = self.Terminal([str(word) for word in command], env, str(folder or self.project))
        self.windows.append(terminal)
        return terminal

    def open(self, *args, folder=None):
        terminal = self.window(*args, folder=folder)
        self.check(f"opens: {' '.join([self.tool, *args])}", terminal.see(*self.ready))
        return terminal

    def starts_on(self, n, terminal):
        """Does it say so?"""
        return re.search(rf"Starting \w+ on acct{n}", terminal.printed())

    def leave(self, terminal):
        """Close the program as a user does; gives the command to open the conversation again."""
        terminal.type(self.exit)
        terminal.ended()
        again = re.search(rf"Open this conversation again:\s+{self.tool} (.+)", terminal.printed())
        return again[1].split() if again else []

    def run(self, *args, folder=None):
        done = subprocess.run([*self.start, *args], env=self.env, cwd=folder or self.project, capture_output=True,
                              encoding="utf-8", timeout=40, stdin=subprocess.DEVNULL)
        return done.stdout + done.stderr

    def check(self, what, good, more=""):
        print(f"  {'PASS' if good else 'FAIL'} {what}", flush=True)
        if not good:
            print("\n".join([str(more), *(w.shown() for w in self.windows), self.log()]), flush=True)

    def pretend_browser(self):
        """From now on a login is done at once, by account $FAKE_LOGIN ("cancel" = the user closes the page)."""
        self.program_file.unlink()
        self.program_file.write_text(f"""#!/usr/bin/env bash
case " $* " in
  *" login "*) echo "$*" >> "$HOME/login.log"
               [ "$FAKE_LOGIN" != cancel ] || exit 1
               exec "{sys.executable}" -B "{TESTS}/bench.py" "{self.tool}" "{self.port}" ;;
  *" logout "*) exit 0 ;;
esac
exec "{os.environ['PROGRAM']}" "$@"
""")
        self.program_file.chmod(0o755)
        self.env["WORK"], self.env["TLS"] = os.environ["WORK"], os.environ["TLS"]

    def close(self):
        for terminal in self.windows:
            terminal.close()
        self.company.kill()


class Claude(PC):
    tool, program, stand_in, ready, exit = "claudefullpool", "claude", "stand_in_anthropic.py", ("bypass permissions on",), "/exit"
    small_model = "claude-haiku-5-5"

    def __init__(self, accounts=2):
        super().__init__(accounts)
        if accounts:
            self.setup()

    def setup(self):
        text = self.run("setup")
        settings = self.files / "pool.conf"
        quick = settings.read_text()
        for name, value in (("SWITCH_COUNTDOWN", 1), ("WAIT_POLL", 3), ("RESET_MARGIN", 1)):
            quick = re.sub(rf"(?m)^{name}=.*$", f"{name}={value}", quick)
        settings.write_text(quick)
        return text

    def connect(self, port):
        super().connect(port)
        self.env["DISABLE_AUTOUPDATER"] = "1"

    def config(self, n):
        return self.home / ".claude.json" if n == 1 else self.folder(n) / ".claude.json"

    def login(self, n, who=None, new_pc=False):
        who, folder = who or n, self.folder(n)
        ids = {"accountUuid": f"00000000-0000-4000-8000-00000000000{who}",
               "organizationUuid": f"00000000-0000-4000-9000-00000000000{who}"}
        folder.mkdir(exist_ok=True, mode=0o700)
        (folder / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
            "accessToken": f"fake-access-{who}", "refreshToken": f"fake-refresh-{who}", "subscriptionType": "max",
            "expiresAt": (int(time.time()) + 28800) * 1000, "scopes": ["user:inference", "user:profile"],
            "rateLimitTier": "default_claude_max_5x", **ids}}))
        config = json.loads(self.config(n).read_text()) if self.config(n).exists() else {}
        config["oauthAccount"] = {"emailAddress": f"user{who}@example.com", "hasExtraUsageEnabled": False, **ids}
        # Anthropic turns this on from its side: Claude Code asks before another account goes on with a conversation
        config["cachedFeatureFlags"] = config["cachedGrowthBookFeatures"] = {"tengu_serene_hammock": True}
        if not new_pc:
            config["hasCompletedOnboarding"] = True
            config.setdefault("projects", {})[self.key(self.project)] = {"hasTrustDialogAccepted": True}
        self.config(n).write_text(json.dumps(config))
        settings = folder / "settings.json"
        content = json.loads(settings.read_text()) if settings.exists() else {}
        content.setdefault("env", {})["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{self.port}"
        settings.write_text(json.dumps(content))

    def key(self, folder):
        """how Claude writes a folder in its config file"""
        return str(folder)

    def used_up(self, n, reset):
        super().used_up(n, reset)
        limited = self.files / "state/limited"
        limited.mkdir(parents=True, exist_ok=True)
        (limited / f"acct{n}").write_text(f"{int(time.time()) + reset} limit\n")

    def plan_mode(self, terminal):
        while "plan mode on" not in terminal.shown() and terminal.wait(0.6):
            terminal.key("shift+tab")

    def in_plan_mode(self, terminal):
        return "plan mode on" in terminal.shown()

    def choose_effort(self, terminal):
        terminal.type("/effort low")

    def effort(self):
        return json.loads(self.last_request())["output_config"]["effort"]

    def break_login(self, n, broken=True):
        self.quota(n, refused=broken)

    def choose(self, terminal, number):
        terminal.see("Your choice")
        terminal.type(str(number)) if number > 1 else terminal.key("enter")

    def log(self):
        log = self.files / "state/pool.log"
        return log.read_text() if log.exists() else ""


class Codex(PC):
    tool, program, stand_in, ready, exit = "codexfullpool", "codex", "stand_in_openai.py", ("? for shortcuts", "for agents"), "/quit"
    small_model = "gpt-6.3-astra-mini"

    def __init__(self, accounts=2):
        super().__init__(accounts)
        program = self.files / "codexfullpool.py"
        program.write_text(program.read_text().replace("RETRY = 60 ", "RETRY = 4 "))

    def connect(self, port):
        super().connect(port)
        authority = os.environ["TLS"] + "/ca.pem"
        self.env.update(CODEX_CA_CERTIFICATE=authority, SSL_CERT_FILE=authority,
                        CODEX_REFRESH_TOKEN_URL_OVERRIDE=f"https://localhost:{port}/oauth/token")

    def login(self, n, who=None, new_pc=False):
        who, folder, token = who or n, self.folder(n), login_token(who or n)
        folder.mkdir(exist_ok=True, mode=0o700)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        (folder / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": None, "last_refresh": now, "tokens": {
            "id_token": token, "access_token": token, "refresh_token": f"r-{who}-{time.time_ns()}", "account_id": f"acct-{who}"}}))
        self.use_stand_in(n)

    def setup(self):
        self.use_stand_in(1)

    def use_stand_in(self, n):
        self.folder(n).mkdir(exist_ok=True, mode=0o700)
        base = f"https://localhost:{self.port}/backend-api"
        (self.folder(n) / "config.toml").write_text(f'chatgpt_base_url = "{base}"\nopenai_base_url = "{base}/codex"\n')

    def plan_mode(self, terminal):
        terminal.type("/plan")

    def in_plan_mode(self, terminal):
        return "Plan mode" in terminal.shown()

    def choose_effort(self, terminal):
        terminal.type("/model")
        terminal.see("Select Model")
        terminal.key("enter")
        terminal.see("Select Reasoning Level")
        terminal.key("down")
        terminal.key("down")
        terminal.key("enter")

    def effort(self):
        request = json.loads(self.last_request())           # Codex adds a changed effort to the conversation
        changes = [item["reasoning"]["effort"] for item in request["input"] if item.get("type") == "configuration_update"]
        return (changes or [request["reasoning"]["effort"]])[-1]

    def break_login(self, n, broken=True):
        self.quota(n, refuse_before=int(time.time()) + 99999 if broken else 0, revoked=broken)

    def choose(self, terminal, number):
        terminal.see("3. Stop")
        for _ in range(number - 1):
            terminal.key("down")
        terminal.key("enter")

    def log(self):
        log = self.home / ".codexfullpool/pool/pool.log"
        return log.read_text() if log.exists() else ""


if __name__ == "__main__":                      # the pretended browser login, see pretend_browser()
    kind = Claude if sys.argv[1] == Claude.tool else Codex
    pc = kind.__new__(kind)                     # the PC exists already
    pc.home, pc.port = Path(os.environ["HOME"]), sys.argv[2]
    pc.project = pc.home / "project"
    number = re.search(r"account(\d+)$", os.environ.get("CLAUDE_CONFIG_DIR") or os.environ.get("CODEX_HOME") or "")
    pc.login(int(number[1]) if number else 1, who=int(os.environ["FAKE_LOGIN"]), new_pc=True)
