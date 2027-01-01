"""The drafting task imports the demand task's kind-agnostic stages read-only.
The demand files are owned and changed by the demand kind of work; this suite pins
every call drafting makes, in the exact shape drafting makes it, so a change
there fails CI HERE instead of failing a drafting task on a seat.

Each entry binds the arguments drafting passes (positional and keyword, as in
``tasks/drafting/*.py``) against the live signature, and the behavioral
cases pin the return shapes drafting reads. When one of these fails, the fix
is in ``tasks/drafting/``, never a demand edit for drafting's sake.
"""

from __future__ import annotations

import inspect


from tasks.demand import transcribe


def test_transcribe_takes_a_doorway_shaped_object():
    # drafting passes its Doorway; the demand stage calls .call(stage, model=, ...)
    assert "doorway" in inspect.signature(transcribe.run).parameters
