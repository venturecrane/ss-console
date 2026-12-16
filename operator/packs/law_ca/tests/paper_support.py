"""An invented court paper, built in code, whose page is what each test changes: its margins, its line numbers (drawn
either way, typed in a frame, or Word's own), its footer, and where its text starts. Every name, number and word is
made up."""

from __future__ import annotations

import io
import zipfile

from packs.law_ca.tests import revise_support as docs

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = (
    f'{docs.NS} xmlns:r="{R}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)
BODY = "The lantern keeper walked the length of the orchard wall before the bell had rung twice in the evening air."
EXACT = '<w:spacing w:before="0" w:after="0" w:line="{}" w:lineRule="exact"/>'
SINGLE, DOUBLE = EXACT.format(240), EXACT.format(480)
FONT = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'


def p(text: str = "", p_pr: str = SINGLE, marks: str = "", size: int = 24) -> str:
    """A paragraph; a tab or an underscore typed in ``text`` is one."""
    r_pr = f'<w:rPr>{FONT}{marks}<w:sz w:val="{size}"/></w:rPr>'
    pieces = "<w:tab/>".join(f'<w:t xml:space="preserve">{t}</w:t>' if t else "" for t in text.split("\t"))
    return f"<w:p><w:pPr>{p_pr}{r_pr}</w:pPr>{f'<w:r>{r_pr}{pieces}</w:r>' if text else ''}</w:p>"


CENTER, BOLD = '<w:jc w:val="center"/>', "<w:b/>"
PAGE = '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>' \
       '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'  # fmt: skip


# -- line numbers -----------------------------------------------------------------------------------------------


def column(first: int = 1, last: int = 28, step: int = 1, pitch: int = 480) -> str:
    return "".join(p(str(n), EXACT.format(pitch) + '<w:jc w:val="right"/>') for n in range(first, last + 1, step))


def drawn(inside: str, left: float = -0.55, relative: str = "margin", width: float = 0.4, top: float = 0) -> str:
    """The numbers in a DrawingML text box, with the VML copy Word keeps for an older one."""
    emu, wide = int(left * 914400), int(width * 914400)
    box = (
        '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/>'
        f'<a:ext cx="{wide}" cy="8534400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></wps:spPr>'
        f"<wps:txbx><w:txbxContent>{inside}</w:txbxContent></wps:txbx>"
        '<wps:bodyPr lIns="0" tIns="0" rIns="0" bIns="0"/></wps:wsp>'
    )
    anchor = (
        '<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="3" behindDoc="1" locked="0" '
        'layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="{relative}"><wp:posOffset>{emu}</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="margin">'
        f"<wp:posOffset>{int(top * 914400)}</wp:posOffset></wp:positionV>"
        f'<wp:extent cx="{wide}" cy="8534400"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
        '<wp:docPr id="1" name="Box"/><wp:cNvGraphicFramePr/><a:graphic>'
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f"{box}</a:graphicData></a:graphic></wp:anchor>"
    )
    return (
        f'<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>{anchor}</w:drawing></mc:Choice>'
        f"<mc:Fallback>{vml_shape(inside, left, relative, width)}</mc:Fallback></mc:AlternateContent></w:r></w:p>"
    )


def vml_shape(inside: str, left: float = -0.55, relative: str = "margin", width: float = 0.4) -> str:
    return (
        f'<w:pict><v:shape type="#_x0000_t202" style="position:absolute;margin-left:{left * 72:g}pt;margin-top:0;'
        f"width:{width * 72:g}pt;height:672pt;mso-position-horizontal-relative:{relative};"
        'mso-position-vertical-relative:margin" stroked="f"><v:textbox style="mso-next-textbox:#x" inset="0,0,0,0">'
        f"<w:txbxContent>{inside}</w:txbxContent></v:textbox></v:shape></w:pict>"
    )


def vml(inside: str, **at: float) -> str:
    return f"<w:p><w:r>{vml_shape(inside, **at)}</w:r></w:p>"  # type: ignore[arg-type]


OWN = '<w:lnNumType w:countBy="1" w:restart="newPage"/>'


# -- the footer -------------------------------------------------------------------------------------------------


NUMBERED = f"<w:p><w:pPr>{CENTER}</w:pPr>{PAGE}</w:p>"
RULED = '<w:pBdr><w:top w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr>'
TITLED = NUMBERED + p("ORLA FENWICK'S REQUESTS FOR LAMPS", RULED + SINGLE + CENTER)


# -- the caption ------------------------------------------------------------------------------------------------


def parties(many: int = 1) -> list[str]:
    names = "; ".join(f"KEEPER NUMBER {n} OF THE LONG WALL" for n in range(many))
    return ["ORLA FENWICK, an individual,", "", "\tPlaintiff,", "", "v.", "", f"{names}, a lamp company,", "", "\tDefendant."]  # fmt: skip


CASE = ["Case No.: 31-LAMP-0417", "", "REQUESTS FOR LAMPS, SET ONE", "", "Filed: March 3, 2031"]
LINES = '<w:tcBorders><w:bottom w:val="single" w:sz="8"/><w:right w:val="single" w:sz="8"/></w:tcBorders>'


def caption(many: int = 1) -> str:
    cells = "".join(
        f'<w:tc><w:tcPr><w:tcW w:w="4680" w:type="dxa"/>{lines}</w:tcPr>{"".join(p(t) for t in said)}</w:tc>'
        for said, lines in ((parties(many), LINES), (CASE, ""))
    )
    grid = '<w:tblGrid><w:gridCol w:w="4680"/><w:gridCol w:w="4680"/></w:tblGrid>'
    return f'<w:tbl><w:tblPr><w:tblW w:w="9360" w:type="dxa"/></w:tblPr>{grid}<w:tr>{cells}</w:tr></w:tbl>'


SIGNING = p("Dated: March 3, 2031") + p() + p(f"By: {'_' * 28}") + p("Tamsin Reeve") + p("Counsel for the Plaintiff")


# -- the paper --------------------------------------------------------------------------------------------------


OPENING = (
    "".join(p(f"Invented counsel line {n}") for n in "abcdef")
    + p() * 2
    + p("THE COURT OF LAMPS", SINGLE + CENTER, BOLD)
    + p("COUNTY OF THE WALL", SINGLE + CENTER, BOLD)
    + p()
)


def paper(
    *,
    left: int = 1440,
    header: str = "box",
    footer: str = TITLED,
    many: int = 1,
    starts: str = "<w:pageBreakBefore/>",
    body: int = 12,
    own: str = "",
    first: tuple[str, str] | None = None,
) -> bytes:
    """One invented court paper. ``header`` "box": the line numbers in a drawn text box; ``first``: page 1's own
    header and footer."""
    header = drawn(column()) if header == "box" else header
    text = "".join(p(BODY, (starts if n == 0 else "") + DOUBLE + '<w:ind w:firstLine="720"/>') for n in range(body))
    made = OPENING + caption(many) + p() + text + SIGNING
    parts = {"hdr1": header, "ftr1": footer} | ({"hdr2": first[0], "ftr2": first[1]} if first else {})
    refs = "".join(
        f'<w:{"header" if k[0] == "h" else "footer"}Reference w:type="{"first" if k[-1] == "2" else "default"}" r:id="{k}"/>'
        for k in parts
    )
    sect = (
        f'<w:sectPr>{refs}<w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1080" '
        f'w:left="{left}" w:header="720" w:footer="360" w:gutter="0"/>{own}{"<w:titlePg/>" if first else ""}</w:sectPr>'
    )
    return _zipped(made + sect, parts)


def _zipped(body: str, parts: dict[str, str]) -> bytes:
    kinds = "".join(
        f'<Override PartName="/word/{k}.xml" ContentType="application/vnd.openxmlformats-officedocument.'
        f'wordprocessingml.{"header" if k[0] == "h" else "footer"}+xml"/>'
        for k in parts
    )
    rels = "".join(
        f'<Relationship Id="{k}" Type="{R}/{"header" if k[0] == "h" else "footer"}" Target="{k}.xml"/>' for k in parts
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", docs.TYPES.replace("</Types>", f"{kinds}</Types>"))
        z.writestr("_rels/.rels", docs.RELS)
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}</w:body></w:document>")
        z.writestr(
            "word/_rels/document.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>',
        )
        for k, xml in parts.items():
            tag = "hdr" if k[0] == "h" else "ftr"
            z.writestr(f"word/{k}.xml", f"<w:{tag} {NS}>{xml}</w:{tag}>")
    return out.getvalue()
