"""The voice a document is written in, added to the drafter's and the checker's briefs (2026-12-10).

Code chose it before the job ran and wrote it beside the examples as ``voice.txt``: whose document this is,
which of the firm's finished documents (under examples/voice/) carry the firm's voice and which that
attorney's own, and the attorney's recorded preferences in their own words. The words are the same block
the seat's drafting lane gives its compose call (operator_connector_sdk.library.voice.brief). A job laid out
without it (a rehearsal, a job laid out before the voice existed) is briefed exactly as before.
"""

from __future__ import annotations

from pathlib import Path

TEXT = "voice.txt"


def with_voice(brief: str, examples_dir: Path | None) -> str:
    """``brief`` with the job's voice after it, or as it was when there is none."""
    try:
        said = (examples_dir / TEXT).read_text(encoding="utf-8").strip() if examples_dir is not None else ""
    except OSError:
        said = ""
    return f"{brief.rstrip()}\n\n{said}\n" if said else brief


__all__ = ["TEXT", "with_voice"]
