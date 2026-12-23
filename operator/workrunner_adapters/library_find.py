"""The firm's own finished papers, found, shown and kept as library examples by a reader (2026-12-22).

What a paper IS and WHOSE it is is a reader's judgment: the workspace's lead at request time (``row_tools
examples-find`` / ``examples-keep``) or the keeper's reader pass ahead of time (stock_reader.py). Code fetches,
checks exactly, stores and caps, and never dead-ends:

- candidates come from the keeper's listing cache (``library-keeper/listing/<matter>.json``): Word files the
  write record does not show the Operator made or wrote, under the library's byte ceiling, not retired, not
  already held, newest first;
- each is pulled through the seat into a ``candidates/`` folder and shown as its first and last
  :data:`HEAD` paragraphs (tables and footers included), at most :data:`EXTRACT_MAX_BYTES`;
- a keep is checked exactly (the id came from this find, the attorney is on the roster, the record still does
  not show it ours, the slot's caps) and goes through the seat's one stock verb (seat_stock ``StockSeat.submit``,
  the root writer's checks), and who chose it and why is recorded in ``kept.json``.

Which kinds exist is the firm's papers' to say: a kind is a registry slot or any well-formed key a reader names
(:func:`kind_key`), its one-line description kept in ``kinds.json``. The seat's writer takes an example of any
such key (``library_accept.OPEN_EXAMPLE_KIND``); a seat on an older image refuses it, and that is said in one
line (``seat_behind``), never waited on.

Every value a test uses is invented; no file's words are logged.
"""

from __future__ import annotations

import contextlib
import fcntl
import re
import shutil
import time
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from workrunner_adapters import stock_keeper_state as S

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
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: Words a file name shares with every kind: never a reason to show it.
_COMMON = frozenset({"the", "and", "for", "of", "to", "re", "docx", "final", "draft", "copy", "doc"})


# ---- kinds ------------------------------------------------------------------------------------------------------


def registry_slots() -> tuple[str, ...]:
    from jobs.library_setup import stock

    return tuple(stock.EXAMPLE_KINDS)


def kind_key(name: str) -> str | None:
    """A reader's name for a kind as a slot key: a registry slot as it is, else lowercase words joined by
    underscores, at most :data:`KEY_LEN` characters; None for a name with no letters to make one from."""
    text = " ".join(str(name or "").split())
    if text in registry_slots():
        return text
    words = re.findall(r"[a-z0-9]+", text.casefold())
    key = "_".join(words)[:KEY_LEN].strip("_")
    return key if _KEY.fullmatch(key) else None


def kinds(keeper: Path) -> dict[str, dict[str, Any]]:
    """The kinds the firm's papers named beyond the registry's: key -> {describe, by, at}."""
    got = S.read_json(keeper / KINDS, {})
    return got if isinstance(got, dict) else {}


def held_kinds(keeper: Path) -> list[tuple[str, str]]:
    """(key, description) of every kind: the registry's, then the ones readers named."""
    named = kinds(keeper)
    return [(k, "") for k in registry_slots()] + [(k, str(v.get("describe") or "")) for k, v in sorted(named.items())]


def name_kind(keeper: Path, key: str, describe: str, by: str) -> str:
    """'' when ``key`` is a kind (a registry slot, a named one, or named now with ``describe``), else the reason."""
    if key in registry_slots() or key.split(".", 1)[0] in {k.split(".", 1)[0] for k in registry_slots()}:
        return "" if key in registry_slots() else "registry_kind_needs_its_slot"
    named = kinds(keeper)
    if key in named:
        return ""
    describe = " ".join(str(describe or "").split())[:200]
    if not describe:
        return "new_kind_needs_describe"
    if len(named) >= MAX_KINDS:
        return "kinds_cap"
    named[key] = {"describe": describe, "by": by, "at": int(time.time())}
    S.write_json(keeper / KINDS, named)
    print(f"STOCKKIND new {key}")
    return ""


def words_of(kind: str) -> set[str]:
    """The words a file name shares with a kind for find: its key's and its registry title's or description's."""
    out = set(re.findall(r"[a-z0-9]+", kind.replace("_", " ").replace(".", " ").casefold()))
    return {w for w in out if len(w) > 2} - _COMMON


# ---- candidates --------------------------------------------------------------------------------------------------


def _written(keeper: Path) -> Any:
    from jobs.firmbase.uploader import Written

    doc = S.read_json(keeper / "record.json", {})
    return Written.from_rows(doc.get("rows") or []) if doc.get("read") else None


def ours(record: Any, row: Mapping[str, Any]) -> bool:
    """The write record shows the Operator made or wrote the file (an upload, a content write, a delivery)."""
    fid = str(row.get("id") or "")
    return fid in record.created or fid in record.content or record.made(fid, str(row.get("dateCreated") or "") or None)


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
) -> tuple[list[dict[str, Any]], str]:
    """(the candidates, newest first, '' or why there are none). ``skip``: ids and digests held or retired, and
    ids already judged. ``words``: only names sharing one of them (None: every Word file)."""
    from workrunner_adapters.stock_plan import _max_copy

    record = _written(keeper)
    if record is None:
        return [], "record_unread"  # without the write record an Operator upload cannot be told from the firm's
    rows = listed(keeper)
    if not rows:
        return [], "nothing_listed"
    cap, out = _max_copy(), []
    for r in rows:
        name = str(r.get("name") or "")
        if not name.lower().endswith(".docx") or int(r.get("sizeBytes") or 0) > cap:
            continue
        if str(r.get("id")) in skip or (library_matter and r["matter_id"] == library_matter) or ours(record, r):
            continue
        if words is not None and not words & set(re.findall(r"[a-z0-9]+", name.casefold())):
            continue
        out.append(r)
    out.sort(key=lambda r: str(r.get("dateModified") or ""), reverse=True)
    return out[:limit], ""


def pull(seat: Any, rows: list[dict[str, Any]], dest: Path) -> dict[str, dict[str, Any]]:
    """Each row's file pulled through the seat into ``dest`` as ``<id>.docx``: id -> {**row, path, sha256}."""
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    by_matter: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_matter.setdefault(str(r["matter_id"]), []).append(r)
    got: dict[str, dict[str, Any]] = {}
    for mid, group in by_matter.items():
        files = {str(r["id"]): f"{r['id']}.docx" for r in group}
        answer = seat("pull_files", {"matter_id": mid, "files": files, "dest": str(dest), "partial": True})
        for r in group:
            sha = (answer.get("sha256") or {}).get(str(r["id"])) if answer.get("ok") else None
            if sha:
                got[str(r["id"])] = {**r, "path": str(dest / files[str(r["id"])]), "sha256": str(sha)}
    return got


def _text(node: Any) -> str:
    return "".join(t.text or "" for t in node.iter(f"{_W}t"))


def _blocks(xml: bytes) -> list[str]:
    """The body's paragraphs and table rows in order (a row's cells joined by ' | ')."""
    body = ET.fromstring(xml).find(f"{_W}body")
    out: list[str] = []
    for node in list(body) if body is not None else []:
        if node.tag == f"{_W}p":
            out.append(_text(node))
        elif node.tag == f"{_W}tbl":
            out += [" | ".join(_text(c) for c in row.iter(f"{_W}tc")) for row in node.iter(f"{_W}tr")]
    return [" ".join(b.split()) for b in out if b.strip()]


def extract(path: Path) -> str:
    """A paper as a reader sees it: its first :data:`HEAD` and last :data:`TAIL` paragraphs, then its headers'
    and footers' lines, at most :data:`EXTRACT_MAX_BYTES`. '' for a file that is not a Word package."""
    try:
        with zipfile.ZipFile(path) as z:
            body = _blocks(z.read("word/document.xml"))
            edges = [n for n in z.namelist() if re.fullmatch(r"word/(header|footer)\d*\.xml", n)]
            margins = [
                " ".join(_text(p).split()) for n in sorted(edges) for p in ET.fromstring(z.read(n)).iter(f"{_W}p")
            ]
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
        return ""
    shown = (
        body if len(body) <= HEAD + TAIL else [*body[:HEAD], f"[... {len(body) - HEAD - TAIL} more ...]", *body[-TAIL:]]
    )
    text = "\n".join([*shown, *(f"[margin] {m}" for m in dict.fromkeys(margins) if m)])
    return text.encode()[:EXTRACT_MAX_BYTES].decode("utf-8", "ignore")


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


def _held(seat_stock: Any, keeper: Path) -> tuple[set[str], dict[Any, int], dict[str, int], str]:
    """(held and retired ids and digests, counts per slot, bytes per kind, '' or why the ledger was not read)."""
    from workrunner_adapters import stock_plan as P

    ledger = seat_stock.ledger()
    if not ledger.get("ok"):
        return set(), {}, {}, "ledger_unreadable"
    held, retired, counts, size, _refused = P._slots(ledger, S.read_json(keeper / "submitted.json", {}))
    for fid, k in S.read_json(keeper / KEPT, {}).items():  # kept since the ledger was last read
        held |= {fid, str(k.get("sha256") or "")}
    return held | retired, counts, size, ""


def checks(
    seat_stock: Any, keeper: Path, cand: Mapping[str, Any], attorney: str, key: str, set_type: str | None
) -> tuple[str, str]:
    """('' or the refusal, the roster's spelling of the attorney): every exact check before the seat is asked."""
    from operator_connector_sdk.library.caller import attorney_key

    from workrunner_adapters.stock_plan import BYTE_CAP, _max_copy

    roster = seat_stock.roster()
    if not roster.get("ok"):
        return "roster_unreadable", ""
    name = next((n for n in roster["names"] if attorney_key(n) == attorney_key(attorney)), "")
    if not name:
        return "not_on_roster", ""
    record = _written(keeper)
    if record is None or ours(record, cand):
        return "operator_upload" if record is not None else "record_unread", name
    size = int(cand.get("sizeBytes") or 0)
    if size > _max_copy():
        return "too_large", name
    held, counts, sizes, why = _held(seat_stock, keeper)
    if why:
        return why, name
    if {str(cand["id"]), str(cand["sha256"])} & held:
        return "already_held", name
    if counts.get((key, set_type, attorney_key(name)), 0) >= PER_ATTORNEY:
        return "slot_full", name
    if sizes.get(key, 0) + size > BYTE_CAP:
        return "kind_bytes_full", name
    return "", name


def keep(
    seat_stock: Any, keeper: Path, cand: Mapping[str, Any], attorney: str, kind: str, why: str, by: str,
    describe: str = "", set_type: str | None = None,
) -> str:  # fmt: skip
    """One reader's keep, checked and submitted: ``kept <kind>``, ``seat_behind <kind>`` or ``refused <reason>``.
    ``by``: who chose (``lead`` or ``reader``), recorded with ``why``."""
    from operator_connector_sdk.library.caller import attorney_key

    key = kind_key(kind)
    why = " ".join(str(why or "").split())[:300]
    if not key:
        return "refused kind_name"
    if not why:
        return "refused why_needed"
    refusal, name = checks(seat_stock, keeper, cand, attorney, key, set_type)
    if refusal or (refusal := name_kind(keeper, key, describe, by)):
        return f"refused {refusal}"
    pick = {"matter_id": cand["matter_id"], "file_id": cand["id"], "sha256": cand["sha256"], "kind": key,
            "set_type": set_type, "version": cand.get("versionId") or "", "attorney_key": attorney_key(name)}  # fmt: skip
    answer = seat_stock.submit(pick)
    status, reasons = str(answer.get("status") or "seat_error"), [str(r) for r in answer.get("reasons") or []]
    if status.startswith("made_") and "kind_has_no_examples" in reasons:
        return f"seat_behind {key}"  # the seat's image predates open kinds: said, never waited on
    if status != "installed":
        return f"not_kept {status} {reasons[0] if reasons else ''}".strip()
    with _kept_lock(keeper):
        kept = S.read_json(keeper / KEPT, {})
        kept[str(cand["id"])] = {"kind": key, "set_type": set_type, "attorney": name, "sha256": cand["sha256"],
                                 "made_sha": answer.get("made_sha"), "matter_id": cand["matter_id"],
                                 "size": int(cand.get("sizeBytes") or 0), "by": by, "why": why,
                                 "at": int(time.time())}  # fmt: skip
        S.write_json(keeper / KEPT, kept)
    return f"kept {key}"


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
    "HEAD",
    "MAX_KINDS",
    "TAIL",
    "candidates",
    "drop",
    "extract",
    "found",
    "held_kinds",
    "keep",
    "kind_key",
    "kinds",
    "pull",
    "said_kinds",
    "save_found",
    "show",
    "words_of",
]
