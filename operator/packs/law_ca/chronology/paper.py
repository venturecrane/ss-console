"""The review notes and the billing worksheet: Word files code writes with the standard library only.

Every sentence in them is the kind's own (``notes.toml`` beside its ``kind.toml``) with code's values put
in; no agent writes a word of either. The billing worksheet lists each charge once (a charge printed on an
itemized statement, a later statement and a claim form of one provider is one charge: one provider, date of service,
code and amount; lines of one document are never merged) and
totals the charges only; an amount the page shows as a payment, adjustment or balance is listed apart, untotalled.
"""

from __future__ import annotations

import io
import zipfile
from html import escape
from typing import Any

from packs.law_ca.chronology import values

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

Block = tuple[str, Any]  # ("title"|"heading"|"line", text) or ("table", [[cell, ...], ...])


def _p(text: str, *, bold: bool = False) -> str:
    run = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return f'<w:p><w:r>{run}<w:t xml:space="preserve">{escape(text, quote=False)}</w:t></w:r></w:p>'


def _table(rows: list[list[str]]) -> str:
    borders = "".join(
        f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    head = f'<w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{borders}</w:tblBorders></w:tblPr>'
    body = "".join(
        "<w:tr>" + "".join(f"<w:tc>{_p(c, bold=i == 0)}</w:tc>" for c in row) + "</w:tr>" for i, row in enumerate(rows)
    )
    return f"<w:tbl>{head}{body}</w:tbl>"


def docx(blocks: list[Block]) -> bytes:
    """The blocks as a Word file's bytes; the same blocks always make the same bytes."""
    body = []
    for kind, value in blocks:
        if kind == "table":
            body.append(_table(value))
        else:
            body.append(_p(str(value), bold=kind in ("title", "heading")))
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{"".join(body)}<w:sectPr/></w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for part, data in (("[Content_Types].xml", _CONTENT_TYPES), ("_rels/.rels", _RELS), ("word/document.xml", xml)):
            z.writestr(zipfile.ZipInfo(part, date_time=(1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def _where(file: Any, page: Any) -> str:
    return f"{file} p. {page}"


def _unconfirmed(said: dict[str, str], f: dict[str, Any]) -> str:
    """A value not confirmed against its page; when it equals another kind of date or amount on the page,
    the sentence names that kind."""
    where, what, written = _where(f["file"], f["page"]), said[f"field_{f['field']}"], f["written"]
    if f.get("matched"):
        kind = said[f"{f['field']}_kind_{f['matched']}"]
        return said["unconfirmed_other_line"].format(where=where, what=what, written=written, kind=kind)
    return said["unconfirmed_line"].format(where=where, what=what, written=written)


def _unshown(said: dict[str, str], f: dict[str, Any]) -> str:
    """A page whose picture could not be made: with the reason when the result keeps one, and whether its text
    was checked or it was not read at all."""
    where = _where(f["file"], f["page"])
    if not f.get("reason"):
        return said["unshown_line"].format(where=where)
    line = "unshown_text_checked_line" if f.get("text_checked") else "unshown_not_read_line"
    return said[line].format(where=where, reason=f["reason"])


def review_notes(said: dict[str, str], found: dict[str, Any]) -> bytes:
    """The review notes: each section the kind declares, with code's findings under it, in a fixed order."""
    blocks: list[Block] = [("title", said["notes_title"]), ("line", said["notes_lead"])]
    measured = [("line", line) for b in found.get("bar") or [] for line in bar_lines(said, b)]
    sections = (
        ("unconfirmed", lambda f: _unconfirmed(said, f)),
        (
            "unread_billing",
            lambda f: said["unread_billing_line" if f["written"] else "unread_billing_blank_line"].format(
                where=_where(f["file"], f["page"]), written=f["written"]
            ),
        ),
        ("from_image", lambda f: said["from_image_line"].format(row=f["row"], source=f["source"])),
        ("left_out", lambda f: said[f"left_out_{f['code']}"].format(where=_where(f["file"], f["page"]))),
        ("unnamed_files", lambda f: said["unnamed_file_line"].format(file=f["file"])),
        ("unreported_kept", lambda f: said["unreported_kept_line"].format(where=_where(f["file"], f["page"]))),
        ("unshown", lambda f: _unshown(said, f)),
        ("co_clients", lambda f: said["co_client_line"].format(**f)),
        ("not_written", lambda f: said["not_written_line" if f["date"] else "not_written_undated_line"].format(**f)),
        ("empty_reads", lambda f: said["empty_read_line" if f["date"] else "empty_read_undated_line"].format(**f)),
        (
            "exhibits_too_large",
            lambda f: said[f"exhibit_{f.get('reason', 'too_large')}_line"].format(where=_where(f["file"], f["page"])),
        ),
        ("set_aside", lambda f: said[f"set_aside_{f['reason']}"].format(file=f["file"])),
        ("not_read", lambda f: said[f"not_read_{f['reason']}"].format(file=f["file"])),
        ("words", lambda f: said[f"word_{f['reason']}"].format(file=f["file"])),
        ("duplicates", lambda f: said["duplicate_line"].format(file=f["file"], kept=f["kept"])),
        (
            "grouping",
            lambda f: said["grouping_line"].format(
                level=said[f"grouping_level_{f['level']}"],
                **{k: f[k] for k in ("lists", "system_rows", "facility_rows")},
            ),
        ),
    )
    for section, line in sections:
        items = found.get(section) or []
        if items:
            blocks.append(("heading", said[f"heading_{section}"]))
            blocks += [("line", line(f)) for f in items]
    if len(blocks) == 2:
        blocks.append(("line", said["notes_nothing"]))
    return docx(blocks[:2] + measured + blocks[2:])


def bar_lines(said: dict[str, str], bar: dict[str, Any]) -> list[str]:
    """Every reading of the bar's measure as found (measure.py), what was repaired, and what was judged, in the
    kind's words; a person's check said when one cleared a hold."""
    out = [_bar_lead(said, bar)]
    for n, r in enumerate(bar.get("readings") or [], start=1):
        out.append(said["bar_reading_line"].format(n=n, **r))
        if r.get("partial"):
            out.append(said["bar_partial_line"].format(n=n, partial=r["partial"]))
    fixed = bar.get("repaired") or {}
    if fixed.get("facts"):
        out.append(said["bar_repaired_line"].format(**fixed))
    judged = bar.get("judged") or {}
    verdict = said["bar_met" if bar.get("met") else "bar_not_met"]
    if bar.get("basis") == "rate" and judged:
        shares = {"missing_share": f"{judged['missing_rate']:.2%}", "wrong_share": f"{judged['wrong_rate']:.2%}"}
        out.append(said["bar_rate_line"].format(verdict=verdict, **judged, **shares))
    elif bar.get("basis") == "whole":
        out.append(said["bar_whole_line"].format(verdict=verdict))
    elif bar.get("basis") == "void":
        out.append(said["bar_void_line"])
    if bar.get("checked_by_smd"):
        out.append(said["bar_checked_line"])
    return out


def _bar_lead(said: dict[str, str], bar: dict[str, Any]) -> str:
    """How many readings were made and how many of the chronology's visits they read: only what the bar records.
    Readings of a sample read different visits; a whole job's later reading reads again visits already read."""
    found = [r.get("visits") or 0 for r in bar.get("readings") or []]
    visits = sum(found) if bar.get("basis") == "rate" else max(found, default=0)
    if bar.get("visits_all"):
        return said["bar_lead"].format(readings=len(found), visits=visits, total=bar["visits_all"])
    return said["bar_lead_uncounted"].format(readings=len(found), visits=visits)


def _identity(line: dict[str, Any]) -> tuple[str, str, str, int] | None:
    """A charge as code tells one from another: who billed it (its provider, or its file when none is known, so
    two unattributed files never share a charge), its date of service, code and amount; None when it prints no
    date or no code, so it is never taken for another line."""
    code = " ".join(str(line.get("code") or "").upper().split())
    if not line.get("date") or not code:
        return None
    return (str(line.get("provider") or f"file:{line['file']}"), line["date"], code, line["amount_cents"])


def charges(lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Each charge once, at the first document it was seen in, with the other documents reprinting it as
    ``also``; and apart, the lines the page shows as a payment, adjustment, balance or other amount
    (``matched``). Within one document every line is its own charge (two units on pages 1 and 2 of one
    statement are two); only another document of the same provider (a later statement, a claim form) printing
    the same charge again is the same one."""
    apart = [line for line in lines if line.get("matched")]
    out: list[dict[str, Any]] = []
    by_identity: dict[tuple[str, str, str, int], list[dict[str, Any]]] = {}
    seen: dict[tuple[Any, ...], int] = {}
    for line in (x for x in lines if not x.get("matched")):
        identity = _identity(line)
        if identity is None:
            out.append({**line, "also": []})
            continue
        k = seen.get((*identity, line["file"]), 0)
        seen[(*identity, line["file"])] = k + 1
        group = by_identity.setdefault(identity, [])
        if k < len(group):
            group[k]["also"].append((line["file"], line["page"]))
            group[k]["unconfirmed"] = bool(group[k].get("unconfirmed")) and bool(line.get("unconfirmed"))
        else:
            group.append({**line, "also": []})
            out.append(group[-1])
    return out, apart


def _cells(said: dict[str, str], line: dict[str, Any]) -> list[str]:
    amount = values.money(line["amount_cents"])
    if line.get("unconfirmed"):
        amount += " " + said["worksheet_unconfirmed"]
    where = _where(line["file"], line["page"])
    if line.get("also"):
        where += "; " + said["worksheet_also_on"].format(where=", ".join(_where(f, p) for f, p in line["also"]))
    return [values.us_date(line.get("date")), line["code"], line["description"], amount, where]


def _order(line: dict[str, Any]) -> tuple[str, str, int]:
    return (line.get("date") or "", line["file"], line["page"])


def worksheet(said: dict[str, str], lines: list[dict[str, Any]]) -> bytes:
    """The billing worksheet: one row per charge code kept, code's total of the charges, and apart the amounts
    the page shows are not charges."""
    kept, apart = charges(lines)
    rows = [said["worksheet_columns"].split("|")] + [_cells(said, line) for line in sorted(kept, key=_order)]
    blocks: list[Block] = [
        ("title", said["worksheet_title"]),
        ("table", rows),
        ("line", said["worksheet_total"].format(total=values.money(sum(line["amount_cents"] for line in kept)))),
    ]
    if any(line.get("unconfirmed") for line in kept):
        blocks.append(("line", said["worksheet_total_unconfirmed"]))
    if apart:
        blocks.append(("heading", said["worksheet_apart_heading"]))
        for line in sorted(apart, key=_order):
            kind = said[f"amount_kind_{line['matched']}"]
            blocks.append(("line", said["worksheet_apart_line"].format(kind=kind, row=" | ".join(_cells(said, line)))))
    return docx(blocks)
