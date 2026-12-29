"""Every name a note to the attorney has been filed under, so a note is never read as a filed document."""

from __future__ import annotations

import fnmatch

NAME = "Check before serving.docx"
#: Every name a job has filed its notes to the attorney under, as a lower-case name pattern: this note's, and
#: the drafting lane's "<title> - <matter> - <date> - attorney notes.docx" (tasks/drafting/finish.py
#: ``_names``), found beside the drafts it was filed with. A notes file is never a
#: filed document.
NOTE_NAMES = (NAME.lower(), "* - attorney notes.docx")


def is_note(name: str) -> bool:
    """Whether a file name is one of the notes a job files beside its documents, under any name it has used."""
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for pattern in NOTE_NAMES)
