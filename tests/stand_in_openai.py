"""A stand-in for OpenAI's server (see stand_in.py), for the real Codex.

It answers every question with "ANSWER-FROM-acct-1". "RUNSHELL: command" makes Codex run that command, "RUNSTEPS 5:
command" runs it five times in one turn, one after the other, "RUNPOLL 5: command" starts it and looks at it five times
while it runs, and "RUNAGENT" makes it start a sub-agent. More in state.json:
    delay            seconds before an answer
    down             the quota can't be read
    refuse_before    logins made before this time are refused
    revoked          the login can't be renewed either
    limit_sub_agent  the 5-hour quota is used up when a sub-agent asks something
"""
import base64
import json
import os
import re
import ssl
import time

from stand_in import FOLDER, StandIn, events, lock, note, serve, state

ABOUT = "https://api.openai.com/auth"
used_keys = set()


def login_token(n):
    """What OpenAI gives out at a login with account n."""
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    now, email = int(time.time()), f"user{n}@example.com"
    return ".".join([part({"alg": "RS256", "typ": "JWT"}), part({
        "sub": f"user-{n}", "iat": now, "exp": now + 864000, "email": email,
        "https://api.openai.com/profile": {"email": email, "email_verified": True},
        ABOUT: {"chatgpt_account_id": f"acct-{n}", "chatgpt_plan_type": "plus",
                "chatgpt_user_id": f"user-{n}", "user_id": f"user-{n}"}}), "c2ln"])


class OpenAI(StandIn):
    def identify(self):
        """The account that asks; None (and an answer) if its login is too old."""
        try:
            login = json.loads(base64.urlsafe_b64decode(self.headers["authorization"].split(".")[1] + "==="))
        except (KeyError, IndexError, ValueError, AttributeError):
            return self.headers.get("chatgpt-account-id") or "?"
        account = login[ABOUT]["chatgpt_account_id"]
        if login["iat"] >= state(account).get("refuse_before", 0):
            return account
        note(account, "refused")
        self.reply(401, {"error": {"message": "Provided authentication token is expired.", "code": "token_expired"}})

    def do_GET(self):
        path = self.path.split("?")[0]
        if self.headers.get("upgrade"):
            return self.reply(426, {"detail": "use http"})
        account = self.identify()
        if not account:
            return
        quota, now = state(account), int(time.time())

        def window(used, reset, length):
            return {"used_percent": quota[used], "limit_window_seconds": length,
                    "reset_after_seconds": max(0, quota[reset] - now), "reset_at": quota[reset]}

        if path.endswith("/usage"):
            time.sleep(quota.get("slow_usage", 0))
            if quota.get("down"):
                return self.reply(500, {"detail": "down"})
            full = max(quota["used5"], quota["used7"]) >= 100
            return self.reply(200, {
                "plan_type": "plus", "additional_rate_limits": None, "rate_limit_reached_type": None,
                "credits": {"has_credits": False, "unlimited": False, "balance": None},
                "rate_limit": {"allowed": not full, "limit_reached": full,
                               "primary_window": window("used5", "reset5", 18000),
                               "secondary_window": window("used7", "reset7", 604800)}})
        if path.endswith("/accounts/check"):
            here = f"https://localhost:{self.server.server_port}"
            return self.reply(200, {"account_ordering": [account], "default_account_id": account, "accounts": [{
                "id": account, "can_access_with_session": True, "structure": "personal", "plan_type": "plus",
                "account_routing_override": "NO_CONSTRAINT", "workspace_backend_origin": here}]})
        self.reply(404, {"detail": "not in the stand-in"})

    def do_POST(self):
        raw, path = self.body(), self.path.split("?")[0]
        if self.headers.get("content-encoding") == "zstd":
            import zstandard
            raw = zstandard.ZstdDecompressor().decompressobj().decompress(raw)
        if path.endswith("/oauth/token"):
            return self.renew(json.loads(raw)["refresh_token"])
        account = self.identify()
        if account and path.endswith("/responses"):
            self.answer(account, json.loads(raw))
        elif account:
            self.reply(404, {"detail": "not in the stand-in"})

    def renew(self, key):
        """A key for a new login works only once, as with OpenAI."""
        n = key.split("-")[1]
        with lock:
            again = key in used_keys
            used_keys.add(key)
        if state(f"acct-{n}").get("revoked"):
            note(f"acct-{n}", "renewal-refused")
            return self.reply(400, {"error": {"message": "revoked", "code": "refresh_token_invalidated"}})
        if again:
            note(f"acct-{n}", "renewal-with-a-used-key")
            return self.reply(400, {"error": {"message": "already used", "code": "refresh_token_reused"}})
        note(f"acct-{n}", "renewal")
        token = login_token(n)
        self.reply(200, {"id_token": token, "access_token": token, "refresh_token": f"r-{n}-{time.time_ns()}"})

    def answer(self, account, question):
        items = question.get("input") or []
        everything = json.dumps(items)
        sub_agent = "SUBTASK" in everything and "RUNAGENT" not in everything
        if sub_agent and state(account).get("limit_sub_agent"):
            everyone = json.loads((FOLDER / "state.json").read_text())
            everyone[account].update(used5=100, limit_sub_agent=False)
            (FOLDER / "state.json").write_text(json.dumps(everyone))
        quota = state(account)
        headers = [("x-codex-primary-used-percent", quota["used5"]), ("x-codex-primary-window-minutes", 300),
                   ("x-codex-primary-reset-at", quota["reset5"]), ("x-codex-secondary-used-percent", quota["used7"]),
                   ("x-codex-secondary-window-minutes", 10080), ("x-codex-secondary-reset-at", quota["reset7"])]
        (FOLDER / "last-request.json").write_text(json.dumps(question))
        if max(quota["used5"], quota["used7"]) >= 100:
            note(account, "limit")
            reset = quota["reset7" if quota["used7"] >= 100 else "reset5"]
            return self.reply(429, {"error": {
                "type": "usage_limit_reached", "message": "The usage limit has been reached", "plan_type": "plus",
                "resets_at": reset, "resets_in_seconds": max(0, reset - int(time.time()))}}, headers)

        def since(k):
            return sum("call_output" in str(item.get("type")) for item in items[k:])

        said = [(k, json.dumps(item, ensure_ascii=False)) for k, item in enumerate(items) if item.get("role") == "user"]
        last, typed = said[-1] if said else (len(items), "")
        results, code = since(last), None
        if (command := re.search(r"RUNSHELL:([^\"\\]+)", typed)) and not results:
            code = "exec_command({cmd:" + json.dumps(command[1].strip()) + "})"
        for k, text in said:                                # they go on after a switch in the middle of them
            work = re.search(r"RUN(STEPS|POLL) (\d+):([^\"\\]+)", text)
            if work and work[1] == "STEPS" and since(k) < int(work[2]) or work and work[1] == "POLL" and not since(k):
                code = "exec_command({cmd:" + json.dumps(work[3].strip()) + ", yield_time_ms: 1000})"
            elif work and work[1] == "POLL" and since(k) <= int(work[2]):
                running = re.findall(r"session.{0,3}ID (\d+)|session_id\W+(\d+)|running (\d+)", everything)[-1]
                code = "write_stdin({session_id: " + "".join(running) + ", chars: '', yield_time_ms: 5000})"
        time.sleep(quota.get("delay", 0))
        if "RUNAGENT" in typed and not sub_agent and results < 2:
            name, arguments = [("spawn_agent", {"task_name": "helper", "message": "SUBTASK", "fork_turns": "none"}),
                               ("wait_agent", {"timeout_ms": 20000})][results]
            item = {"type": "function_call", "id": f"fc_{results}", "call_id": f"call_{results}",
                    "namespace": "collaboration", "name": name, "arguments": json.dumps(arguments)}
        elif code:
            call = time.time_ns()
            item = {"type": "custom_tool_call", "id": f"ctc_{call}", "call_id": f"call_{call}", "status": "completed",
                    "name": "exec", "input": f"text(await tools.{code})"}
        else:
            item = {"type": "message", "role": "assistant", "id": "msg_1",
                    "content": [{"type": "output_text", "text": f"ANSWER-FROM-{account}"}]}
        note(account, "answer" if item["type"] == "message" else "tool")
        usage = {"input_tokens": 1, "input_tokens_details": None, "output_tokens": 1, "output_tokens_details": None,
                 "total_tokens": 2}
        self.reply(200, events(("response.created", {"response": {"id": "resp_1"}}),
                               ("response.output_item.done", {"item": item}),
                               ("response.completed", {"response": {"id": "resp_1", "usage": usage}})),
                   headers, "text/event-stream")


if __name__ == "__main__":
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(os.environ["TLS"] + "/server.pem", os.environ["TLS"] + "/server.key")
    serve(OpenAI, lambda socket: tls.wrap_socket(socket, server_side=True, do_handshake_on_connect=False))
