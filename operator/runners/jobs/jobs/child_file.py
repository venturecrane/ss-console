"""A file the root daemon writes for the jobs-uid child to read. $0.

WHY (2026-12-06, A&P, a redone chronology that would not file). The daemon
inherits the entrypoint's ``umask 027``, so a file it writes into a job dir is
``0640 root:root``. The child runs as the jobs uid, which owns the job dir but
is neither the file's owner nor in its group: it cannot read the file. The
lane's answer to a redo's "has the firm had a newer chronology?" ask was such a
file; the child waited its 120 s, read nothing, took "unknown", and the redo
held before filing after every check had passed. The same class as the
request-additions lock of 2026-11-24 (``request_additions._shareable``).

So the mode is set outright (the umask cannot narrow ``fchmod``) and, when
root writes, the file is handed to the job dir's owner, the child.
"""

from __future__ import annotations

import os
from pathlib import Path


def write_for_child(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` (in a job dir) whole, readable by the child
    whoever writes it: written to a temporary name, made ``0644`` and owned
    by the job dir's owner, then renamed into place."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.write(fd, text.encode("utf-8"))
        if os.geteuid() == 0:
            dst = os.stat(path.parent)
            os.fchown(fd, dst.st_uid, dst.st_gid)
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - an answer the jobs-uid child must read; it holds a job id or "none", no client text.
        os.fchmod(fd, 0o644)
    finally:
        os.close(fd)
    tmp.replace(path)
