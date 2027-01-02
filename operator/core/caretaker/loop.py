"""The one root loop: the env it starts from, its tick, its sleep and its stop.

Each installer gives a tick. Everything around a tick is the same for all of
them and is here: a tick that raises is logged and the next one runs, a stop is
honoured within a second, and a stop by signal ends 130 so the entrypoint does
not start an installer again on a Machine that is going down.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import time
from collections.abc import Callable
from typing import Any

#: A signalled stop. Not 0: the entrypoint's respawn loop restarts on 0.
EXIT_STOPPED = 130
#: A loop that cannot start: an env var it needs is unset.
EXIT_NOT_STARTED = 2

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"

Stop = Callable[[], bool]


def require_env(name: str, *, who: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{who}: required env var {name} is unset")
    return value


def slug_and_bucket(who: str) -> tuple[str, str]:
    """Whose Operator this is, and the vault it reads."""
    return require_env("CUSTOMER_SLUG", who=who), require_env("R2_BUCKET_CONFIG", who=who)


def poll_seconds(name: str, default: float) -> float:
    """Seconds between ticks. Not a number, or under 1 (a busy loop), is the default."""
    try:
        value = float(os.environ.get(name) or default)
    except ValueError:
        return default
    return value if value >= 1.0 else default


def vault_client(who: str) -> Any:
    """The R2 client, from the Machine's env. boto3 loads here, never at import."""
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=require_env("R2_ENDPOINT_URL", who=who),
        aws_access_key_id=require_env("R2_ACCESS_KEY_ID", who=who),
        aws_secret_access_key=require_env("R2_SECRET_ACCESS_KEY", who=who),
    )


def recorder_client(slug: str) -> Any:
    """The Recorder's client the installers write their CONFIG_WRITE rows with."""
    from core.recorder.client import audit_client_from_env

    return audit_client_from_env(customer_slug=slug)


def run_forever(tick: Callable[[], object], *, seconds: float, stop: Stop, log: logging.Logger, who: str) -> None:
    """Tick until ``stop()``. No tick ends the loop, whatever it raises."""
    while not stop():
        try:
            tick()
        except Exception:
            log.exception("%s: unexpected error in poll tick; continuing", who)
        slept = 0.0
        while slept < seconds and not stop():
            time.sleep(min(1.0, seconds - slept))
            slept += 1.0
    log.info("%s: stop requested; poll loop ending", who)


def logger_for(who: str, module_name: str) -> logging.Logger:
    """The logger an installer writes under: its own name, which its level env var
    sets; or ``__main__`` when it is the program, which the boot check looks for."""
    return logging.getLogger(module_name if module_name == "__main__" else who)


def start_logging(level_var: str) -> None:
    logging.basicConfig(level=os.environ.get(level_var, "INFO"), format=LOG_FORMAT)


def on_signal(log: logging.Logger, who: str) -> Stop:
    """Install the SIGTERM and SIGINT handlers; the answer says whether one came."""
    stopped = {"flag": False}

    def _request_stop(signum: int, _frame: Any) -> None:
        log.info("%s: received signal %s; stopping", who, signum)
        stopped["flag"] = True

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    return lambda: stopped["flag"]


def serve(
    build: Callable[[], Any],
    *,
    who: str,
    level_var: str,
    log: logging.Logger,
    once: Callable[[Any], int] | None = None,
    once_not_started: int = EXIT_NOT_STARTED,
) -> int:
    """An installer's whole command line: build it, then run it until signalled.

    ``once`` is the boot fetch: one pass, in place of the loop, whose exit code
    is its own. ``once_not_started`` is what a boot fetch that could not be
    built returns, which is 0 where a boot must go on without it.
    """
    start_logging(level_var)
    # A boot fetch keeps the default: nothing in it would read the flag, so a
    # handler would only make it deaf to a stop.
    stop = on_signal(log, who) if once is None else None
    try:
        poller = build()
    except SystemExit as exc:
        log.error("%s: startup failed: %s", who, exc)
        return EXIT_NOT_STARTED if once is None else once_not_started
    if once is not None:
        return once(poller)
    assert stop is not None
    poller.run_forever(stop=stop)
    return EXIT_STOPPED if stop() else 0


def wants_once(argv: list[str] | None, *, who: str, boot: bool = True) -> bool:
    """Whether the boot fetch was asked for. ``boot=False``: this loop has none.

    An argument it does not know is passed over, as it always was: a boot line in
    an older image must not stop an installer from starting.
    """
    parser = argparse.ArgumentParser(prog=f"python -m {who}")
    if boot:
        parser.add_argument("--once", action="store_true", help="one pass, then exit: the boot fetch")
    known, _unknown = parser.parse_known_args(argv)
    return bool(getattr(known, "once", False))
