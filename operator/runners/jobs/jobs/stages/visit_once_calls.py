"""The paid calls of the `visit_once` stage (composition tier), and the page
text they read. ``stages/visit_once.py`` decides which visits are composed and
puts the entry together; ``stages/visit_once_check.py`` proves nothing was
lost. This module only asks and validates (``docs/plans/chron-visit-once``,
steps 1-3, 7 and 9).

THE MODEL NEVER WRITES A CITATION. A fact names the page ids it came from
(ids code gave it, validated against the piece); a merged or repaired sentence
names the ids of the facts it states. Code turns ids into citations.

EVERY ANSWER IS SAVED BEFORE IT IS USED, under ``runs/<unit>/visit_once/
<kind>-<hash>.json`` where the hash is of the system prompt, the model and the
request text (for a facts call: the page ids and page texts). A recurring
piece, or a resumed run, reads the saved answer and pays nothing. A saved
reply that does not validate is read back as the failed attempt it was: a
resume asks only the attempt not yet made, and after the second, nothing (a
failure at $0, never asked again by a later visit or a resume).

A REPLY THAT DOES NOT VALIDATE (unparsable, cut off, a page or fact id that
is not in the request) is asked once more. What happens after that is per
call: a piece is halved down to single pages, and a page that still fails
leaves the piece out of the result (its visits fall back), a merge halves its facts down to depth 3 and then returns them unmerged, a
repair returns [], a reader returns None.

A model call the stage's compose budget cannot fit raises ``BudgetStop``
(from the driver's ``before_request`` hook, as the stage wraps it); it is
never one failed attempt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import llm
from ..limits import LimitHold
from ..medchron import form as FORM, prompts
from ..medchron.update.values import numbers
from .base import StageRun, read_json
from .visit_once_check import BudgetStop

#: The ledger's stage name for every call here (``projection.stage_usd``).
STAGE = "visit_once"
#: Answer files, per unit.
DIR = "visit_once"
#: Opus passes high explicitly (llm.EFFORT_DEFAULTS: the default differs by model).
EFFORT = "high"
MAX_TOKENS = 16_000
#: A piece over this many characters of page text is split before it is
#: asked: on the A&P redo of 12-03 every piece up to 8,685 characters answered
#: within MAX_TOKENS, and every one from 26,750 up was cut off.
PIECE_CHARS = 8_000
#: A reply cut off at MAX_TOKENS is asked once more with this budget.
RETRY_MAX_TOKENS = 32_000
LABELS = ("history", "exam", "results", "medications", "procedures", "assessment", "plan", "other")
#: A label's facts longer than this are merged in chunks, then reduced.
CHUNK_CHARS = PIECE_CHARS  # the same measured size a reply fits (see PIECE_CHARS)
#: Reduce rounds after the first merge of a chunked label.
MAX_REDUCE = 2
#: A merge whose reply fails twice is halved, at most this many times.
MAX_HALVE_DEPTH = 3
_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})$|(\d{4})-(\d{1,2})-(\d{1,2})$")
_SIDES = (re.compile(r"(?i)\bleft\b"), re.compile(r"(?i)\bright\b"))


@dataclass
class Fact:
    """One statement of the record: `pages` are the piece's page ids it came
    from, `date` the date of service the page states (MM/DD/YYYY) or ""."""

    id: str
    text: str
    pages: list
    label: str
    date: str


# ---- page text ----------------------------------------------------------------
def _exhibit_pages(slug_dir: Path, unit: str) -> dict[int, list[str]]:
    """Exhibit number -> its page texts (index 0 is p. 1), from the job's
    page-marked text files (text/<id>.txt) mapped through exhibit_map.json.

    The pages the union entry cites are these per-file pages: visit_once runs
    after merge and before strip and the exhibit merge, the stages that
    renumber pages. A file whose name two records share is left out (no page
    text: its visits are ineligible). Ported from PR #4323 ``merge.page_texts``."""
    from ..medchron.update.select import pages_of_text  # lazy: select imports the stage tree
    from .coverage import file_key

    exhibit = read_json(slug_dir / "runs" / unit / "exhibit_map.json", {})
    recs: dict[str, list[dict[str, Any]]] = {}
    for f in read_json(slug_dir / "units" / f"{unit}.json", []):
        if isinstance(f, dict) and f.get("id") and f.get("name"):
            recs.setdefault(file_key(f), []).append(f)  # the name assemble's exhibit map is keyed by
    out: dict[int, list[str]] = {}
    for name, ex in (exhibit or {}).items():
        rs = recs.get(name) or []
        if len(rs) != 1:
            continue
        tp = slug_dir / "text" / f"{rs[0]['id']}.txt"
        if not tp.is_file() and rs[0].get("text_path"):
            tp = Path(str(rs[0]["text_path"]))
        if not tp.is_file():
            continue
        pg = pages_of_text(tp.read_text(encoding="utf-8", errors="replace"))
        if pg:
            out[int(ex)] = [pg.get(i, "") for i in range(1, max(pg) + 1)]
    return out


def page_texts(sr: StageRun, cited: Iterable[tuple[Any, Any]]) -> dict[tuple[int, int], str]:
    """{(exhibit, page): text} for each cited page that has saved, non-empty
    text. A cited page absent from the result has none (the caller's
    eligibility test)."""
    by_ex = _exhibit_pages(sr.slug_dir, sr.unit.unit)
    out: dict[tuple[int, int], str] = {}
    for ex, pg in cited:
        try:
            e, p = int(ex), int(pg)
        except (TypeError, ValueError):
            continue
        pages = by_ex.get(e) or []
        if 1 <= p <= len(pages) and pages[p - 1].strip():
            out[(e, p)] = pages[p - 1]
    return out


# ---- the one asking loop --------------------------------------------------------
def _hash(system: str, model: str, user: str) -> str:
    blob = json.dumps({"system": system, "model": model, "user": user}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _save(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(path)


def parse_json(text: str) -> Any:
    """The JSON value a reply carries (a ```json fence allowed), or None."""
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        pass
    for open_, close in (("[", "]"), ("{", "}")):
        a, b = t.find(open_), t.rfind(close)
        if 0 <= a < b:
            try:
                return json.loads(t[a : b + 1])
            except ValueError:
                continue
    return None


def _ask(
    sr: StageRun, kind: str, key: str, system: str, user: str, validate: Callable[[Any, int], Any], saved_only=False
) -> Any:
    """The validated answer to one request, or None after two failed attempts.
    `validate(parsed, attempt)` returns the answer or None; attempt 2 may be
    more lenient. A saved answer is reused (no call) when it validates;
    `saved_only` returns None rather than asking."""
    model = llm.model_for(sr.cfg, "composition")
    h = _hash(system, model, user)
    path = sr.slug_dir / "runs" / sr.unit.unit / DIR / f"{kind}-{h[:32]}.json"
    saved = read_json(path, None)
    first, max_tokens = 1, MAX_TOKENS
    if isinstance(saved, dict) and saved.get("hash") == h:
        done = int(saved.get("attempt") or 1)
        if saved.get("stop_reason") != "max_tokens":
            got = validate(parse_json(str(saved.get("text") or "")), done)
            if got is not None:
                return got
        else:
            max_tokens = RETRY_MAX_TOKENS
        first = done + 1  # only the attempts not yet made; after attempt 2, none: a failure at $0
    if saved_only:
        return None
    for attempt in range(first, 3):
        try:
            r = sr.doorway.call(
                STAGE,
                model=model,
                system=system,
                messages=[{"role": "user", "content": user}],
                max_tokens=max_tokens,
                effort=EFFORT,
                stream=True,
                custom_id=f"{kind}-{key}-{attempt}",
            )
        except (LimitHold, BudgetStop):
            raise  # a limit stops the stage and reaches the driver as a hold; the budget stops the stage
        except Exception as exc:  # noqa: BLE001 - one failed call is one failed attempt
            sr.log(f"  visit_once {kind} {key} attempt {attempt} failed: {str(exc)[:110]}")
            continue
        _save(path, {"hash": h, "model": model, "text": r.text, "stop_reason": r.stop_reason, "attempt": attempt})
        if r.stop_reason == "max_tokens":
            sr.log(f"  visit_once {kind} {key} attempt {attempt} cut off at {max_tokens} tokens")
            max_tokens = RETRY_MAX_TOKENS
            continue
        got = validate(parse_json(r.text), attempt)
        if got is not None:
            return got
        sr.log(f"  visit_once {kind} {key} attempt {attempt}: reply did not validate")
    return None


def _system(name: str, sr: StageRun) -> str:
    return prompts.load(name, sr.cfg, admin_pages=FORM.of(sr))


# ---- step 2: facts per piece ----------------------------------------------------
def _norm_date(raw: Any) -> str:
    s = str(raw or "").strip()
    m = _DATE.match(s)
    if not m:
        return s  # an unreadable date equals no visit date, so the fact is never used for one
    if m.group(1):
        mo, d, y = m.group(1), m.group(2), m.group(3)
    else:
        y, mo, d = m.group(4), m.group(5), m.group(6)
    return f"{int(mo):02d}/{int(d):02d}/{y}"


def _facts_validator(piece_id: str, ids: set[str]) -> Callable[[Any, int], list[Fact] | None]:
    """Attempt 1: any page id outside the piece fails the reply. Attempt 2:
    those ids are dropped, and a fact left with none is dropped."""

    def validate(data: Any, attempt: int) -> list[Fact] | None:
        if isinstance(data, dict) and isinstance(data.get("facts"), list):
            data = data["facts"]
        if not isinstance(data, list):
            return None
        out: list[Fact] = []
        for row in data:
            if not isinstance(row, dict) or not str(row.get("t") or "").strip():
                return None
            pages = [str(p) for p in row.get("pages") or [] if isinstance(p, (str, int))]
            good = [p for p in pages if p in ids]
            if len(good) != len(pages) and attempt < 2:
                return None
            if not good:
                if attempt < 2:
                    return None
                continue
            label = str(row.get("label") or "").strip().lower()
            fact_id = f"{piece_id}.f{len(out)}"
            out.append(
                Fact(
                    fact_id,
                    str(row["t"]).strip(),
                    good,
                    label if label in LABELS else "other",
                    _norm_date(row.get("date")),
                )
            )
        return out

    return validate


def _piece_text(pages: list[tuple[str, str]]) -> str:
    return "\n\n".join(f"[page {pid}]\n{text.strip()}" for pid, text in pages)


def _piece_facts(sr: StageRun, system: str, piece_id: str, pages: list[tuple[str, str]]) -> list[Fact] | None:
    """A piece's facts. One over PIECE_CHARS is halved before it is asked
    (unless a saved answer for it validates), and one whose reply fails twice
    after; down to single pages, None when a page still fails. Halves are new
    requests, so a resume reuses every answer already paid for."""
    ids = {str(pid) for pid, _ in pages}
    big = len(pages) > 1 and sum(len(t) for _, t in pages) > PIECE_CHARS
    got = _ask(sr, "facts", piece_id, system, _piece_text(pages), _facts_validator(piece_id, ids), saved_only=big)
    if got is not None or len(pages) < 2:
        return got
    total, run, mid = sum(len(t) for _, t in pages), 0, 1
    for mid in range(1, len(pages)):  # the page where half the text is reached
        run += len(pages[mid - 1][1])
        if run * 2 >= total:
            break
    sr.log(f"  visit_once facts {piece_id}: split into {mid} and {len(pages) - mid} pages")
    out: list[Fact] = []
    for half, tag in ((pages[:mid], "a"), (pages[mid:], "b")):
        part = _piece_facts(sr, system, f"{piece_id}{tag}", half)
        if part is None:
            return None
        out += part
    return out


def facts(sr: StageRun, pieces: list[tuple[str, list[tuple[str, str]]]]) -> dict[str, list[Fact]]:
    """{piece_id: [Fact]}; a piece any page of which never validated is
    absent from the result: nothing was read from it."""
    system = _system("visit-facts-system", sr)
    out: dict[str, list[Fact]] = {}
    for piece_id, pages in pieces:
        if not pages:
            out[piece_id] = []
            continue
        got = _piece_facts(sr, system, piece_id, pages)
        if got is None:
            sr.log(f"  visit_once facts {piece_id}: no valid reply; its pages are unread")
            continue
        out[piece_id] = got
    return out


# ---- steps 3 and 7: {t, from} replies ---------------------------------------------
Item = tuple[str, list[str]]


def _from_validator(refs: dict[str, list[str]], must_cover: set[str]) -> Callable[[Any, int], list[Item] | None]:
    """A reply of [{t, from:[local ids]}]: every id known, every id in
    `must_cover` stated by some sentence. Local ids map to `refs` (their fact
    ids), in order, deduplicated."""

    def validate(data: Any, attempt: int) -> list[Item] | None:
        if isinstance(data, dict) and isinstance(data.get("sentences"), list):
            data = data["sentences"]
        if not isinstance(data, list) or not data:
            return None
        out: list[Item] = []
        used: set[str] = set()
        for row in data:
            if not isinstance(row, dict) or not str(row.get("t") or "").strip():
                return None
            frm = [str(x) for x in row.get("from") or [] if isinstance(x, (str, int))]
            if not frm or any(x not in refs for x in frm):
                return None
            used.update(frm)
            ids = list(dict.fromkeys(i for x in frm for i in refs[x]))
            out.append((str(row["t"]).strip(), ids))
        return out if must_cover <= used else None

    return validate


def _numbered(items: list[Item]) -> tuple[str, dict[str, list[str]]]:
    refs = {str(i + 1): ids for i, (_, ids) in enumerate(items)}
    body = json.dumps([{"id": str(i + 1), "t": t} for i, (t, _) in enumerate(items)], indent=0)
    return body, refs


def _heavy(text: str) -> bool:
    """A fact carrying two or more numbers, or both left and right (rule 5)."""
    return len(numbers(text)) >= 2 or all(s.search(text) for s in _SIDES)


def _rule5(merged: list[Item], items: list[Item]) -> list[Item]:
    """A merged or repaired sentence stating two or more heavy items is
    replaced by the items it states, verbatim (two measurements or times are
    never combined). An item is stated when all its ids are the sentence's."""
    out: list[Item] = []
    for text, ids in merged:
        have = set(ids)
        stated = [(t, list(i)) for t, i in items if i and set(i) <= have]
        if sum(1 for t, _ in stated if _heavy(t)) < 2:
            out.append((text, ids))
            continue
        out += [row for row in stated if row not in out]
    return out


def _merge_group(sr: StageRun, system: str, label: str, items: list[Item], tag: str, depth: int) -> list[Item]:
    if len(items) < 2:
        return list(items)
    body, refs = _numbered(items)
    got = _ask(sr, "merge", f"{label}-{tag}", system, f"LABEL: {label}\n\n{body}", _from_validator(refs, set(refs)))
    if got is not None:
        return got
    if depth >= MAX_HALVE_DEPTH:
        sr.log(f"  visit_once merge {label}-{tag}: left unmerged")
        return list(items)
    mid = len(items) // 2
    return _merge_group(sr, system, label, items[:mid], f"{tag}a", depth + 1) + _merge_group(
        sr, system, label, items[mid:], f"{tag}b", depth + 1
    )


def _chunks(items: list[Item]) -> list[list[Item]]:
    out: list[list[Item]] = []
    cur: list[Item] = []
    size = 0
    for it in items:
        if cur and size + len(it[0]) > CHUNK_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += len(it[0])
    if cur:
        out.append(cur)
    return out


def merge_label(sr: StageRun, label: str, facts: list[Fact]) -> list[Item]:
    """[(sentence, fact ids)] stating each fact of one label once. Over
    CHUNK_CHARS the facts are merged in chunks and the results merged again,
    at most MAX_REDUCE more rounds. Rule 5 applied to every reply."""
    singles: list[Item] = [(f.text, [f.id]) for f in facts]
    if len(singles) < 2:
        return singles
    system = _system("visit-merge-system", sr)
    level = singles
    for rnd in range(MAX_REDUCE + 1):
        groups = _chunks(level)
        level = [it for k, g in enumerate(groups) for it in _merge_group(sr, system, label, g, f"r{rnd}c{k}", 0)]
        if len(groups) == 1:
            break
    return _rule5(level, singles)


def _missing_item(m: Any) -> tuple[str, str, list[Any]]:
    """(id, text, values) of one missing item: a Fact, (id, text) or (id, text, values)."""
    if isinstance(m, Fact):
        return m.id, m.text, []
    vals = list(m[2]) if len(m) > 2 and m[2] else []
    return str(m[0]), str(m[1]), vals


def repair(sr: StageRun, heading: str, sentences: list[Item], missing: list[Any]) -> list[Item]:
    """The heading's sentences again with every missing item stated, as
    [(sentence, ids)]; [] when no reply validated. `sentences` are
    [(text, fact ids)]; each missing item is a Fact, an (id, text) pair, or
    (id, text, values) where `values` names what the text holds that the
    sentences lost. A sentence's ids are the union of what it states."""
    items: list[dict[str, Any]] = []
    refs: dict[str, list[str]] = {}
    for i, (text, ids) in enumerate(sentences, 1):
        refs[f"s{i}"] = list(ids)
        items.append({"id": f"s{i}", "t": text})
    must = set(refs)
    for i, m in enumerate(missing, 1):
        mid, text, vals = _missing_item(m)
        refs[f"m{i}"] = [str(mid)]
        items.append({"id": f"m{i}", "t": text, **({"missing": [str(v) for v in vals]} if vals else {})})
        must.add(f"m{i}")
    if not refs:
        return []
    user = f"HEADING: {heading}\n\n{json.dumps(items, indent=0)}"
    key = re.sub(r"\W+", "-", heading)[:40]
    got = _ask(sr, "repair", key, _system("visit-repair-system", sr), user, _from_validator(refs, must))
    if not got:
        return []
    given = list(sentences) + [(m[1], [m[0]]) for m in map(_missing_item, missing)]
    return _rule5(got, [(str(t), [str(i) for i in ids]) for t, ids in given])


# ---- step 9: the reader -------------------------------------------------------
def _reader_validator(valid: set[str]) -> Callable[[Any, int], list[str] | None]:
    """{"missing": [{"id", "fact"}]} (a bare list too). Every id must be a
    paragraph id of the input ("[P3]" read as "P3"); any other id, bare or
    named, fails the reply: a missing fact the code cannot put back."""

    def one(raw: Any) -> str | None:
        pid = str(raw).strip()
        if pid in valid:
            return pid
        inner = pid[1:-1].strip() if pid[:1] + pid[-1:] in ("[]", "()") else ""
        return inner if inner in valid else None

    def validate(data: Any, attempt: int) -> list[str] | None:
        if isinstance(data, dict):
            data = data.get("missing")
        if not isinstance(data, list):
            return None
        out: list[str] = []
        for row in data:
            if isinstance(row, dict):
                row = row.get("id")
            pid = one(row) if isinstance(row, (str, int)) else None
            if pid is None:
                return None
            out.append(pid)
        return list(dict.fromkeys(out))

    return validate


def reader(sr: StageRun, delivered_paragraphs: list[tuple[str, str]], final_text: str) -> list[str] | None:
    """The ids of the delivered paragraphs that hold a fact the final text
    lacks (who recorded or performed it included); None when no reply
    validated."""
    if not delivered_paragraphs:
        return []
    valid = {str(pid) for pid, _ in delivered_paragraphs}
    numbered = "\n\n".join(f"[{pid}] {text.strip()}" for pid, text in delivered_paragraphs)
    user = f"DELIVERED PARAGRAPHS\n\n{numbered}\n\nFINAL ENTRY\n\n{final_text.strip()}"
    return _ask(sr, "reader", "r", _system("visit-reader-system", sr), user, _reader_validator(valid))


# ---- spend ------------------------------------------------------------------------
def usd_spent(sr: StageRun, pricing: Any = None) -> float:
    """Dollars this unit's ledger shows for the stage, priced by the rate card
    (``paid.session.load_pricing`` when none is given)."""
    from ..ledger import read_rows, unsent

    if pricing is None:
        from ..paid.session import load_pricing

        pricing = load_pricing()
    rows = read_rows(sr.slug_dir / "runs" / sr.unit.unit / "usage-ledger.jsonl")
    return sum(pricing.price_row(r) for r in rows if r.get("stage") == STAGE and not unsent(r))
