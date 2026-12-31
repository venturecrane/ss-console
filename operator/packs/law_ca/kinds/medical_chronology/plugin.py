"""A medical chronology: the law pack's chronology job (packs/law_ca/chronology/task.py), with this kind's words.

Its words to the firm (the marks in the chronology, the review notes, the billing worksheet, the file
names) are notes.toml's, beside kind.toml; its questions and stops are kind.toml's.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.chronology import task

TASK = task.Chronology(Path(__file__).parent)
run_step = TASK.run_step
check_step = TASK.check_step
