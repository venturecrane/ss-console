"""Script actions that are the world sending the runner a signal. Builder B owns this file from here.

Each is one ``signals.receive`` on the primary task, keyed by the action's place
in the script, so the payload shapes are the ones core/signals.py documents.
Like a real person replying, each echoes the id of the request it answers:
the client the question's wait id (from what the responder delivered), the
approver and the helper the id in the request delivered to them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from document_deliverables.runs.core import responses, signals
from document_deliverables.runs.standins.people import StandinApprover, StandinHelper
from document_deliverables.runs.standins.responder import FileResponder
from document_deliverables.runs.reference.scenarios import schema

if TYPE_CHECKING:
    from document_deliverables.runs.reference.harness import Driver


def _send(driver: Driver, index: int, payload: dict[str, Any], idem_key: str | None = None) -> None:
    signals.receive(
        driver.store,
        task_id=driver.primary,
        idem_key=idem_key or f"{driver.row.id}:script:{index}",
        payload=payload,
        now=driver.clock.now(),
    )


def _question_wait(driver: Driver, code: str) -> int | None:
    """The wait id of the newest question for ``code`` the client was sent, if any."""
    responder = driver.ports.responder
    if not isinstance(responder, FileResponder):
        raise TypeError("the harness answers through the responder stand-in")
    found = None
    for sent in responder.sent():
        task, _gen, which = responses.parse_idem_key(sent["idem_key"])
        if task == driver.primary and which == "need_something" and sent["code"] == code:
            found = int(sent["idem_key"].split(":")[3])
    return found


def _with_wait(driver: Driver, payload: dict[str, Any]) -> dict[str, Any]:
    wait = _question_wait(driver, str(payload.get("code")))
    return payload if wait is None or "wait" in payload else {**payload, "wait": wait}


def _approval_wait(driver: Driver) -> int | None:
    approver = driver.ports.approver
    if not isinstance(approver, StandinApprover):
        raise TypeError("the harness approves through the approver stand-in")
    return approver.echo(driver.primary, "wait")


def _help_id(driver: Driver) -> int | None:
    helper = driver.ports.helper
    if not isinstance(helper, StandinHelper):
        raise TypeError("the harness helps through the helper stand-in")
    return helper.echo(driver.primary, "help")


def answer_client(driver: Driver, action: schema.AnswerClient, index: int) -> None:
    _send(driver, index, _with_wait(driver, {"type": "answer", "code": action.code, "value": action.value}))


def approve(driver: Driver, action: schema.Approve, index: int) -> None:
    _send(driver, index, {"type": "approval", "approved": True, "wait": _approval_wait(driver)})


def refuse(driver: Driver, action: schema.Refuse, index: int) -> None:
    _send(driver, index, {"type": "approval", "approved": False, "wait": _approval_wait(driver)})


def helper_clear(driver: Driver, action: schema.HelperClear, index: int) -> None:
    _send(driver, index, {"type": "help_clear", "clearance": action.clearance, "help": _help_id(driver)})


def helper_step_in(driver: Driver, action: schema.HelperStepIn, index: int) -> None:
    _send(driver, index, {"type": "help_step_in", "result": action.result, "help": _help_id(driver)})


def helper_silent(driver: Driver, action: schema.HelperSilent, index: int) -> None:
    """The helper does not answer: nothing happens, which is the point."""


def stop(driver: Driver, action: schema.Stop, index: int) -> None:
    _send(driver, index, {"type": "stop"})


def rerun(driver: Driver, action: schema.Rerun, index: int) -> None:
    _send(driver, index, {"type": "rerun", "inputs": dict(action.inputs)})


def raw_signal(driver: Driver, action: schema.Signal, index: int) -> None:
    """A raw signal as the row writes it; an answer is given the wait id the client would echo."""
    payload = dict(action.payload)
    if payload.get("type") == "answer":
        payload = _with_wait(driver, payload)
    _send(driver, index, payload, idem_key=action.idem_key)
