"""The one subprocess seam.

Every external call `fleet` makes (flyctl, wrangler, aws, crane, the boot smoke
script) goes through :class:`CommandRunner`, so the tests replace exactly one
object and the classification of "the tool broke" lives in one place.

THE THREE OUTCOMES A ROLLOUT DISTINGUISHES. A seat check can PASS, FAIL (the
seat is genuinely unhealthy, so the release is rolled back), or end in a
TOOLING ERROR (ssh hung, the Fly agent errored, wrangler could not reach D1).
Only a FAIL may roll a seat back: rolling back on a tooling error would act on
a guess, and on 2026-10-18 a single hung ssh would have reverted a healthy seat.
A command that overruns its timeout, or cannot be started at all, raises
:class:`ToolingError` here; callers decide what a non-zero exit means.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Mapping, Protocol, Sequence

from . import signals


class ToolingError(RuntimeError):
    """A tool failed to give an answer (timeout, not installed, transport error)."""


class CommandTimeout(ToolingError, TimeoutError):
    """A command overran its budget and was killed. A TimeoutError too, so
    signals.changing can tell it from a command that answered, without importing this
    module: a seat-changing command cut off here may still be changing the seat at Fly."""


class Refusal(RuntimeError):
    """A check said no. Nothing was touched; the reason is the message."""


@dataclass(frozen=True)
class Result:
    rc: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.rc == 0

    @property
    def text(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


class Runner(Protocol):
    def run(
        self,
        argv: Sequence[str],
        *,
        input_text: str | None = None,
        timeout: float = 120,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> Result: ...


# How often a running command looks for a cancel: a worker thread hears no signal.
CANCEL_POLL_S = 0.2


class CommandRunner:
    """Run a command with a wall-clock budget; never via a shell.

    A cancelled run (signals.CANCELLED) stops its children rather than waiting
    them out: the command running when the cancel lands is killed and reaped
    before the cancel goes on unwinding (Terminated in the main thread,
    Cancelled in a worker), so a step that is reported stopped has no child
    left changing anything. A worker thread starts no NEW command after the
    cancel. Bookkeeping and cleanup (signals.unwinding: every D1 call, clearing
    this run's marker) always run, never killed for the cancel, each capped at
    signals.UNWIND_TIMEOUT_S once the run is cancelled.
    """

    def run(
        self,
        argv: Sequence[str],
        *,
        input_text: str | None = None,
        timeout: float = 120,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> Result:
        worker = threading.current_thread() is not threading.main_thread()
        cleanup = signals.is_unwinding()
        if worker:
            signals.refuse_new_work()
        if cleanup and signals.CANCELLED.is_set():
            timeout = min(timeout, signals.UNWIND_TIMEOUT_S)
        watch = not cleanup and (worker or not signals.CANCELLED.is_set())
        full_env = {**os.environ, **(env or {})}
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv list, never a shell
                list(argv),
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=cwd,
                env=full_env,
            )
        except OSError as exc:
            raise ToolingError(f"could not run {argv[0]}: {exc}") from exc
        try:
            out, err = self._communicate(proc, input_text, timeout, watch)
        except subprocess.TimeoutExpired as exc:
            raise CommandTimeout(f"{argv[0]} gave no answer in {timeout:.0f}s ({' '.join(argv[:3])} ...)") from exc
        return Result(proc.returncode, out or "", err or "")

    @staticmethod
    def _communicate(
        proc: subprocess.Popen[str], input_text: str | None, timeout: float, watch: bool
    ) -> tuple[str, str]:
        deadline = time.monotonic() + timeout
        pending = input_text
        try:
            while True:
                left = deadline - time.monotonic()
                try:
                    return proc.communicate(pending, timeout=max(0.0, min(CANCEL_POLL_S, left)))
                except subprocess.TimeoutExpired:
                    pending = None  # sent with the first call; a retry may not send it again
                    if watch:
                        signals.check()
                    if time.monotonic() >= deadline:
                        raise
        except BaseException:
            proc.kill()
            proc.communicate()  # reap it: the step is stopped only once its child is gone
            raise


# Output that means the TRANSPORT failed, not the thing being asked about. Fly's
# agent and ssh layer, and wrangler's API layer, print these; a check whose
# command failed with one of them returned no verdict.
TRANSPORT_MARKERS: tuple[str, ...] = (
    "context deadline exceeded",
    "connection refused",
    "connection reset",
    "i/o timeout",
    "error connecting to",
    "failed to connect",
    "tunnel unavailable",
    "agent error",
    "agent not running",
    "failed to start agent",
    "ssh: handshake failed",
    "unexpected eof",
    # Go's net/http names a connection the server dropped mid-response as a bare
    # EOF after the URL: `Get "https://api.machines.dev/...": EOF`.
    '": eof',
    "temporary failure in name resolution",
    "no such host",
    "502 bad gateway",
    "503 service unavailable",
    "authentication error",
    "fetch failed",
    "econnreset",
    # Go's HTTP/2 client names a stream the server reset as
    # `stream error: stream ID 1; INTERNAL_ERROR; received from peer`. On
    # 2026-11-12 the Machines API answered two of five `fly machines list`
    # calls that way, and each one ended a smd-guide release before it began.
    "stream error: stream id",
)


def looks_like_transport_failure(result: Result) -> bool:
    low = result.text.lower()
    return any(marker in low for marker in TRANSPORT_MARKERS)


# The image build's own transport failures: every TRANSPORT_MARKERS entry plus
# the remote builder's gRPC stream dropping mid-build. On 2026-11-04 two of three
# `fly deploy --build-only --push` runs died at the final chmod layer with
# `rpc error: code = Unavailable desc = error reading from server: EOF`, which
# decides nothing about the image. Kept apart from TRANSPORT_MARKERS because
# classify_deploy reads that list for SEAT rollouts, whose classification must
# not move.
BUILD_TRANSPORT_MARKERS: tuple[str, ...] = TRANSPORT_MARKERS + ("code = unavailable", "error reading from server")


def looks_like_build_transport_failure(result: Result) -> bool:
    low = result.text.lower()
    return any(marker in low for marker in BUILD_TRANSPORT_MARKERS)


def require_ok(result: Result, what: str) -> Result:
    """Raise :class:`ToolingError` (naming ``what``) unless the command exited 0."""
    if not result.ok:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise ToolingError(f"{what} failed (rc={result.rc}): {' / '.join(tail)}")
    return result
