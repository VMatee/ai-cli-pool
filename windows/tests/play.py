"""The scenarios of ../../tests/scenarios.py, played with the Windows version, and some that only Windows needs.
Started by run.py on Windows, and by run.sh on Linux, where pretend_windows.py stands in for Windows.

    play.py claude              the names of the scenarios for claudefullpool
    play.py claude standby      play one
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "tests"), str(HERE)]
import bench  # noqa: E402
from bench import soon  # noqa: E402
from scenarios import main, scenario  # noqa: E402

WINDOWS = os.name == "nt"
PYTHON = [os.environ["POOL_PYTHON"], "-X", "utf8", "-I"]
GIT = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}

if WINDOWS:
    from conpty import Terminal  # noqa: E402
    bench.SLOW = 2.5
else:
    class Terminal(bench.Terminal):
        """It writes down what it shows. So the tools can read it, as they can read a console on Windows."""

        def __init__(self, command, env, folder):
            self.file = Path(tempfile.mktemp(dir=os.environ["WORK"], prefix="screen-"))
            super().__init__(command, {**env, "PRETEND_SCREEN": str(self.file)}, folder)

        def answer(self, data):
            new = self.file.with_suffix(".new")
            new.write_text("\n".join(line.rstrip() for line in self.screen.display))
            new.replace(self.file)
            super().answer(data)


class WindowsPC(bench.PC):
    Terminal = Terminal

    def install(self):
        """As install.ps1 does it: the whole folder in AppData, and the command in ~/.local/bin."""
        self.clone = self.home / "AppData/Local/ai-cli-pool"
        self.files = self.clone / "windows" / self.tool
        shutil.copytree(bench.REPO / "common", self.clone / "common", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(HERE.parent, self.files.parent, ignore=shutil.ignore_patterns(
            "state", "accounts.conf", "pool.conf", "tests", "python", "__pycache__"))
        self.start = [*PYTHON, str(self.files / f"{self.tool}.py")]
        self.program_file = self.bin / f"{self.program}.exe"
        if WINDOWS:                             # Codex needs the files next to it, so it stays where it is
            self.program_file = Path(os.environ["PROGRAM"])
        else:
            self.program_file.symlink_to(os.environ["PROGRAM"])
            (self.bin / "git.exe").symlink_to("/usr/bin/git")
            (self.bin / "taskkill").write_text('#!/bin/sh\npkill -s "$2"\n')
            (self.bin / "taskkill").chmod(0o755)

    def connect(self, port):
        super().connect(port)
        self.env.update(USERPROFILE=str(self.home), LOCALAPPDATA=str(self.home / "AppData/Local"), PYTHONDONTWRITEBYTECODE="1")
        if WINDOWS:
            private = ("CLAUDE", "CODEX", "ANTHROPIC", "OPENAI", "POOL_", "GITHUB", "HOME", "SHELL", "PYTHON")
            usual = {name: value for name, value in os.environ.items() if not name.upper().startswith(private)}
            self.env = {**usual, **{name: value for name, value in self.env.items() if name not in ("HOME", "SHELL", "TERM", "LANG", "PATH")}}
            self.env.update(PATH=os.pathsep.join([str(self.bin), str(self.program_file.parent), os.environ["PATH"]]), APPDATA=str(self.home / "AppData/Roaming"))
            if sys.argv[2] != "no_question_about_the_other_account":        # with this Claude never asks that question
                self.env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"

    def starts_on(self, n, terminal):
        """A console on Windows sends what changed now and then. A text that the program covers at once is never sent."""
        return super().starts_on(n, terminal) or WINDOWS and re.search(rf"START +acct{n} ", self.log())

    def pretend_browser(self):
        if not WINDOWS:
            return super().pretend_browser()
        source, self.program_file = self.root / "browser.cs", self.bin / f"{self.program}.exe"
        source.write_text(BROWSER.replace("REAL", os.environ["PROGRAM"]).replace("PYTHON", sys.executable).replace(
            "SCRIPT", (HERE / "play.py").as_posix()).replace("WORDS", f"{self.tool} {self.port}"), encoding="utf-8")
        compiler = Path(os.environ["SystemRoot"], "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
        subprocess.run([compiler, "/nologo", f"/out:{self.program_file}", source], check=True)
        self.env.update({name: os.environ[name] for name in ("WORK", "TLS", "POOL_PYTHON", "PROGRAM")})


BROWSER = r"""using System; using System.Diagnostics; using System.IO;
class Program {
  static int Main(string[] words) {
    string all = Environment.CommandLine, pick = Environment.GetEnvironmentVariable("FAKE_LOGIN");
    if (all.Contains(" login")) {
      File.AppendAllText(Path.Combine(Environment.GetEnvironmentVariable("USERPROFILE"), "login.log"), string.Join(" ", words) + "\n");
      return pick == "cancel" ? 1 : Run(@"PYTHON", "-X utf8 \"SCRIPT\" browser WORDS");
    }
    if (all.Contains(" logout")) return 0;
    int start = all.StartsWith("\"") ? all.IndexOf('"', 1) + 1 : (all + " ").IndexOf(' ');
    return Run(@"REAL", all.Substring(Math.Min(start, all.Length)));
  }
  static int Run(string program, string words) {
    var process = Process.Start(new ProcessStartInfo(program, words) { UseShellExecute = false });
    process.WaitForExit();
    return process.ExitCode;
  }
}
"""


class Claude(WindowsPC, bench.Claude):
    def key(self, folder):
        return str(folder).replace("\\", "/")


class Codex(WindowsPC, bench.Codex):
    def __init__(self, accounts=2):
        super().__init__(accounts)
        self.run("setup")                       # makes the command


# ============================== only Windows ==============================

@scenario(only="claude")
def mode_changed_without_a_message(pc):
    """Here Claude is closed too hard to save the mode by itself."""
    window = pc.open()
    window.type("first")
    window.see("ANSWER-FROM-acct-1")
    window.wait(1)
    pc.plan_mode(window)
    pc.run("switch", "2")
    pc.check("the window is on acct2", soon(lambda: "on acct2 (auto)" in pc.run("status"), 20, window))
    window.wait(4)
    pc.check("plan mode was turned on after the last message: it is still on", pc.in_plan_mode(window))


@scenario()
def update_question(pc):
    """A new version on GitHub (here: another folder): it asks before the start."""
    question, git = "Do you want to update before starting? [Y/n]", shutil.which("git")
    server, env = pc.root / "github", {**pc.env, **GIT}

    def run_git(*words, folder=server):
        return subprocess.run([git, "-c", "core.autocrlf=false", *words], cwd=folder, env=env, check=True, capture_output=True, encoding="utf-8").stdout.strip()

    def release(name):
        (server / "VERSION").write_text(name)
        run_git("add", "-A")
        run_git("commit", "-qm", name)

    def window(*words):
        return pc.terminal([*pc.start, *words], env)

    def seen(terminal):                         # also what was there before Codex cleared the window
        return " ".join((terminal.text() + terminal.printed()).split())

    def version():
        return (pc.clone / "VERSION").read_text()

    shutil.copytree(pc.clone, server, ignore=shutil.ignore_patterns("state", "accounts.conf", "pool.conf"))
    (server / ".gitignore").write_text("state/\naccounts.conf\npool.conf\n__pycache__/\n")
    run_git("init", "-q", "-b", "main")
    release("version-1")
    run_git("clone", "-q", "--no-checkout", str(server), str(pc.root / "clone"))
    shutil.move(pc.root / "clone/.git", pc.clone / ".git")
    run_git("reset", "-q", "--hard", folder=pc.clone)
    del env["POOL_NO_UPDATE"]

    first = window()
    pc.check("nothing new: starts without a question", first.see(*pc.ready) and question not in seen(first), seen(first))
    pc.leave(first)
    for number in range(2, 9):
        release(f"version-{number}")
    first = window()
    pc.check("a new version: asks", first.see(question))
    text = first.text()
    pc.check("… and says what is new, the newest five", all(f"  - version-{n}" in text for n in (4, 8)) and "version-3" not in text and "and 2 more" in text, text)
    first.type("what")
    pc.check("an answer it does not know: asks again", soon(lambda: first.text().count(question) == 2, 10, first))
    first.type("n")
    pc.check("n: starts", first.see(*pc.ready))
    pc.check("… the installed version", version() == "version-1", version())
    pc.leave(first)
    second = window("1")
    second.see(question)
    second.key("enter")
    pc.check("Enter: updates and starts, with the words that were typed", second.see(*pc.ready), second.text())
    pc.check("… the new version", version() == "version-8" and "Updated to the latest version" in seen(second) and "(auto · acct1)" in pc.run("status"), seen(second))
    pc.leave(second)
    release("version-9")
    status = pc.run("status")
    pc.check("status does not ask", question not in status, status)
    done = subprocess.run([*pc.start, "update"], env=env, cwd=pc.project, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    pc.check("update: updates without the question", version() == "version-9" and question not in done.stderr, done.stdout + done.stderr)
    (pc.clone / "VERSION").write_text("mine")
    release("version-10")
    third = window()
    pc.check("a changed file is in the way: says so and starts", third.see(*pc.ready) and "NOT installed" in seen(third) and question not in seen(third), seen(third))
    pc.leave(third)
    server.rename(pc.root / "gone")
    fourth = window()
    pc.check("GitHub can't be reached: says so and starts", fourth.see(*pc.ready) and "Could not reach GitHub" in seen(fourth), seen(fourth))


if WINDOWS:
    sys.path.insert(0, str(HERE.parent / "common"))
    import win  # noqa: E402

    @scenario()
    def close_the_terminal(pc):
        """The X of the window. Windows ends everything in it."""
        window = pc.open()
        window.type("hello")
        window.see("ANSWER-FROM-acct-")
        table, family = win.processes(), [window.pid]
        for parent in family:
            family += [process for process, (its_parent, name) in table.items() if its_parent == parent and name != "conhost.exe"]
        since = {process: win.started(process) for process in family}           # Windows soon uses the numbers again
        pc.check(f"{pc.program} runs under it", any(table[process][1] == f"{pc.program}.exe" for process in family), family)

        def left():
            return [(process, table[process][1]) for process in family if since[process] and win.started(process) == since[process]]
        window.close()
        pc.check("it ends when the terminal is closed", window.code is not None)
        pc.check("and leaves nothing running", soon(lambda: not left(), 10), left())
        status = pc.run("status")
        pc.check("and nothing in status", "running now" not in status, status)

    @scenario(only="claude")
    def status_bar_with_any_user_name(pc):
        """Claude starts the status bar through a shell: Git Bash if it is installed, else PowerShell."""
        bash = Path(os.environ["ProgramFiles"], "Git/bin/bash.exe")
        for number, name in enumerate(("simple", "Somchai Jaidee", "สมชาย", "Jörg & Söhne", "O'Neil (100%) $x")):
            os.environ["WORK"] = str(pc.root / str(number) / name)
            os.makedirs(os.environ["WORK"])
            other = Claude(1)
            line = json.loads((other.folder(1) / "settings.json").read_text(encoding="utf-8"))["statusLine"]["command"]
            for shell in ([str(bash), "-c"], ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]):
                for text in (line, "claudefullpool statusline"):
                    done = subprocess.run([*shell, text], env=other.env, cwd=other.project, capture_output=True, input=b"{}", timeout=60)
                    said = (done.stdout + done.stderr).decode(errors="replace")
                    pc.check(f"{name}, {Path(shell[0]).stem}: {text}", done.returncode == 0 and "acct1" in said, said[-700:])
            other.close()

    @scenario()
    def typed_command(pc):
        """The commands that install.ps1 makes, as they are typed in PowerShell, cmd.exe and Git Bash."""
        pc.run("setup")
        bash = Path(os.environ["ProgramFiles"], "Git/bin/bash.exe")
        for shell, command in (("cmd.exe", ["cmd.exe", "/d", "/c", f"{pc.tool} help"]), ("PowerShell", ["powershell.exe", "-NoProfile", "-Command", f"{pc.tool} help"]),
                               ("Git Bash", [str(bash), "-c", f"{pc.tool} help"])):
            if shell == "Git Bash" and not bash.exists():
                continue
            done = subprocess.run(command, env=pc.env, cwd=pc.project, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
            pc.check(f"{shell} finds the command", done.returncode == 0 and "in yolo mode" in done.stdout, done.stdout + done.stderr)
        window = pc.terminal(["cmd.exe", "/d"], pc.env)
        window.see(">")
        pc.used_up(1, reset=9000), pc.used_up(2, reset=9000)
        window.type(pc.tool)
        pc.check("stands by", window.see("Standing by until"))
        window.wait(2)
        window.send(b"\x03")
        window.wait(3)
        pc.check("Ctrl+C ends it, without another question", "Terminate" not in window.text() and window.shown().rstrip().endswith(">"), window.text())


if __name__ == "__main__":
    if sys.argv[1] == "browser":                # the login of pretend_browser(): this PC exists already
        pc = {Claude.tool: Claude, Codex.tool: Codex}[sys.argv[2]].__new__({Claude.tool: Claude, Codex.tool: Codex}[sys.argv[2]])
        pc.home, pc.port = Path(os.environ["USERPROFILE"]), sys.argv[3]
        pc.project = pc.home / "project"
        number = re.search(r"account(\d+)$", os.environ.get("CLAUDE_CONFIG_DIR") or os.environ.get("CODEX_HOME") or "")
        pc.login(int(number[1]) if number else 1, who=int(os.environ["FAKE_LOGIN"]), new_pc=True)
    else:
        main(claude=Claude, codex=Codex)
