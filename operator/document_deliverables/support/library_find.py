"""The firm's own finished papers, found, shown and kept as library examples by a reader (2026-12-22).

What a paper IS and WHOSE it is is a reader's judgment: the workspace's lead at request time (``row_tools
examples-find`` / ``examples-keep``). Code fetches,
checks exactly, stores and caps, and never dead-ends:

- candidates come from the keeper's listing cache (``library-keeper/listing/<matter>.json``): Word files the
  write record does not show the Operator made or wrote, under the library's byte ceiling, not retired, not
  already held, newest first;
- each is pulled through the seat into a ``candidates/`` folder and shown as its first and last
  :data:`HEAD` paragraphs (tables and footers included), at most :data:`EXTRACT_MAX_BYTES`;
- a keep is checked exactly (the id came from this find, the attorney is on the roster, the line the reader
  quoted as its signature is in the paper and names that attorney (:func:`signed_check`), the bytes are the ones
  pulled, the keeper's own judgment of the file says it is not the Operator's (:class:`Judge`), the slot's caps) and goes through the seat's one stock verb (seat_stock ``StockSeat.submit``,
  the root writer's checks), and who chose it and why is recorded in ``kept.json``.

Which kinds exist is the firm's papers' to say: a kind is a registry slot or any well-formed key a reader names
(:func:`kind_key`), its one-line description kept in ``kinds.json``. A name in the :func:`form` of a kind there is
IS that kind and takes its rules; a new kind is named only when asked for (``--new-kind`` with ``--describe``). The seat's writer takes an example of any
such key (``library_accept.OPEN_EXAMPLE_KIND``); a seat on an older image refuses it, and that is said in one
line (``seat_behind``), never waited on.

Every value a test uses is invented; no file's words are logged.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import re
import shutil
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from document_deliverables.support import stock_keeper_state as S

#: Paragraphs shown from each end of a candidate.
HEAD = TAIL = 30
#: The most bytes of one candidate's extract: what a reader is given of one paper.
EXTRACT_MAX_BYTES = 12_000
#: The most candidates one find gives the lead.
FIND_MAX = 12
#: Examples of one kind for one attorney the library keeps (stock_plan.TARGET).
PER_ATTORNEY = 3
#: The most kinds a firm's papers may name beyond the registry's: counted and reported when hit.
MAX_KINDS = 80
KEY_LEN = 48
_KEY = re.compile(r"[a-z][a-z0-9_]{1,47}")
CANDIDATES = "candidates"
FOUND = "found.json"
KINDS = "kinds.json"
KEPT = "kept.json"
#: Words a file name shares with every kind: never a reason to show it.
_COMMON = frozenset({"the", "and", "for", "of", "to", "re", "docx", "final", "draft", "copy", "doc"})


# ---- kinds ------------------------------------------------------------------------------------------------------


def registry_slots() -> tuple[str, ...]:
    from tasks.library_setup import stock

    return tuple(stock.EXAMPLE_KINDS)


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 2:
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


def form(name: str) -> str:
    """One comparison form for every kind name, key and title: casefolded, each word's plural ending dropped, the
    words run together with every other character gone. Two names in one form are one kind. The root writer
    compares the same way (``library_accept.kind_form``, pinned to this by test)."""
    return "".join(_singular(w) for w in re.findall(r"[a-z0-9]+", str(name or "").casefold()))


def _titles() -> dict[str, str]:
    """The registry's library title of each kind (``contracts/document-kinds.yaml``), by key."""
    path = Path(__file__).resolve().parents[2] / "contracts" / "document-kinds.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(re.findall(r"^  - key: ([a-z_]+)\n    library_title: (.+)$", text, re.M))


def existing(keeper: Path) -> dict[str, str]:
    """Every kind there is, by its :func:`form`: each registry slot, each registry kind and title (a kind with
    variants maps to its bare key, which is not a slot), and each kind the firm's papers named."""
    out: dict[str, str] = {}
    for slot in registry_slots():
        out.setdefault(form(slot), slot)
        out.setdefault(form(slot.split(".", 1)[0]), slot.split(".", 1)[0])
    for key, title in _titles().items():
        out.setdefault(form(title), out.get(form(key), key))
    for key in kinds(keeper):
        out.setdefault(form(key), key)
    return out


def kind_key(name: str) -> str | None:
    """A name as a new slot key: lowercase words joined by underscores, at most :data:`KEY_LEN` characters; None
    for a name with no letters to make one from. A registry slot is returned as it is."""
    text = " ".join(str(name or "").split())
    if text in registry_slots():
        return text
    words = re.findall(r"[a-z0-9]+", text.casefold())
    key = "_".join(words)[:KEY_LEN].strip("_")
    return key if _KEY.fullmatch(key) else None


def resolve(keeper: Path, name: str, new_kind: bool = False) -> tuple[str | None, str]:
    """(the kind's key, '' or why not). A name in the form of a kind there is IS that kind, with its rules; any
    other name is a new kind only when ``new_kind`` asks for one (else ``unknown_kind``)."""
    if not form(name):
        return None, "kind_name"
    key = existing(keeper).get(form(name))
    if key:
        return key, ""
    if not new_kind:
        return None, "unknown_kind"
    key = kind_key(name)
    return (key, "") if key else (None, "kind_name")


def kinds_said(keeper: Path) -> str:
    """The kinds there are, as a reader is told them when a name matched none."""
    return "KINDS THERE ARE: " + ", ".join(k for k, _d in held_kinds(keeper))


def kinds(keeper: Path) -> dict[str, dict[str, Any]]:
    """The kinds the firm's papers named beyond the registry's: key -> {describe, by, at}."""
    got = S.read_json(keeper / KINDS, {})
    return got if isinstance(got, dict) else {}


def held_kinds(keeper: Path) -> list[tuple[str, str]]:
    """(key, description) of every kind: the registry's, then the ones readers named."""
    named = kinds(keeper)
    return [(k, "") for k in registry_slots()] + [(k, str(v.get("describe") or "")) for k, v in sorted(named.items())]


def kind_problem(keeper: Path, key: str, describe: str) -> str:
    """'' when ``key`` may take an example (a registry slot, a named kind, or a new one with ``describe`` under
    the cap), else the reason. Writes nothing: a new kind is recorded only once its first example is installed."""
    if key in registry_slots():
        return ""
    if key.split(".", 1)[0] in {k.split(".", 1)[0] for k in registry_slots()}:
        return "registry_kind_needs_its_slot"
    named = kinds(keeper)
    if key in named:
        return ""
    if not " ".join(str(describe or "").split()):
        return "new_kind_needs_describe"
    return "kinds_cap" if len(named) >= MAX_KINDS else ""


def record_kind(keeper: Path, key: str, describe: str, by: str) -> None:
    """A new kind recorded, after its first example was installed (registry and named kinds: nothing)."""
    named = kinds(keeper)
    if key in registry_slots() or key in named:
        return
    named[key] = {"describe": " ".join(str(describe or "").split())[:200], "by": by, "at": int(time.time())}
    S.write_json(keeper / KINDS, named)


def words_of(kind: str) -> set[str]:
    """The words a file name shares with a kind for find: its key's and its registry title's or description's."""
    out = set(re.findall(r"[a-z0-9]+", kind.replace("_", " ").replace(".", " ").casefold()))
    return {w for w in out if len(w) > 2} - _COMMON


# ---- candidates --------------------------------------------------------------------------------------------------


def _written(keeper: Path) -> Any:
    from document_deliverables.support import stock_plan as P

    doc = S.read_json(keeper / "record.json", {})
    return P.written(doc.get("rows") or [], True, str(doc.get("first_ts") or "")) if doc.get("read") else None


class Judge:
    """Whether the Operator wrote a file, by the keeper's own judgment (``uploader.verdict``, as stock_keeper
    judges every file): the bytes the Operator wrote first (a draft the firm re-saved under a new file id is
    still ours), the write record, the Operator's own owner id, the seat's start, and the file's own marks
    (``adopt.marks``) when its bytes are at hand. A file the keeper cannot tell (``uploader.UNSURE``) is never
    the firm's."""

    def __init__(self, keeper: Path, record: Any) -> None:
        from document_deliverables.support import stock_plan as P

        doc = S.read_json(keeper / "record.json", {})
        self.record, self.seat_since = record, str(doc.get("seat_since") or "") or None
        self.owner, code = P.owner(listed(keeper), record)
        self.exclusive = code == "owner_known"
        self.firm = P.firm_digests(S.read_json(keeper / "verdicts.json", {}), record)

    def verdict(self, row: Mapping[str, Any], blob: bytes | None = None, sha: str | None = None) -> tuple[bool, str]:
        """(ours or cannot tell, the code). ``blob``: the file's bytes, for its marks; None judges without them."""
        from tasks.firmbase import adopt
        from tasks.firmbase.uploader import UNSURE, verdict

        marks = adopt.marks(blob) if blob is not None else None
        ours, code = verdict(str(row.get("id") or ""), str(row.get("ownerId") or "") or None, self.record,
                             self.owner, marks, False, self.firm, sha, str(row.get("dateCreated") or "") or None,
                             exclusive=self.exclusive, seat_since=self.seat_since)  # fmt: skip
        return ours or code in UNSURE, code


def ours(judge: Judge, row: Mapping[str, Any]) -> bool:
    """The Operator made or wrote the file, as far as its listing row tells (no bytes: the record, the owner)."""
    got, code = judge.verdict(row)
    return got and code != "before_record_owner_unknown"  # without the bytes an older file is told at the keep


def listed(keeper: Path) -> list[dict[str, Any]]:
    """Every row of the keeper's listing cache, each with its matter."""
    out: list[dict[str, Any]] = []
    folder = keeper / "listing"
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        rows = S.read_json(path, {}).get("rows") or []
        out += [{**r, "matter_id": path.stem} for r in rows if isinstance(r, dict)]
    return out


def candidates(
    keeper: Path,
    skip: set[str] = frozenset(),  # type: ignore[assignment]
    words: set[str] | None = None,
    limit: int = FIND_MAX,
    library_matter: str = "",
    counts: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """(the candidates, newest first, '' or why there are none). ``skip``: ids and digests held or retired, and
    ids already judged. ``words``: only names sharing one of them (None: every Word file). The firm's Document
    Library matter (``customer.yaml`` ``self_initiation.document_library``, as the keeper's matters read found it
    in ``matters.json``) is never a source: it holds forms and bases, not finished papers. The listing cache holds
    Word files only (seat_stock_scripts LIST_SCRIPT keeps ``fileExtension`` ``.docx``), and a name there has no
    extension, so the name is never the test. ``counts``: filled with how many rows each step left out."""
    from document_deliverables.support.stock_plan import _max_copy

    record = _written(keeper)
    if record is None:
        return [], "record_unread"  # without the write record an Operator upload cannot be told from the firm's
    judge = Judge(keeper, record)
    lib = S.read_json(keeper / "matters.json", {}).get("library") or {}
    if lib.get("state") == "unreadable":
        return [], "library_unreadable"  # its forms and bases could not be told from finished papers
    library_matter = library_matter or str(lib.get("matter_id") or "")
    rows = listed(keeper)
    if not rows:
        return [], "nothing_listed"
    cap, out = _max_copy(), []
    tally = counts if counts is not None else {}
    tally["rows"] = len(rows)
    for r in rows:
        name = str(r.get("name") or "")
        ext = str(r.get("fileExtension") or ".docx").lower()
        code = ("not_word" if ext != ".docx" else "too_large" if int(r.get("sizeBytes") or 0) > cap
                else "held_or_judged" if str(r.get("id")) in skip
                else "library_matter" if library_matter and r["matter_id"] == library_matter
                else "ours" if ours(judge, r)
                else "name_unlike" if words is not None and not words & set(re.findall(r"[a-z0-9]+", name.casefold()))
                else "")  # fmt: skip
        if code:
            tally[code] = tally.get(code, 0) + 1
            continue
        out.append(r)
    tally["kept"] = len(out)
    out.sort(key=lambda r: str(r.get("dateModified") or ""), reverse=True)
    return out[:limit], ""


#: The pull's codes for a file the seat will not give (seat_errors.why_not_read of a 403 or 404), and for one
#: too large for this machine: no retry changes either.
GONE = frozenset({"refused", "not_held", "too_large"})


def pull(
    seat: Any, rows: list[dict[str, Any]], dest: Path, refused: set[str] | None = None,
    errors: set[str] | None = None, at_once: int = 1,
) -> dict[str, dict[str, Any]]:  # fmt: skip
    """Each row's file pulled through the seat into ``dest`` as ``<id>.docx``: id -> {**row, path, sha256}.
    ``refused``: filled with the ids the seat answered for and will not give (:data:`GONE`: refused or not held,
    that file and not the seat; a 429 or 5xx passes and is never counted there). ``errors``: the ids the seat
    answered with an error of its own for (a 5xx, a busy or full seat), counted on their own. ``at_once``: how many
    matters' calls run side by side (each call lays its files out under their own ids through a folder of its own,
    seat_pull.py); the answers are read here, in this thread, so what is counted does not change."""
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    by_matter: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_matter.setdefault(str(r["matter_id"]), []).append(r)
    groups = [(mid, group, {str(r["id"]): f"{r['id']}.docx" for r in group}) for mid, group in by_matter.items()]

    def call(g: tuple[str, list[dict[str, Any]], dict[str, str]]) -> dict[str, Any]:
        return seat("pull_files", {"matter_id": g[0], "files": g[2], "dest": str(dest), "partial": True})

    got: dict[str, dict[str, Any]] = {}
    for (_mid, group, files), answer in zip(groups, _side_by_side(call, groups, at_once, seat), strict=True):
        for r in group:
            sha = (answer.get("sha256") or {}).get(str(r["id"])) if answer.get("ok") else None
            if sha:
                got[str(r["id"])] = {**r, "path": str(dest / files[str(r["id"])]), "sha256": str(sha)}
            elif refused is not None and answer.get("ok") and (answer.get("failed") or {}).get(str(r["id"])) in GONE:
                refused.add(str(r["id"]))  # the seat's lasting no for this file; a busy or failing seat is not one
            elif errors is not None and answer.get("ok") and str(r["id"]) in (answer.get("failed") or {}):
                errors.add(str(r["id"]))  # the seat answered with an error of its own for this file (a 5xx)
    return got


def _side_by_side(call: Callable[[Any], dict[str, Any]], items: list[Any], at_once: int, seat: Any = None,
                  ) -> list[dict[str, Any]]:  # fmt: skip
    """Each item's answer, in the items' order: one after another at 1, else at most ``at_once`` in flight. A stop
    (SIGTERM raised as an exit in this thread) starts no further call, tells the seat (its ``stopping``, which its
    calls read before their own retries and its details passes, seat_calls.RealSeat; a download's own retries in
    tasks/matter/pull.py ``fetch_all`` do not read it, so a running call may still pause there) and waits for the
    running ones; it is then raised, so nothing is counted as pulled.

    The waiting thread looks every :data:`verify_pool.LOOK_S` rather than waiting once for all: a SIGTERM the kernel
    hands to one of the pool's threads (any thread may take a signal sent to the process) is run by Python only in
    the main thread, and only when it next wakes, so a single unbroken wait would hold the stop until the slowest
    running call ended (2026-12-23, seen 12 s late under load)."""
    if at_once <= 1 or len(items) <= 1:
        return [call(i) for i in items]
    import threading
    from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

    from document_deliverables.support.verify_pool import LOOK_S

    stop, told = threading.Event(), hasattr(seat, "stopping")
    before = seat.stopping if told else None
    if told:
        seat.stopping = stop.is_set
    pool = ThreadPoolExecutor(max_workers=min(at_once, len(items)), thread_name_prefix="pull")
    try:
        futures = [pool.submit(lambda i: {"ok": False, "error": "stopped"} if stop.is_set() else call(i), i)
                   for i in items]  # fmt: skip
        left = set(futures)
        while left:  # each wake runs a stop that landed meanwhile; an item's own error ends the wait as map's did
            done, left = wait(left, timeout=LOOK_S, return_when=FIRST_EXCEPTION)
            for f in done:
                f.result()
        return [f.result() for f in futures]
    except BaseException:
        stop.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        if told:
            seat.stopping = before


def _lines(doc: Any) -> list[str]:
    """The body's paragraphs and table rows in order (a row's cells joined by ' | '), read by python-docx."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    out: list[str] = []
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            out.append(block.text)
        elif isinstance(block, Table):
            out += [" | ".join(c.text for c in row.cells) for row in block.rows]
    return [" ".join(b.split()) for b in out if b.strip()]


def extract(path: Path) -> str:
    """A paper as a reader sees it: its first :data:`HEAD` and last :data:`TAIL` paragraphs, then its headers'
    and footers' lines, at most :data:`EXTRACT_MAX_BYTES`. '' for a file that is not a Word package."""
    import docx

    try:
        doc = docx.Document(str(path))
        body = _lines(doc)
        margins = [
            " ".join(p.text.split())
            for s in doc.sections
            for part in (s.header, s.footer)
            if not part.is_linked_to_previous
            for p in part.paragraphs
        ]
    except Exception:  # noqa: BLE001 - a file python-docx cannot open is shown as nothing, never a crash
        return ""
    shown = (
        body if len(body) <= HEAD + TAIL else [*body[:HEAD], f"[... {len(body) - HEAD - TAIL} more ...]", *body[-TAIL:]]
    )
    text = "\n".join([*shown, *(f"[margin] {m}" for m in dict.fromkeys(margins) if m)])
    return text.encode()[:EXTRACT_MAX_BYTES].decode("utf-8", "ignore")


#: The longest line a reader may quote as a paper's signature.
SIGNED_AS_MAX = 200
#: What a reader says when an unsigned paper shows no line of the firm's: whose it is is the matter's.
SIGNED_NONE = "none"
MATTER_ATTORNEY = "matter_attorney"
#: A keep that quotes no line at all: refused before anything is read, as one with no reason is.
SIGNED_AS_NEEDED = "signed_as_needed"
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "esq"}
_FOLDS = str.maketrans({**dict.fromkeys("\u2018\u2019\u201a\u201b\u2032`", "'"),
                        **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"'),
                        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")})  # fmt: skip


def fold(text: str) -> str:
    """Text as the signature check compares it: quotes, hyphens and white space folded, case ignored."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_FOLDS).split()).casefold()


#: The tag :func:`extract` puts before a header or footer line; a quote of one is taken without it.
MARGIN = "[margin]"


def surname(name: str) -> str:
    """A roster name's surname, folded: its last word that is not a suffix (a hyphenated one whole)."""
    words = [w for w in re.findall(r"[^\W\d_][\w'-]*", fold(name)) if w.strip(".") not in _SUFFIXES]
    return words[-1] if words else ""


def _names(quoted: str, last: str) -> bool:
    """``quoted`` names the surname ``last`` as a whole word, a hyphen counting as part of a word (a surname of
    "doe" is not in "doe-smith"), and a hyphenated surname spelled with a space instead ("smith jones") is it."""
    parts = [re.escape(p) for p in last.split("-") if p]
    return bool(parts) and re.search(rf"(?<![\w-])(?:{'[- ]'.join(parts)})(?![\w-])", quoted) is not None


def text_of(blob: bytes) -> str:
    """Every line of a Word paper: its body, tables, headers and footers, '' when it is not a Word package."""
    import docx

    try:
        doc = docx.Document(io.BytesIO(blob))
        margins = [p.text for s in doc.sections for part in (s.header, s.footer) for p in part.paragraphs]
        margins += [c.text for s in doc.sections for part in (s.header, s.footer) for t in part.tables
                    for row in t.rows for c in row.cells]  # fmt: skip
        return "\n".join([*_lines(doc), *margins])
    except Exception:  # noqa: BLE001 - a file python-docx cannot open has no line to quote
        return ""


def signed_check(text: str, name: str, signed_as: str, because: str, responsible: Any) -> str:
    """'' when the reader's account of whose the paper is holds exactly, else ``signed_as_not_in_paper``.

    ``signed_as`` is the line the reader relied on (a signature, or for an unsigned paper the letterhead, from line
    or footer showing the firm wrote it): at most :data:`SIGNED_AS_MAX` characters, in the paper's text and naming
    the attorney's surname, folded (:func:`fold`). ``none`` holds only with ``because`` :data:`MATTER_ATTORNEY` and
    the attorney the matter's responsible one (``responsible``: called for the name only then). Nothing else
    decides whose a paper is: the judgment is the reader's, the check is that it rests on the paper's own words."""
    from operator_connector_sdk.library.caller import attorney_key

    quoted = fold(signed_as)
    if quoted.startswith(MARGIN):  # copied from the extract with its tag: the paper's line is what follows it
        quoted = quoted[len(MARGIN) :].strip()
    if not quoted:
        return SIGNED_AS_NEEDED
    if quoted == SIGNED_NONE:
        ok = (
            because == MATTER_ATTORNEY
            and bool(attorney_key(name))
            and attorney_key(responsible() or "") == attorney_key(name)
        )
        return "" if ok else "signed_as_not_in_paper"
    last = surname(name)
    if len(quoted) > SIGNED_AS_MAX or not last or quoted not in fold(text):
        return "signed_as_not_in_paper"
    return "" if _names(quoted, last) else "signed_as_not_in_paper"


def show(c: Mapping[str, Any]) -> str:
    """One candidate as the reader reads it."""
    head = f"=== CANDIDATE {c['id']} matter {c['matter_id']} saved {str(c.get('dateModified') or '')[:10]}"
    return f"{head} file {c.get('name')}\n{extract(Path(c['path']))}\n"


def found(folder: Path) -> dict[str, dict[str, Any]]:
    got = S.read_json(folder / FOUND, {})
    return got if isinstance(got, dict) else {}


def save_found(folder: Path, got: Mapping[str, Mapping[str, Any]]) -> None:
    S.write_json(folder / FOUND, {k: dict(v) for k, v in got.items()})


def drop(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)


# ---- keeping -----------------------------------------------------------------------------------------------------


@contextlib.contextmanager
def _kept_lock(keeper: Path) -> Iterator[None]:
    keeper.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(keeper / ".kept.lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


#: A keep under way (file id and digest), held against a second keep of the same file until it ends.
PENDING = "pending.json"
#: A pending mark older than this is a keep that died: never a block.
PENDING_S = 900


def _pending(keeper: Path) -> dict[str, dict[str, Any]]:
    got = S.read_json(keeper / PENDING, {})
    now = time.time()
    return {
        k: v for k, v in (got if isinstance(got, dict) else {}).items() if now - float(v.get("at") or 0) < PENDING_S
    }


def _held(seat_stock: Any, keeper: Path) -> tuple[set[str], dict[Any, int], dict[str, int], str]:
    """(held, retired and pending ids and digests, counts per slot, bytes per kind, '' or why the ledger was not
    read)."""
    from document_deliverables.support import stock_plan as P

    ledger = seat_stock.ledger()
    if not ledger.get("ok"):
        return set(), {}, {}, "ledger_unreadable"
    held, retired, counts, size, _refused = P._slots(ledger, S.read_json(keeper / "submitted.json", {}))
    for fid, k in S.read_json(keeper / KEPT, {}).items():  # kept since the ledger was last read
        held |= {fid, str(k.get("sha256") or "")}
    for k in _pending(keeper).values():
        held |= {str(k.get("file_id") or ""), str(k.get("sha256") or "")}
    return (held | retired) - {""}, counts, size, ""


def _signed_kind(key: str) -> bool:
    from tasks.firmbase.hunt_rules import RULES

    return key in RULES and RULES[key].signed


def checks(
    seat_stock: Any, keeper: Path, cand: Mapping[str, Any], attorney: str, key: str, set_type: str | None,
    signed_as: str = "", because: str = "",
) -> tuple[str, str]:  # fmt: skip
    """('' or the refusal, the roster's spelling of the attorney): every exact check before the seat is asked."""
    from operator_connector_sdk.library.caller import attorney_key

    from tasks.library_setup.stock import set_type_refusal

    if code := set_type_refusal(key, set_type):
        return code, ""  # the seat's own rule, read here first: a wrong set never costs a seat call
    roster = seat_stock.roster()
    if not roster.get("ok"):
        return "roster_unreadable", ""
    name = next((n for n in roster["names"] if attorney_key(n) == attorney_key(attorney)), "")
    if not name:
        return "not_on_roster", ""
    code, blob = _the_file(keeper, cand)
    if code:
        return code, name
    if fold(signed_as) == SIGNED_NONE and _signed_kind(key):
        return "signed_as_not_in_paper", name  # a kind that is signed is never the matter's by default
    if why := signed_check(text_of(blob), name, signed_as, because,
                           lambda: seat_stock.responsible(str(cand.get("matter_id") or ""))):  # fmt: skip
        return why, name
    return _room(seat_stock, keeper, cand, key, set_type, name), name


def _the_file(keeper: Path, cand: Mapping[str, Any]) -> tuple[str, bytes]:
    """('' or the refusal, the bytes): the file is the one the find pulled, and not the Operator's (:class:`Judge`)."""
    record = _written(keeper)
    if record is None:
        return "record_unread", b""
    try:
        blob = Path(str(cand.get("path") or "")).read_bytes()
    except OSError:
        return "file_unread", b""
    if hashlib.sha256(blob).hexdigest() != str(cand.get("sha256") or ""):
        return "file_changed", b""  # the bytes judged are the bytes the find pulled, or nothing is kept
    try:
        mine, code = Judge(keeper, record).verdict(cand, blob, str(cand["sha256"]))
    except (zipfile.BadZipFile, KeyError, ValueError):
        return "file_unread", b""
    if mine:
        return ("cannot_tell" if code == "before_record_owner_unknown" else "operator_upload"), b""
    return "", blob


def _room(seat_stock: Any, keeper: Path, cand: Mapping[str, Any], key: str, set_type: str | None, name: str) -> str:
    """'' or the refusal: the file is not held already, and the attorney's slot and the kind's bytes have room."""
    from operator_connector_sdk.library.caller import attorney_key

    from document_deliverables.support.stock_plan import BYTE_CAP, _max_copy

    size = int(cand.get("sizeBytes") or 0)
    if size > _max_copy():
        return "too_large"
    held, counts, sizes, why = _held(seat_stock, keeper)
    if why:
        return why
    if {str(cand["id"]), str(cand["sha256"])} & held:
        return "already_held"
    if counts.get((key, set_type, attorney_key(name)), 0) >= PER_ATTORNEY:
        return "slot_full"
    if sizes.get(key, 0) + size > BYTE_CAP:
        return "kind_bytes_full"
    return ""


def keep(
    seat_stock: Any, keeper: Path, cand: Mapping[str, Any], attorney: str, kind: str, why: str, by: str,
    describe: str = "", set_type: str | None = None, new_kind: bool = False, signed_as: str = "", because: str = "",
) -> str:  # fmt: skip
    """One reader's keep, checked and submitted: ``kept <kind>``, ``seat_behind <kind>``, ``not_kept ...`` or
    ``refused <reason>``. ``by``: who chose (``lead`` or ``reader``), recorded with ``why``. The checks and a
    pending mark are taken under one lock, so two keeps of one file never both reach the seat. ``signed_as`` and
    ``because``: the reader's account of whose the paper is (:func:`signed_check`)."""
    from operator_connector_sdk.library.caller import attorney_key

    key, refusal = resolve(keeper, kind, new_kind)
    why = " ".join(str(why or "").split())[:300]
    if not key:
        return f"refused {refusal}"
    if not why:
        return "refused why_needed"
    if not fold(signed_as):
        return f"refused {SIGNED_AS_NEEDED}"
    mark = f"{cand['id']}|{cand['sha256']}"
    with _kept_lock(keeper):
        refusal, name = checks(seat_stock, keeper, cand, attorney, key, set_type, signed_as, because)
        if refusal or (refusal := kind_problem(keeper, key, describe)):
            return f"refused {refusal}"
        pending = _pending(keeper)
        pending[mark] = {"file_id": str(cand["id"]), "sha256": str(cand["sha256"]), "at": int(time.time())}
        S.write_json(keeper / PENDING, pending)
    try:
        pick = {"matter_id": cand["matter_id"], "file_id": cand["id"], "sha256": cand["sha256"], "kind": key,
                "set_type": set_type, "version": cand.get("versionId") or "", "attorney_key": attorney_key(name)}  # fmt: skip
        answer = seat_stock.submit(pick)
        status, reasons = str(answer.get("status") or "seat_error"), [str(r) for r in answer.get("reasons") or []]
        if status.startswith("made_") and "kind_has_no_examples" in reasons:
            return f"seat_behind {key}"  # the seat's image predates open kinds: said, never waited on
        if status != "installed":
            return f"not_kept {status} {reasons[0] if reasons else ''}".strip()
        with _kept_lock(keeper):
            record_kind(keeper, key, describe, by)
            kept = S.read_json(keeper / KEPT, {})
            kept[str(cand["id"])] = {"kind": key, "set_type": set_type, "attorney": name, "sha256": cand["sha256"],
                                     "signed_as": " ".join(signed_as.split()), "because": because,
                                     "made_sha": answer.get("made_sha"), "matter_id": cand["matter_id"],
                                     "size": int(cand.get("sizeBytes") or 0), "by": by, "why": why,
                                     "at": int(time.time())}  # fmt: skip
            S.write_json(keeper / KEPT, kept)
        return f"kept {key}"
    finally:
        with _kept_lock(keeper):
            pending = S.read_json(keeper / PENDING, {})
            if isinstance(pending, dict) and pending.pop(mark, None) is not None:
                S.write_json(keeper / PENDING, pending)


def said_kinds(keeper: Path, names: list[str], signer: str = "") -> str:
    """The library's kinds as the lead is told them: each named one with its description, the signer's first."""
    from operator_connector_sdk.library.caller import attorney_key

    described = {k: str(v.get("describe") or "") for k, v in kinds(keeper).items()}
    mine = {str(k.get("kind")) for k in S.read_json(keeper / KEPT, {}).values()
            if signer and attorney_key(str(k.get("attorney") or "")) == attorney_key(signer)}  # fmt: skip
    ordered = sorted(names, key=lambda n: (n not in mine, n))
    return ", ".join(f"{n} ({described[n]})" if described.get(n) else n for n in ordered)


__all__ = [
    "CANDIDATES",
    "EXTRACT_MAX_BYTES",
    "FIND_MAX",
    "MARGIN",
    "MATTER_ATTORNEY",
    "SIGNED_AS_NEEDED",
    "SIGNED_AS_MAX",
    "SIGNED_NONE",
    "HEAD",
    "MAX_KINDS",
    "TAIL",
    "candidates",
    "drop",
    "extract",
    "fold",
    "found",
    "held_kinds",
    "keep",
    "kind_key",
    "kind_problem",
    "kinds_said",
    "record_kind",
    "resolve",
    "form",
    "kinds",
    "pull",
    "said_kinds",
    "save_found",
    "show",
    "signed_check",
    "surname",
    "text_of",
    "words_of",
]
