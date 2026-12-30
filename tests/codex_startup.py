"""Offline Codex login checks and account switching during conversation startup."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str((ROOT / "windows" if os.name == "nt" else ROOT) / "codexfullpool"))
with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, USERPROFILE=home):
    import codexfullpool as pool


class LoginChecks(unittest.IsolatedAsyncioTestCase):
    async def test_workspace_refused_before_quota(self):
        failure = RuntimeError("account/read failed: workspace routing discovery unauthorized (401) (code -32603)")
        rpc = Mock(call=AsyncMock(side_effect=failure))
        with self.assertRaisesRegex(pool.codex_accounts.LoginRejected, "401 Unauthorized"):
            await pool.codex_accounts.usage(rpc, True)
        rpc.call.assert_awaited_once_with("account/read", {"refreshToken": False})

    async def test_quota_can_also_reject_login(self):
        account = {"account": {"type": "chatgpt"}}
        failure = RuntimeError("account/rateLimits/read: failed: 401 Unauthorized; body=private details")
        rpc = Mock(call=AsyncMock(side_effect=[account, failure]))
        with self.assertRaises(pool.codex_accounts.LoginRejected) as caught:
            await pool.codex_accounts.usage(rpc, True)
        self.assertNotIn("private details", str(caught.exception))

    async def test_no_chatgpt_login(self):
        for account in (None, {"type": "apiKey"}):
            rpc = Mock(call=AsyncMock(return_value={"account": account}))
            with self.assertRaises(pool.codex_accounts.LoginRejected):
                await pool.codex_accounts.usage(rpc, True)

    async def test_unrelated_error_is_not_a_login_rejection(self):
        for error in ("connection refused", "failed: 500; body=401 Unauthorized", "429 Too Many Requests"):
            rpc = Mock(call=AsyncMock(side_effect=RuntimeError(error)))
            with self.assertRaises(RuntimeError):
                await pool.codex_accounts.usage(rpc, True)

    def test_cancel_without_account_changes(self):
        for reply in ("", "q", EOFError()):
            with patch("builtins.input", side_effect=[reply]):
                self.assertEqual(pool.codex_accounts.recovery(2, None, "rejected", True, True, Mock()), "quit")


class Channel:
    def __init__(self):
        self.received = []
        self.send = AsyncMock()

    async def __aiter__(self):
        for message in self.received:
            yield json.dumps(message)
        self.received.clear()


class Startup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = pool.Session([1, 2], False, 1, True, "auto")
        self.session.save = Mock()
        self.session.rpc = Mock(call=AsyncMock())
        self.link = pool.Link(Channel(), Channel())
        self.session.links.append(self.link)
        self.login = patch.object(pool, "read_login", return_value=Mock(token="test", account_id="example"))
        self.login.start()
        self.addCleanup(self.login.stop)

    async def start(self, method):
        self.link.screen.received.append({"id": 5, "method": method, "params": {}})
        await self.session.from_screen(self.link)

    async def reply(self, response):
        self.link.server.received.append(response)
        await self.session.from_server(self.link)

    async def test_switch_waits_for_matching_start_response(self):
        await self.start("thread/start")
        change = asyncio.create_task(self.session.switch_now(2))
        await asyncio.sleep(0)
        await self.reply({"id": 6, "result": {}})
        await self.reply({"id": 5, "method": "server/request", "params": {}})
        self.session.rpc.call.assert_not_awaited()
        self.assertEqual(self.session.active, 1)
        await self.reply({"id": 5, "result": {}})
        await asyncio.wait_for(change, 2)
        self.assertEqual(self.session.active, 2)

    async def test_error_also_allows_switch(self):
        await self.start("thread/fork")
        await self.reply({"id": 5, "error": {"code": -1, "message": "cancelled"}})
        await asyncio.wait_for(self.session.use(2), 2)
        self.assertEqual(self.session.active, 2)

    async def test_resume_waits_for_change(self):
        entered, done = asyncio.Event(), asyncio.Event()

        async def login(*args):
            entered.set()
            await done.wait()

        self.session.rpc.call = login
        change = asyncio.create_task(self.session.use(2))
        await asyncio.wait_for(entered.wait(), 2)
        start = asyncio.create_task(self.start("thread/resume"))
        await asyncio.sleep(0)
        self.link.server.send.assert_not_awaited()
        done.set()
        await asyncio.wait_for(asyncio.gather(change, start), 2)
        self.link.server.send.assert_awaited_once()
        await self.reply({"id": 5, "result": {}})


if __name__ == "__main__":
    unittest.main()
