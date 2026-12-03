"""An attorney's change to a form interrogatory response the Operator filed,
made IN the filed file, like every other response.

The base is the file as it sits on the matter now, read by the paper reader
(``paper/responses``: each "FORM INTERROGATORY NO. 8.4" its own response,
``Response.sub``). The text in the filed file wins: a line the firm's office
typed is never lost. The values saved at delivery (``saved``) are only the
writer's input, for their cites.

CODE decides every step:

* which responses change (``targets``): ONE model call names them, each
  with the attorney's own words, and code checks every one
  (``revise_targets``); any failed check is a hold, never a guess;
* how many calls: ONE write per touched section and at most ONE repair, told
  every problem (the reply's shape, a line the office typed that the reply
  dropped, or, in a response the change does not name, a value the file
  gives that the reply drops); then a hold. A section's verified answers are
  saved as it finishes (``keep``), so a resumed job pays only for the rest;
* what is filed: only the touched responses' answer lines change (``edits``,
  ``paper/write``), aligned by their words, so a line whose words stay keeps
  its filed text (a client marker the office took out stays out). Every other
  paragraph is its filed XML: the restated interrogatory and the firm's own
  objections of a touched response too. A number the firm's policy fills (not
  applicable, 17.1) is left as filed.

Every hold has one closed reason (``HOLDS``), nothing is filed, and the firm
is told nothing new: ``unread`` (the file does not read as a form response),
``structure_change`` (which responses the change means does not pass code's
checks, or it names only numbers the firm's policy fills),
``region_change`` (the answer starts in its heading line, which this never
rewrites, or the written file would move words outside the touched answers),
``over_cap`` (the projected spend is over the cap, or a section is still not
right after its repair).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping

from ..evidence.shapes import DocPages
from ..outcome import MARKERS
from ..paper import blocks as blocks_mod, read as read_mod, responses as rs_mod, write as write_mod
from ..paper.model import Paper, Unread
from . import answer_render, answer_stage, revise_targets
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
_QUOTED = re.compile(r"[\"“]([^\"“”]{3,})[\"”]")
#: A sentence about layout alone: it can change no value.
_LAYOUT = re.compile(
    r"(?i)\b(own line|separate line|new line|line break|each subpart|sub-?parts? (?:on|in)|indent|spacing|"
    r"format(?:ting)?|layout|bold|font|run together|one per line|break (?:it|them) out|list(?:ed)? separately)\b"
)
#: What a value carries: a sentence holding one is never about layout alone.
_VALUE_SIGN = re.compile(r"[\d$\"“”]")
#: Sentence ends, never after "No." / "Nos." (a number follows).
_SENTENCE = re.compile(r"(?<!\bNo\.)(?<!\bNos\.)(?<=[.!?])\s+(?=[A-Z\"“(])|\n+")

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
    """The written file is not the filed file with only the touched answers
    changed (the revise job holds it as ``region_change``)."""


def layout_only(change: str) -> bool:
    """Every sentence of the change asks for layout and nothing else: none
    holds a digit, a "$", a quote or a number, which only a value carries."""
    parts = [p.strip() for p in _SENTENCE.split(change) if p.strip()]

    def bare(p: str) -> str:  # the response numbers it names are no value
        for s, e in sorted(revise_targets.spans(p), reverse=True):
            p = p[:s] + " " + p[e:]
        return p

    return bool(parts) and all(_LAYOUT.search(p) and not _VALUE_SIGN.search(bare(p)) for p in parts)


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
#: The target call: (system, user) -> the model's parsed reply.
Ask = Callable[[str, str], Any]


def targets(change: str, keys: list[str], cat: Catalogue, ask: Ask) -> revise_targets.Found:
    """The responses the change asks to change (``revise_targets``): read by
    ONE model call, its answer held to code's checks. ``Held``
    (structure_change) on any failed check: a number not on the form or not
    in the file, words that are not the attorney's or do not point to the
    number, a form number in the change the answer leaves out, or no
    response at all. Code never guesses which responses a change means."""
    got = revise_targets.check(ask(revise_targets.SYSTEM, revise_targets.user(change, keys, cat)), change, keys, cat)
    if got.problems:
        raise Held("structure_change", "which responses to change is not clear: " + "; ".join(got.problems))
    return got


# ---- what each touched response says ---------------------------------------------------------------------
def staff_lines(filed: list[str], ours: list[str], leads: tuple[str, ...] = ()) -> list[str]:
    """The filed lines the values saved at delivery do not give: typed by the
    firm's office. The answer's OPENING lead-in is code's to set
    (``lead_line``); one the office typed inside the answer is the office's."""
    mine = {plain(x) for x in ours}
    opens = 1 if filed and is_lead_in(filed[0], leads) else 0
    return [plain(x) for x in filed[opens:] if plain(x) and plain(x) not in mine]


def lead_line(filed: list[str], firms: str, leads: tuple[str, ...]) -> list[str]:
    """The line a changed answer opens with: the firm's stated lead-in when it
    states one for this answer (``firms``), else the filed answer's own opening
    lead-in, carried as the office left it; none when the file has none."""
    if firms:
        return []  # rendered with the answer (``render_body``)
    return filed[:1] if filed and is_lead_in(filed[0], leads) else []


def quotes_by_number(
    change: str, found: tuple[revise_targets.Target, ...], keys: tuple[str, ...]
) -> dict[str, list[str]]:
    """The words the attorney quotes, by the response each quote is about:
    the targets whose words sit in the quote's own sentence, else every
    touched response."""
    out: dict[str, list[str]] = {}
    for part in _SENTENCE.split(change):
        qs = [" ".join(q.split()).lower() for q in _QUOTED.findall(part or "")]
        flat = " ".join((part or "").split())
        here = [t.number for t in found if t.quote in flat]
        for n in (here or keys) if qs else ():
            out.setdefault(n, []).extend(qs)
    return out


def lost(staff: list[str], new: list[str], quoted: list[str]) -> list[str]:
    """Office lines the new response drops. A line holding, as whole words,
    words the attorney quotes about THIS response is his to change."""
    now = {plain(x) for x in new}
    asked = [re.compile(r"(?<!\w)" + re.escape(q) + r"(?!\w)") for q in quoted]
    return [s for s in staff if s not in now and not any(q.search(s.lower()) for q in asked)]


def as_filed(new: list[str], filed: list[str]) -> list[str]:
    """A new line whose words are a filed line's is that filed line, as the
    office left it (a client marker it took out stays out)."""
    by = {}
    for x in filed:
        by.setdefault(plain(x), x)
    return [by.get(plain(x), x) for x in new]


def values_dropped(
    n: str, delivered: list[str], filed: list[str], new: list[str], fixed: set[str], leads: tuple[str, ...] = ()
) -> list[str]:
    """In a response the change does not name: each subpart (or the answer)
    the file still gives a delivered value for that the new lines no longer
    give one for. ``fixed``: the firm's sentences, and a lead-in line: no value."""

    def counts(lines: list[str]) -> dict[str, int]:
        out: dict[str, int] = {}
        for x in lines:
            m = re.match(r"\(([a-z])\)\s+(.*)$", plain(x))
            body, letter = (m.group(2), m.group(1)) if m else (plain(x), "")
            if body and body not in fixed and not is_lead_in(x, leads):
                out[letter] = out.get(letter, 0) + 1
        return out

    still = {plain(x) for x in filed}
    was, now = counts([x for x in delivered if plain(x) in still]), counts(new)
    return [f"No. {n} no longer gives the value the file gives{' for (' + k + ')' if k else ''}"
            for k, c in was.items() if now.get(k, 0) < c]  # fmt: skip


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
    """The touched numbers a call writes, by section. ``Held``
    (structure_change) for a number the form does not have, and when every
    touched number is one the firm's policy fills (nothing a change can write)."""
    odd = [n for n in keys if not cat.has(n)]
    if odd:
        raise Held("structure_change", f"the filed response answers No(s). {', '.join(odd)}, which the form lacks")
    fixed = set(policy.not_applicable) | {answer_stage.ADMISSIONS}
    out = [g for g in work_units([n for n in keys if n not in fixed], cat) if g.numbers]
    if keys and not out:
        raise Held("structure_change", f"No(s). {', '.join(keys)} are answered by the firm's policy, not by a change")
    return out


@dataclass(frozen=True)
class _Ctx:
    filed: Filed
    form: Any
    policy: Any
    cat: Catalogue
    objected: tuple[str, ...]
    leads: tuple[str, ...]
    named: frozenset[str]
    ours: dict[str, list[str]]
    staff: dict[str, list[str]]
    quoted: dict[str, list[str]]


def _lines(c: _Ctx, got: list[Answer]) -> dict[str, list[str]]:
    rendered = response_lines(got, c.policy, c.form, c.cat, c.objected)
    return {n: as_filed(lead_line(c.filed.lines(n), c.form.lead(n in c.objected), c.leads) + ls, c.filed.lines(n))
            for n, ls in rendered.items()}  # fmt: skip


def _problems(c: _Ctx, nums: tuple[str, ...], lines: dict[str, list[str]], got: list[Answer]) -> list[str]:
    out = [f"No. {n} drops this line the firm's office typed: {s}" for n in nums
           for s in lost(c.staff[n], lines[n], c.quoted.get(n, []))]  # fmt: skip
    kinds = {a.number: a.kind for a in got}
    for n in (n for n in nums if n not in c.named):  # the change does not name it: what the file gives stays
        fixed = {c.form.sentence(n, k) for k in ("none", "no_information", "not_applicable")}
        out += values_dropped(n, c.ours[n], c.filed.lines(n), lines[n], fixed, c.leads)
        gave = [x for x in c.filed.lines(n) if not is_lead_in(x, c.leads) and plain(x) not in fixed]
        if kinds.get(n) in ("none", "no_information") and gave:
            out.append(f"No. {n} comes back as {kinds[n]}, but the file answers it and the change does not name it")
    return list(dict.fromkeys(out))


def _section(c: _Ctx, g: WorkUnit, user: str, write: Write, corpus: Any) -> tuple[list[Answer], dict, int]:
    fix, problems, calls = "", ["no reply"], 0
    for _attempt in range(2):  # one write, one repair
        calls += 1
        try:
            got = [answer_stage.keep_verified(a, corpus) for a in write(SYSTEM, user + fix, g.numbers, STAGE)]
            lines = _lines(c, got)
            problems = _problems(c, g.numbers, lines, got)
        except (AnswerError, answer_render.BodyCheckFailed) as exc:
            problems = list(getattr(exc, "problems", None) or [str(exc)])
        if not problems:
            return got, lines, calls
        fix = "\n\nYOUR LAST REPLY WAS NOT USED, for these problems; reply again in the shape: " + "; ".join(
            str(p) for p in problems
        )
    raise Held("over_cap", f"section {g.section} is not right after its one repair: {'; '.join(map(str, problems))}")


@dataclass(frozen=True)
class Saved:
    """A section's verified answers, saved as it finished, and what they were written for (``section_stamp``)."""

    stamp: str
    answers: tuple[Answer, ...]


def section_stamp(change: str, base: str, keys: tuple[str, ...], numbers: tuple[str, ...]) -> str:
    """What a section's answers were written for: the change's words, the filed file, the touched responses."""
    return hashlib.sha256(json.dumps([change, base, list(keys), list(numbers)]).encode("utf-8")).hexdigest()


def _fits(s: Saved, stamp: str, groups: list[WorkUnit], section: str) -> bool:
    nums = next(g.numbers for g in groups if g.section == section)
    return s.stamp == stamp and sorted(a.number for a in s.answers) == sorted(nums)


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
    done: Mapping[str, Saved] | None = None,
    keep: Callable[[str, Saved], None] = lambda _s, _a: None,
    base: str = "",
    found: revise_targets.Found | None = None,
) -> Revised:
    """The touched responses written again, section by section, each checked
    before anything is placed (``found``: the checked targets ``keys`` came
    from; without it every key counts as named by number). ``price`` is told the characters of every
    call still to make (write and repair) before the first. ``done``: the
    sections a resumed job already wrote (``keep`` saved each as it finished),
    reused with no call only when written for this very change to this very
    file (``base``: the filed draft's sha256), for the same touched
    responses, and covering exactly the section's numbers."""
    form = answer_stage.effective_form(policy, inp)
    by = {a.number: a for a in saved}
    groups = plan(keys, policy, cat)
    done = done or {}
    stamps = {g.section: section_stamp(change, base, keys, g.numbers) for g in groups}
    reuse = {s: done[s].answers for s in stamps if s in done and _fits(done[s], stamps[s], groups, s)}
    objected = tuple(n for g in groups for n in g.numbers if filed.objected(n))
    leads = tuple(x for x in (form.lead_in, form.lead_in_after_objection) if x)
    try:
        ours = {n: response_lines([by[n]], policy, form, cat, objected)[n] if n in by else []
                for g in groups for n in g.numbers}  # fmt: skip
    except answer_render.BodyCheckFailed as exc:
        raise Held("structure_change", f"the values saved at delivery no longer lay out: {exc}") from None
    staff = {n: staff_lines(filed.lines(n), ours[n], leads) for g in groups for n in g.numbers}
    # named by their own number; one reached by its series or its subject keeps every value the file gives
    named = frozenset(found.listed if found else keys)
    quoted = quotes_by_number(change, found.targets if found else (), keys)
    c = _Ctx(filed, form, policy, cat, objected, leads, named, ours, staff, quoted)
    filed_text = "\n".join(plain(x) for g in groups for n in g.numbers for x in filed.lines(n))
    corpus = corpus_of(saved, change, filed_text)
    users = {g.section: _user(g.numbers, g, filed, by, staff, change, inp, cat) for g in groups}
    price(2 * sum(len(SYSTEM) + len(u) for s, u in users.items() if s not in reuse))
    out: list[Answer] = []
    changed: dict[str, list[str]] = {}
    calls = 0
    for g in groups:
        if g.section in reuse:
            got = list(reuse[g.section])
            lines = _lines(c, got)
        else:
            got, lines, n_calls = _section(c, g, users[g.section], write, corpus)
            calls += n_calls
            keep(g.section, Saved(stamps[g.section], tuple(got)))
        out += got
        changed.update({n: lines[n] for n in g.numbers if lines[n] != filed.lines(n)})
        log(f"  form revise: section {g.section}, {len(g.numbers)} response(s), {len(changed)} changed so far")
    return Revised(
        tuple(out), changed, calls, tuple(g.section for g in groups), _parts(out, _stated), _parts(out, _kept)
    )


# ---- placed in the filed file ---------------------------------------------------------------------------
_SUBPART = re.compile(r"\s*\([a-z]\)\s")


def _role(text: str, lettered: bool) -> str:
    """A line's role, for the paragraph a new line is cloned from: the
    lead-in, a value (a lettered subpart, or a line of an unlettered
    answer), or an item's name (a plain line of a lettered answer)."""
    if is_lead_in(text):
        return "lead_in"
    return "value" if _SUBPART.match(text) or not lettered else "item_name"


def edits(filed: Filed, changed: Mapping[str, list[str]]) -> list[write_mod.PaperEdit]:
    """Each changed response's answer paragraphs given its new lines, in
    place, aligned by their words: a paragraph whose words stay is not
    touched, a changed one gets its new words, a new line is a clone of the
    nearest paragraph of its own role (lead-in, item name, value), a line that
    goes is removed. An answer after the firm's objections stays after them.
    ``Held`` when an answer starts on its heading line, or the response has
    no paragraph to write into."""
    import difflib

    out: list[write_mod.PaperEdit] = []
    by = {b.id: b.text for b in filed.paper.blocks}
    own = [i for k in filed.responses.keys for i in filed.ids(k)]
    role_of: dict[str, str] = {}
    for k in filed.responses.keys:
        ids = filed.ids(k)
        lett = any(_SUBPART.match(by[i]) for i in ids)
        role_of.update({i: _role(by[i], lett) for i in ids})
    for key, new in changed.items():
        r = filed.responses.by_key()[key]
        old = filed.ids(key)
        if len(r.answer) != len(old):  # the answer starts on the heading line, which is never rewritten
            raise Held("region_change", f"No. {key}'s answer starts on its heading line, which is never rewritten")
        if r.head_id is None or not (old or own):
            raise Held("structure_change", f"No. {key} has no response paragraph to write into")

        lettered = any(_SUBPART.match(x) for x in [*new, *(by[i] for i in old)])

        def like(t: str, at: int, old: list[str] = old, key: str = key, lettered: bool = lettered) -> str:
            """The paragraph a new line is cloned from: the nearest of its own role in this answer, else
            in the file. A lead-in where the file has none takes a value's paragraph; nothing else is a guess."""
            near = sorted(old, key=lambda i: abs(old.index(i) - at))
            for want in (_role(t, lettered), *(("value",) if _role(t, lettered) == "lead_in" else ())):
                got = next((i for i in [*near, *own] if role_of[i] == want), None)
                if got is not None:
                    return got
            raise Held("structure_change", f"No. {key} has no paragraph like its new line to copy: {t[:60]}")

        # the last paragraph placed so far: an answer goes after the firm's objections, never above them
        cursor = r.objection_ids[-1] if r.objection_ids else r.head_id
        sm = difflib.SequenceMatcher(None, [plain(by[i]) for i in old], [plain(t) for t in new], autojunk=False)
        k = 0
        for _tag, i1, i2, j1, j2 in sm.get_opcodes():
            olds, news = old[i1:i2], new[j1:j2]
            used: set[str] = set()
            last = -1
            for t in news:  # a new line takes the next filed paragraph of its own role, in order
                j = next((j for j in range(last + 1, len(olds)) if role_of[olds[j]] == _role(t, lettered)), None)
                if j is None:
                    nid = f"{key}+{k}"
                    k += 1
                    out.append(write_mod.Insert(cursor, like(t, i1), t, nid))
                    cursor = nid
                    continue
                last, cursor = j, olds[j]
                used.add(olds[j])
                if by[olds[j]] != t:
                    out.append(write_mod.SetText(olds[j], t))
            out += [write_mod.Remove(i) for i in olds if i not in used]
    return out


def place(filed: Filed, source: Path, changed: Mapping[str, list[str]]) -> write_mod.Written:
    """The changed responses written into the filed file, proven: only their
    paragraphs differ from the filed XML, and the written file reads back with
    every other response and every restated interrogatory as filed."""
    try:
        w = write_mod.write(filed.paper, edits(filed, changed), source)
    except write_mod.WriteRefused as exc:
        raise PlaceRefused(str(exc)[:400]) from None
    if w.problems:
        raise PlaceRefused("; ".join(w.problems)[:400])
    back = read_mod.read(blocks_mod.from_document(_doc(w.blob)))
    if isinstance(back, Unread):
        raise PlaceRefused(f"the written file does not read back: {back.why}")
    now, was = rs_mod.of(back).by_key(), filed.responses.by_key()
    if list(now) != list(was):
        raise PlaceRefused("the written file answers other numbers than the filed one")
    moved = [k for k in was if now[k].request != was[k].request or now[k].objections != was[k].objections
             or (k not in changed and now[k].words != was[k].words)]  # fmt: skip
    if moved:
        raise PlaceRefused(f"words outside the changed responses moved: No(s). {', '.join(moved)}")
    return w


def _doc(blob: bytes) -> Any:
    import io

    import docx

    return docx.Document(io.BytesIO(blob))


def load_saved(raw: Mapping[str, Any]) -> tuple[Answer, ...]:
    return tuple(answer_from(a) for a in raw["answers"])
