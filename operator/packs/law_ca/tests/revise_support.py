"""Invented Word files for the revision tests, built from their parts with the standard library.

Two documents, both made up: pleading-style responses to special interrogatories (a caption table, bold
labels, objection and answer paragraphs, a highlighted answer, double spacing, a signature table, an exhibit
index, notes for the attorney, line-numbered pleading paper) and a mediation brief with styled headings.
"""

from __future__ import annotations

import io
import zipfile

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
)
DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>'
LABEL_PPR = '<w:pPr><w:keepNext/><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
BOLD = "<w:rPr><w:b/></w:rPr>"
PLAIN = '<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr>'
HIGHLIGHT = '<w:rPr><w:highlight w:val="yellow"/><w:sz w:val="24"/></w:rPr>'
SECT = (
    '<w:sectPr><w:lnNumType w:countBy="1" w:restart="newPage"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
)
STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles {NS}><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
    "<w:rPr><w:b/><w:caps/></w:rPr></w:style></w:styles>"
)
SETTINGS = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {NS}><w:zoom w:percent="100"/></w:settings>'
)
TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
)
RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'officeDocument" Target="word/document.xml"/></Relationships>'
)


def run(text: str, r_pr: str = PLAIN) -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*runs: str, p_pr: str = DOUBLE, pid: str = "") -> str:
    ids = f' w14:paraId="{pid}"' if pid else ""
    return f"<w:p{ids}>{p_pr}{''.join(runs)}</w:p>"


def cell(*paras: str) -> str:
    return f'<w:tc><w:tcPr><w:tcW w:w="4680" w:type="dxa"/></w:tcPr>{"".join(paras)}</w:tc>'


def table(*rows: list[str]) -> str:
    body = "".join(f"<w:tr>{''.join(r)}</w:tr>" for r in rows)
    return f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/></w:tblPr>{body}</w:tbl>'


def docx(body: str) -> bytes:
    xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{body}{SECT}</w:body></w:document>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", xml)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/settings.xml", SETTINGS)
    return buffer.getvalue()


ANSWERS = {1: "Yes.", 2: "Responding Party saw the light turn red.", 3: "No.", 4: "Yes.", 5: "Dr. Lee at Mesa Clinic."}


def _item(n: int, more: tuple[tuple[str, str], ...] = ()) -> str:
    """One item; ``more``: further objection paragraphs after its first, each (words, paragraph properties)."""
    request = para(run(f"State whether fact number {n} is true."))
    label = para(run(f"SPECIAL INTERROGATORY NO. {n}:", BOLD), p_pr=LABEL_PPR, pid=f"0000{n}0A0")
    if n == 3:  # the response's words in the heading's own paragraph, a run of their own
        return (
            label + request + para(run("RESPONSE TO SPECIAL INTERROGATORY NO. 3:", BOLD), run(" No."), p_pr=LABEL_PPR)
        )
    response = para(run(f"RESPONSE TO SPECIAL INTERROGATORY NO. {n}:", BOLD), p_pr=LABEL_PPR)
    objection = para(run("Responding Party objects to this interrogatory as vague and overbroad."))
    objection += "".join(para(run(words), p_pr=p_pr) for words, p_pr in more)
    answer = para(
        run("Without waiving said objections, Responding Party responds as follows: "),
        run(ANSWERS[n], HIGHLIGHT if n in (1, 4) else PLAIN),
    )
    return label + request + response + objection + answer


#: A further objection paragraph, in the first one's own properties (a firm's multi-paragraph objections).
PRIVACY = "Responding Party further objects on the ground that the interrogatory seeks private information."


def responses(more: dict[int, tuple[tuple[str, str], ...]] | None = None) -> bytes:
    """Responses to five interrogatories; ``more``: item number -> its further objection paragraphs."""
    caption = table(
        [
            cell(para(run("JOHN DOE,"), p_pr="<w:pPr/>"), para(run("Plaintiff,"), p_pr="<w:pPr/>")),
            cell(para(run("Case No.: 24CV0118"), p_pr="<w:pPr/>")),
        ],
    )
    head = (
        para(run("SUPERIOR COURT OF THE STATE OF CALIFORNIA", BOLD), p_pr='<w:pPr><w:jc w:val="center"/></w:pPr>')
        + caption
        + para(
            run("PLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", BOLD),
            p_pr='<w:pPr><w:jc w:val="center"/></w:pPr>',
        )
        + para(run("Plaintiff responds to the interrogatories as follows."))
    )
    items = "".join(_item(n, (more or {}).get(n, ())) for n in range(1, 6))
    sign = table(
        [cell(para(run("By: /s/ Jane Roe"), p_pr="<w:pPr/>"), para(run("Attorney for Plaintiff"), p_pr="<w:pPr/>"))]
    )
    closing = para(run("DATED: December 1, 2026")) + sign
    index = para(run("INDEX OF EXHIBITS", BOLD)) + para(run("Exhibit A: Mesa Clinic records"))
    notes = para(run("NOTES FOR THE ATTORNEY", BOLD)) + para(run("Response 5 names the treating doctor."))
    return docx(head + items + closing + index + notes)


def _heading(text: str) -> str:
    return para(run(text), p_pr='<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>')


def brief() -> bytes:
    head = (
        para(run("SUPERIOR COURT OF THE STATE OF CALIFORNIA", BOLD), p_pr='<w:pPr><w:jc w:val="center"/></w:pPr>')
        + para(run("Case No.: 24CV0207"), p_pr="<w:pPr/>")
        + para(run("PLAINTIFF'S MEDIATION BRIEF", BOLD), p_pr='<w:pPr><w:jc w:val="center"/></w:pPr>')
    )
    body = (
        _heading("INTRODUCTION")
        + para(run("This case arises from a collision on Main Street."))
        + _heading("STATEMENT OF FACTS")
        + para(run("The defendant ran the red light. "), run("Plaintiff was stopped.", BOLD))
        + para(run("Two witnesses saw the collision."))
        + _heading("DAMAGES")
        + para(run("Plaintiff's medical bills total $48,200."))
        + _heading("CONCLUSION")
        + para(run("Plaintiff asks for a fair settlement."))
    )
    closing = para(run("Respectfully submitted,")) + para(run("/s/ Jane Roe"))
    return docx(head + body + closing)
