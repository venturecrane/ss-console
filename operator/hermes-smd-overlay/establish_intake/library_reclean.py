"""SMD re-cleans the Word files a firm's Document Library already holds of the hidden data of the matter each came from.

WHY (2026-12-23). Since this date a file is cleaned before the library accepts it (``jobs.firmbase.adopt.library_clean``)
and the root writer refuses one that still holds hidden data (``library_accept.hidden_refusals``): one definition, the
filing check's (``records_contract.borrowed``). Files accepted before then were not cleaned, and a draft begun from one
carries another matter's data into the firm's filing. This makes each held file what an acceptance today would make it.

WHAT ONE RUN DOES, for every Word entry in use (a base, a marked form, a prototypes reference, an example; a court form
is a PDF and is never read). The copy is read from the vault and checked against the sha256 the ledger names, and
:func:`records_contract.borrowed.reset` makes the clean bytes, exactly as acceptance does. Each entry is then:

* ``unchanged``: nothing to remove (a second run finds every file it cleaned here);
* ``would_clean``: the clean bytes pass the root writer's own checks of the bytes (a Word package, under the copy
  ceiling, no hidden data left by the same definition) and every LOOK PART is byte for byte what it was: the
  styles, theme, numbering, font table, embedded fonts, headers, footers and their relationships (found by content
  type, never by name), and the settings except for the document variables, attached template and mail merge the
  clean removes (compared element by element with those left out). ``jobs.document_start`` ties a draft to the
  file it began from by these parts, so a re-clean changes nothing it reads;
* ``look_changed``: the clean would change a look part (a comment's mark or a tracked change in a header or footer,
  where removing it changes the part). Counted, never written, unless ``--with-look-changed``;
* ``shows_removed_data``: a BASE (not an example) whose visible field result or bound content control shows a
  case-system id, or words equal to a value held in its custom properties, custom XML data or document variables
  (where a case system keeps a matter's data): the reset would lock another matter's words into the firm's base.
  Counted, never written, whatever the flags (``records_contract.shown_data``, which says what it cannot
  catch). A base showing words from its describing properties (its title, company and the like) is not judged by this rule: those are counted as
  ``base_shows_field_text`` (any base with a reading field or bound control showing words), a fact for a reader;
* ``failed <code>``: ``copy_missing``, ``copy_sha_mismatch``, ``not_word``, ``too_large``, ``still_hidden``.

The dry run (no ``--confirm``) prints those counts and a digest of the plan, and writes nothing. ``--confirm DIGEST``
writes only when the same plan gives the same digest, in batches of ``--batch`` entries: each batch puts the clean
copies (each read back), keeps the ledger before it as every write does, and writes ONE new ledger in which each
cleaned entry keeps its place, kind, attorney, file, version, contract and set type with the new sha256, and its old
form moves to ``superseded``, retired by ``--by`` with the reason "re-cleaned" (so no reader returns it, and the
keeper, which skips held and retired ids alike, never stocks the file again). The ledger is the one truth: a batch's
entries are re-read from the ledger before it is written, and one whose sha256 moved since the plan stops the run
(``ledger_changed``). After the seat installs a batch, each new copy is read back from the seat's installed copies
and its sha256 and hidden data checked: ``verified`` or ``failed <code>`` (``not_installed``, ``installed_mismatch``,
``installed_hidden``). A stopped run is resumed by running the dry run again: what is done reads ``unchanged``.

Never run by a replay or a rehearsal: only by this command, as root on the seat with the intake's environment::

    python -m establish_intake.library_reclean --by NAME [--batch 20] [--with-look-changed]
    python -m establish_intake.library_reclean --by NAME ... --confirm DIGEST

Prints JSON of counts and codes only: never a file's name, id, value or words.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from records_contract import borrowed, safe_xml, shown_data

from establish_intake import library_accept as A
from shared import library_ledger as L
from spec_applier import library as lib

WHY = "re-cleaned: the hidden data of the matter it came from removed"
BATCH = 20
#: Content types (their last word, before ``+xml``) of the parts that make a paper's look (module doc).
LOOK_TYPES = frozenset(
    {
        "styles",
        "stylesWithEffects",
        "numbering",
        "fontTable",
        "theme",
        "header",
        "footer",
        "webSettings",
    }
)
FONT_TYPES = ("obfuscatedFont", "font")
SETTINGS_TYPE = "settings"
CT = "[Content_Types].xml"


@dataclass(frozen=True)
class Planned:
    entry: L.Entry
    status: str  # unchanged | would_clean | look_changed | shows_removed_data | failed
    code: str = ""
    clean: bytes = b""
    shows_text: bool = False

    @property
    def new_sha(self) -> str:
        return hashlib.sha256(self.clean).hexdigest() if self.clean else ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _types(parts: dict[str, bytes]) -> dict[str, str]:
    """Each part's content type, from the package's own list."""
    if CT not in parts:
        return {}
    root = safe_xml.parse(parts[CT])
    by_ext = {
        el.attrib.get("Extension", "").casefold(): el.attrib.get("ContentType", "")
        for el in root
        if _local(el.tag) == "Default"
    }
    over = {
        el.attrib.get("PartName", "").lstrip("/"): el.attrib.get("ContentType", "")
        for el in root
        if _local(el.tag) == "Override"
    }
    return {n: over.get(n) or by_ext.get(n.rsplit(".", 1)[-1].casefold(), "") for n in parts}


def _word(content_type: str) -> str:
    return content_type.rsplit(".", 1)[-1].split("+", 1)[0]


def _rels_of(name: str) -> str:
    head, _, tail = name.rpartition("/")
    return f"{head}/_rels/{tail}.rels" if head else f"_rels/{tail}.rels"


def look_parts(parts: dict[str, bytes]) -> tuple[set[str], set[str]]:
    """(the look parts compared byte for byte, the settings parts compared with the link settings left out)."""
    types = _types(parts)
    look, settings = set(), set()
    for name, ct in types.items():
        word = _word(ct)
        if word in LOOK_TYPES or any(f in ct for f in FONT_TYPES):
            look |= {name, _rels_of(name)} & set(parts) | {name}
        elif word == SETTINGS_TYPE:
            settings.add(name)
    return look, settings


def _shape(el: safe_xml.Element, skip: frozenset[str]) -> tuple[Any, ...]:
    kids = tuple(_shape(c, frozenset()) for c in el if _local(c.tag) not in skip)
    return (el.tag, tuple(sorted(el.attrib.items())), (el.text or "").strip(), kids)


def look_changed(before: bytes, after: bytes) -> bool:
    """Whether ``after`` changes a look part of ``before`` (module doc)."""
    with zipfile.ZipFile(io.BytesIO(before)) as z:
        old = {i.filename: z.read(i.filename) for i in z.infolist()}
    with zipfile.ZipFile(io.BytesIO(after)) as z:
        new = {i.filename: z.read(i.filename) for i in z.infolist()}
    look, settings = look_parts(old)
    if any(old.get(n) != new.get(n) for n in look):
        return True
    skip = frozenset(borrowed.LINK_SETTINGS)
    for n in settings:
        if n not in new:
            return True
        if _shape(safe_xml.parse(old[n]), skip) != _shape(safe_xml.parse(new[n]), skip):
            return True
    return False


def byte_refusals(data: bytes) -> list[str]:
    """The root writer's own checks of a file's bytes (``library_accept.refusals``): a Word package, under the copy
    ceiling, no hidden data left. Not its no-client-text check: that was passed by the file as first accepted, with
    fixed strings the ledger does not keep, and a clean only takes data out."""
    if not A.blank_form.is_word_package(data):
        return ["not_word"]
    if len(data) > lib.MAX_COPY_BYTES:
        return ["too_large"]
    return ["still_hidden"] if A.hidden_refusals(data) else []


def plan_entry(entry: L.Entry, data: bytes | None, with_look: bool) -> Planned:
    if data is None:
        return Planned(entry, "failed", "copy_missing")
    if hashlib.sha256(data).hexdigest() != entry.sha256:
        return Planned(entry, "failed", "copy_sha_mismatch")
    if not A.blank_form.is_word_package(data):
        return Planned(entry, "failed", "not_word")
    base = entry.contract != L.EXAMPLE
    shows_text = base and shown_data.shows_text(data)
    if base and shown_data.shows_removed(data):
        return Planned(entry, shown_data.CODE, shows_text=shows_text)
    clean = borrowed.reset(data, own=False)
    if clean == data and not borrowed.left(data, own_file=False):
        return Planned(entry, "unchanged", shows_text=shows_text)
    if bad := byte_refusals(clean):
        return Planned(entry, "failed", bad[0], shows_text=shows_text)
    try:
        changed = look_changed(data, clean)
    except (safe_xml.Refused, zipfile.BadZipFile, KeyError):
        return Planned(entry, "failed", "not_word")
    if changed and not with_look:
        return Planned(entry, "look_changed", shows_text=shows_text)
    return Planned(entry, "would_clean", "look_changed" if changed else "", clean, shows_text)


def plan(vault: A.Vault, with_look: bool) -> tuple[bytes | None, L.Ledger, list[Planned]]:
    current, ledger, fault = A._current_ledger(vault)  # noqa: SLF001 - the writer's own read
    if ledger is None:
        raise ValueError(fault or "ledger_unreadable")
    out = []
    for e in ledger.entries:
        if e.is_court_form:
            continue
        try:
            data = lib.get_object(vault.s3_client, vault.bucket, lib.copy_key(vault.slug, e.sha256))
        except Exception:  # noqa: BLE001 - a vault fault reads as a missing copy, counted
            data = None
        out.append(plan_entry(e, data, with_look))
    return current, ledger, out


def digest_of(current: bytes | None, planned: list[Planned], by: str, with_look: bool) -> str:
    todo = sorted(
        (p.entry.kind, p.entry.file_id, p.entry.version, p.entry.sha256, p.new_sha)
        for p in planned
        if p.status == "would_clean"
    )
    raw = json.dumps(
        {
            "ledger": hashlib.sha256(current or b"").hexdigest(),
            "todo": todo,
            "by": by.strip(),
            "look": with_look,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def counts(planned: list[Planned]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "would_clean": 0, "unchanged": 0, "look_changed": 0, shown_data.CODE: 0, "failed": {},
        "base_shows_field_text": sum(p.shows_text for p in planned),
    }  # fmt: skip
    for p in planned:
        if p.status == "failed":
            out["failed"][p.code] = out["failed"].get(p.code, 0) + 1
        else:
            out[p.status] += 1
            if p.status == "would_clean" and p.code == "look_changed":
                out["look_changed"] += 1
    return out


def recleaned(ledger: L.Ledger, batch: list[Planned], by: str, at: str) -> L.Ledger:
    """The ledger with each of ``batch`` at its new sha256 in its place and its old form retired (module doc).
    Pure. Raises ValueError when an entry is no longer in the ledger as planned."""
    mark = {"by": by.strip(), "at": at, "why": WHY}
    if problems := L.retired_problems("re-clean", mark, True):
        raise ValueError("; ".join(problems))
    swap = {
        (p.entry.kind, p.entry.file_id, p.entry.version, p.entry.sha256): p.new_sha for p in batch
    }
    entries, gone = [], []
    for e in ledger.entries:
        new = swap.pop((e.kind, e.file_id, e.version, e.sha256), None)
        if new is None:
            entries.append(e)
            continue
        entries.append(replace(e, sha256=new))
        gone.append(replace(e, retired=mark))
    if swap:
        raise ValueError("ledger_changed")
    return replace(ledger, entries=tuple(entries), superseded=ledger.superseded + tuple(gone))


def verify(vault: A.Vault, batch: list[Planned]) -> dict[str, int]:
    """Each new copy read back from the seat's installed copies: its sha256 and no hidden data left."""
    out: dict[str, int] = {}
    for p in batch:
        path = Path(vault.spec_dir) / lib.copy_rel(p.new_sha)
        try:
            data = path.read_bytes()
        except OSError:
            code = "not_installed"
        else:
            if hashlib.sha256(data).hexdigest() != p.new_sha:
                code = "installed_mismatch"
            elif borrowed.left(data, own_file=False):
                code = "installed_hidden"
            else:
                code = "verified"
        out[code] = out.get(code, 0) + 1
    return out


def _write_batch(
    vault: A.Vault, batch: list[Planned], by: str, at: str
) -> tuple[str, dict[str, int]]:
    current, ledger, fault = A._current_ledger(vault)  # noqa: SLF001
    if ledger is None:
        return "ledger_unreadable", {}
    try:
        new = recleaned(ledger, batch, by, at)
        new_raw = L.dump_ledger(new)
        L.parse_ledger(new_raw)
    except (ValueError, L.LedgerInvalid) as exc:
        return "ledger_changed" if "ledger_changed" in str(exc) else "ledger_invalid", {}
    try:
        for p in batch:
            A._put(vault, lib.copy_key(vault.slug, p.new_sha), p.clean, "application/octet-stream")  # noqa: SLF001
        if current is not None:
            A._put(vault, lib.previous_ledger_key(vault.slug), current, "application/json")  # noqa: SLF001
        A._put(vault, lib.ledger_key(vault.slug), new_raw, "application/json")  # noqa: SLF001
    except Exception:  # noqa: BLE001 - any vault fault answers, never raises
        return "vault_write_failed", {}
    if not A._converged(vault, hashlib.sha256(new_raw).hexdigest()):  # noqa: SLF001
        return "not_installed_yet", {"pending": len(batch)}
    return "", verify(vault, batch)


def run(vault: A.Vault, *, by: str, confirm: str | None, at: str, batch: int = BATCH, with_look: bool = False
        ) -> dict[str, Any]:  # fmt: skip
    """The dry run (``confirm`` None) or the batched write; the answer as JSON (counts and codes only)."""
    if not by.strip():
        return {"status": "rejected", "reasons": ["by_missing"]}
    try:
        current, _ledger, planned = plan(vault, with_look)
    except ValueError:
        return {"status": "error", "reasons": ["ledger_unreadable"]}
    out: dict[str, Any] = {**counts(planned), "digest": digest_of(current, planned, by, with_look)}
    todo = [
        p
        for p in planned
        if p.status == "would_clean"
        and not (p.entry.contract != L.EXAMPLE and shown_data.shows_removed(p.clean))
    ]
    if confirm is None:
        return {"status": "dry_run", **out}
    if confirm != out["digest"]:
        return {"status": "rejected", "reasons": ["digest_mismatch"]}
    checked: dict[str, int] = {}
    written = 0
    for i in range(0, len(todo), max(1, batch)):
        part = todo[i : i + max(1, batch)]
        code, got = _write_batch(vault, part, by, at)
        for k, n in got.items():
            checked[k] = checked.get(k, 0) + n
        if code:
            return {
                "status": "stopped",
                "code": code,
                "written": written,
                "checked": checked,
                **out,
            }
        written += len(part)
    bad = sum(n for k, n in checked.items() if k != "verified")
    return {"status": "failed" if bad else "done", "written": written, "checked": checked, **out}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m establish_intake.library_reclean")
    ap.add_argument("--by", required=True, help="who at SMD re-cleans (no client text)")
    ap.add_argument("--batch", type=int, default=BATCH, help="entries per ledger write")
    ap.add_argument(
        "--with-look-changed", action="store_true", help="clean files whose look parts would change"
    )
    ap.add_argument("--confirm", default=None, help="the dry run's digest")
    a = ap.parse_args(argv)
    from establish_intake import library_stock

    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = run(
        library_stock._vault(),  # noqa: SLF001 - the intake's own vault wiring
        by=a.by,
        confirm=a.confirm,
        at=at,
        batch=a.batch,
        with_look=a.with_look_changed,
    )
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0 if out["status"] in ("dry_run", "done") else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "WHY",
    "byte_refusals",
    "counts",
    "look_changed",
    "look_parts",
    "main",
    "plan",
    "recleaned",
    "run",
    "verify",
]
