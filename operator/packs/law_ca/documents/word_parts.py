"""The pack's one guarded reader of a Word file's XML parts (format_check.py, rendered.py, every format reader).

A model-written Word file is untrusted. ``part`` refuses a part far larger than any real document's, and any
part declaring a DOCTYPE or an entity, before expat reads it (expat resolves no external entity); ``parse``
parses only what ``part`` gave. The jobs venv carries no defusedxml, so this is the overlay's own rule
(hermes-smd-overlay/establish_intake/safe_package.py), kept in one place.
"""

from __future__ import annotations

import re
import zipfile

# stdlib ElementTree because the jobs venv carries no defusedxml: part() refuses any DOCTYPE or ENTITY and caps
# each part's size before parsing, and expat resolves no external entity (as hermes-smd-overlay safe_package.py).
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

#: The most of one XML part code reads.
MAX_PART_BYTES = 64 * 1024 * 1024
#: A declaration that could expand into more than the file holds: refused before parsing.
_DECLARED = re.compile(rb"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)


def part(parts: zipfile.ZipFile, name: str) -> bytes | None:
    """One part of an untrusted Word file as its bytes, or None: absent, too large, or declaring a DOCTYPE or
    an entity."""
    try:
        if parts.getinfo(name).file_size > MAX_PART_BYTES:
            return None
        data = parts.read(name)
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    return data if declares_nothing(data) else None


def declares_nothing(data: bytes) -> bool:
    """Whether a part's bytes carry no DOCTYPE and no entity, so expat may read them."""
    return _DECLARED.search(data) is None


def parse(data: bytes | None) -> ElementTree.Element | None:
    """A part ``part`` gave, parsed, or None."""
    if data is None:
        return None
    try:
        return ElementTree.fromstring(data)  # a DOCTYPE or ENTITY was refused by part()
    except ElementTree.ParseError:
        return None


__all__ = ["MAX_PART_BYTES", "declares_nothing", "parse", "part"]
