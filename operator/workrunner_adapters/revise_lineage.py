"""A delivered document as the firm has it now, when our file of it is gone (2026-12-14).

A revision reads each delivered document by its file id (seat_revise.py: A DOCUMENT IS ITS FILE ID). A firm
may delete the file we delivered and save its own edited copy as a NEW file, beside it or in a folder of its
own ("<our name> - <their words>"). Read by id alone, that revision ends ``revise_delivered_file_missing``.

A DOCUMENT IS ITS CONTENT, NOT ITS NAME. Many different documents carry our name inside theirs: the same
responses for a second defendant, a signed copy, a cover letter about it, another party's brief. So a name
only narrows where to look, and the copy is the one whose WORDS are ours. In order:

- only a delivered file that is GONE (deleted, or no longer listed) is looked for. A file still there is
  revised as it is, whatever sits beside it: switching to another file while ours exists is where a wrong
  document would be revised;
- the name pre-filter (``candidates``), anywhere on the matter (the firm files its finals in a folder of its
  own, never ours, on the case that found this): the same kind of file, our file name inside its
  name as whole words after case and punctuation are evened out, CREATED after our delivery job (its own
  ULID time; never our file's modified time, which the firm's own edits move), not deleted, and never a
  file any delivery of the revision names;
- not made by us: never a file an Operator delivery proved it filed, nor one any write to the firm's
  Smokeball from the seat returned (``SMOKEBALL_WRITE`` result rows, whoever wrote it). When a delivery of
  the revision's filing proof failed and was not proven after, what it filed is not fully known: the job is
  held, never guessed;
- the content (``same_document``): at least ``SHARE`` of our delivered document's paragraphs appear, word
  for word after case, spacing, tabs, breaks, curly quotes and dashes are evened out, in the copy; and the
  copy brings in no party of the matter (its party records) ours did not name: none ours never named, and
  no paragraph of ours back with another party's name in it (``swapped``).

Exactly one copy left is the document the revision revises: it is read, and the new version is filed onto
THAT file's id. None ends ``delivered_file_missing`` as before, several ``firm_copy_ambiguous``, and our own
words unreadable ``firm_copy_unread``: each before any paid work, and the hand-over takes each.
"""

from __future__ import annotations

import difflib
import io
import re
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Any

MISSING = "delivered_file_missing"
AMBIGUOUS = "firm_copy_ambiguous"
#: Who made a copy, or what our delivered document said, could not be read: never guessed.
UNREAD = "firm_copy_unread"
REPLACED = "replaced"
#: The roles a revision reads beside its documents and never needs as the firm has them now (seat_revise.py
#: ``roles_of``): the check-before-serving note, the exhibits and their index, a court form. One the firm
#: deleted never holds the revision: it is read as we filed it, and nothing is filed onto it. A draft, or a
#: file whose role is not recorded, is a document the revision changes: its firm copy is looked for.
REFERENCE_ROLES = frozenset({"attorney_notes", "exhibit", "exhibit_index", "form"})
#: The share of our document's paragraphs a copy must hold to be our document. A firm's edit of a filed draft
#: rewrites a minority of its paragraphs (the tests' edited copy changes 3 of 10 and adds 2, 0.7); a different
#: document that shares our caption, definitions and boilerplate holds far fewer of our paragraphs word for
#: word (the tests' other documents share 2 to 4 of 10). 0.7 sits between them, on the side that holds.
SHARE = 0.7
#: The share of the COPY's own paragraphs that must be ours: the match runs both ways. A document that holds
#: ours and much more is not ours: the other side's responses restate every one of our requests and answer each
#: below it, so about half of their paragraphs are ours by construction (the tests' responses: 0.51), and a
#: packet that binds ours in with other papers is less (the tests' packet: 0.31). A firm's copy of ours is
#: nearly all ours (the case measured 2026-12-14 kept 1.000, 1.000 and 0.995 of ours; the tests'
#: edited copy, 3 reworded and 2 added: 10 of 12, 0.83). 0.6 sits above the half a responses document can reach.
OF_THEIRS = 0.6
#: A paragraph of the copy this close to one of ours (difflib's ratio) is ours reworded, for ``OF_THEIRS``: a
#: firm's edit rewords our sentences; an answer under a restated request is new words (the tests' objection
#: against our closest paragraph: 0.41; a reworded paragraph of ours: 0.88).
REWORDED = 0.8
#: A paragraph shorter than this, evened out, is a heading, a number or a blank line: never evidence.
MIN_CHARS = 25

_PARA = re.compile(r"<w:p[\s>].*?</w:p>|<w:p/>", re.S)
_RUN = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
#: A tab or a line break inside a paragraph is a space between its words.
_GAP = re.compile(r"<w:(?:tab|br|cr)(?:\s[^>]*)?/>")
#: What Word's typing turns plain marks into: curly quotes, dashes and a hard space, back to the plain ones.
_PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
                        "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"',
                        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
                        "\u2015": "-", "\u2212": "-", "\u00a0": " ", "\u202f": " "})  # fmt: skip


def normal(name: str) -> str:
    """A file name's stem, cased and punctuated alike: words of letters and digits, one space apart."""
    return " ".join(re.sub(r"[\W_]+", " ", Path(str(name)).stem.casefold()).split())


def descends(ours: str, theirs: str) -> bool:
    """Whether ``theirs`` carries ``ours`` as whole words: "<ours> - edited", "edited <ours>", "<ours>"."""
    o, t = normal(ours), normal(theirs)
    return bool(o) and f" {o} " in f" {t} "


def _texts(docx: bytes) -> list[str]:
    """A Word file's paragraphs as plain text, evened out: case, spacing, tabs and breaks, and the curly quotes
    and dashes Word's typing makes (a firm's edit turns our straight quotes curly); [] for any other file."""
    try:
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError, OSError):
        return []
    out = []
    for p in _PARA.findall(xml):
        words = unescape("".join(_RUN.findall(_GAP.sub("<w:t> </w:t>", p)))).translate(_PLAIN)
        out.append(" ".join(words.casefold().split()))
    return out


def paragraphs(docx: bytes) -> set[str]:
    """A Word file's paragraphs long enough to tell documents apart (``_texts``)."""
    return {t for t in _texts(docx) if len(t) >= MIN_CHARS}


def _words(text: str) -> str:
    return " " + " ".join(re.sub(r"[\W_]+", " ", text.casefold()).split()) + " "


def _named(texts: list[str] | set[str], names: list[str]) -> set[str]:
    """Which of the matter's party ``names`` the paragraphs ``texts`` name, each as whole words in one paragraph."""
    said = [_words(t) for t in texts]
    return {n for n in names if _words(n).strip() and any(_words(n) in t for t in said)}


def names_in(docx: bytes, names: list[str]) -> set[str]:
    """Which of the matter's party ``names`` a Word file names, each as whole words."""
    return _named(_texts(docx), names)


def _blanked(text: str, names: list[str]) -> str:
    """A paragraph with every party name in it put out, longest first: what it says about whoever it names."""
    out = _words(text)
    for n in sorted((_words(n) for n in names if _words(n).strip()), key=len, reverse=True):
        out = out.replace(n, " \x00 ")
    return out


def swapped(ours: list[str], theirs: list[str], names: list[str]) -> bool:
    """Whether a paragraph of ours comes back in ``theirs`` word for word but naming a party it did not: the
    same responses served for another defendant ("Responding party: <A>" made "<B>"). Our caption names every
    party, so the document as a whole names no one new; the paragraph does."""
    added, dropped = set(theirs) - set(ours), set(ours) - set(theirs)
    was: dict[str, set[str]] = {}
    for d in dropped:
        was.setdefault(_blanked(d, names), set()).update(_named([d], names))
    return any(_named([t], names) - was[key] for t in added if (key := _blanked(t, names)) in was and "\x00" in key)


def of_theirs(ours: list[str], theirs: list[str]) -> float:
    """The share of ``theirs`` (a copy's long paragraphs, every one, repeats counted) that is ours: word for
    word, or ours reworded (``REWORDED``), each paragraph of ours standing for one of theirs at most. A
    responses document's thirty-five "Objection ..." answers are thirty-five paragraphs, never one. 0 for a copy
    with none."""
    if not theirs:
        return 0.0
    mine, got = Counter(ours), Counter(theirs)
    left, reworded = sorted((mine - got).elements()), 0
    for t in sorted((got - mine).elements()):
        near = next(
            (m for m in left if difflib.SequenceMatcher(None, m, t).quick_ratio() >= REWORDED
             and difflib.SequenceMatcher(None, m, t).ratio() >= REWORDED),
            None,
        )  # fmt: skip
        if near is not None:
            left.remove(near)
            reworded += 1
    return (sum((mine & got).values()) + reworded) / len(theirs)


def same_document(ours: bytes, theirs: bytes, parties: list[str] | None = None) -> bool:
    """Whether ``theirs`` holds at least ``SHARE`` of our document's paragraphs (none: never the same), is
    itself at least ``OF_THEIRS`` ours (never a document that holds ours and much more: the other side's
    responses restating our requests, a packet), and brings in no party of the matter (``parties``: its party records) that ours did not name where it names
    one: the copy names no party ours never named, and no paragraph of ours comes back naming another party
    (``swapped``). A firm's edit of ours does not put another party in our words; the same responses for
    another defendant do."""
    mine, texts = paragraphs(ours), _texts(theirs)
    names, ours_texts = list(parties or []), _texts(ours)
    long = [t for t in texts if len(t) >= MIN_CHARS]
    if not mine or len(mine & set(long)) < SHARE * len(mine):
        return False
    if of_theirs([t for t in ours_texts if len(t) >= MIN_CHARS], long) < OF_THEIRS:
        return False
    if _named(texts, names) - _named(ours_texts, names):
        return False
    return not swapped(ours_texts, texts, names)


def stamp(value: Any) -> float | None:
    """An ISO time as seconds; None when it is not one."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def ulid_s(job_id: str) -> float | None:
    """A job id's own time (its ULID), in seconds; None when it is not a ULID."""
    from jobs.drafting.set_package import ulid_ms  # pyright: ignore[reportMissingImports] - the jobs runner

    ms = ulid_ms(str(job_id or ""))
    return ms / 1000 if ms is not None else None


def full_name(row: dict[str, Any]) -> str:
    name, ext = str(row.get("name") or ""), str(row.get("ext") or "").lstrip(".")
    return f"{name}.{ext}" if ext and not name.casefold().endswith("." + ext.casefold()) else name


def candidates(fid: str, ours: dict[str, Any], listing: list[dict[str, Any]], named: set[str]) -> list[dict[str, Any]]:
    """The listed files anywhere on the matter that may be the firm's copy of gone file ``fid``, by when and name
    only: a firm files its finals in a folder of its own (2026-12-14: every one outside our delivery's folder)."""
    row = next((r for r in listing if str(r.get("id")) == fid), None)
    since = ulid_s(str(ours.get("delivery") or "")) if ours.get("delivery") else None
    if since is None and row is not None:
        since = stamp(row.get("created"))  # no delivery job named: our file's own creation, never its edits
    if since is None:
        return []  # when our file was filed is not known: no copy is ever guessed
    name = str(ours.get("name") or "")
    out = []
    for r in listing:
        rid, theirs, made = str(r.get("id")), full_name(r), stamp(r.get("created"))
        if r.get("deleted") or rid == fid or rid in named:
            continue
        if made is None or made <= since or Path(name).suffix.casefold() != Path(theirs).suffix.casefold():
            continue
        if descends(name, theirs):
            out.append({"file_id": rid, "name": theirs})
    return out


def resolve(
    lineage: dict[str, Any],
    listing: list[dict[str, Any]],
    ours_made: Callable[[set[str], set[str]], set[str] | None],
    same: Callable[[str, list[str]], list[str] | None],
) -> dict[str, Any]:
    """``{"current": {delivered id: {"file_id", "name", "why"}}}`` for each gone delivered document whose
    firm copy is the document now, and ``"gone"``: the gone files of a ``REFERENCE_ROLES`` role (never looked
    for, read as filed); or ``{"error": code}``. ``lineage``: ``{"files": {id: {"name", "role", "folder_id",
    "delivery", "sha256", "size"}}, "named": [every id the revise block names]}``. ``ours_made(ids, jobs)``:
    of ``ids``, those we wrote (None when that cannot be known, a delivery of ``jobs`` unproven).
    ``same(id, ids)``: of ``ids``, the files whose content is delivered file ``id``'s (None: ours unread)."""
    files: dict[str, dict[str, Any]] = dict(lineage.get("files") or {})
    named = {str(i) for i in lineage.get("named") or []} | set(files)
    live = {str(r.get("id")) for r in listing if not r.get("deleted")}
    gone = sorted(f for f, o in files.items() if f not in live and str(o.get("role") or "") in REFERENCE_ROLES)
    found = {
        fid: candidates(fid, ours, listing, named) for fid, ours in files.items() if fid not in live and fid not in gone
    }
    asked = {c["file_id"] for cs in found.values() for c in cs}
    mine: set[str] = set()
    if asked:
        jobs = {str(o.get("delivery")) for o in files.values() if o.get("delivery")}
        got = ours_made(asked, jobs)
        if got is None:
            return {"error": UNREAD}
        mine = set(got)
    current: dict[str, dict[str, str]] = {}
    for fid, cs in found.items():
        names = {c["file_id"]: c["name"] for c in cs if c["file_id"] not in mine}
        matched = same(fid, sorted(names)) if names else []
        if matched is None:
            return {"error": UNREAD}
        if not matched:
            return {"error": MISSING}
        if len(matched) > 1:
            return {"error": AMBIGUOUS}
        current[fid] = {"file_id": matched[0], "name": names[matched[0]], "why": REPLACED}
    if len({c["file_id"] for c in current.values()}) != len(current):
        return {"error": AMBIGUOUS}  # one firm copy cannot stand for two delivered documents
    return {"current": current, **({"gone": gone} if gone else {})}


#: The seat's audit rows that say we wrote a file, read by id only (read only): of the ids handed in, those an
#: Operator delivery proved it filed (workspace_broker/delivery_proof.py ``PROVEN_TYPE``) or any write to the
#: firm's Smokeball returned (write_record.py ``SMOKEBALL_WRITE`` result rows, whoever wrote). A delivery of the
#: jobs handed in whose filing proof failed (``DELIVERY_PROOF_FAILED`` with a filing code) and was not proven
#: after answers ``unproven``: what it filed is not known. A failed review or reply proof says nothing of files.
OURS_SCRIPT = r"""
import json, sqlite3, sys
paths, ids, jobs = json.loads(sys.argv[1]), set(json.loads(sys.argv[2])), set(json.loads(sys.argv[3]))
filing = {"readback_unproven", "readback_mismatch", "proof_missing", "upload_held"}
hit, read, held = set(), False, {}
for path in paths:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        rows = conn.execute("SELECT action_type, metadata FROM audit_log WHERE action_type IN "
                            "('DELIVERY_PROVEN', 'SMOKEBALL_WRITE', 'DELIVERY_PROOF_FAILED') ORDER BY rowid").fetchall()
    except sqlite3.Error:
        continue
    read = True
    for kind, meta in rows:
        try:
            m = json.loads(meta or "{}") or {}
        except ValueError:
            continue
        job = str(m.get("job_id") or "")
        if kind == "DELIVERY_PROVEN":
            hit |= {str(f.get("file_id")) for f in m.get("files") or [] if isinstance(f, dict)} & ids
            held[job] = False
        elif kind == "SMOKEBALL_WRITE":
            if str(m.get("returned_id") or "") in ids:
                hit.add(str(m["returned_id"]))
        elif job in jobs and str(m.get("code") or "") in filing:
            held[job] = True
unproven = any(held.get(j) for j in jobs)
out = {"ok": True, "ids": sorted(hit), "unproven": unproven} if read else {"ok": False, "error": "no_ledger"}
print("@@SEAT@@" + json.dumps(out))
"""

__all__ = ["AMBIGUOUS", "MISSING", "OF_THEIRS", "OURS_SCRIPT", "REFERENCE_ROLES", "REPLACED", "SHARE", "UNREAD", "candidates", "descends", "normal",
           "names_in", "of_theirs", "paragraphs", "resolve", "same_document", "swapped"]  # fmt: skip
