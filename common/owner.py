"""Ask the current operating system to verify the local user. No elevated actions."""
import getpass
import os
import subprocess
import sys
import warnings
from pathlib import Path


def terminal():
    if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()):
        raise SystemExit("Use a private, interactive terminal for this command.")


def secret(prompt):
    terminal()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except getpass.GetPassWarning:
            raise SystemExit("Cannot hide input in this terminal. Cancelled.")


def identity():
    if os.name == "nt":
        import ctypes
        # NameSamCompatible gets DOMAIN\user from the current security context.
        name, size = ctypes.create_unicode_buffer(512), ctypes.c_ulong(512)
        if not ctypes.windll.secur32.GetUserNameExW(2, name, ctypes.byref(size)):
            raise SystemExit("Windows could not identify the current user.")
        return name.value
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


def verify(expected):
    terminal()
    if identity() != expected:
        raise SystemExit("This is not the computer account that set up the lock.")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        domain, username = expected.split("\\", 1)
        token = wintypes.HANDLE()
        password = ctypes.create_unicode_buffer(secret(f"Windows password for {expected} (not PIN): "))
        try:
            # LOGON32_LOGON_NETWORK checks credentials without caching them.
            if password.value and ctypes.windll.advapi32.LogonUserW(
                    username, domain, password, 3, 0, ctypes.byref(token)):
                ctypes.windll.kernel32.CloseHandle(token)
                return True
            return False
        finally:
            ctypes.memset(password, 0, ctypes.sizeof(password))

    # Let the OS handle the prompt through its su authentication policy. Use the
    # current unprivileged account and run only /bin/true, never a login shell.
    if os.getuid() == 0 or os.geteuid() != os.getuid():
        raise SystemExit("Verify ownership as your normal computer user, without sudo.")
    if sys.platform == "darwin":
        return subprocess.run(["/usr/bin/dscl", ".", "-authonly", expected], cwd="/").returncode == 0
    print(f"System password for {expected}: ", end="", file=sys.stderr, flush=True)
    # PAM reads from the terminal itself. Require an actual password challenge,
    # even on systems configured to let this account use su without a password.
    result = subprocess.run(["/bin/su", "-s", "/bin/true", "--", expected], cwd="/",
                            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stderr=subprocess.PIPE)
    print(file=sys.stderr)
    return result.returncode == 0 and b"Password:" in result.stderr


def restrict_export(path):
    if os.name == "nt":
        # POSIX creation modes alone cannot restrict access on Windows. Set the
        # ACL on the new, empty file before writing the key.
        program = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
        result = subprocess.run([program, path, "/inheritance:r", "/grant:r", identity() + ":F"],
                                capture_output=True)
        if result.returncode:
            raise SystemExit("Could not make the recovery file private. No key written.")


def desktop():
    """Use the OS Desktop, including redirected Windows and translated XDG folders."""
    if os.name == "nt":
        import ctypes
        folder = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY, including redirection to OneDrive.
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, folder) != 0 or not folder.value:
            raise SystemExit("Windows could not locate your Desktop. No key was changed.")
        return Path(folder.value)
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
    try:
        lines = config.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        if line.startswith('XDG_DESKTOP_DIR="') and line.endswith('"'):
            raw = line.split('"', 1)[1][:-1]
            path = Path(raw.replace("$HOME/", str(home) + "/", 1))
            if path.is_absolute() and path != home:
                return path
    return home / "Desktop"
