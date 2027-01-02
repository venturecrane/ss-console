"""Where a blank DISC-001's fields sit, read from the blank itself: its layout.

The court's blank and a firm's own copy print the same form but are different
builds: the court's names its fields by its XFA tree
(``...AttyPartyInfo[0].Name[0]``) and carries Print/Save/Reset buttons; a
firm's copy can name them ``Text Field0``..``Text Field19`` and
``Check Box0``..``Check Box89``, with no buttons and one more text field (a
signature-name line). So the catalogue keeps one layout per blank, keyed by
the blank's sha256, and every layout is found the same way, never typed:

* each text field's ROLE is the label printed beside it (``FIELD_LABELS``):
  the nearest field on the label's row to its right, else the nearest field
  above or below it that it overlaps; a tie stops the build;
* each checkbox's KEY (an interrogatory number, or "4(a)(1)") is the
  catalogue's printed box its centre sits inside, on the same page;
* a push button (a /Btn field with the push-button flag: the court blank's
  Print, Save, Reset, Warning and court-link widgets) is never part of the
  layout, at any revision: it holds no value, and a firm copy that kept the
  court's buttons is the court's printed form all the same (2026-12-13: every
  fillable 2024 copy that kept them was refused as carrying widgets that are
  not form fields). A firm blank carries none: ``firm_blank.clear`` deletes
  them, with every action;
* every other widget is an extra; a firm's copy may have none.

A layout is refused unless every required role, and every box, takes exactly
one widget, and every text field takes exactly one role.

The labels are read from the page with its widgets removed (``labels_doc``):
a filled copy's typed values are part of the page's text layer, and a value
must never be read as a label (2026-12-13: a firm's filled copy was refused).

A revision the filler does not fill (DISC-001 Rev. January 1, 2008, read for
its boxes only) takes a box-only layout (``boxes_only``): its boxes and the
three caption lines a set count reads (``READ_ROLES``), every other text field
an extra.

Moved into the package from ``tools/forms/`` (2026-12-13): a firm blank's
layout is derived at run time beside the stocked copy (``firm_blank.py``).
"""

from __future__ import annotations

from typing import Any, Mapping

from document_deliverables.matter_file.papers import pdf as matter_pdf

#: Each role and the label printed beside it, whitespace normalised.
FIELD_LABELS: dict[str, str] = {
    "attorney_name": "NAME:", "bar_number": "STATE BAR NUMBER:", "firm_name": "FIRM NAME:",
    "street": "STREET ADDRESS:", "city": "CITY:", "state": "STATE:", "zip": "ZIP CODE:",
    "telephone": "TELEPHONE NO.:", "fax": "FAX NO.:", "email": "EMAIL ADDRESS:",
    "attorney_for": "ATTORNEY FOR (name):", "county": "SUPERIOR COURT OF CALIFORNIA, COUNTY OF",
    "short_title": "SHORT TITLE OF CASE:", "case_number": "CASE NUMBER:",
    "asking_party": "Asking Party:", "answering_party": "Answering Party:", "set_number": "Set No.:",
    "date": "(Date)", "definition_text": "(2) INCIDENT means (insert your definition here or",
    "signature_name": "(SIGNATURE)",
}  # fmt: skip
#: The roles a box-only layout reads (both revisions print these labels the
#: same): who asks, who answers, the set number. Never filled.
READ_ROLES = ("asking_party", "answering_party", "set_number")
#: Roles a blank may lack (the court's blank has no signature-name field).
OPTIONAL = frozenset({"signature_name"})
ROW_SLACK = 2.0  # a field "beside" a label starts at most this far left of the label's end
TIE_PT = 0.5  # two fields nearer to a label than this apart are a tie, never a pick
#: A field above or below a label names it only this close (the court form's
#: widest is the INCIDENT definition box, 21.5 points under its label's first line).
STACK_MAX_PT = 30.0
KINDS = ("court", "firm")


#: The /Ff bit that makes a /Btn field a push button (PDF 32000-1, 12.7.4.2.1).
PUSH_BUTTON_FLAG = 1 << 16


def is_push_button(w: Any) -> bool:
    """A push button: a /Btn field with the push-button flag. It holds no value
    of the form's data, so it is never a field of a layout and never an extra;
    a firm copy's are deleted from the blank derived from it
    (``form_fill.remove_push_buttons``), so no caption, image or action of the
    served matter reaches a new filing."""
    return str(w.field_type_string) in ("Button", "PushButton") and bool(int(w.field_flags or 0) & PUSH_BUTTON_FLAG)


def ws(text: str) -> str:
    return " ".join(text.split())


def _r(rect: Any) -> list[float]:
    return [round(float(v), 1) for v in rect]


def label_rects(doc: Any, roles: tuple[str, ...] | None = None) -> dict[str, tuple[int, Any]]:
    """Each role's printed label (every role, or ``roles``): (page, rectangle);
    exactly one line per label. ``doc`` is the page with its widgets removed."""
    import pymupdf

    labels = {r: t for r, t in FIELD_LABELS.items() if roles is None or r in roles}
    found: dict[str, list[tuple[int, Any]]] = {role: [] for role in labels}
    wanted = {text: role for role, text in labels.items()}
    for pi, page in enumerate(doc):
        for text, box in matter_pdf.text_lines(page):
            role = wanted.get(ws(text))
            if role:
                found[role].append((pi, pymupdf.Rect(box)))
    bad = {role: len(hits) for role, hits in found.items() if len(hits) != 1}
    if bad:
        raise ValueError(f"labels not printed exactly once: {bad}")
    return {role: hits[0] for role, hits in found.items()}


def _row_overlap(a: Any, b: Any) -> float:
    return min(a.y1, b.y1) - max(a.y0, b.y0)


def nearest_field(label: Any, fields: list[Any]) -> Any:
    """The field a label names: the nearest one beside it on its row (starting at
    the label's end), else the nearest one above or below that it overlaps
    horizontally. Two fields equally near is an error, never a pick."""
    beside = [
        (f.rect.x0 - label.x1, f)
        for f in fields
        if _row_overlap(label, f.rect) > min(label.height, f.rect.height) / 2 and f.rect.x0 >= label.x1 - ROW_SLACK
    ]
    stacked = [
        (gap, f)
        for f in fields
        if min(label.x1, f.rect.x1) > max(label.x0, f.rect.x0)
        and (gap := max(f.rect.y0 - label.y1, label.y0 - f.rect.y1, 0.0)) <= STACK_MAX_PT
    ]
    ranked = sorted(beside or stacked, key=lambda t: t[0])
    if not ranked:
        raise LookupError(f"no field beside, above or under the label at {_r(label)}")
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < TIE_PT:
        raise ValueError(f"two fields equally near the label at {_r(label)}")
    return ranked[0][1]


def assign_fields(doc: Any, labels_doc: Any = None, roles: tuple[str, ...] | None = None) -> dict[str, dict[str, Any]]:
    """role -> the text field its printed label names (name, page, rectangle).
    A required role with no field, a field two labels name, or (reading every
    role) a text field no label names stops the build. Labels are read from
    ``labels_doc`` (the same pages, widgets removed) when given; ``roles``
    reads only those roles, and leaves the other text fields unnamed."""
    labels = label_rects(doc if labels_doc is None else labels_doc, roles)
    text = {pi: [w for w in page.widgets() if w.field_type_string == "Text"] for pi, page in enumerate(doc)}
    out: dict[str, dict[str, Any]] = {}
    for role, (pi, rect) in labels.items():
        try:
            w = nearest_field(rect, text[pi])
        except LookupError:
            if role in OPTIONAL:
                continue
            raise ValueError(f"the {role} label ({FIELD_LABELS[role]}) names no field") from None
        out[role] = {"name": w.field_name, "page": pi, "rect": _r(w.rect), "label": FIELD_LABELS[role]}
    names = [f["name"] for f in out.values()]
    every = [w.field_name for on_page in text.values() for w in on_page]
    if len(set(names)) != len(names):
        raise ValueError("two labels name the same field")
    if roles is None and sorted(names) != sorted(every):
        raise ValueError(f"text fields no label names: {sorted(set(every) - set(names))}")
    return out


def _inside(rect: Any, box: list[float]) -> bool:
    cx, cy = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3]


def assign_boxes(doc: Any, printed: Mapping[str, tuple[int, list[float]]]) -> dict[str, dict[str, Any]]:
    """key -> the checkbox widget whose centre sits inside that key's printed
    box ``printed[key] = (page, rect)``; one widget per box, one box per widget."""
    out: dict[str, dict[str, Any]] = {}
    for pi, page in enumerate(doc):
        for w in page.widgets():
            if w.field_type_string != "CheckBox":
                continue
            keys = [k for k, (p, box) in printed.items() if p == pi and _inside(w.rect, box)]
            if len(keys) != 1 or keys[0] in out:
                raise ValueError(f"page {pi + 1}: the checkbox {w.field_name!r} sits in {len(keys)} printed boxes")
            out[keys[0]] = {"name": w.field_name, "page": pi, "rect": _r(w.rect)}
    missing = sorted(set(printed) - set(out))
    if missing:
        raise ValueError(f"printed boxes with no checkbox: {missing}")
    return {k: out[k] for k in printed}


def layout(
    doc: Any,
    kind: str,
    printed: Mapping[str, tuple[int, list[float]]],
    *,
    labels_doc: Any = None,
    boxes_only: bool = False,
) -> dict[str, Any]:
    """The blank's layout: its fields by role, its checkboxes by key, and the
    names of every other widget but a push button (``is_push_button``): a
    firm's copy may carry none, unless the layout is box-only (a revision read
    for its boxes and never filled)."""
    if kind not in KINDS:
        raise ValueError(f"a blank is one of {KINDS}, not {kind!r}")
    fields = assign_fields(doc, labels_doc, READ_ROLES if boxes_only else None)
    boxes = assign_boxes(doc, printed)
    known = {f["name"] for f in fields.values()} | {b["name"] for b in boxes.values()}
    extras = sorted(
        {w.field_name for page in doc for w in page.widgets() if w.field_name not in known and not is_push_button(w)}
    )
    if kind == "firm" and extras and not boxes_only:
        raise ValueError(f"a firm's blank carries widgets that are not form fields: {extras}")
    return {"kind": kind, "fields": fields, "boxes": boxes, "extras": extras}
