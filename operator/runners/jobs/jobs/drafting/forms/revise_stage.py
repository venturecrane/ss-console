"""An attorney's change to a form interrogatory response the Operator filed,
made IN the filed file, like every other response.

The base is the file as it sits on the matter now, read by the paper reader
(``paper/responses``: each "FORM INTERROGATORY NO. 8.4" its own response,
``Response.sub``). The text in the filed file wins: a line the firm's office
typed is never lost. The values saved at delivery (``saved``) are only the
writer's input, for their cites.

CODE decides every step:

* which responses change (``targets``): the dotted numbers the change names
  ("8.4", "No. 6.4"), a range ("8.4 to 8.8") and a series ("the 8 series");
  when it names none, every response. Only numbers the file answers: a number
  it does not is a hold, never a guess;
* how many calls: ONE write per touched section and at most ONE repair, told
  every problem (the reply's shape, or a line the office typed that the reply
  dropped); then a hold;
* what is filed: only the touched responses' own lines change (``edits``,
  ``paper/write``); every other paragraph of the file is its filed XML, and
  the restated interrogatory of a touched response too. A number the firm's
  policy fills (not applicable, 17.1) is left as filed.

Every hold has one closed reason (``HOLDS``), nothing is filed, and the firm
is told nothing new: ``unread`` (the file does not read as a form response),
``structure_change`` (the change names a number the file does not answer, or
one the form does not have), ``region_change`` (the response's words sit in
its heading line, which this never rewrites), ``over_cap`` (the projected
spend is over the cap, or a section is still not right after its repair).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping

from ..evidence.shapes import DocPages
from ..outcome import MARKERS
from ..paper import blocks as blocks_mod, read as read_mod, responses as rs_mod, write as write_mod
from ..paper.model import Paper, Unread
from . import answer_render, answer_stage
from .answers import Answer, AnswerError, Value, WorkUnit, work_units
from .catalog import Catalogue
from .checks import check, is_lead_in
from .render_body import render, to_markdown
from .saved import answer_from, answer_to

STAGE = "form_revise"
ATTORNEY = answer_render.PER_ATTORNEY
#: The file a value kept word for word from the filed response cites.
FILED = "FILED"
FORM_TYPE = "responses_to_form_interrogatories"
HOLDS = ("region_change", "structure_change", "unread", "over_cap")
#: The roles of a response's own lines (``render_body``): never its label or restated text.
_OWN = ("lead_in", "item_name", "value", "fixed")
_NUM = r"\d{1,2}\.\d{1,2}"
_RANGE = re.compile(
    rf"(?i)(?<![\w.$])({_NUM})\s*(?:-|–|—|\bto\b|\bthrough\b|\bthru\b)\s*(?:nos?\.?\s*)?({_NUM})(?![\d]|\.\d)"
)
_ONE = re.compile(rf"(?<![\w.$])({_NUM})(?![\d]|\.\d)")
_SERIES = re.compile(r"(?i)\b(\d{1,2})(?:\.0|\.x)?\s+series\b")
_QUOTED = re.compile(r"[\"“]([^\"“”]{3,})[\"”]")
#: A sentence about layout alone: it can change no value.
_LAYOUT = re.compile(
    r"(?i)\b(own line|separate line|new line|line break|each subpart|sub-?parts? (?:on|in)|indent|spacing|"
    r"format(?:ting)?|layout|bold|font|run together|one per line|break (?:it|them) out|list(?:ed)? separately)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")

#: The per-section call: (system, user, numbers, stage) -> the answers, or
#: ``AnswerError``. Today ``answer_stage.write_once``; the shared per-part
#: writer replaces it when it is routed.
Write = Callable[[str, str, tuple[str, ...], str], list[Answer]]


class Held(Exception):
    """The change cannot be made in the file: SMD's, nothing filed, the firm told nothing new."""

    def __init__(self, reason: str, why: str) -> None:
        if reason not in HOLDS:
            raise ValueError(f"not a hold reason: {reason}")
        super().__init__(f"held_for_smd: {reason}: {why}; nothing was filed"[:480])
        self.reason, self.why = reason, why


class PlaceRefused(ValueError):
    """The written file is not the filed file with only the touched responses changed."""


def layout_only(change: str) -> bool:
    """Every sentence of the change asks for layout and nothing else."""
    parts = [p.strip() for p in _SENTENCE.split(change) if p.strip()]
    return bool(parts) and all(_LAYOUT.search(p) for p in parts)


def plain(line: str) -> str:
    """A line's words with the lane's markers taken out."""
    return " ".join(MARKERS.sub(" ", line).split())


# ---- the filed file ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Filed:
    paper: Paper
    responses: rs_mod.Responses

    def ids(self, key: str) -> list[str]:
        """The response's answer paragraphs, in file order. Its objections
        (written by the firm, never by this lane) are carried as filed."""
        r = self.responses.by_key()[key]
        at = {b.id: k for k, b in enumerate(self.paper.blocks)}
        return sorted(r.answer_ids, key=lambda i: at[i])

    def objected(self, key: str) -> bool:
        """Whether an objection precedes the response's answer."""
        return bool(self.responses.by_key()[key].objections)

    def lines(self, key: str) -> list[str]:
        by = {b.id: b.text for b in self.paper.blocks}
        return [by[i] for i in self.ids(key)]


def read_filed(path: Path) -> Filed:
    got = read_mod.read(blocks_mod.read_docx(path))
    if isinstance(got, Unread):
        raise Held("unread", f"the filed form response does not read ({got.region}: {got.why})")
    try:
        rs = rs_mod.of(got)
    except rs_mod.NotResponses as exc:
        raise Held("unread", f"the filed file holds no responses ({exc})") from None
    if got.type != FORM_TYPE or not rs.items or any(r.sub is None for r in rs.items):
        raise Held("unread", f"the filed file reads as {got.type}, not as form interrogatory responses")
    return Filed(got, rs)


# ---- which responses ----------------------------------------------------------------------------------
def targets(change: str, keys: list[str], cat: Catalogue) -> tuple[str, ...]:
    """The responses the change touches, in file order: the numbers, ranges
    and series it names; every response when it names none. A dotted number
    the form does not have ("12.50" an hour) is not a response. ``Held``
    (structure_change) for a form number, range end or series the file does
    not answer."""
    order = {k: i for i, k in enumerate(keys)}
    hit: set[str] = set()
    missing: list[str] = []

    def need(n: str) -> None:
        if n in order:
            hit.add(n)
        elif cat.has(n):
            missing.append(n)

    text = change
    for m in _RANGE.finditer(change):
        a, b = m.group(1), m.group(2)
        if not (cat.has(a) and cat.has(b)):
            continue
        if a not in order or b not in order:
            missing += [n for n in (a, b) if n not in order]
        else:
            lo, hi = sorted((order[a], order[b]))
            hit.update(keys[lo : hi + 1])
        text = text.replace(m.group(0), " ")
    for n in _ONE.findall(text):
        need(n)
    for m in _SERIES.finditer(change):
        got = [k for k in keys if k.split(".")[0] == m.group(1)]
        if got:
            hit.update(got)
        else:
            missing.append(f"the {m.group(1)} series")
    if missing:
        raise Held("structure_change", f"the change names No(s). {', '.join(dict.fromkeys(missing))}, "
                   "which the filed response does not answer")  # fmt: skip
    return tuple(sorted(hit, key=order.__getitem__)) if hit else tuple(keys)


# ---- what each touched response says ---------------------------------------------------------------------
def staff_lines(filed: list[str], ours: list[str], leads: tuple[str, ...] = ()) -> list[str]:
    """The filed lines the values saved at delivery do not give: typed by the
    firm's office. A lead-in line is code's to set (``lead_line``), never the writer's."""
    mine = {plain(x) for x in ours}
    return [plain(x) for x in filed if plain(x) and plain(x) not in mine and not is_lead_in(x, leads)]


def lead_line(filed: list[str], firms: str, leads: tuple[str, ...]) -> list[str]:
    """The line a changed answer opens with: the firm's stated lead-in when it
    states one for this answer (``firms``), else the filed answer's own opening
    lead-in, carried as the office left it; none when the file has none."""
    if firms:
        return []  # rendered with the answer (``render_body``)
    return filed[:1] if filed and is_lead_in(filed[0], leads) else []


def _quoted(change: str) -> list[str]:
    return [" ".join(q.split()).lower() for q in _QUOTED.findall(change)]


def lost(staff: list[str], new: list[str], change: str) -> list[str]:
    """Office lines the new response drops. A line holding words the attorney
    quotes is his to change."""
    now = {plain(x) for x in new}
    asked = _quoted(change)
    return [s for s in staff if s not in now and not any(q in s.lower() for q in asked)]


def _as_stated(v: Value) -> Value:
    return replace(v, cites=tuple(replace(c, file=ATTORNEY) if c.file == FILED else c for c in v.cites))


def _marks_as(answers: list[Answer]) -> list[Answer]:
    """For the client marker only: a value kept from the filed file is no
    single-page record cite, so it is marked as a stated value is (not at all)."""
    return [
        replace(a, items=tuple(replace(it, parts={k: _as_stated(v) for k, v in it.parts.items()}) for it in a.items))
        for a in answers
    ]


def response_lines(
    answers: list[Answer], policy: Any, form: Any, cat: Catalogue, objected: tuple[str, ...] = ()
) -> dict[str, list[str]]:
    """Each number's own lines (its lead-in, then its answer), laid out by the
    same code as at delivery, checked, then marked. ``objected``: the numbers
    whose filed response carries an objection before the answer.
    ``answer_render.BodyCheckFailed`` when a check fails."""
    nums = tuple(a.number for a in answers)
    blocks = render(nums, answers, form, cat, objected)
    found = check(to_markdown(blocks), nums, answers, form, cat, objected)
    if found:
        raise answer_render.BodyCheckFailed(found)
    out: dict[str, list[str]] = {n: [] for n in nums}
    for b in answer_render.marked(blocks, tuple(_marks_as(answers)), policy, cat):
        if b.role in _OWN:
            out[b.number].append(b.text)
    return out


def corpus_of(saved: tuple[Answer, ...], change: str, filed_text: str) -> dict[str, DocPages]:
    """What a change can verify against: every excerpt verified at delivery,
    on its page, the attorney's own words, and the filed responses' words."""
    pages: dict[str, dict[int, list[str]]] = {}
    for a in saved:
        for it in a.items:
            for v in it.parts.values():
                for c in v.cites:
                    pages.setdefault(c.file, {}).setdefault(c.page, []).append(c.excerpt)
    out = {f: DocPages(f, {p: "\n".join(x) for p, x in ps.items()}) for f, ps in pages.items()}
    out[ATTORNEY] = DocPages(ATTORNEY, {1: change})
    out[FILED] = DocPages(FILED, {1: filed_text})
    return out


SYSTEM = (
    answer_stage.SYSTEM
    + " This is a CHANGE to responses already filed: return every number you are given, changed only as the "
    "attorney's request asks and otherwise exactly as it stands in the filed file. The filed file wins over the "
    'values saved at delivery. A value the attorney himself states is cited to file "ATTORNEY", page 1, with '
    'his words as the excerpt. A value kept word for word from the filed file is cited to file "FILED", page 1.'
)


def _user(nums: tuple[str, ...], group: WorkUnit, filed: Filed, saved: dict[str, Answer], staff: dict[str, list[str]],
          change: str, inp: Any, cat: Catalogue) -> str:  # fmt: skip
    now = "\n\n".join(f"{n}:\n" + "\n".join(filed.lines(n)) for n in nums)
    kept = "\n".join(f"{n}: {s}" for n in nums for s in staff[n])
    return "\n\n".join(
        x
        for x in (
            f"THE RESPONDING PARTY: {inp.responding_party}",
            f"SECTION {group.section} {group.title}: THE INTERROGATORIES (official text):\n\n"
            + answer_stage._numbers_text(nums, cat),
            "THE RESPONSES AS THEY STAND IN THE FILED FILE (the text that wins):\n\n" + now,
            "THE VALUES SAVED AT DELIVERY (JSON; for their cites only):\n"
            + json.dumps({"answers": [answer_to(saved[n]) for n in nums if n in saved]}, indent=1),
            ("LINES THE FIRM'S OFFICE TYPED (keep each one word for word unless the request changes it):\n" + kept)
            if kept
            else "",
            "THE ATTORNEY'S REQUEST (the instruction):\n" + change,
        )
        if x
    )


@dataclass(frozen=True)
class Revised:
    #: Every touched number's answer, as the next change's saved values.
    answers: tuple[Answer, ...]
    #: Each touched response whose lines change: its new lines.
    changed: dict[str, list[str]]
    calls: int
    sections: tuple[str, ...]
    per_attorney: tuple[tuple[str, str], ...]  # (number, subpart) the attorney's words support
    kept: tuple[tuple[str, str], ...]  # (number, subpart) kept word for word from the filed file


def _parts(answers: list[Answer], keep: Callable[[Value], bool]) -> tuple[tuple[str, str], ...]:
    return tuple((a.number, k) for a in answers for it in a.items for k, v in it.parts.items() if keep(v))


def _stated(v: Value) -> bool:
    return any(c.file == ATTORNEY for c in v.cites)


def _kept(v: Value) -> bool:
    return bool(v.cites) and all(c.file == FILED for c in v.cites)


def plan(keys: tuple[str, ...], policy: Any, cat: Catalogue) -> list[WorkUnit]:
    """The touched numbers a call writes, by section; ``Held`` for a number the form does not have."""
    odd = [n for n in keys if not cat.has(n)]
    if odd:
        raise Held("structure_change", f"the filed response answers No(s). {', '.join(odd)}, which the form lacks")
    fixed = set(policy.not_applicable) | {answer_stage.ADMISSIONS}
    return [g for g in work_units([n for n in keys if n not in fixed], cat) if g.numbers]


def revise(
    filed: Filed,
    saved: tuple[Answer, ...],
    change: str,
    inp: Any,
    policy: Any,
    write: Write,
    cat: Catalogue,
    keys: tuple[str, ...],
    price: Callable[[int], None] = lambda _c: None,
    log: Callable[[str], None] = lambda _m: None,
) -> Revised:
    """The touched responses written again, section by section, each checked
    before anything is placed. ``price`` is told every call's characters
    (write and repair) before the first."""
    form = answer_stage.effective_form(policy, inp)
    by = {a.number: a for a in saved}
    groups = plan(keys, policy, cat)
    objected = tuple(n for g in groups for n in g.numbers if filed.objected(n))
    leads = tuple(x for x in (form.lead_in, form.lead_in_after_objection) if x)
    ours = {n: response_lines([by[n]], policy, form, cat, objected)[n] if n in by else []
            for g in groups for n in g.numbers}  # fmt: skip
    staff = {n: staff_lines(filed.lines(n), ours[n], leads) for g in groups for n in g.numbers}
    filed_text = "\n".join(plain(x) for g in groups for n in g.numbers for x in filed.lines(n))
    corpus = corpus_of(saved, change, filed_text)
    users = [_user(g.numbers, g, filed, by, staff, change, inp, cat) for g in groups]
    price(2 * sum(len(SYSTEM) + len(u) for u in users))
    out: list[Answer] = []
    changed: dict[str, list[str]] = {}
    calls = 0
    for g, user in zip(groups, users):
        fix, problems = "", ["no reply"]
        got: list[Answer] = []
        lines: dict[str, list[str]] = {}
        for _attempt in range(2):  # one write, one repair
            calls += 1
            try:
                got = [answer_stage.keep_verified(a, corpus) for a in write(SYSTEM, user + fix, g.numbers, STAGE)]
                lines = {n: lead_line(filed.lines(n), form.lead(n in objected), leads) + ls
                         for n, ls in response_lines(got, policy, form, cat, objected).items()}  # fmt: skip
                problems = [f"No. {n} drops this line the firm's office typed: {s}" for n in g.numbers
                            for s in lost(staff[n], lines[n], change)]  # fmt: skip
            except (AnswerError, answer_render.BodyCheckFailed) as exc:
                problems = list(getattr(exc, "problems", None) or [str(exc)])
            if not problems:
                break
            fix = "\n\nYOUR LAST REPLY WAS NOT USED, for these problems; reply again in the shape: " + "; ".join(
                problems
            )
        else:
            raise Held("over_cap", f"section {g.section} is not right after its one repair: {'; '.join(problems)}")
        out += got
        changed.update({n: lines[n] for n in g.numbers if lines[n] != filed.lines(n)})
        log(f"  form revise: section {g.section}, {len(g.numbers)} response(s), {len(changed)} changed so far")
    return Revised(
        tuple(out), changed, calls, tuple(g.section for g in groups), _parts(out, _stated), _parts(out, _kept)
    )


# ---- placed in the filed file ---------------------------------------------------------------------------
def edits(filed: Filed, changed: Mapping[str, list[str]]) -> list[write_mod.PaperEdit]:
    """Each changed response's own paragraphs given its new lines, in place:
    a paragraph whose words stay is not touched, an extra line is a clone of
    the response's last paragraph, a surplus one goes. ``Held`` when a
    response's words sit in its heading line, or it has no paragraph of its
    own to clone."""
    out: list[write_mod.PaperEdit] = []
    by = {b.id: b.text for b in filed.paper.blocks}
    any_own = next((i for k in filed.responses.keys for i in filed.ids(k)), None)
    for key, new in changed.items():
        r = filed.responses.by_key()[key]
        old = filed.ids(key)
        if len(r.answer) != len(old):  # the answer starts on the heading line, which is never rewritten
            raise Held("region_change", f"No. {key}'s answer starts on its heading line, which is never rewritten")
        like = old[-1] if old else any_own
        if like is None or r.head_id is None:
            raise Held("structure_change", f"No. {key} has no response paragraph to write into")
        out += [write_mod.SetText(i, t) for i, t in zip(old, new) if by[i] != t]
        after = old[-1] if old else r.head_id
        for j, t in enumerate(new[len(old) :]):
            nid = f"{key}+{j}"
            out.append(write_mod.Insert(after, like, t, nid))
            after = nid
        out += [write_mod.Remove(i) for i in old[len(new) :]]
    return out


def place(filed: Filed, source: Path, changed: Mapping[str, list[str]]) -> write_mod.Written:
    """The changed responses written into the filed file, proven: only their
    paragraphs differ from the filed XML, and the written file reads back with
    every other response and every restated interrogatory as filed."""
    w = write_mod.write(filed.paper, edits(filed, changed), source)
    if w.problems:
        raise PlaceRefused("; ".join(w.problems)[:400])
    back = read_mod.read(blocks_mod.from_document(_doc(w.blob)))
    if isinstance(back, Unread):
        raise PlaceRefused(f"the written file does not read back: {back.why}")
    now, was = rs_mod.of(back).by_key(), filed.responses.by_key()
    if list(now) != list(was):
        raise PlaceRefused("the written file answers other numbers than the filed one")
    moved = [k for k in was if now[k].request != was[k].request or (k not in changed and now[k].words != was[k].words)]
    if moved:
        raise PlaceRefused(f"words outside the changed responses moved: No(s). {', '.join(moved)}")
    return w


def _doc(blob: bytes) -> Any:
    import io

    import docx

    return docx.Document(io.BytesIO(blob))


def load_saved(raw: Mapping[str, Any]) -> tuple[Answer, ...]:
    return tuple(answer_from(a) for a in raw["answers"])
