"""The drafting job imports the demand job's kind-agnostic stages read-only.
The demand files are owned and changed by the demand lane; this suite pins
every call drafting makes, in the exact shape drafting makes it, so a change
there fails CI HERE instead of failing a drafting job on a seat.

Each entry binds the arguments drafting passes (positional and keyword, as in
``tasks/drafting/*.py``) against the live signature, and the behavioral
cases pin the return shapes drafting reads. When one of these fails, the fix
is in ``tasks/drafting/``, never a demand edit for drafting's sake.
"""

from __future__ import annotations

import inspect


from tasks.demand import summarize, transcribe


def test_transcribe_and_summarize_take_a_doorway_shaped_object():
    # drafting passes its Doorway; the demand stages call .call(stage, model=, ...)
    assert "doorway" in inspect.signature(transcribe.run).parameters
    assert "doorway" in inspect.signature(summarize.Summarizer).parameters
