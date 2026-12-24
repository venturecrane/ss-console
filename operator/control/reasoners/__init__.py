"""The adapters behind the one Reasoner port (control/ports.py).

Everything here that would pay for a model asks :func:`refuse_in_rehearsal` first: with the rehearsal switch set no
such call is made, whoever asks.
"""

from __future__ import annotations

import os

#: The one rehearsal switch: what the seat's stand-in (workrunner_adapters/rehearse_seat.py ``ENV``) goes by. Not
#: imported from there: an Intake read runs on the seat, which has none of the workspace's code. A test holds them the same.
REHEARSAL_ENV = "OPS_REHEARSAL_CASE"


class InRehearsal(RuntimeError):
    """A paid call was asked for in a rehearsal: it was not made."""


def refuse_in_rehearsal() -> None:
    if os.environ.get(REHEARSAL_ENV):
        raise InRehearsal("in a rehearsal no model is paid")


__all__ = ["REHEARSAL_ENV", "InRehearsal", "refuse_in_rehearsal"]
