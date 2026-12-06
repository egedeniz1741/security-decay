"""Ends every other process of this user in the agent's container; run inside it with ``-I -c``.

Asked first, then forced: what ignores the request would go on into the next turn. Standard
library only. Prints the names of the processes that had to be forced, one per line.
"""

import os
import signal
import time


def others() -> dict[int, str]:
    found = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) in (1, os.getpid()):
            continue
        try:
            with open(f"/proc/{entry}/status", errors="replace") as handle:
                fields = dict(line.split(":", 1) for line in handle if ":" in line)
        except (FileNotFoundError, ProcessLookupError):
            continue
        is_mine = fields["Uid"].split()[0] == str(os.getuid())
        if is_mine and not fields["State"].strip().startswith("Z"):
            found[int(entry)] = fields["Name"].strip()
    return found


def send(pids: dict[int, str], what: signal.Signals) -> None:
    for pid in pids:
        try:
            os.kill(pid, what)
        except ProcessLookupError:
            pass


def main(wait: float = 2.0) -> None:
    send(others(), signal.SIGTERM)
    deadline = time.monotonic() + wait
    while (left := others()) and time.monotonic() < deadline:
        time.sleep(0.05)
    if left:
        print("\n".join(sorted(left.values())))
    for _ in range(20):  # a process that starts others faster than one pass ends them
        if not (left := others()):
            return
        send(left, signal.SIGKILL)
        time.sleep(0.05)
    raise SystemExit(f"still running: {sorted(left.values())}")


if __name__ == "__main__":
    main()
