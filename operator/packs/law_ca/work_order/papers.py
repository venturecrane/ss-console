"""Which of a matter's papers the request planner opens, and what it is served of each (PR #4611, design D).

The planner's pick (packs/law_ca/work_order/job.py) asked an agent for at most 12 files and refused a list of
13 as unusable, so a busy matter ended ``work_failed``. Code now chooses first, by the grammar of a court
paper's name, and the agent's pick is only a ranking for what a name cannot tell:

* ``klass``: a file's class by its name: the complaint and its amendments, a Doe amendment, a dismissal, a
  cross-complaint (``CLASSES``); an email is never one. The words are the law's names for its papers, never a
  file of a matter.
* ``chosen``: the complaints, Doe amendments, dismissals and cross-complaints the listing names, then the
  agent's ranked picks, to ``MAX_OPEN`` distinct papers; the classes ``NEVER_CUT`` are never cut, whatever the
  room. Everything else past the room is counted (``not_opened``), never refused. Email hits (a dismissal
  signed and not filed is known only from an email: workrunner_adapters/order_pages.py) open beside them,
  outside the cap, at most ``EMAIL_ROOM``. A complaint whose name tells nothing ("Scan_0041.pdf") still opens
  through the agent's ranking.
* ``open_distinct``: each chosen paper read once: the same bytes under two listing ids open once, the other id
  kept as an alias so a cite of either resolves; two copies whose first two pages are the same text (ratio
  ``NEAR_COPY``) open once, the copy with a court's filed mark kept, else the one with more text; a scanned copy
  is never dropped as a copy of one with a text layer.
* ``thin_caption``: page 1 of a pleading whose text layer names neither a plaintiff nor a defendant is read like
  a scan (records_contract.order_rules ``caption_thin``): its text is the layer and the reading.
* ``seen``: every capitalised name printed after "Defendant" in the operative complaint, Doe designations aside.
  The read must place each (a defendant, left out with a reason, or not a party): a name code saw that the read
  ignores is sent back once, as a dropped party; code's list alone never holds a request.
* ``served``: what of a long file the read is given: every page of the operative complaint up to
  ``COMPLAINT_PAGES``, else its caption pages and each page holding a word of a party record or a dismissal. A
  page not served is blank, so page numbers still cite the file; the check reads every page.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from records_contract import order, order_rules, set_names

#: The most distinct papers one read opens (the never-cut classes aside).
MAX_OPEN = 12
#: The most saved emails opened beside the papers, outside the cap.
EMAIL_ROOM = 5
#: Two copies alike past this on their first two pages are one paper.
NEAR_COPY = 0.9
#: The most pages of the operative complaint the read is served; a longer file is cut like any other.
COMPLAINT_PAGES = 30
#: A file at most this long is served whole.
WHOLE = 12
#: The caption pages of a long file, always served.
CAPTION_PAGES = 2

COMPLAINT, AMENDMENT, DISMISSAL, CROSS = "complaint", "doe_amendment", "dismissal", "cross_complaint"
#: The classes code opens first, in this order.
CLASSES = (COMPLAINT, AMENDMENT, DISMISSAL, CROSS)
#: The classes never cut for room: they say who the defendants are.
NEVER_CUT = (COMPLAINT, AMENDMENT, DISMISSAL)
EMAILS = (".msg", ".eml")

#: A paper about another paper ("Answer to Complaint", "Proof of Service of Summons and Complaint") is not it.
_ABOUT = re.compile(
    r"(?<![a-z])(?:answer|respon\w*|reply|demurrer|motion|notice of motion|proof|pos|service|summons|cover|"
    r"exhibit|opposition|strike|objection|declaration|subpoena|letter|memo\w*|template|sample|form\s+of|"
    r"redline|ruling|tentative|minute|discovery|interrogator\w*|request\w* for (?:admission|production))(?![a-z])"
)
_COMPLAINT = re.compile(r"(?<![a-z])complaint(?![a-z])|(?<![a-z])(?:fac|sac|tac)(?![a-z])")
_CROSS = re.compile(r"(?<![a-z])cross[\s-]*complaint(?![a-z])")
_AMENDMENT = re.compile(
    r"(?<![a-z])(?:amendment\s+to\s+(?:the\s+)?(?:\w+\s+)?complaint|doe\s+amendment|"
    r"amendment\b.*\b(?:true\s+name|fictitious|doe))(?![a-z])"
)
_DISMISSAL = re.compile(r"(?<![a-z])(?:dismiss(?:al|ed)?|civ[\s-]*110)(?![a-z])")
_NOT_A_DISMISSAL = re.compile(r"(?<![a-z])(?:motion|opposition|reply|template|sample|blank)(?![a-z])")


def _stem(name: str) -> str:
    stem = Path(str(name)).stem if Path(str(name)).suffix.lower() in (".pdf", ".docx", ".doc", ".txt") else str(name)
    return " ".join(re.sub(r"[_]+", " ", set_names.norm(stem)).split())


def klass(name: str) -> str | None:
    """A file's class (``CLASSES``) by its name as the listing shows it; None for any other, and for an email."""
    if Path(str(name)).suffix.lower() in EMAILS:
        return None
    stem = _stem(name)
    if _AMENDMENT.search(stem) and not _ABOUT.search(stem):
        return AMENDMENT
    if _DISMISSAL.search(stem) and not _NOT_A_DISMISSAL.search(stem):
        return DISMISSAL
    if _CROSS.search(stem) and not _ABOUT.search(stem):
        return CROSS
    if _COMPLAINT.search(stem) and not _ABOUT.search(stem):
        return COMPLAINT
    return None


@dataclass(frozen=True)
class Chosen:
    """The papers a read opens, in order (``ids``: the classes, then the agent's ranking, then email hits), how
    many candidates were cut for room (``not_opened``), and each id's class."""

    ids: list[str]
    not_opened: int
    classes: dict[str, str] = field(default_factory=dict)
    emails: list[str] = field(default_factory=list)


def chosen(
    listing: list[dict[str, Any]],
    ranked: Any,
    email_hits: Iterable[str] = (),
    room: int = MAX_OPEN,
    email_room: int = EMAIL_ROOM,
) -> Chosen:
    """The papers to open (module doc). ``listing``: the matter's rows ``{"id", "name", ...}``; ``ranked``: the
    agent's pick, ids best first (anything not an id of the listing is skipped, never a refusal; a dict
    ``{"files": [...]}`` is read for its list); ``email_hits``: saved emails code found, newest first."""
    names = {str(r["id"]): str(r.get("name") or "") for r in listing if isinstance(r, dict) and r.get("id")}
    if isinstance(ranked, dict):
        ranked = ranked.get("files")
    picks = [str(f) for f in ranked] if isinstance(ranked, list) else []
    classes = {fid: k for fid, n in names.items() if (k := klass(n)) is not None}
    by_class = [fid for k in CLASSES for fid in names if classes.get(fid) == k]
    keep = [fid for fid in by_class if classes[fid] in NEVER_CUT]
    rest = [fid for fid in by_class if classes[fid] not in NEVER_CUT]
    rest += [p for p in dict.fromkeys(picks) if p in names and p not in by_class]
    space = max(0, room - len(keep))
    ids = keep + rest[:space]
    emails = [e for e in dict.fromkeys(str(x) for x in email_hits) if e in names and e not in ids][:email_room]
    return Chosen(ids=ids + emails, not_opened=len(rest) - len(rest[:space]), classes=classes, emails=emails)


# -- reading each paper once ------------------------------------------------------------------------------------

_MARK = re.compile(r"(?<![a-z])(?:endorsed|electronically\s+filed|filed|conformed\s+copy)(?![a-z])")


@dataclass
class Opened:
    """The distinct papers read: each id's pages (split at form feeds) and sha256, the raw bytes kept for the
    read, the aliases (a dropped copy's id -> the id kept), and the ids no text could be read from."""

    pages: dict[str, list[str]] = field(default_factory=dict)
    sha256: dict[str, str] = field(default_factory=dict)
    data: dict[str, bytes] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)
    scanned: set[str] = field(default_factory=set)
    #: Each kept id's pages with no usable text layer, as the doorway named them.
    no_layer: dict[str, list[int]] = field(default_factory=dict)
    #: Of those, the pages a page store filled.
    filled: dict[str, list[int]] = field(default_factory=dict)


def _head(pages: list[str]) -> list[str]:
    return set_names.norm(" ".join(pages[:2])).split()


def _alike(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _better(a: str, b: str, got: Opened) -> str:
    """Of two copies of one paper, the one to keep: the one with a court's filed mark, else more text."""
    marked = [x for x in (a, b) if _MARK.search(set_names.norm(" ".join(got.pages[x][:2])))]
    if len(marked) == 1:
        return marked[0]
    return max((a, b), key=lambda x: (len("".join(got.pages[x]).strip()), x == a))


def open_distinct(ids: list[str], read: Callable[[str], Any], room: int | None = None) -> Opened:
    """Each id's text read once, copies dropped (module doc). ``read(id)``: the doorway's ``file_text`` answer,
    ``{"path", "no_layer"?: [pages]}`` (``no_layer``: the pages with no text layer, so the file is a scan); a
    KeyError is an unreadable file, counted. ``room``: the most distinct papers kept (None: all)."""
    got = Opened()
    for fid in ids:
        if room is not None and len(got.pages) >= room:
            break
        try:
            answer = read(fid)
        except KeyError:
            got.unreadable.append(fid)
            continue
        data = Path(str(answer["path"])).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        same = next((k for k, v in got.sha256.items() if v == sha), None)
        if same is not None:
            got.aliases[fid] = same
            continue
        pages = data.decode("utf-8", errors="replace").split("\f")
        scan = bool(answer.get("no_layer")) if isinstance(answer, dict) else False
        head = _head(pages)
        twin = next(
            (k for k in got.pages if (k in got.scanned) == scan and _alike(_head(got.pages[k]), head) >= NEAR_COPY),
            None,
        )
        got.pages[fid], got.sha256[fid], got.data[fid] = pages, sha, data
        if scan:
            got.scanned.add(fid)
            got.no_layer[fid] = [int(p) for p in answer["no_layer"]]
            got.filled[fid] = [int(p) for p in answer.get("filled") or []]
        if twin is not None:
            drop = twin if _better(twin, fid, got) == fid else fid
            kept = fid if drop == twin else twin
            for k in (drop, *[a for a, v in got.aliases.items() if v == drop]):
                got.aliases[k] = kept
            for store in (got.pages, got.sha256, got.data, got.no_layer, got.filled):
                store.pop(drop, None)
            got.scanned.discard(drop)
    return got


def resolve(fid: Any, opened: Opened) -> str:
    """The id a cite's file id stands for: itself, or the copy kept for it."""
    return opened.aliases.get(str(fid), str(fid))


# -- what a file says, and what of it the read is served --------------------------------------------------------


def thin_caption(pages: list[str]) -> bool:
    """Page 1's text layer names neither a plaintiff nor a defendant: read like a scan."""
    return bool(pages) and order_rules.caption_thin(pages[0])


#: A name printed after "Defendant": capitalised words, with a corporate ending after a comma.
_CAP = r"[A-Z][A-Z0-9.'&-]*"
_SUFFIX = r"(?:,\s*(?:INC|LLC|L\.L\.C|LLP|LP|L\.P|CORP|CO|LTD|P\.C|PC)\.?)"
_NAME = rf"{_CAP}(?:\s+(?:{_CAP}|&))*{_SUFFIX}?"
_AFTER = re.compile(rf"\bDefendants?\b[\s,]*((?:{_NAME})(?:\s*(?:,|;|,?\s*and)\s*(?:{_NAME}))*)")
_ONE = re.compile(_NAME)
#: Capitalised words that are a pleading's own words, never a party ("DEFENDANTS", "COMPLAINT").
_PLEADING = frozenset(
    "defendant defendants plaintiff plaintiffs complaint cross and or the a an each all of them inclusive".split()
)


def seen(pages: list[str]) -> list[str]:
    """Every capitalised name printed after "Defendant" in ``pages`` (module doc), each once (``order.same``),
    Doe designations and a pleading's own words aside."""
    out: list[str] = []
    text = " ".join(" ".join(pages).split())
    for m in _AFTER.finditer(text):
        for one in _ONE.findall(m.group(1)):
            name = one.strip(" ,;.") if not re.search(_SUFFIX + "$", one) else one.strip(" ,;")
            words = [w for w in re.findall(r"[a-z0-9]+", name.lower())]
            if not words or all(w in _PLEADING for w in words) or len(name) < 3:
                continue
            if order_rules.doe(name) or any(order.same(name, n) for n in out):
                continue
            out.append(name)
    return out


def _holds_word(page: str, words: set[str]) -> bool:
    found = set(re.findall(r"[a-z0-9]+", page.lower()))
    return bool(found & words) or bool(re.search(r"(?<![a-z])dismiss", page.lower()))


def served(pages: list[str], cls: str | None, record: Iterable[str]) -> list[str]:
    """The pages the read is served (module doc): every page of a file of at most ``WHOLE`` pages, the
    operative complaint's first ``COMPLAINT_PAGES``; else the caption pages and each page holding a word of a
    party record (``record``: the matter's party names) or a dismissal word. A page not served is "" (numbering
    kept)."""
    if len(pages) <= WHOLE or (cls == COMPLAINT and len(pages) <= COMPLAINT_PAGES):
        return list(pages)
    if cls == COMPLAINT:
        return [p if n < COMPLAINT_PAGES else "" for n, p in enumerate(pages)]
    words = {w for name in record for w in re.findall(r"[a-z0-9]+", str(name).lower()) if len(w) > 2}
    words -= _PLEADING
    return [p if n < CAPTION_PAGES or _holds_word(p, words) else "" for n, p in enumerate(pages)]


__all__ = [
    "AMENDMENT",
    "CLASSES",
    "COMPLAINT",
    "COMPLAINT_PAGES",
    "CROSS",
    "DISMISSAL",
    "EMAIL_ROOM",
    "MAX_OPEN",
    "NEAR_COPY",
    "NEVER_CUT",
    "Chosen",
    "Opened",
    "chosen",
    "klass",
    "open_distinct",
    "resolve",
    "seen",
    "served",
    "thin_caption",
]
