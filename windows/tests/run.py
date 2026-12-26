"""Tests the Windows version on Windows, with the real Claude Code and the real Codex. Every scenario gets a throwaway home
folder and a stand-in for the company's server. No quota is used, your accounts are not touched.

    python windows/tests/run.py                             everything
    python windows/tests/run.py codex                       only codexfullpool
    python windows/tests/run.py claude standby login        only these scenarios

First: python -m pip install pyte zstandard. It uses the Python that install.ps1 gets, and needs openssl (it comes with Git).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
import win  # noqa: E402

PRIVATE = HERE.parent / "python/python.exe"
AT_ONCE = int(os.environ.get("MAX", 3))


def certificate(folder):
    openssl = shutil.which("openssl") or str(Path(win.find_program("git")).parents[1] / "usr/bin/openssl.exe")
    (folder / "extensions").write_text("subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n")
    (folder / "config").write_text("[req]\ndistinguished_name=name\nx509_extensions=ca\n[name]\n[ca]\nbasicConstraints=critical,CA:TRUE\n")
    for words in ("req -x509 -newkey rsa:2048 -nodes -days 9 -subj /CN=ai-cli-pool-test -config config -keyout ca.key -out ca.pem",
                  "req -newkey rsa:2048 -nodes -subj /CN=localhost -config config -keyout server.key -out server.csr",
                  "x509 -req -in server.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 9 -extfile extensions -out server.pem"):
        subprocess.run([openssl, *words.split()], cwd=folder, check=True, capture_output=True)


def play(tool, name, env):
    start = time.time()
    command = [sys.executable, "-X", "utf8", "-B", "-u", str(HERE / "play.py"), tool, name]
    process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    try:
        text = process.communicate(timeout=400)[0]
    except subprocess.TimeoutExpired:
        win.stop_tree(process.pid)
        text = process.communicate()[0] + "\n  FAIL it took too long"
    good = process.returncode == 0 and "  FAIL" not in text and "  PASS" in text
    print(f"{win.TICK if good else win.CROSS} {tool} {name} ({text.count('  PASS')} checks, {time.time() - start:.0f} s)" + ("" if good else "\n" + text), flush=True)
    if not good:
        note("error", f"{tool} {name}", "\n".join(line for line in text.splitlines() if line.startswith(("  PASS", "  FAIL"))) + "\n" + text[max(0, min(text.find("  FAIL"), text.find("Traceback") % len(text))):])
    return good


def note(kind, title, text):
    """On GitHub everybody can read this; the log only who is logged in. (4 KB each, 10 of a kind)"""
    if os.environ.get("GITHUB_ACTIONS"):
        text = text.encode()[:3900].decode(errors="ignore").replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::{kind} title={title}::{text}", flush=True)


def main(tools, names):
    work = Path(os.path.realpath(tempfile.mkdtemp(prefix="pool-")))
    (work / "tls").mkdir()
    (work / "Jörg สมชาย & Co").mkdir()
    certificate(work / "tls")
    env = {**os.environ, "WORK": str(work), "TLS": str(work / "tls"), "POOL_PYTHON": str(PRIVATE)}
    jobs = []
    for tool in tools:
        program = win.find_program(tool)
        listing = subprocess.run([sys.executable, "-X", "utf8", str(HERE / "play.py"), tool], env=env, capture_output=True, encoding="utf-8")
        for name in names or listing.stdout.split():
            jobs.append((tool, name, {**env, "PROGRAM": program}))
        if not names:                               # a user name that is not easy: space, &, letters that no old code page has together
            jobs.append((tool, "yolo_and_switch", {**env, "PROGRAM": program, "WORK": str(work / "Jörg สมชาย & Co")}))
        print(f"{tool}: {program}, {subprocess.run([program, '--version'], capture_output=True, encoding='utf-8').stdout.strip()} {listing.stderr}", flush=True)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = list(pool.map(lambda job: play(*job), jobs))
    print(f"{sum(results)} of {len(results)} scenarios fine")
    note("notice", f"{sum(results)} of {len(results)} scenarios fine", "Not: " + " ".join(name for (_, name, _), good in zip(jobs, results) if not good))
    shutil.rmtree(work, True)
    return results.count(False)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:2] or ["claude", "codex"], sys.argv[2:]))
