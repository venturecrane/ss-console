"""The transcription's required ``HANDWRITING:`` field becomes the chronology's page mark (``stages/vision``)."""

from __future__ import annotations

from document_deliverables.matter_file.stages import vision


def test_the_chronology_page_mark_is_unchanged():
    """The chronology keeps its own reading of the field: ``[handwritten]`` on
    yes, nothing on no, and a reply without the field marked handwritten."""
    assert vision.handwriting_field("HANDWRITING: yes\nBP 142/102") == "[handwritten]\nBP 142/102"
    assert vision.handwriting_field("HANDWRITING: no\nBP 142/102") == "BP 142/102"
    assert vision.handwriting_field("BP 142/102") == "[handwritten]\nBP 142/102"
    assert vision.handwriting_field(vision.FAILED) == vision.FAILED
