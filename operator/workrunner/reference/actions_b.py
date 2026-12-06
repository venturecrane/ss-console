"""Script actions that are the world sending the runner a signal. Builder B owns this file from here.

Each is one ``signals.receive`` on the primary job, keyed by the action's place
in the script, so the payload shapes are the ones core/signals.py documents.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from workrunner.core import signals
from workrunner.reference.scenarios import schema

if TYPE_CHECKING:
    from workrunner.reference.harness import Driver


def _send(driver: Driver, index: int, payload: dict[str, Any], idem_key: str | None = None) -> None:
    signals.receive(
        driver.store,
        job_id=driver.primary,
        idem_key=idem_key or f"{driver.row.id}:script:{index}",
        payload=payload,
        now=driver.clock.now(),
    )


def answer_client(driver: Driver, action: schema.AnswerClient, index: int) -> None:
    _send(driver, index, {"type": "answer", "code": action.code, "value": action.value})


def approve(driver: Driver, action: schema.Approve, index: int) -> None:
    _send(driver, index, {"type": "approval", "approved": True})


def refuse(driver: Driver, action: schema.Refuse, index: int) -> None:
    _send(driver, index, {"type": "approval", "approved": False})


def helper_clear(driver: Driver, action: schema.HelperClear, index: int) -> None:
    _send(driver, index, {"type": "help_clear", "clearance": action.clearance})


def helper_step_in(driver: Driver, action: schema.HelperStepIn, index: int) -> None:
    _send(driver, index, {"type": "help_step_in", "result": action.result})


def helper_silent(driver: Driver, action: schema.HelperSilent, index: int) -> None:
    """The helper does not answer: nothing happens, which is the point."""


def stop(driver: Driver, action: schema.Stop, index: int) -> None:
    _send(driver, index, {"type": "stop"})


def rerun(driver: Driver, action: schema.Rerun, index: int) -> None:
    _send(driver, index, {"type": "rerun", "inputs": dict(action.inputs)})


def raw_signal(driver: Driver, action: schema.Signal, index: int) -> None:
    _send(driver, index, dict(action.payload), idem_key=action.idem_key)
