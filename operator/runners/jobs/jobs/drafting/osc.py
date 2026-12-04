"""A response to an Order to Show Cause (kind 3, design 2026-12-03): the
firm's own filed response is the frame, the court's values come from the
court's papers by code, and the attorney's points go in his order and his words.
A mixin on ``DraftingRun`` beside ``placing.Placing``; it never composes,
audits or repairs a word.

THE DOCUMENT, one Word file on the firm's pleading paper, in order: the
attorney block and the court's caption (``place.caption_md``), the firm's title
and hearing lines, the firm's opening with the OSC hearing date, time,
department and CMC date filled by code, his points word for word, the firm's
closing with the date line blank, the footer.

THE STAGES, after facts, destination, the wording freeze and the attorney:

* ``osc-frame`` ($0, before the pull): the firm's accepted library file must
  carry a Response to OSC frame made from its own filed response
  (``library_setup/osc_frame.py``), and the firm must have pleading paper
  (authored, or drawn in that file). Without either the job fails
  ``no_firm_exemplar`` before anything is paid: never a starter in its place;
* pull and preflight, then ``osc-scope``: only papers that may be the court's
  are transcribed (their names, or their text naming a court);
* ``osc-points`` (one small read of his email, ``osc_points``): no point holds
  the job for SMD (``request_incomplete``);
* transcribe, the printed-email wall, the caption read;
* ``osc-values`` (one read of the court papers, ``osc_values``): no court paper
  carrying the case number holds the job for SMD (``no_court_paper``); a value
  no paper sets prints as the attorney's marker, said once in the reply;
* ``osc-render``: the document, the pleading check, the verbatim proof of his
  points, the notes, the manifest. The review is code's (``code_only``).

Differences between his points and the court's papers (a hearing date, a CMC
date, a case number) are found by code only (``osc_points.differences``) and
said in the reply, one sentence each; the firm's calendar is compared with the
papers' hearing date too. The document is never changed for them.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from ..demand import deliver, preflight, summarize
from . import (
    caption as caption_mod,
    exemplar_gate,
    firm_frame,
    format_check,
    library_pick,
    osc_points,
    osc_values,
    place,
    pleading,
    render,
)
from .finish import Finish, Unit
from .outcome import DraftingFailed, DraftingHold, markers

KIND = "osc_response"
STAGES = ("osc-scope", "osc-points", "transcribe", "wall-transcribed", "caption", "osc-values", "osc-render")
_TITLE = re.compile(r"^\[\[osc\.title\]\]")
_HEARING = re.compile(r"^\[\[osc\.hearing\.(\d+)\]\]")
_NUMBERED = "[[osc.points.numbered]]"
#: A paper that may be the court's: by its name, or its text naming a court.
_COURT_NAME = re.compile(
    r"(?i)\b(osc|order|show\s+cause|notice|minute|hearing|continu\w*|cmc|case\s+management|ruling|summons|"
    r"complaint|petition|court)\b"
)
#: Each value place and what its marker says when no court paper sets it.
ATTORNEY = {
    "osc_hearing_date": "the OSC hearing date; no court paper in the file sets it",
    "osc_hearing_time": "the OSC hearing time; no court paper in the file sets it",
    "department": "the OSC hearing's department; no court paper in the file names it",
    "cmc_date": "the case management conference date; no court paper in the file sets it",
    "osc_subject": "what the OSC is about; no court paper in the file says it",
    "plaintiff": "the plaintiff as captioned",
    "defendant": "the defendant as captioned",
    "signer": "the signing attorney",
}
MARKED_PLACES = frozenset(ATTORNEY)


@dataclass(frozen=True)
class OscFrame:
    title: str
    hearing: list[str]
    numbered: bool
    frame: firm_frame.Frame


def read_frame(blob: bytes | None) -> OscFrame | None:
    """The Response to OSC frame a library file carries, or None."""
    frame = firm_frame.read(blob)
    if frame is None or frame.set_type != KIND or blob is None:
        return None
    texts = firm_frame._body_texts(blob)
    title = "".join(t[_TITLE.match(t).end() :] for t in texts if _TITLE.match(t)).strip()  # type: ignore[union-attr]
    hearing: list[tuple[int, str]] = []
    for t in texts:
        m = _HEARING.match(t)
        if m:
            hearing.append((int(m.group(1)), t[m.end() :].strip()))
    if not title:
        return None
    return OscFrame(title, [h for _n, h in sorted(hearing)], _NUMBERED in texts, frame)


def fill(text: str, values: dict[str, str]) -> str:
    return firm_frame.VALUE.sub(lambda m: values.get(m.group(1), _marker(m.group(1))), text)


def _marker(key: str) -> str:
    return "{{ATTORNEY: " + ATTORNEY.get(key, key.replace("_", " ")) + "}}"


def _block_md(paras: list[tuple[str, bool]], values: dict[str, str]) -> list[str]:
    out = []
    for text, head in paras:
        if text == firm_frame.HOLE:
            continue
        filled = fill(text, values).rstrip()
        out.append(f"**{filled}**" if head else filled)
    return out


def points_md(points: list[osc_points.Point], numbered: bool) -> list[str]:
    """His points as paragraphs, each his email's own run; joined white space
    (a wrapped line) becomes one space, nothing else changes."""
    out = []
    for i, p in enumerate(points, 1):
        text = " ".join(p.text.split())
        out.append(f"{i}. {text}" if numbered else text)
    return out


#: The court's own "re:" before what the OSC is about: the firm's frame prints its own.
_RE = re.compile(r"(?i)^\s*re\s*:\s*")


def title_values(title: str, values: dict[str, str]) -> dict[str, str]:
    """The firm's all-capitals title takes what the OSC is about in capitals."""
    bare = firm_frame.VALUE.sub("", title)
    if "osc_subject" in values and bare == bare.upper():
        return {**values, "osc_subject": values["osc_subject"].upper()}
    return values


def dated(today: dt.date | None) -> str:
    """The Dated line's date as the firm signs it: the month and year of the
    day the draft is made, the day left for the attorney ("March ___, 2026")."""
    return f"{today:%B} ___, {today.year}" if today else ""


def values_of(
    checked: dict[str, Any], fields: dict[str, Any], block: list[str], today: dt.date | None = None
) -> dict[str, str]:
    """Every value place's text: the court's values from their papers, the
    parties from the caption, the signer from the authored block, the Dated
    line's month and year with its day blank (``dated``).
    A place with nothing behind it is absent (``fill`` prints its marker)."""
    out: dict[str, str] = {"date": dated(today)}
    if checked.get(osc_values.HEARING):
        out["osc_hearing_date"] = osc_values.long_date(dt.date.fromisoformat(checked[osc_values.HEARING]["date"]))
    if checked.get(osc_values.CMC):
        out["cmc_date"] = osc_values.long_date(dt.date.fromisoformat(checked[osc_values.CMC]["date"]))
    if checked.get("time"):
        out["osc_hearing_time"] = checked["time"]["value"]
    if checked.get("department"):
        out["department"] = checked["department"]["value"]
    if checked.get("subject"):
        out["osc_subject"] = _RE.sub("", checked["subject"]["text"])
    for side, key in (("plaintiffs", "plaintiff"), ("defendants", "defendant")):
        if place._names(fields, side):
            out[key] = place._names(fields, side)
    if block:
        out["signer"] = re.split(r"\s*\(SBN", block[0])[0].strip()
    return out


def document_md(
    of: OscFrame, fields: dict[str, Any], block: list[str], values: dict[str, str], points: list[osc_points.Point]
) -> str:
    title = fill(of.title, title_values(of.title, values))
    caption = place.caption_md(fields, block, title)
    rows = [f"| | {fill(h, values)} |" for h in of.hearing]
    caption = "\n".join([caption, *rows]) if rows else caption
    front = _block_md(of.frame.blocks[firm_frame.FRONT], values)
    closing = _block_md(of.frame.blocks[firm_frame.CLOSING], values)
    if not any(ln.lstrip("*").upper().startswith(("DATED", "DATE:")) for ln in closing):
        closing += _signature(block, values)  # the firm's closing prose kept no signature block of its own
    return "\n\n".join([caption, *front, *points_md(points, of.numbered), *closing]) + "\n"


def _signature(block: list[str], values: dict[str, str]) -> list[str]:
    """The roster's signature, date line blank, when the firm's frame kept no closing."""
    firm = block[1] if len(block) > 1 else ""
    return [
        f"Dated: {values.get('date') or ''}".rstrip(),
        *([f"**{firm}**"] if firm else []),
        "By: ______________________________",
        values.get("signer") or _marker("signer"),
        f"Attorneys for Plaintiff {values.get('plaintiff') or _marker('plaintiff')}",
    ]


def unplaced_markers(md: str) -> list[str]:
    """Attorney markers outside a value place: none may exist."""
    allowed = {_marker(k) for k in MARKED_PLACES}
    return [m for m in re.findall(r"\{\{[^{}]*\}\}", md) if m not in allowed and not m.startswith("{{NOT IN RECORD")]


class OscResponse(Finish):
    """Mixin of ``DraftingRun``: what it supplies is below."""

    if TYPE_CHECKING:
        dview: Any

        @property
        def seat(self) -> Any: ...
        def _write(self, name: str, obj: Any) -> None: ...
        def _stage(self, name: str, fn: Callable[[], Any]) -> None: ...
        def _state(self) -> dict[str, Any]: ...
        def _estimate(self) -> None: ...
        def _close_request(self) -> None: ...
        def _transcribed(self) -> None: ...
        def _caption(self) -> Any: ...
        def _file(self) -> Any: ...

    def osc(self) -> bool:
        return self.cls == KIND

    def _osc_walk(self) -> Any:
        """After the pull and preflight (``run._walk``): no digest, no compose, no review model."""
        self._stage("osc-scope", self._osc_scope)
        self._estimate()
        self._close_request()
        self._stage("osc-points", self._osc_points)
        self._points()  # no point to make: held before the file is read
        self._transcribed()
        self._stage("caption", self._caption)
        self._stage("osc-values", self._osc_values)
        self._osc_finish()
        return self._file()

    def _osc_current(self) -> str:
        """The first stage of this walk not done (``run._current``)."""
        head = ("facts", "destination", "exemplar", "osc-frame", "pull", "preflight", *STAGES, "manifest")
        st = self._state()
        return next((s for s in head if st.get(s, {}).get("status") != "done"), "file")

    # ---- before any spend ---------------------------------------------------------
    def _osc_frame(self) -> OscFrame:
        got = getattr(self, "_osc_frame_memo", None)
        if got is not None:
            return got
        # The firm's own file passed ``exemplar_gate.require`` before this stage; a
        # file that is the firm's but not a Response frame stops under the same code.
        blob = library_pick.pick_base(self, marked_ok=False).styles
        of = read_frame(blob)
        if of is None:
            raise DraftingFailed(
                f"{exemplar_gate.CODE}: frame: the firm's document library holds no Response to OSC made from one "
                "of its own filed responses; nothing was started"
            )
        fmt = self.firm.data["format"]
        if pleading.spec_for(fmt) is None and pleading.drawn_numbers(blob or b"") is None:
            raise DraftingFailed(
                f"{exemplar_gate.CODE}: pleading paper: the firm has no pleading paper authored or drawn in its "
                "Response to OSC file; nothing was started"
            )
        self._osc_frame_memo = of
        return of

    def _osc_scope(self) -> None:
        """Only papers that may be the court's are transcribed; the estimate is
        over those and the two small reads."""
        rows = [json.loads(x) for x in (self.data / "extracted.jsonl").read_text(encoding="utf-8").splitlines() if x]
        for r in rows:
            name = str(r.get("name") or "")
            text = Path(r["text_path"]).read_text(encoding="utf-8", errors="replace") if r.get("text_path") else ""
            court = caption_mod._kind(name) is not None or _COURT_NAME.search(name) or osc_values.COURT.search(text)
            if not court or r.get("kind") == "email":
                r["transcribe"] = []
        preflight.write_extracted(self.data, rows)
        b = self.firm.data["budget"]
        tail = lambda ex: {"usd": sum(int(r.get("chars") or 0) for r in ex) / 1e6 * float(b["usd_per_million_chars"])}  # noqa: E731 - a one-line projection
        report = self._json("preflight.json")
        report["estimate"] = preflight.estimate(rows, self.dview, tail)
        self._write("preflight.json", report)

    def _osc_points(self) -> None:
        try:
            got = osc_points.read(self.doorway, self.firm.model("transcription"), self.job.request_text, self.log)
        except osc_points.PointsUnproven as exc:
            raise DraftingFailed(f"osc_points_unproven: his points were not read word for word: {exc}") from None
        self._write("osc-points.json", osc_points.as_json(got))

    def _points(self) -> osc_points.Points:
        pts = osc_points.from_json(self._json("osc-points.json"))
        if not pts.points:
            raise DraftingHold("request_incomplete: the request makes no point for the response to the OSC to make")
        return pts

    # ---- the court's values -------------------------------------------------------
    def _case_number(self) -> str:
        cap = self._json("caption.json") if (self.data / "caption.json").is_file() else {}
        return str(((cap.get("fields") or {}).get("case_number") or {}).get("value") or "")

    def _osc_values(self) -> None:
        papers = osc_values.court_papers(summarize.corpus_files(self.data), self._case_number())
        if not papers:
            raise DraftingHold(
                "no_court_paper: no court paper in the file carries this matter's case number; nothing was filed"
            )
        try:
            answer = osc_values.read(self.doorway, self.firm.model("transcription"), papers, self.log)
        except osc_values.ValuesUnread as exc:
            raise DraftingFailed(f"osc_values_unread: {exc}") from None
        checked = osc_values.check(answer, papers)
        checked["calendar"] = self._calendar(checked)
        self._write("osc-values.json", checked)

    def _calendar(self, checked: dict[str, Any]) -> dict[str, Any] | None:
        """The calendar's OSC hearing, compared with the papers' ($0)."""
        from ..litigation import courtdates

        hearing = checked.get(osc_values.HEARING)
        if not hearing:
            return None
        try:
            events = courtdates.pull(self.seat, [self.job.matter_id], self.data, self.log).get(self.job.matter_id)
        except Exception as exc:  # noqa: BLE001 - the papers' date stands; the notes say the calendar was not read
            self.log(f"  osc: the calendar could not be read ({type(exc).__name__})")
            return None
        if events is None:
            return None
        today = dt.datetime.strptime(self.date_stamp, "%m-%d-%y").date()
        return osc_values.calendar_statement(hearing["date"], osc_values.calendar_dates(events, today), hearing["name"])

    # ---- the document ---------------------------------------------------------------
    def _osc_unit(self) -> Unit:
        u = Unit("", "Response to OSC", None, None, self.data)
        self._units = [u]
        return u

    def _osc_render(self) -> None:
        of, pts = self._osc_frame(), self._points()
        cap = self._json("caption.json") if (self.data / "caption.json").is_file() else {}
        fields, block = cap.get("fields") or {}, self._block_lines()
        checked = self._json("osc-values.json")
        values = values_of(checked, fields, block, dt.date.today())
        md = document_md(of, fields, block, values, pts.points)
        stray = unplaced_markers(md)
        if stray:
            raise DraftingFailed(f"format_check: a marker outside a value place: {stray[0][:120]}")
        u = self._osc_unit()
        out, fmt = deliver.out_dir(self.data), self.firm.data["format"]
        made_in = library_pick.pick_base(self, marked_ok=False)
        path, _report = render.render(md, self.cls, out / self._names(u)["draft"], fmt, made_in.styles)
        laid = pleading.retitle_footer(path, fmt, self.cls)
        spec = pleading.spec_for(fmt)
        laid += pleading.apply_for(path, fmt, self.cls) if spec is not None else []
        res = format_check.check(path, self.cls, fmt, "", None, "pleading" if spec is not None else "plain")
        if res.fails:
            raise DraftingFailed("format_check: the format check refused the response: " + "; ".join(res.fails)[:400])
        text = self._doc_text(path)
        lost = place.missing([p.text for p in pts.points], text)
        if lost:
            raise DraftingFailed(f"format_check: a point is not in the response word for word: {lost[0][:120]}")
        said = osc_points.differences(pts.points, checked, self._case_number())
        cal = checked.get("calendar")
        self._write("osc-statements.json", [*said, *([cal] if cal else [])])
        self._uwrite(
            u, "rendered.json", {"path": str(path), "paper": "pleading", "markers": markers(md), "notes": laid}
        )

    @staticmethod
    def _doc_text(path: Path) -> str:
        import io

        import docx

        return format_check.doc_text(docx.Document(io.BytesIO(path.read_bytes())))

    def _osc_notes(self) -> str:
        checked = self._json("osc-values.json")
        pts = self._points()
        lines = [f"# Attorney notes: {self._title}", ""]
        lines += [f"- {{{{{m['kind']}}}}} {m['text']}".rstrip() for m in self._all_markers()]
        lines += ["", "## The court's values, each from its paper", ""]
        names = {
            osc_values.HEARING: "OSC hearing",
            "time": "hearing time",
            "department": "department",
            osc_values.CMC: "case management conference",
        }
        for key, label in names.items():
            v = checked.get(key)
            if v:
                shown = v.get("date") or v.get("value")
                lines.append(f'- {label}: {shown}, from "{v["name"]}" p. {v["page"]}')
            else:
                lines.append(f"- {label}: no court paper in the file sets it")
        if checked.get("subject"):
            s = checked["subject"]
            lines.append(f'- what the OSC is about: "{s["text"]}", from "{s["name"]}" p. {s["page"]}')
        lines += [f"- not used: {r}" for r in checked.get("refused") or []]
        lines += ["", "## Your points", "", f"- {len(pts.points)} placed word for word, in your order"]
        lines += [f'- not placed (not a point): "{x}"' for x in pts.unused]
        lines += ["", "## Where your points and the court's papers differ", ""]
        said = self._json("osc-statements.json")
        lines += [f"- {statement(s)}" for s in said] or ["- None."]
        md = "\n".join(lines) + "\n"
        self._atomic("notes-final.md", md)
        return md

    def _osc_finish(self) -> None:
        self._stage("osc-render", self._osc_render)
        self._osc_unit()
        if self._is_done("manifest"):
            return
        notes_md = self._osc_notes()
        out, nm = deliver.out_dir(self.data), self._names()
        notes = deliver.render_plain(notes_md, out, nm["notes"], str(self.firm.get("firm", "display_name")))
        draft = Path(self._rendered(self.units()[0])["path"])
        deliver.write_manifest(out, nm["folder"], [("draft", draft), ("attorney_notes", notes)])
        self._done("manifest")
        self._done("render", markers=self._all_markers())

    def osc_statements(self) -> list[dict[str, Any]]:
        p = self.data / "osc-statements.json"
        return list(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else []


def statement(s: dict[str, Any]) -> str:
    """One difference as the notes say it (the reply's words: the broker's
    ``delivered_matter`` SENTENCES ``osc_*``, the same facts)."""
    if s.get("kind") == "point_date":
        return (
            f"Point {s['point']} gives the {s['what']} as {s['given']}. The court's {s['source']} gives "
            f"{s['court']} ({s['paper']}). Left as you wrote it."
        )
    if s.get("kind") == "point_case":
        return (
            f"Point {s['point']} gives the case number as {s['given']}. The court's papers give {s['court']}. "
            "Left as you wrote it."
        )
    return (
        f"The firm's calendar has the OSC hearing on {s['calendar']}. The court's {s['source']} sets it for "
        f"{s['court']} ({s['paper']}), and the response gives {s['court']}."
    )


__all__ = [
    "ATTORNEY",
    "KIND",
    "STAGES",
    "OscFrame",
    "OscResponse",
    "document_md",
    "fill",
    "points_md",
    "read_frame",
    "statement",
    "unplaced_markers",
    "dated",
    "values_of",
]
