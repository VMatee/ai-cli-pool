"""Run with python3 tests/security.py. Never use a real account, password or Desktop."""
import concurrent.futures
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "common"))
if os.name == "nt":
    sys.path.insert(0, str(PROJECT / "windows" / "common"))
import owner
import pool_reset
import pool_security as security

real_desktop = owner.desktop
PASSWORD = "a test password"
NEW = "a different password"


class Security(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.desktop = self.home / "Desktop"
        self.folder = self.home / ".ai-cli-pool"
        self.key = self.desktop / "ai-cli-pool_recovery_key.txt"
        self.claude = self.home / "test-install" / "claudefullpool"
        self.codex = self.home / ".codexfullpool"
        environment = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                           XDG_CONFIG_HOME=str(self.home / ".config"), POOL_NO_UPDATE="1")
        for name in list(environment):
            if name.startswith(("CLAUDEFULLPOOL_", "CODEXFULLPOOL_")):
                del environment[name]
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, environment, clear=True))
        self.stack.enter_context(patch.multiple(security, FOLDER=self.folder, STATE=self.folder / "security.json"))
        self.stack.enter_context(patch.object(pool_reset, "ROOT", self.claude.parent))
        self.stack.enter_context(patch.object(owner, "desktop", return_value=self.desktop))
        self.output = self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def command(self, *args, secrets=(), answers=(), verified=True):
        with patch.object(owner, "verify", return_value=verified), patch.object(owner, "secret", side_effect=secrets), \
                patch("builtins.input", side_effect=answers):
            security.command(list(args), False)

    def setup_lock(self, recover="n"):
        self.command("lock", secrets=[PASSWORD, PASSWORD], answers=[recover, "y"])
        self.assertTrue(security.read()["locked"])

    def unlock(self, password=PASSWORD):
        self.command("unlock", secrets=[password])
        self.assertFalse(security.read()["locked"])

    def test_optional(self):
        for word in ("resume", "status", "accounts", "1,4", "login", "update"):
            self.assertEqual(security.guard([word]), "-")
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.desktop.exists())
        with self.assertRaisesRegex(SystemExit, "No password"):
            self.command("resetfactory")

    def test_initial_setup(self):
        with self.assertRaisesRegex(SystemExit, "verification failed"):
            self.command("lock", verified=False)
        with self.assertRaisesRegex(SystemExit, "do not match"):
            self.command("lock", secrets=["abc", "def"])
        with self.assertRaisesRegex(SystemExit, "required"):
            self.command("lock", secrets=[" "])
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            self.command("lock", secrets=[PASSWORD, PASSWORD], answers=["n", "n"])
        self.assertIsNone(security.read())
        original = self.key.read_bytes()
        self.setup_lock()
        self.assertEqual(self.key.read_bytes(), original)
        replacement = self.desktop / "ai-cli-pool_recovery_key_2.txt"
        contents = replacement.read_text()
        key = contents.splitlines()[2]
        self.assertRegex(key, r"^(?:[A-F0-9]{4}-){9}[A-F0-9]{4}$")
        self.assertIn("claudefullpool unlock --recover", contents)
        self.assertNotIn(PASSWORD, contents)
        self.assertNotIn(key, self.output.getvalue())
        for value in (PASSWORD, key):
            self.assertNotIn(value, security.STATE.read_text())
        if os.name != "nt":
            self.assertEqual(replacement.stat().st_mode & 0o777, 0o600)
            self.assertEqual(security.STATE.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)

    def test_both_launchers(self):
        self.setup_lock()
        for name in ("claudefullpool", "codexfullpool"):
            if os.name == "nt":
                cmd = [sys.executable, "-X", "utf8", "-I", PROJECT / "windows" / name / (name + ".py")]
            else:
                cmd = [PROJECT / name / name]

            def run(*args):
                return subprocess.run([*cmd, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, timeout=20, encoding="utf-8")

            for args in [(), ("1,4", "resume", "startwith", "4"), ("accounts", "list"), ("logout", "2", "--yes"),
                         ("login",), ("log",), ("status",), ("doctor",), ("update",), ("uninstall",),
                         ("setup",), ("resetfactory",), ("passwd",), ("recovery", "regenerate"), ("--", "help")]:
                result = run(*args)
                self.assertNotEqual(result.returncode, 0, args)
                self.assertIn("is locked", result.stdout, args)
            self.assertIn("unlock --recover", run("help").stdout)
            self.assertIn("pools are locked", run("lock", "status").stdout)
            self.assertIn("AI CLI Pool", run("version").stdout)
            self.assertIn("interactive terminal", run("unlock").stdout)
            self.assertNotEqual(run("unlock", PASSWORD).returncode, 0)
        self.unlock()
        before = security.guard([])
        self.command("lock")
        self.unlock()
        self.assertTrue(security.stopped(before))  # even an immediate unlock leaves old sessions stopped

    def test_throttle_persists_and_expires(self):
        self.setup_lock()
        with patch("time.time", return_value=1000.5) as now:
            for i in range(9):
                with self.assertRaisesRegex(SystemExit, f"remaining: {9-i}/10"):
                    self.command("unlock", secrets=["wrong"])
            with self.assertRaisesRegex(SystemExit, "30 seconds"):
                self.command("unlock", "--recover", secrets=["wrong"])
            self.command("lock")  # must not clear the delay
            now.return_value += 29.99
            with self.assertRaisesRegex(SystemExit, "Try again"):
                self.unlock()
            now.return_value = 1030.5
            self.unlock()
            self.assertEqual(security.read()["failures"], 0)
            self.assertEqual(security.read()["until"], 0)

    def test_concurrent_failures(self):
        self.setup_lock()
        initial = security.read()

        def attempt(_):
            with self.assertRaises(SystemExit):
                security.authenticate(initial, method="recovery")

        with patch.object(owner, "secret", return_value="wrong"), concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(attempt, range(10)))
        self.assertGreater(security.read()["until"], 0)

    def test_recovery_and_password_change(self):
        self.setup_lock()
        first = self.key.read_text().splitlines()[2]
        with self.assertRaisesRegex(SystemExit, "not enabled"):
            self.command("unlock", "--owner")
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            self.command("unlock", "--recover", secrets=[first, NEW, NEW], answers=["n"])
        self.assertTrue(security.read()["locked"])
        self.command("unlock", "--recover", secrets=[first.lower(), NEW, NEW], answers=["y"])
        self.assertFalse(security.read()["locked"])
        self.command("lock")
        with self.assertRaisesRegex(SystemExit, "Verification failed"):
            self.command("unlock", "--recover", secrets=[first])
        with self.assertRaisesRegex(SystemExit, "Verification failed"):
            self.unlock()
        self.unlock(NEW)
        before = security.read()["recovery"]
        self.command("recovery", "regenerate", secrets=[NEW], answers=["yes"])
        self.assertNotEqual(before, security.read()["recovery"])
        self.command("passwd", secrets=[NEW, PASSWORD, PASSWORD])
        self.command("lock")
        self.unlock()

    def test_owner_recovery(self):
        self.setup_lock("yes")
        with self.assertRaisesRegex(SystemExit, "Verification failed"):
            self.command("unlock", "--owner", verified=False)
        self.command("unlock", "--owner", secrets=[NEW, NEW], answers=["y"])
        self.command("lock")
        self.unlock(NEW)

    def test_export_failure_preserves_old_lock(self):
        self.setup_lock()
        previous = security.read()
        key = self.key.read_text().splitlines()[2]
        with patch.object(owner, "desktop", return_value=self.key), self.assertRaises(OSError):
            self.command("unlock", "--recover", secrets=[key, NEW, NEW])
        self.assertEqual(previous, security.read())

    def test_corrupt_state_fails_closed(self):
        self.folder.mkdir()
        for bad in ("", "[]", "null", '{"locked":false}', "{"):
            security.STATE.write_text(bad)
            with self.assertRaisesRegex(SystemExit, "Access blocked"):
                security.guard(["status"])
            self.assertTrue(security.stopped("-"))

    def test_lost_state_does_not_allow_reenrollment(self):
        self.setup_lock()
        security.STATE.unlink()
        with self.assertRaisesRegex(SystemExit, "Access blocked"):
            self.command("lock")
        with self.assertRaisesRegex(SystemExit, "Access blocked"):
            security.guard(["login"])

    @unittest.skipIf(os.name == "nt", "Linux Desktop settings")
    def test_desktop_redirect(self):
        config = self.home / ".config"
        config.mkdir()
        (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/My files/Desktop"\n')
        self.assertEqual(real_desktop(), self.home / "My files/Desktop")

    def test_factory_reset(self):
        self.setup_lock()
        self.unlock()
        state = security.read()
        private = [self.home / ".codex/auth.json", self.home / ".claude/.credentials.json",
                   self.codex / "sessions/history.jsonl", self.codex / "pool/config.toml",
                   self.claude / "state/backups/custom", self.claude / "state/usage/unrelated.txt",
                   self.home / "project/file"]
        settings = [self.claude / "pool.conf", self.claude / "accounts.conf",
                    self.claude / "state/usage/acct1.json", self.claude / "state/limited/acct1",
                    self.claude / "state/claims/acct1.123"]
        orders = [self.claude / "state/account-order", self.codex / "pool/account-order"]
        for path in private + settings + orders:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("acct1 acct2\nacct2 acct1\n" if path in orders else "private")
        for password, verified, confirm in (("wrong", True, "RESET FACTORY"), (PASSWORD, False, "RESET FACTORY"), (PASSWORD, True, "y")):
            with self.assertRaises(SystemExit):
                self.command("resetfactory", secrets=[password], answers=[confirm], verified=verified)
            self.assertTrue(all(path.exists() for path in settings + orders))
        self.command("resetfactory", secrets=[PASSWORD], answers=["RESET FACTORY"])
        self.assertFalse(any(path.exists() for path in settings + orders))
        self.assertTrue(all(path.read_text() == "private" for path in private))
        self.assertEqual(security.read(), state)

    @unittest.skipIf(os.name == "nt", "Unprivileged Windows symlink creation is optional")
    def test_reset_rejects_symlink(self):
        self.setup_lock()
        self.unlock()
        (self.claude / "state").mkdir(parents=True)
        (self.claude / "state/usage").symlink_to(self.home)
        target = self.home / "acct1.json"
        target.write_text("private")
        with self.assertRaisesRegex(SystemExit, "Refusing"):
            self.command("resetfactory", secrets=[PASSWORD], answers=["RESET FACTORY"])
        self.assertEqual(target.read_text(), "private")


if __name__ == "__main__":
    unittest.main()
