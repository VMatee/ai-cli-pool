"""Keep Claude a direct child of its Bash launcher, as required by the Linux hooks."""
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pool_security


def monitor(pid, generation):
    # The child can signal only its own parent. It exits when Claude exits, even
    # on a normal switch. Keep no terminal, pipes or account locks open.
    os.setsid()
    os.closerange(0, 1024)
    while os.getppid() == pid:
        time.sleep(0.4)
        if pool_security.stopped(generation):
            if os.getppid() == pid:
                os.kill(pid, signal.SIGTERM)
            for _ in range(80):
                if os.getppid() != pid:
                    return
                time.sleep(0.1)
            if os.getppid() == pid:
                os.kill(pid, signal.SIGKILL)
            return


if __name__ == "__main__":
    generation, program, *args = sys.argv[1:]
    pool_security.check(generation)
    pid = os.getpid()
    if os.fork() == 0:
        try:
            monitor(pid, generation)
        finally:
            os._exit(0)
    os.execv(program, [program, *args])
