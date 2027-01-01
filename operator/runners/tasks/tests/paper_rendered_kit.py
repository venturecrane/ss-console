"""Discovery papers as the Operator itself renders them, for the paper reader.

Each sample is markdown in the shapes the kind of work writes (the response shell's
blocks, ``served.instruction``'s labels, the form-response body from
``forms.render_body``, the code-written index of exhibits and the 2030.050
declaration), rendered to Word by the kind's own renderer (``render.render``:
``docx_format.render_document`` plus the first-page passes), with and without
a firm's house style. Every name, party and fact is invented.
"""

from __future__ import annotations

from collections.abc import Iterator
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
FORM_NUMBERS = ("1.1", "2.1", "2.2", "6.4")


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


def _section(title: str, lay: Layout) -> str:
    return f"# {title}" if lay.sections == "heading" else f"**{title}**"


def _label(text: str, lay: Layout) -> str:
    if lay.label == "heading":
        return f"### {text}"
    if lay.label == "plain":
        return text
    return f"**{text}**"


def _ident(propounding: str, responding: str, set_no: str, lay: Layout) -> str:
    rows = (("PROPOUNDING PARTY:", propounding), ("RESPONDING PARTY:", responding), ("SET NO.:", set_no))
    if lay.ident == "table":
        return "| | |\n| --- | --- |\n" + "\n".join(f"| {a} | {b} |" for a, b in rows)
    return "\n\n".join(f"{a} {b}" for a, b in rows)


def _title(text: str, lay: Layout) -> str:
    return f"# {text}" if lay.title == "heading" else f"**{text}**"


def _closing() -> str:
    return "Dated: an invented date\n\nEXAMPLE LAW GROUP\n\nBy: Alex Example\n\nAttorneys for Plaintiff PAT SAMPLE"


def _verification(lay: Layout) -> str:
    cap = (
        "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**\n\n"
        "| PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant. | Case No. 00CV000000 |\n| --- | --- |\n\n"
        if lay.verification_caption
        else ""
    )
    return (
        f"{cap}{_section('VERIFICATION', lay)}\n\n"
        "I am the plaintiff in the above-entitled action. I have read the foregoing responses and know their "
        "contents. The matters stated in them are true of my own knowledge.\n\n"
        "I declare under penalty of perjury under the laws of the State of California that the foregoing is true "
        "and correct.\n\nPAT SAMPLE"
    )


def _pos(lay: Layout) -> str:
    return (
        f"{_section('PROOF OF SERVICE', lay)}\n\n"
        "I am employed in the invented county. On `{{FILL: date of service | at service}}`, I served the "
        "foregoing document on the parties in this action by electronic service.\n\n"
        "I declare under penalty of perjury that the foregoing is true and correct."
    )


def _item(kind: str, k: int, lay: Layout, response: bool, label: str | None = None) -> list[str]:
    label = label or KINDS[kind][0]
    request = f"State each fact about invented topic {k}."
    out = [f"**{label} NO. {k}:** {request}"] if lay.label == "inline" else [_label(f"{label} NO. {k}:", lay), request]
    if not response:
        return out
    answer = (
        f"Responding Party will produce the invented records attached as Exhibit {'A' if k % 2 else 'B'}."
        if kind == "rfp"
        else "Admit."
        if kind == "rfa"
        else f"Responding Party answers: invented answer {k}."
    )
    objection = "Responding Party objects to this request as vague and overbroad."
    head = _label(f"RESPONSE TO {label} NO. {k}:", lay)
    if lay.inline_answer:
        return [*out, f"{head} {objection}", f"Without waiving these objections, {answer}"]
    return [*out, head, objection, f"Without waiving these objections, {answer}"]


def response_md(kind: str, lay: Layout, n: int = 5, label: str | None = None) -> str:
    _, plural, _ = KINDS[kind]
    parts = [
        COURT,
        _title(f"PLAINTIFF PAT SAMPLE'S RESPONSES TO DEFENDANT RIVER CO.'S {plural}, SET ONE", lay),
        _ident("Defendant RIVER CO.", "Plaintiff PAT SAMPLE", "ONE", lay),
    ]
    if lay.front:
        parts += [
            _section("PRELIMINARY STATEMENT", lay),
            "Responding party has not completed investigation of the invented facts relating to this case.",
            _section("GENERAL OBJECTIONS", lay),
            "Responding party objects to each request to the extent it seeks privileged material.",
        ]
    for k in range(1, n + 1):
        parts += _item(kind, k, lay, response=True, label=label)
    if kind == "rfp":  # the index of exhibits as exhibit_index.write lays it
        parts += [
            "INDEX OF EXHIBITS",
            "EXHIBIT A: INVENTED MEDICAL RECORDS",
            "1. Invented clinic records.pdf (Request Nos. 1, 3, 5)",
            "EXHIBIT B: INVENTED BILLS",
            "1. Invented billing ledger.pdf (Request Nos. 2, 4)",
        ]
    parts += [_closing(), _verification(lay), _pos(lay)]
    return "\n\n".join(parts) + "\n"


def set_md(kind: str, lay: Layout, n: int = 5, declaration: bool = True, label: str | None = None) -> str:
    _, plural, _ = KINDS[kind]
    parts = [
        COURT,
        _title(f"PLAINTIFF PAT SAMPLE'S {plural} TO DEFENDANT RIVER CO., SET ONE", lay),
        _ident("Plaintiff PAT SAMPLE", "Defendant RIVER CO.", "ONE", lay),
        _section("DEFINITIONS", lay),
        '"INCIDENT" means the invented event described in the complaint.',
        '"YOU" and "YOUR" mean Defendant RIVER CO. and its agents.',
    ]
    for k in range(1, n + 1):
        parts += _item(kind, k, lay, response=False, label=label)
    parts.append(_closing())
    if kind == "srog" and declaration:  # the 2030.050 declaration as render._fill_decl leaves it
        parts += [
            "# DECLARATION FOR ADDITIONAL DISCOVERY (CODE CIV. PROC. § 2030.050)",
            "I, Alex Example, declare: I am an attorney for Plaintiff.",
            f"I am propounding to Defendant RIVER CO. the attached set of {n} special interrogatories.",
            "I declare under penalty of perjury that the foregoing is true and correct.",
        ]
    parts.append(_pos(lay))
    return "\n\n".join(parts) + "\n"


def form_md(lay: Layout) -> str:
    """A form interrogatory response: the body laid out by ``forms.render_body``."""
    from tasks.drafting.forms import answers, render_body

    policy = render_body.policy_from_mapping(
        {
            "sentences": {
                "none": "Invented sentence: no.",
                "no_information": "Invented sentence: not known after a diligent search.",
                "not_applicable": "Invented sentence: does not apply.",
            }
        }
    )
    cite = {"file": "f1.pdf", "page": 2, "excerpt": "an invented excerpt"}
    raw = [
        {"number": "1.1", "kind": "answered", "items": [{"name": "Invented Person", "text": "Invented helper", "cites": [cite]}]},
        {"number": "2.1", "kind": "none"},
        {"number": "2.2", "kind": "no_information"},
        {
            "number": "6.4",
            "kind": "answered",
            "items": [
                {"name": f"Invented Provider {i}", "parts": {k: {"text": f"value {i}{k}", "cites": [cite]} for k in "abcd"}}
                for i in (1, 2)
            ],
        },
    ]  # fmt: skip
    ans = answers.parse_section({"answers": raw}, list(FORM_NUMBERS))
    body = render_body.to_markdown(render_body.render(list(FORM_NUMBERS), ans, policy))
    parts = [
        COURT,
        _title("PLAINTIFF PAT SAMPLE'S RESPONSES TO DEFENDANT RIVER CO.'S FORM INTERROGATORIES, SET ONE", lay),
        _ident("Defendant RIVER CO.", "Plaintiff PAT SAMPLE", "ONE", lay),
        body.strip(),
        _closing(),
        _verification(lay),
        _pos(lay),
    ]
    return "\n\n".join(parts) + "\n"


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


def samples(n: int = 5) -> Iterator[Sample]:
    keys = tuple(str(k) for k in range(1, n + 1))
    for lname, lay in LAYOUTS.items():
        for kind, (_, _, typ) in KINDS.items():
            yield Sample(f"response-{kind}-{lname}", "discovery_response", f"responses_to_{typ}", keys,
                         response_md(kind, lay, n), lay.house)  # fmt: skip
            yield Sample(f"set-{kind}-{lname}", "discovery_set", typ, keys, set_md(kind, lay, n), lay.house)
        if lay.label not in ("inline", "heading", "plain") and not lay.inline_answer:
            yield Sample(f"response-form-{lname}", "discovery_response", "responses_to_form_interrogatories",
                         FORM_NUMBERS, form_md(lay), lay.house)  # fmt: skip


def fmt(house: bool) -> dict[str, Any]:
    """The firm's authored format block, or only a font and size (no layout)."""
    return firm_data()["format"] if house else {"font": "Arial", "size_pt": 12}


def render(sample: Sample, out_dir: Path) -> Path:
    from tasks.drafting import render as render_mod

    path, _ = render_mod.render(sample.md, sample.cls, out_dir / f"{sample.name}.docx", fmt(sample.house))
    return path


__all__ = ["KINDS", "LAYOUTS", "Layout", "Sample", "form_md", "render", "response_md", "samples", "set_md"]
