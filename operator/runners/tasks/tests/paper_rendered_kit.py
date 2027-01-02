"""Discovery papers as the Operator itself renders them, for the paper reader.

Each sample is markdown in the shapes the kind of work writes (the response shell's
blocks, ``served.instruction``'s labels, the form-response body from
``forms.render_body``, the code-written index of exhibits and the 2030.050
declaration), rendered to Word by the kind's own renderer (``render.render``:
``docx_format.render_document`` plus the first-page passes), with and without
a firm's house style. Every name, party and fact is invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drafting_testkit import firm_data

#: label word, plural title words, paper type, response class
KINDS: dict[str, tuple[str, str, str]] = {
    "srog": ("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", "special_interrogatories"),
    "rfp": ("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", "requests_for_production"),
    "rfa": ("REQUEST FOR ADMISSION", "REQUESTS FOR ADMISSION", "requests_for_admission"),
}


@dataclass(frozen=True)
class Layout:
    """One way the kind of work may lay a paper out."""

    #: How an item label is marked: "bold" (**LABEL NO. 1:**), "heading"
    #: (### LABEL NO. 1:), "plain" (no markup), "inline" (bold label, then the
    #: request's words in the same paragraph).
    label: str = "bold"
    #: The title as a bold line or a "#" heading.
    title: str = "bold"
    #: The identification lines as a table ("table") or as lines ("lines").
    ident: str = "table"
    #: A response's words start on its heading's line.
    inline_answer: bool = False
    #: Front sections: preliminary statement and general objections.
    front: bool = True
    #: Section titles as "#" headings ("heading") or bold lines ("bold").
    sections: str = "heading"
    #: The verification page carries its own caption (the response shell does).
    verification_caption: bool = True
    #: The firm's house style (enforced layout) or the product default.
    house: bool = True


LAYOUTS: dict[str, Layout] = {
    "shell": Layout(),
    "heading_labels": Layout(label="heading", title="heading"),
    "plain_labels": Layout(label="plain"),
    "inline_request": Layout(label="inline"),
    "inline_answer": Layout(inline_answer=True),
    "ident_lines": Layout(ident="lines", sections="bold"),
    "no_front": Layout(front=False, verification_caption=False),
    "default_style": Layout(house=False),
}

COURT = (
    "Alex Example, Esq. (SBN 000001)\n\nEXAMPLE LAW GROUP\n\nAttorneys for Plaintiff PAT SAMPLE\n\n"
    "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**\n\n**COUNTY OF EXAMPLETOWN**\n\n"
    "| PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant. | Case No. 00CV000000 |\n| --- | --- |\n"
)


@dataclass(frozen=True)
class Sample:
    name: str
    cls: str
    #: The paper type the reader must find.
    type: str
    #: The item keys the reader must find, in order.
    keys: tuple[str, ...]
    md: str
    house: bool


def fmt(house: bool) -> dict[str, Any]:
    """The firm's authored format block, or only a font and size (no layout)."""
    return firm_data()["format"] if house else {"font": "Arial", "size_pt": 12}


def render(sample: Sample, out_dir: Path) -> Path:
    from tasks.drafting import render as render_mod

    path, _ = render_mod.render(sample.md, sample.cls, out_dir / f"{sample.name}.docx", fmt(sample.house))
    return path
