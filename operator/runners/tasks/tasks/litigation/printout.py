"""`printout`: the status list as one printable PDF, a case to a page.

WHY (2026-10-29). The attorneys print the list, and a case's dates belong
together on the page they hold: every court date (from the court papers and
from the firm's own calendar, each naming its source, ``courtdates.py``), then
the defendants and the discovery exactly as the workbook shows them.

Cases run in attorney order (the Smokeball responsible person), then by case
name. Every case starts on a new page. Built from the same shown values as
the workbook (never a second read), every string through ``book.clean``, and
the built file is scanned with the workbook's own leak patterns before it is
filed (``scan``). What a case's page holds, and in what order, is the firm's
recipe (``layout.py``, ``printout`` in ``litigation-firm.yaml``); with none it
prints as it did before the recipe existed. The sections are built in
``printpage.py``.
"""

from __future__ import annotations

import datetime as dt
import io
import sys
import unicodedata
from pathlib import Path
from typing import Any

from . import book
from .layout import DEFAULT as DEFAULT_LAYOUT, Layout
from .printpage import (  # re-exported: the read-back, the review and the tests name them here
    D12_DECLINED,
    D12_NOT_READ,
    ZWSP,
    case_html,
    case_name as _case,
    court_rows,
    esc as _e,
    headings,
    held_dates,
    section_dates,
)

#: The proof alert a task raises when the firm's recipe was refused and the
#: print-out fell back to the default (``layout.refused``): SMD only.
RECIPE_REFUSED = "stage_refused"

SUFFIX = " court dates"
PAGE_W, PAGE_H = 612.0, 792.0  # portrait Letter, points (Chris prints portrait, 2026-10-30)
MARGIN = 36.0
FOOT = 20.0
#: No background colour anywhere, header cells included. MuPDF's Story
#: (pymupdf 1.28.2) paints a table header cell's background again on every
#: later page the table runs onto, at the y the header held on the first page
#: and 4 points tall (its padding, no text), so a grey band crossed a row on
#: 974 of the 1,274 pages of the 2026-11-02 discovery book. Headers are told
#: apart by bold alone; a background only paints, so the layout and the page
#: count are the same without it.
CSS = """
* { font-family: sans-serif; }
body { font-size: 8.5pt; }
h1 { font-size: 13pt; margin: 0 0 4pt 0; }
h2 { font-size: 10pt; margin: 8pt 0 3pt 0; }
h3 { font-size: 9pt; margin: 5pt 0 2pt 0; }
p { margin: 0 0 3pt 0; }
table { border-collapse: collapse; width: 100%; }
th { text-align: left; font-weight: bold; }
th, td { border: 0.5pt solid #999999; padding: 2pt 3pt; vertical-align: top; }
.flag { font-weight: bold; }
"""
#: Pages one case may take before the layout is called stuck (the longest real
#: case took 28).
MAX_CASE_PAGES = 80


def path_for(main: Path) -> Path:
    """'<main stem> court dates.pdf', beside the list it was built with."""
    return main.with_name(f"{main.stem}{SUFFIX}.pdf")


def order(ms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attorney (responsible) order, then case name."""
    return sorted(ms, key=lambda m: ((m.get("responsible") or "~").lower(), str(_case(m)).lower()))


def _cover(ms: list[dict[str, Any]], as_of: dt.date, discovery_note: str) -> str:
    flagged = sum(1 for m in ms if (m.get("court_dates") or {}).get("flag"))
    dated = sum(1 for m in ms if (m.get("next_court_date") or {}).get("date"))
    lines = [
        f"Cases: {len(ms)}, in attorney order, then by case name. Each case starts on a new page.",
        f"Cases with an upcoming court date: {dated}.",
        "Each date names its source: the court paper it was read from, or the Smokeball calendar "
        "(entries LawToolBox made are marked LawToolBox).",
        f"Cases where the court papers give a court date the calendar does not have: {flagged}. "
        "Each is marked on its page.",
    ]
    if discovery_note:
        lines.append(discovery_note)
    if any(isinstance(m.get("discovery12"), dict) for m in ms):  # always printed (Layout.sections_for)
        lines.append(
            "Discovery is shown in twelve sections. Each date names the paper it was read from; "
            "a section with nothing found reads None in file."
        )
    body = "".join(f"<p>{_e(x)}</p>" for x in lines)
    return f"<body><h1>{_e(_heading(ms, as_of))}</h1>{body}</body>"


def _heading(ms: list[dict[str, Any]], as_of: dt.date) -> str:
    """The cover's title. Case and defendant values read on an earlier day say
    that day; only the court dates are as of ``as_of`` (2026-10-30: values read
    10-23 printed under "as of 2026-10-30")."""
    read = sorted(
        {str(p.get("read_at"))[:10] for m in ms if isinstance(p := m.get("provenance"), dict) and p.get("read_at")}
    )
    if not read or read == [as_of.isoformat()]:
        return f"Litigation status, court dates, as of {as_of.isoformat()}"
    when = read[0] if len(read) == 1 else f"{read[0]} to {read[-1]}"
    return f"Litigation status as read {when}, court dates as of {as_of.isoformat()}"


#: Points taken off the bottom of the frame, tried in turn until a case lays
#: out clean. MuPDF's layout can cycle on one exact break position: on
#: 2026-10-30 one case of 230 repeated the same three pages and a blank one
#: forever (pymupdf 1.28.2) and failed the whole run at the page cap. Moving
#: the break by 4 points laid it out in 10 pages; the effect is not monotonic
#: (16 points cycled again), so every attempt is checked, never assumed.
TRIMS = (0.0, 4.0, 8.0, 24.0, 36.0)


def cycled(pages: list[str]) -> bool:
    """A laid-out case is broken when a page is blank or repeats an earlier
    page's text: the layout engine went round instead of forward."""
    return any(not t.strip() for t in pages) or len(set(pages)) < len(pages)


def _lay(html_: str, trim: float) -> bytes | None:
    """One case laid out alone in a frame ``trim`` points shorter; None when
    it ran past the page cap or cycled."""
    import pymupdf

    where = pymupdf.Rect(MARGIN, MARGIN, PAGE_W - MARGIN, PAGE_H - MARGIN - FOOT - trim)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    story = pymupdf.Story(html=html_, user_css=CSS)
    n, more = 0, True
    while more and n < MAX_CASE_PAGES:
        dev = writer.begin_page(pymupdf.Rect(0, 0, PAGE_W, PAGE_H))
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        n += 1
    writer.close()
    if more:
        return None
    with pymupdf.open(stream=buf.getvalue(), filetype="pdf") as doc:
        return None if cycled([p.get_text() for p in doc]) else buf.getvalue()


def _place(doc: Any, html_: str) -> int:
    """Append one case, laid out clean, to ``doc``; returns its page count."""
    import pymupdf

    for trim in TRIMS:
        got = _lay(html_, trim)
        if got is not None:
            with pymupdf.open(stream=got, filetype="pdf") as part:
                doc.insert_pdf(part)
                return part.page_count
    from .outcome import LitigationFailed

    raise LitigationFailed(f"stage_unfinished: book: a case of the print-out did not fit in {MAX_CASE_PAGES} pages")


def build(
    ms: list[dict[str, Any]],
    out: Path,
    as_of: dt.date,
    *,
    discovery_note: str = "",
    layout: Layout = DEFAULT_LAYOUT,
) -> dict[str, Any]:
    """Write the PDF at ``out`` from the SHOWN values (``courtdates.shown``),
    laid out by the firm's recipe (``layout.py``); returns its stats."""
    import pymupdf

    cases = order(ms)
    by_def = _by_defendant(ms)
    doc = pymupdf.open()
    pages = _place(doc, _cover(cases, as_of, discovery_note))
    starts = []
    for m in cases:
        disc = [r[3:] for r in book._discovery_rows([m])]
        starts.append(pages)
        pages += _place(doc, case_html(m, by_def.get(id(m), []), disc, discovery_note, layout))
    title = {s: f"{m.get('number') or ''} {book.clean(_case(m))}" for s, m in zip(starts, cases)}
    head = ""
    for i, page in enumerate(doc):
        head = title.get(i, head)
        foot = f"{head}    page {i + 1} of {doc.page_count}".strip()
        page.insert_text((MARGIN, PAGE_H - MARGIN / 2), foot, fontsize=7)
    out.parent.mkdir(parents=True, exist_ok=True)
    # garbage=4 merges identical objects: each case is laid out alone and
    # carries its own copy of the fonts, which made a 1,005-page book 50.7 MB
    # instead of 4.1 MB (2026-10-30).
    doc.save(out, garbage=4, deflate=True)
    doc.close()
    return {
        "as_of": as_of.isoformat(),
        "cases": len(cases),
        "pages": pages,
        "with_court_date": sum(1 for m in cases if (m.get("next_court_date") or {}).get("date")),
        "flagged": sum(1 for m in cases if (m.get("court_dates") or {}).get("flag")),
    }


def text_of(pdf: Path) -> list[str]:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return [unicodedata.normalize("NFKC", p.get_text()).replace(ZWSP, "") for p in doc]


def scan(pdf: Path) -> list[tuple[str, str, str]]:
    """The workbook's leak patterns over every page's text: (page, what, match)."""
    from .gates import LEAK_PATTERNS

    out = []
    for i, t in enumerate(text_of(pdf), 1):
        for what, rx in LEAK_PATTERNS:
            hit = rx.search(t)
            if hit:
                out.append((f"page {i}", what, hit.group(0)))
    return out


def refused_note(firm: Any, log: Any) -> dict[str, Any]:
    """A refused recipe (``layout.refused``), noted in the task's log and its
    ``book-printout.json`` for SMD; the print-out was built with the default.
    Empty when the recipe is sound or absent."""
    from .layout import refused_for

    problems = refused_for(firm)
    if not problems:
        return {}
    log(f"[printout] the firm's printout recipe was refused, printed with the default: {'; '.join(problems)}"[:600])
    return {"recipe_refused": problems}


def alerts(stats: dict[str, Any]) -> list[str]:
    """The proof alerts a print-out's stats owe SMD (``proof.alerts``)."""
    return [RECIPE_REFUSED] if stats.get("recipe_refused") else []


def _by_defendant(ms: list[dict[str, Any]]) -> dict[int, list[tuple[list[Any], dict[str, Any]]]]:
    """Each case's defendants: their cells (``percase.DEF_COLS``) and values."""
    out: dict[int, list[tuple[list[Any], dict[str, Any]]]] = {}
    for r in book.defendant_rows(ms):
        out.setdefault(id(r["m"]), []).append((r["cells"][7:], r["d"]))
    return out


def _opens(page: str, number: str) -> bool:
    """The page opens with the case's heading: its number, then its name (if any)."""
    first = page.lstrip().split("\n", 1)[0]
    return first == number or first.startswith(f"{number} ")


def case_pages(pages: list[str], cases: list[dict[str, Any]]) -> list[str | None]:
    """Each case's own pages as one text, in ``cases`` order (the order they
    were built in); None for a case whose heading opens no page. A case's
    pages run from the page its heading opens to the next case's."""
    starts: list[int | None] = []
    at = 1  # page 0 is the cover
    for m in cases:
        head = str(m.get("number"))
        hit = next((i for i in range(at, len(pages)) if _opens(pages[i], head)), None)
        starts.append(hit)
        at = hit + 1 if hit is not None else at
    found = sorted(s for s in starts if s is not None)
    out: list[str | None] = []
    for s in starts:
        end = next((f for f in found if f > s), len(pages)) if s is not None else 0
        out.append("\n".join(pages[s:end]) if s is not None else None)
    return out


def _in_order(lines: list[str], want: list[str]) -> list[str]:
    """The headings in ``want`` not found as lines, in order, in ``lines``."""
    at, lost = 0, []
    for h in want:
        hit = next((i for i in range(at, len(lines)) if lines[i] == h), None)
        if hit is None:
            lost.append(h)
        else:
            at = hit + 1
    return lost


def _dates_part(lines: list[str], want: list[str], title: str) -> str:
    """The text of the case's dates section: from its title to the next heading."""
    if title not in lines:
        return ""
    a = lines.index(title)
    nxt = want[want.index(title) + 1] if title in want and want.index(title) + 1 < len(want) else None
    b = next((i for i in range(a + 1, len(lines)) if lines[i] == nxt), len(lines)) if nxt else len(lines)
    return "\n".join(lines[a:b])


def _flat(t: str) -> str:
    """Text with no whitespace: a value the layout wrapped across lines still matches."""
    return "".join(str(t).split())


def _case_problems(m: dict[str, Any], text: str, lay: Layout) -> list[str]:
    """One case's page text against the case's own values: every section the
    recipe prints for it, in order, and every date the case holds
    (``held_dates``), whatever the recipe chose to print; under
    ``sourced_dates`` each with its source."""
    n, out = m.get("number"), []
    lines = [ln.strip() for ln in text.splitlines()]
    want = headings(m, lay)
    lost = _in_order(lines, want)
    if lost:
        out.append(f"matter {n}: {len(lost)} sections are not printed ({', '.join(lost)})")
    flat, held = _flat(text), held_dates(m, lay)
    worked_out = set(section_dates(m, lay))  # the firm sections' computed dates, on top of the held ones
    missing = sorted({d for d, _s in held if d not in flat} | {d for d in worked_out if d not in flat})
    if missing:
        out.append(f"matter {n}: {len(missing)} dates are not printed on its pages")
    bare = sorted({d for d, s in held if lay.sourced_dates and s and _flat(book.clean(s)) not in flat})
    if bare:
        out.append(f"matter {n}: {len(bare)} dates are printed without their source")
    rows = court_rows(m, lay)
    if rows and not lay.next_row:  # one event, one row: no date printed more often than its rows hold it
        part = _dates_part(lines, want, lay.title)
        twice = [
            d
            for d in {str(r[1]) for r in rows if r[1]}
            if part.count(d) > sum(str(c).count(d) for r in rows for c in r)
        ]
        if twice:
            out.append(f"matter {n}: {len(twice)} court dates are printed more than once")
    return out


def check(pdf: Path, ms: list[dict[str, Any]], layout: Layout = DEFAULT_LAYOUT) -> list[str]:
    """The built PDF re-read from its text against the shown values, each
    case on its own pages: its heading, every section the recipe
    (``layout.py``) prints for it in order, and every date the case holds,
    which no recipe shrinks (``printpage.held_dates``); with ``next_row``
    off, no court date more often than its rows. Empty means it agrees."""
    cases = order(ms)
    out = []
    for m, text in zip(cases, case_pages(text_of(pdf), cases)):
        if text is None:
            out.append(f"matter {m.get('number')} has no page in the print-out")
            continue
        out += _case_problems(m, text, layout)
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m tasks.litigation.printout <job data dir> --layout <yaml> --out <pdf>``:
    a task's print-out rebuilt under a recipe, counts only (``printreplay.py``)."""
    from .printreplay import main as replay

    return replay(sys.argv[1:] if argv is None else argv)


__all__ = [
    "D12_DECLINED",
    "D12_NOT_READ",
    "build",
    "check",
    "court_rows",
    "order",
    "path_for",
    "scan",
]


if __name__ == "__main__":
    raise SystemExit(main())
