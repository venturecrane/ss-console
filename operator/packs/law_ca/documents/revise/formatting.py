"""Whether a document has a caption, and how that was found."""

from __future__ import annotations


# ---- the part asked of, and its property written ---------------------------------------------------------------


CAPTION_EVIDENCE = ("court", "case_number")


def caption_evidence(data: bytes) -> tuple[bool, str]:
    """Whether the document has a caption, and how that was found, as a code: a caption is a court line or a case
    number read as caption fields (units.py), ``fields:<names>``. A title alone (an all-capital line naming a brief,
    memorandum, requests or responses) is any document's heading, never a caption: ``title_only``; ``none``."""
    from packs.law_ca.documents.revise import units as units_mod

    names = sorted(c.label for c in units_mod.read(data).units if c.kind == "caption")
    if any(n in CAPTION_EVIDENCE for n in names):
        return True, "fields:" + "+".join(names)
    return False, "title_only" if names else "none"


__all__ = ["CAPTION_EVIDENCE", "caption_evidence"]
