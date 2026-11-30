#!/usr/bin/env python3
"""Drive an interactive command under a real pseudo-terminal, answering its prompts.

    pty_drive.py TRANSCRIPT_FILE -- command [args...]

Each prompt the guided `sdd wave` loop can show is answered with a fixed reply. Exit status is the
command's. The full transcript is written to TRANSCRIPT_FILE so tests can assert on it.
Optional env REPLIES='regex=>reply;regex=>reply' prepends extra/overriding answers (first match wins),
e.g. to reject once: REPLIES='waiting for you at the spec gate.*?> $=>...'.
"""
import os
import pty
import re
import select
import sys
import time

DEFAULT = [
    (r"Start the constitution now\? \[y/N\] $", "y"),
    (r"Accept them anyway\? \[y/N\] $", "y"),
    (r"\[a\]pprove / \[r\]eject / \[s\]kip / \[q\]uit > $", "a"),
    (r"Merge into the base branch and start replanning\? \[y/N\] $", "y"),
    (r"Sign the entry check off by hand\? \[y/N\] $", "y"),
    (r"Retry the failed step\? \[y/N\] $", "n"),
]


def main() -> int:
    transcript, sep, *cmd = sys.argv[1:]
    assert sep == "--" and cmd, __doc__
    extra = [tuple(x.split("=>", 1)) for x in os.environ.get("REPLIES", "").split(";") if "=>" in x]
    rules = [(re.compile(r, re.S), v) for r, v in extra] + [(re.compile(r), v) for r, v in DEFAULT]
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(cmd[0], cmd)
    buf, log, deadline = "", [], time.time() + float(os.environ.get("PTY_TIMEOUT", "600"))
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.5)
        if not r:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                break
            continue
        try:
            chunk = os.read(fd, 4096).decode(errors="replace")
        except OSError:
            break
        if not chunk:
            break
        log.append(chunk)
        buf += chunk
        for rx, reply in rules:
            if rx.search(buf[-1500:]):
                os.write(fd, (reply + "\n").encode())
                log.append(f"<<{reply}>>\n")
                buf = ""
                break
    else:
        os.kill(pid, 9)
        open(transcript, "w").write("".join(log) + "\n[pty_drive: TIMEOUT]\n")
        return 124
    try:
        _, status = os.waitpid(pid, 0)
    except ChildProcessError:
        status = 0
    open(transcript, "w").write("".join(log))
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    sys.exit(main())
