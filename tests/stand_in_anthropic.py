"""A stand-in for Anthropic's server (see stand_in.py), for the real Claude Code.

It answers every question with "ANSWER-FROM-acct-1". "RUNSHELL: command" makes Claude run that command,
"RUNBACKGROUND: command" runs it in the background.
More in state.json: refused (the login no longer works), delay (seconds before an answer).
"""
import json
import re
import time

from stand_in import FOLDER, StandIn, events, note, serve, state


class Anthropic(StandIn):
    def account(self):
        login = re.search(r"fake-access-(\d+)", self.headers.get("authorization", ""))
        return f"acct-{login[1]}" if login else "API-KEY" if self.headers.get("x-api-key") else "?"

    def error(self, code, kind, message, headers=()):
        self.reply(code, {"type": "error", "error": {"type": kind, "message": message}}, headers)

    def do_HEAD(self):
        self.reply(200, "")

    def do_GET(self):
        self.error(404, "not_found_error", "not in the stand-in")

    def do_POST(self):
        raw, path, account = self.body(), self.path.split("?")[0], self.account()
        if path.endswith("/count_tokens"):
            return self.reply(200, {"input_tokens": 10})
        if not path.endswith("/v1/messages"):
            return self.error(404, "not_found_error", "not in the stand-in")
        question, quota = json.loads(raw), state(account)
        chat = len(question.get("tools") or []) > 5         # otherwise something on the side, like a title
        if quota.get("refused"):
            note(account, "refused")
            return self.error(401, "authentication_error", "Invalid authentication credentials")

        full5, full7 = quota["used5"] >= 100, quota["used7"] >= 100
        word = {True: "rejected", False: "allowed"}
        limits = {"status": word[full5 or full7], "reset": quota["reset7" if full7 else "reset5"],
                  "representative-claim": "seven_day" if full7 else "five_hour",
                  "5h-status": word[full5], "5h-utilization": quota["used5"] / 100, "5h-reset": quota["reset5"],
                  "7d-status": word[full7], "7d-utilization": quota["used7"] / 100, "7d-reset": quota["reset7"],
                  "overage-status": "rejected", "overage-disabled-reason": "org_level_disabled"}
        headers = [("anthropic-ratelimit-unified-" + name, value) for name, value in limits.items()]
        if full5 or full7:
            note(account, "limit" if chat else "side")
            return self.error(429, "rate_limit_error", "This request would exceed your account's rate limit.", headers)

        new = []                                            # what came since the last answer
        for message in reversed(question.get("messages") or []):
            if message.get("role") == "assistant":
                break
            content = message.get("content")
            new = (content if isinstance(content, list) else [{"type": "text", "text": str(content)}]) + new
        typed = re.sub(r"<system-reminder>.*?</system-reminder>", "", " ".join(p.get("text", "") for p in new), flags=re.S)
        command = re.search(r"RUN(?:SHELL|BACKGROUND):([^\n\"<]+)", typed) if chat else None
        if any(part.get("type") == "tool_result" for part in new):
            command = None
        if chat:
            (FOLDER / "last-request.json").write_text(json.dumps(question))
            time.sleep(quota.get("delay", 0))
        note(account, "tool" if command else "answer" if chat else "side")

        text = f"ANSWER-FROM-{account}"
        message = {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": question.get("model"),
                   "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}
        if not question.get("stream"):
            message.update(content=[{"type": "text", "text": text}], stop_reason="end_turn")
            return self.reply(200, message, headers)
        if command:
            block = {"type": "tool_use", "id": f"toolu_{time.time_ns()}", "name": "Bash", "input": {}}
            arguments = {"command": command[1].strip(), "description": "Run the test command",
                         "run_in_background": "RUNBACKGROUND" in typed}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(arguments)}
        else:
            block, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": text}
        stop = {"stop_reason": "tool_use" if command else "end_turn", "stop_sequence": None}
        self.reply(200, events(("message_start", {"message": message}),
                               ("content_block_start", {"index": 0, "content_block": block}),
                               ("content_block_delta", {"index": 0, "delta": delta}),
                               ("content_block_stop", {"index": 0}),
                               ("message_delta", {"delta": stop, "usage": {"output_tokens": 5}}),
                               ("message_stop", {})), headers, "text/event-stream")


if __name__ == "__main__":
    serve(Anthropic)
