"""The quality checker's paper habits: what EVERY one of the firm's own finished
documents of one kind shares, measured by code, and a first draft stopped
before filing when it departs from one (2026-12-04).

WHY. A discovery-response draft was laid on the wrong paper: another footer,
the wrong Responding Party, "Claimant"/"Respondent" where the firm's papers
say "Plaintiff"/"Defendant", and another spacing under each label. Every one
of those is something the firm's own papers never do, and each was sent with
a note at most. A departure from the firm's own paper is not a note: the draft
stops before it is filed (``CODE``), SMD's to fix, the firm told nothing.

WHAT IS MEASURED (:func:`measure`, pure code over the Word file, $0). Each
field is a value per paper, from a closed set of fields:

* ``footer.*``: whether a PAGE field numbers the pages, the shape of the
  page-number line ("Page # of #"), how many distinct lines the footers hold,
  whether a footer line repeats the document's own title, whether a footer
  line is ruled;
* ``party_line:<LABEL>``: each "PROPOUNDING PARTY:"-style line the paper
  carries, as typed (label style is part of the habit), and ``.role`` the
  party word after its colon (Plaintiff, Defendant, ...); ``party_line.sep``,
  a tab or a space after the colon;
* ``role:<word>``: whether each party word of a closed list (``ROLES``) is used
  before the first item label (the caption, the party lines, the opening);
* ``caption:<part>``: whether each caption part of a closed list
  (``CAPTION_PARTS``) is there;
* ``label.shape:<shape>``: each kind of item label ("RESPONSE TO SPECIAL
  INTERROGATORY NO. #:"), as typed; ``label.bold``, ``label.underline``,
  ``label.own_line`` and ``label.spacing`` (blank lines and points before and
  after the label), each the value most of the paper's labels show.

WHAT A HABIT IS (:func:`learn`). A field is a habit only when every one of the
firm's papers of the kind shows the same value, and there are at least
``HOLD_MIN`` of them: one paper is a layout, not yet a habit. A field one
paper lacks reads as absent for an open family (a party line or a label shape
another paper has), so a label every paper has is held, and a label or party
line no paper has, in a draft, departs too. Values are field names and
closed words only, never a document's text: a habit can never hold a client's
name, and the stop's reason names fields, never words of any paper.

WHERE THE PAPERS COME FROM. The firm's own documents of the unit's kind the
draft was written from: its Document Library examples for that kind
(``library_examples.CHOICE``), else the firm file's exemplars of that kind
(``firm.exemplar_paths``). Fewer than ``HOLD_MIN`` readable: no habit, nothing
stops, and the job is what it was. A filed final reaches here by being
accepted into the library (the library is the one home).

    python -m jobs.drafting.paper.habits replay <firm-dir> <drafts-dir>

reads ``<firm-dir>/<kind>/*.docx`` and ``<drafts-dir>/<kind>/*.docx`` and
prints, per kind, counts and field names only: papers read, habits held, drafts
checked, drafts stopped, and per field how many drafts it stopped.
"""

from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The reason code of a draft stopped for departing from a habit (``endings.py``).
CODE = "firm_paper_departure"
#: Fewer of the firm's papers of a kind than this hold no habit. A constant of
#: the check, never a firm's setting.
HOLD_MIN = 2
#: The open families: a field of one that the firm's papers never show, in a
#: draft, departs (a footer has no open family: its fields are closed).
OPEN = ("party_line:", "label.shape:")

Value = bool | str

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ROLES = (
    "plaintiff",
    "defendant",
    "claimant",
    "respondent",
    "petitioner",
    "cross-complainant",
    "cross-defendant",
    "appellant",
    "appellee",
)
_ROLE = re.compile(r"(?i)\b(" + "|".join(re.escape(r) for r in ROLES) + r")s?\b")
CAPTION_PARTS: dict[str, re.Pattern[str]] = {
    k: re.compile(v, re.I)
    for k, v in {
        "bar_number": r"\bstate bar no\b|\bsbn\b|\bbar no\.",
        "attorneys_for": r"\battorneys? for\b",
        "court": r"\b(superior|district|municipal) court\b|\bcourt of\b",
        "county": r"\bcounty of\b",
        "case_number": r"\bcase no\b|\bcase number\b",
        "judge": r"\bjudge\b|\bhon\.",
        "department": r"\bdept\b|\bdepartment\b",
        "filed": r"\b(complaint|action) filed\b",
        "trial_date": r"\btrial date\b",
        "does": r"\bdoes 1\b",
    }.items()
}
#: An item label: a few words naming a request, its number, an optional colon.
_LABEL = re.compile(
    r"^\s*((?:[A-Za-z][A-Za-z'’,.()/-]*\s+){1,9}?(?:NO\.|No\.|NUMBER|Number)\s*\d+[A-Za-z]?(?:\.\d+)?\s*:?)"
)
_LABEL_WORDS = re.compile(r"(?i)interrogator|request|admission|production|response|demand|inspection")
_PARTY_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{2,30}PARTY|SET\s+(?:NO\.?|NUMBER))\s*:([ \t]*)(.*)$", re.I)


def _ws(s: str) -> str:
    return " ".join(s.split())


def _shape(s: str) -> str:
    return _ws(re.sub(r"\d+[A-Za-z]?(?:\.\d+)*", "#", s))


def _role(text: str) -> str:
    m = _ROLE.search(text)
    return m.group(1).lower() if m else "-"


# ---- the footer -------------------------------------------------------------


def _footer_line(p: Any) -> tuple[str, bool]:
    """A footer paragraph's text with each field's result as "#", and whether a
    PAGE field is in it. A field's cached result is never read: Word saves one
    and our render does not."""
    out, page, state = [], False, None
    skip = {d for fs in p.iter(f"{_W}fldSimple") for d in fs.iter() if d is not fs}
    for el in p.iter():
        if el in skip:
            continue
        if el.tag == f"{_W}fldSimple":
            page |= "PAGE" in (el.get(f"{_W}instr") or "").upper()
            out.append("#")
        elif el.tag == f"{_W}fldChar":
            kind = el.get(f"{_W}fldCharType")
            state = {"begin": "instr", "separate": "result", "end": None}.get(kind, state)
            if kind == "separate":
                out.append("#")
        elif el.tag == f"{_W}instrText":
            page |= "PAGE" in (el.text or "").upper()
        elif el.tag == f"{_W}t" and state is None:
            out.append(el.text or "")
        elif el.tag == f"{_W}tab" and state is None:
            out.append(" ")
    return _shape("".join(out)), page


def _words(s: str) -> set[str]:
    return {w.removesuffix("'s").removesuffix("’s") for w in re.findall(r"[a-z][a-z'’]{2,}", s.lower())}


def _titled(line: str, body: list[set[str]]) -> bool:
    """Whether a footer line names the document as its body does: four words
    or more, nearly all of them in one body paragraph (a footer title often
    drops the party's name the body title carries)."""
    w = _words(line)
    return len(w) >= 4 and any(len(w & b) >= 0.8 * len(w) for b in body)


def _footer(blob: bytes, body: list[set[str]]) -> dict[str, Value]:
    from lxml import etree

    lines: list[str] = []
    page_text, page, ruled = "-", False, False
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in sorted(n for n in z.namelist() if re.fullmatch(r"word/footer\d*\.xml", n)):
            root = etree.fromstring(z.read(name))
            for p in root.iter(f"{_W}p"):
                text, has_page = _footer_line(p)
                ruled |= p.find(f"{_W}pPr/{_W}pBdr") is not None
                if has_page:
                    page = True
                    page_text = text if len(text) <= 24 else "long"
                if text.strip("# ") and text not in lines:
                    lines.append(text)
    return {
        "footer.page_field": page,
        "footer.page_text": page_text,
        "footer.lines": str(len(lines)),
        "footer.title": any(_titled(x, body) for x in lines),
        "footer.ruled": ruled,
    }


# ---- the body ----------------------------------------------------------------


def _space(p: Any, attr: str) -> str:
    v, s = getattr(p.paragraph_format, attr), p.style
    while v is None and s is not None:
        v, s = getattr(s.paragraph_format, attr), s.base_style
    return "-" if v is None else str(round(v.pt))


def _flag(p: Any, attr: str, upto: int) -> bool:
    """Whether every run with text inside the label's first ``upto`` characters
    is ``attr`` (bold, underline), the style chain read when the run says nothing."""
    seen, at = [], 0
    for r in p.runs:
        if at >= upto:
            break
        at += len(r.text)
        if r.text.strip():
            v, s = getattr(r.font, attr), r.style
            while v is None and s is not None:
                v, s = getattr(s.font, attr), s.base_style
            ps = p.style
            while v is None and ps is not None:
                v, ps = getattr(ps.font, attr), ps.base_style
            seen.append(bool(v))
    return bool(seen) and all(seen)


def label_of(text: str) -> str | None:
    """The item label ``text`` starts with, as typed, or None."""
    m = _LABEL.match(text)
    return m.group(1).strip() if m and _LABEL_WORDS.search(m.group(1)) else None


def _labels(paras: list[Any]) -> dict[str, Value]:
    out: dict[str, Value] = {}
    styles: Counter[tuple[bool, bool, bool, str]] = Counter()
    texts = [p.text for p in paras]
    for i, p in enumerate(paras):
        lab = label_of(texts[i])
        if lab is None:
            continue
        out[f"label.shape:{_shape(lab)}"] = True
        before = next((k for k in range(i) if texts[i - 1 - k].strip()), i)
        after = next((k for k in range(len(texts) - i - 1) if texts[i + 1 + k].strip()), 0)
        own = not texts[i].strip()[len(lab) :].strip()
        spacing = f"blank_before={before} blank_after={after if own else '-'} "
        spacing += f"before={_space(p, 'space_before')} after={_space(p, 'space_after')}"
        styles[(_flag(p, "bold", len(lab)), _flag(p, "underline", len(lab)), own, spacing)] += 1
    if styles:
        bold, under, own, spacing = styles.most_common(1)[0][0]
        out.update({"label.bold": bold, "label.underline": under, "label.own_line": own, "label.spacing": spacing})
    return out


def _head(texts: list[str]) -> dict[str, Value]:
    """Party lines, party words and caption parts, read before the first label."""
    first = next((i for i, t in enumerate(texts) if label_of(t)), len(texts))
    head = texts[:first]
    out: dict[str, Value] = {}
    seps: Counter[str] = Counter()
    for t in head:
        m = _PARTY_LINE.match(t)
        if m:
            lab = _ws(m.group(1)) + ":"
            out[f"party_line:{lab}"] = True
            out[f"party_line:{lab}.role"] = _role(m.group(3))
            seps["tab" if "\t" in m.group(2) else "space"] += 1
    if seps:
        out["party_line.sep"] = seps.most_common(1)[0][0]
    words = {m.group(1).lower() for t in head for m in _ROLE.finditer(t)}
    out.update({f"role:{r}": r in words for r in ROLES})
    joined = "\n".join(head)
    out.update({f"caption:{k}": bool(rx.search(joined)) for k, rx in CAPTION_PARTS.items()})
    return out


def measure(blob: bytes) -> dict[str, Value]:
    """Every field (the module docstring) the Word file ``blob`` shows."""
    import docx
    from docx.text.paragraph import Paragraph

    doc = docx.Document(io.BytesIO(blob))
    every = [Paragraph(p, doc.part).text for p in doc.element.body.iter(f"{_W}p")]
    body = [_words(t) for t in every if t.strip()]
    out = _footer(blob, body)
    out.update(_head(every))
    out.update(_labels(list(doc.paragraphs)))
    return out


# ---- habits and departures -----------------------------------------------------


@dataclass
class Habits:
    """What every one of ``documents`` papers of a kind shares (``held``), and
    every field any of them showed (``seen``, for the open families)."""

    documents: int
    held: dict[str, Value] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)


def _open(name: str) -> bool:
    return name.startswith(OPEN) and not name.endswith(".role")


def learn(papers: Iterable[dict[str, Value]]) -> Habits:
    """The habits of the measured ``papers`` (module docstring): none below ``HOLD_MIN``."""
    got = list(papers)
    seen = {k for p in got for k in p}
    if len(got) < HOLD_MIN:
        return Habits(len(got), {}, seen)
    held: dict[str, Value] = {}
    for name in sorted(seen):
        vals = {p.get(name, False) if _open(name) else p.get(name) for p in got}
        only = vals.pop() if len(vals) == 1 else None
        if only is not None:
            held[name] = only
    return Habits(len(got), held, seen)


def departures(habits: Habits, draft: dict[str, Value]) -> list[tuple[str, Value, Value]]:
    """``(field, the firm's value, the draft's)`` for each habit the draft breaks,
    and each open-family field the draft shows that no paper of the firm's does."""
    out: list[tuple[str, Value, Value]] = []
    for name, want in habits.held.items():
        got = draft.get(name, False if _open(name) else "-")
        if got != want:
            out.append((name, want, got))
    if habits.held:
        out += [(n, False, True) for n in sorted(draft) if _open(n) and n not in habits.seen and draft[n] is True]
    return out


def _shown(v: Value) -> str:
    return json.dumps(v) if isinstance(v, bool) else v


def reason(kind: str, habits: Habits, found: list[tuple[str, Value, Value]]) -> str:
    """The stop's reason: field names and values only, never a paper's words."""
    head = (
        f"{CODE}: the draft departs from {len(found)} habit(s) all {habits.documents} of the firm's own {kind} share: "
    )
    return head + "; ".join(f"{n} expected {_shown(w)} got {_shown(g)}" for n, w, g in found)


# ---- the job ----------------------------------------------------------------------


def _measured(blobs: Iterable[bytes], log: Any = None) -> list[dict[str, Value]]:
    out = []
    for b in blobs:
        try:
            out.append(measure(b))
        except Exception as exc:  # noqa: BLE001 - a paper that does not read teaches no habit
            if log is not None:
                log(f"  firm paper habits: one of the firm's papers did not read ({exc.__class__.__name__})")
    return out


def firm_papers(run: Any, u: Any) -> list[bytes]:
    """The firm's own documents of ``u``'s kind (module docstring): the library
    examples the unit's choice names, else the firm file's exemplars of the kind."""
    from .. import library_examples as lx

    choice = Path(u.data) / lx.CHOICE
    if choice.is_file():
        c = json.loads(choice.read_text(encoding="utf-8"))
        if c.get("source") == lx.LIBRARY:
            return lx.example_bytes(run, run.cls, c["files"])
        if c.get("source") == lx.NONE:
            return []
    paths = run.firm.exemplar_paths(run.cls, getattr(u, "variant", None))
    return [p.read_bytes() for p in paths if p.is_file()]


def stop_if_departs(run: Any, u: Any, path: Path) -> None:
    """``finish._render_unit``'s check of the rendered draft at ``path``: raises
    ``DraftingFailed`` (``CODE``) on any departure from the firm's habits for
    its kind. Fewer than ``HOLD_MIN`` papers: nothing, and the job is as it was.
    A rendered draft that cannot be measured, against held habits, stops too:
    a held habit is never passed unread."""
    from ..outcome import DraftingFailed

    habits = learn(_measured(firm_papers(run, u), run.log))
    if not habits.held:
        return
    kind = f"{run.cls}/{getattr(u, 'variant', None) or '-'}"
    try:
        draft = measure(Path(path).read_bytes())
    except Exception as exc:
        raise DraftingFailed(f"{CODE}: the rendered draft could not be measured ({exc.__class__.__name__})") from exc
    found = departures(habits, draft)
    run.log(f"  firm paper habits: {len(habits.held)} held from {habits.documents} papers; {len(found)} departure(s)")
    if found:
        raise DraftingFailed(reason(kind, habits, found)[:600])


# ---- the $0 replay ---------------------------------------------------------------------


def replay(firm_dir: Path, drafts_dir: Path) -> list[str]:
    """Counts and field names only, per kind folder (module docstring)."""
    out = []
    for kind in sorted(p.name for p in drafts_dir.iterdir() if p.is_dir()):
        firm = sorted((firm_dir / kind).glob("*.docx")) if (firm_dir / kind).is_dir() else []
        measured = _measured(p.read_bytes() for p in firm)
        habits = learn(measured)
        drafts = sorted((drafts_dir / kind).glob("*.docx"))
        stops: Counter[str] = Counter()
        stopped = unread = 0
        for d in drafts:
            try:
                found = departures(habits, measure(d.read_bytes()))
            except Exception:  # noqa: BLE001 - counted, never named
                unread += 1
                continue
            stopped += bool(found)
            stops.update(n for n, _w, _g in found)
        out.append(
            f"{kind}: firm papers {len(firm)} ({len(measured)} read), habits held {len(habits.held)}, "
            f"drafts {len(drafts)} ({unread} unread), stopped {stopped}"
        )
        out += [f"  stopped by {n}: {c}" for n, c in stops.most_common()]
    return out


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 3 or a[0] != "replay":
        print("usage: python -m jobs.drafting.paper.habits replay <firm-dir> <drafts-dir>")
        return 2
    print("\n".join(replay(Path(a[1]), Path(a[2]))))
    return 0


__all__ = [
    "CAPTION_PARTS",
    "CODE",
    "HOLD_MIN",
    "ROLES",
    "Habits",
    "departures",
    "firm_papers",
    "label_of",
    "learn",
    "measure",
    "reason",
    "replay",
    "stop_if_departs",
]

if __name__ == "__main__":
    sys.exit(main())
