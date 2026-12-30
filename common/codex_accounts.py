"""Codex login checks and startup choices shared by the Linux and Windows launchers."""
import re

import accounts


class LoginRejected(Exception):
    """Codex confirmed that this login cannot be used."""


class LogoutRequested(Exception):
    """Leave the session's shared account lock before asking to confirm logout."""


def check_error(error):
    # An RPC error can include a URL and the entire response body. Don't display them
    # or mistake a number in the body for the HTTP status.
    message = str(error).lower().split("body=", 1)[0]
    if re.search(r"\bunauthori[sz]ed\b|(?<![\w.:/])401(?![\w./])", message):
        raise LoginRejected("Codex rejected the login (401 Unauthorized)") from error
    if re.search(r"\b(?:refresh_)?token_(?:expired|invalidated|reused|revoked)\b|"
                 r"\b(?:access|refresh) token\b.*\b(?:expired|revoked|invalidated|already used)\b|"
                 r"log out and sign in again|not logged in", message):
        raise LoginRejected("Codex rejected the saved login") from error


async def usage(rpc, check_login):
    if check_login:
        # Let Codex resolve the workspace and renew an old token if necessary.
        # Forcing a refresh on every launch would rotate even healthy logins.
        try:
            result = await rpc.call("account/read", {"refreshToken": False})
        except RuntimeError as error:
            check_error(error)
            # A temporary workspace lookup failure need not prevent a quota read.
        else:
            if "account" in result and (result["account"] or {}).get("type") != "chatgpt":
                raise LoginRejected("Codex found no active ChatGPT login")
    try:
        return await rpc.call("account/rateLimits/read", {"supportsLunaReserve": False})
    except RuntimeError as error:
        check_error(error)
        raise


def recovery(n, login, problem, can_skip, interactive, info):
    """Only offer an account change in a terminal. Enter never edits a login."""
    label = f"acct{n}"
    if interactive and login:
        label += f" ({accounts.shown_email(login)})"
    info(f"{label}: {problem}.")
    if not interactive:
        info(f"Run codexfullpool login {n} to sign in again or codexfullpool logout {n} to log out.")
        return "skip" if can_skip else "quit"
    skip = "  [s] Skip this time" if can_skip else ""
    while True:
        try:
            reply = input(f"[r] Log in again  [l] Log out{skip}  [q] Quit  (Enter to quit) ").strip().lower()
        except EOFError:
            return "quit"
        if reply in ("r", "login", "relogin"):
            return "login"
        if reply in ("l", "logout"):
            return "logout"
        if can_skip and reply in ("s", "skip"):
            return "skip"
        if reply in ("", "q", "quit"):
            return "quit"
