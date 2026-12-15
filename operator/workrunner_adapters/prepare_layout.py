"""The prepared matter's layout, wall, record, texts and summaries (prepare_matter.py).

Every file of the matter as an index entry from chron_records.lay_out, the privilege wall on saved and printed
emails, the seat's matter record, the text and Word copies under prepared/, and each long file's checked summary.
"""

from __future__ import annotations

import email
import email.policy
import hashlib
import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from records_contract import wall as contract_wall

from packs.law_ca.documents.prepared import page_block
from workrunner_adapters import chron_records as CR
from workrunner_adapters.prepare_reads import (
    asked,
    BRIEF,
    DIGEST,
    INDEX,
    LOCKED,
    OWN,
    Purse,
    RECORD,
    Reader,
    SUMMARY,
    SUMMARY_CHARS,
    SUMMARY_MAX_TOKENS,
    SUMMARY_MIN_CHARS,
    TEXT,
    WORD,
    WORD_FILES,
    _CITE,
    _FIGURE,
    _SAFE,
    _safe,
)

# ---- the layout ------------------------------------------------------------------------------------------


def _kind(path: Path | None, default: str = "pdf") -> str:
    ext = path.suffix.lower() if path else ""
    kinds = {".pdf": "pdf", ".docx": "docx", ".doc": "doc", ".msg": "email", ".eml": "email"}
    return kinds.get(ext, "image" if ext in CR.IMAGES else default)


def _modified(path: Path | None) -> str | None:
    if path is None or not path.exists():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")


def _entry(name: str, file_id: str, path: Path | None, *, kind: str, source: Path | None = None, **over: Any) -> dict[str, Any]:  # fmt: skip
    sha = over.pop("sha256", None) or (CR.sha256_of(path) if path is not None and path.is_file() else None)
    return {"name": name, "file_id": file_id, "sha256": sha, "pages": 0, "modified": _modified(source or path),
            "kind": kind, "read": [], "no_text": [], "not_read": None, "text": None, "summary": None,
            "_path": str(path) if path else None, "_pages": {}, **over}  # fmt: skip


def _laid(records: Path, manifest: dict[str, Any], sources: dict[str, Path]) -> list[dict[str, Any]]:
    """The manifest's records and Word files as index entries, each page's text where it has a layer."""
    where = json.loads((records / CR.INDEX).read_text(encoding="utf-8"))
    out = []
    for f in manifest["files"]:
        path = Path(where[f["file_id"] or f["file"]])
        source = sources.get(str(f.get("parent_file_id") or f["file_id"]))
        e = _entry(f["file"], f["file_id"], path, kind=_kind(path), source=source, pages=int(f["page_count"]),
                   sha256=f.get("sha256"), _parent=f.get("parent_file_id"))  # fmt: skip
        for p in f["pages"]:
            if p.get("text"):
                e["_pages"][int(p["page"])] = (records / p["text"]).read_text(encoding="utf-8")
        out.append(e)
    for d in manifest["documents"]:
        path = sources.get(d["file_id"] or d["file"])
        out.append(_entry(d["file"], d["file_id"], path, kind="docx", pages=1,
                          _pages={1: (records / d["text"]).read_text(encoding="utf-8")}))  # fmt: skip
    return out


def lay_out(matter_dir: Path, records: Path, tools: CR.PdfTools, own_records: bool) -> list[dict[str, Any]]:
    """Every file of the matter as an index entry (``_pages``: the text read so far, ``_path``: its bytes)."""
    CR.lay_out(matter_dir, records, tools)
    manifest = json.loads((records / CR.MANIFEST).read_text(encoding="utf-8"))
    sources = {CR.split_id(p.name)[0] or CR.split_id(p.name)[1]: p for p in matter_dir.iterdir() if p.is_file()}
    entries = _laid(records, manifest, sources)
    unread = {u["file_id"] for u in manifest["not_read"]}
    own = manifest["own_delivery"]
    if own and own_records:  # a file named like an exhibit is a chronology's own delivery, but a draft's record
        lay = CR._Layout(records / OWN, tools)
        for o in own:
            path = sources[o["file_id"] or o["file"]]
            (lay.word if path.suffix.lower() in (CR.WORD, *CR.OLD_WORD) else lay.record)(path, o["file"], o["file_id"])
        (records / OWN / CR.INDEX).write_text(json.dumps(lay.index), encoding="utf-8")
        entries += _laid(records / OWN, lay.manifest(), sources)
        manifest["not_read"] += lay.unread
    else:
        entries += [_entry(o["file"], o["file_id"], sources.get(o["file_id"]), kind="pdf", not_read="own_delivery") for o in own]  # fmt: skip
    for fid, path in sources.items():
        if path.suffix.lower() in CR.EMAILS and fid not in unread:
            entries.append(_email(path, fid))
    for u in manifest["not_read"]:
        path = sources.get(u["file_id"] or u["file"])
        entries.append(_entry(u["file"], u["file_id"], path, kind=_kind(path, "other"), not_read=_why(path, u["why"])))
    entries += _subfolder_and_attached_word(matter_dir, records)
    by_id = {e["file_id"]: e for e in entries}
    for d in manifest["duplicates"]:
        first = by_id.get(d["duplicate_of"]) or {}
        entries.append({**first, "name": d["file"], "file_id": d["file_id"], "duplicate_of": first.get("name")})
    return entries


def _read_word(path: Path) -> str | None:
    try:
        from jobs.matter.word import record_docx_text  # pyright: ignore[reportMissingImports] - the jobs runner

        return record_docx_text(path) if path.suffix.lower() == CR.WORD else None
    except Exception:  # noqa: BLE001 - a Word file no reader opens is still copied, its text not read
        return None


def _word_entry(name: str, file_id: str, path: Path, source: Path) -> dict[str, Any]:
    text = _read_word(path)
    return _entry(name, file_id, path, kind=_kind(path), source=source, pages=1 if text else 0,
                  _pages={1: text} if text else {}, not_read=None if text else CR.WORD_NOT_READ,
                  _parent=file_id.partition("#")[0] if "#" in file_id else None)  # fmt: skip


def _subfolder_and_attached_word(matter_dir: Path, records: Path) -> list[dict[str, Any]]:
    """The Word files lay_out does not walk: any in a subfolder, and each attached to a saved email (its bytes
    written beside the records, outside the row)."""
    out = []
    for path in sorted(p for p in matter_dir.rglob("*") if p.is_file() and p.parent != matter_dir):
        if path.suffix.lower() in WORD_FILES:
            fid, name = CR.split_id(path.name)
            out.append(_word_entry(name, fid or str(path.relative_to(matter_dir)), path, path))
    for mail in sorted(p for p in matter_dir.iterdir() if p.is_file() and p.suffix.lower() in CR.EMAILS):
        fid, name = CR.split_id(mail.name)
        try:
            attached = CR.email_attachments(mail)
        except Exception:  # noqa: BLE001 - an email no reader opens is listed unread already
            continue
        for k, (att, data, _error) in enumerate(attached, start=1):
            if data is None or Path(att).suffix.lower() not in WORD_FILES:
                continue
            laid = records / ".word" / f"{_SAFE.sub('_', fid)}-{k}{Path(att).suffix.lower()}"
            laid.parent.mkdir(parents=True, exist_ok=True)
            laid.write_bytes(data)
            out.append(_word_entry(f"{Path(name).stem} - {Path(att).name}", f"{fid}#{k}", laid, mail))
    return out


def _email(path: Path, file_id: str) -> dict[str, Any]:
    """A saved email's own words as one page (its attachments are files of their own)."""
    from workrunner_adapters import doc_pages

    name = CR.split_id(path.name)[1]
    try:
        text = doc_pages.email_text(path)
    except Exception:  # noqa: BLE001 - an email no reader opens is listed unread
        return _entry(name, file_id, path, kind="email", not_read=CR.EMAIL_UNREADABLE)
    return _entry(name, file_id, path, kind="email", pages=1, _pages={1: text})


def _why(path: Path | None, why: str) -> str:
    """lay_out's code, or ``pdf_locked`` for a PDF that opens only with a password."""
    if why != CR.UNREADABLE_PDF or path is None:
        return why
    try:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs import unopened  # pyright: ignore[reportMissingImports] - the jobs runner

        with pymupdf.open(str(path)) as doc:
            return LOCKED if unopened.locked(doc) else why
    except Exception:  # noqa: BLE001 - not openable at all: lay_out's own code stands
        return why


# ---- the record and the wall -----------------------------------------------------------------------------


def read_record(seat: Any, matter: str, work: Path) -> dict[str, Any]:
    """The seat's matter record and the firm's privilege settings (seat_matter_record.py), and the matter's
    parties (seat_order ``matter_parties``). A seat that answered without them (an image before the op) gives
    every field null and no privilege settings, so every saved email is walled; one that could not be reached
    raises Unreachable, and nothing is written."""
    from workrunner_adapters.seat_matter_record import FIELDS

    def ask(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if seat is None:
            return {}
        got = asked(seat, op, args, op)
        return got if got.get("ok") else {}

    got = ask("matter_record", {"matter_id": matter})
    work.mkdir(parents=True, exist_ok=True)
    parties = []
    if ask("matter_parties", {"matter_id": matter, "dest": str(work / "parties.json")}):
        parties = json.loads((work / "parties.json").read_text(encoding="utf-8")).get("parties") or []
    record = {k: (got.get("record") or {}).get(k) for k in FIELDS}
    return {"matter": matter, "read": bool(got), **record, "parties": parties, "_privilege": got.get("privilege"),
            "_errors": [str(x) for x in got.get("errors") or []]}  # fmt: skip


def _parties(path: Path) -> tuple[str, list[str]] | None:
    """(sender, recipients) of a saved email by address, the demand lane's reader for a .msg; None unreadable."""
    try:
        if path.suffix.lower() == ".msg":
            from jobs.demand.pull import _open_msg  # pyright: ignore[reportMissingImports] - the jobs runner

            msg = _open_msg(path)
            return None if msg is None else (str(msg["sender"]), list(msg["recipients"]))
        m = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        rcpt = [a for h in ("To", "Cc", "Bcc") for a in contract_wall.addresses(m.get(h))]
        return (next(iter(contract_wall.addresses(m.get("From"))), ""), rcpt)
    except Exception:  # noqa: BLE001 - an email no reader opens cannot be placed: it is walled
        return None


#: The matter record's read errors that leave its client set unknown (jobs/demand/facts.py ``_safe`` names).
CLIENT_READS = ("client contact", "matter", "the seat backend has no connector client")


def wall_inputs(record: dict[str, Any]) -> dict[str, Any]:
    """What the wall weighs, as kept on the matter side for the worker's own reads (``wall.json``): the firm's
    privilege settings (None: not read, so every saved email is walled and every page shaped like a printed
    email), the client's addresses, and whether the client set is known at all."""
    unknown = any(str(e).split(":", 1)[0].strip() in CLIENT_READS for e in record.get("_errors") or [])
    return {"privilege": record.get("_privilege") or None, "client": sorted(record.get("client_emails") or []),
            "client_unknown": unknown or not record.get("read")}  # fmt: skip


def page_walled(text: str, inputs: dict[str, Any]) -> bool:
    """Whether a page's text is a printed email the wall holds out. With no privilege settings the shape
    alone walls it (contract_wall ``printed_email_wall``'s four header lines and an address)."""
    head, privilege = text[:3000], inputs.get("privilege")
    shaped = all(re.search(rf"(?im)^\s*{f}\s*:", head) for f in ("from", "sent", "to", "subject"))
    if not shaped or "@" not in contract_wall.header_line(head, "from") + contract_wall.header_line(head, "to"):
        return False
    if not privilege or inputs.get("client_unknown"):
        return True
    firm, consumer = tuple(privilege["firm_domains"]), tuple(privilege["consumer_domains"])
    return bool(contract_wall.printed_email_wall(head, firm, consumer, set(inputs.get("client") or [])))


def wall(entries: list[dict[str, Any]], record: dict[str, Any]) -> None:
    """Each saved email the wall holds out, its attachments with it, and each printed email: ``walled``. With
    no privilege settings, or no known client set, every saved email is walled."""
    inputs = wall_inputs(record)
    privilege, client = inputs["privilege"], set(inputs["client"])
    firm = tuple(privilege["firm_domains"]) if privilege else ()
    consumer = tuple(privilege["consumer_domains"]) if privilege else ()
    held: set[str] = set()
    for e in entries:
        if e["kind"] == "email" and e.get("_path") and not e.get("duplicate_of"):
            who = _parties(Path(e["_path"])) if privilege and not inputs["client_unknown"] else None
            if who is None or contract_wall.wall_reason(who[0], who[1], firm, client, consumer):
                held.add(e["file_id"])
    for e in entries:
        text = "\n".join(e["_pages"][n] for n in sorted(e["_pages"]))
        printed = e["kind"] != "email" and page_walled(text, inputs)
        if e["file_id"] in held or e.get("_parent") in held or printed:
            e.update(walled=True, _pages={})


# ---- writing it out --------------------------------------------------------------------------------------


def write_texts(out: Path, entries: list[dict[str, Any]]) -> None:
    """text/<file>.txt for each entry with a page read, word/<file> for each Word file, and the page lists."""
    (out / TEXT).mkdir(parents=True, exist_ok=True)
    (out / WORD).mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    words: set[str] = set()
    for e in entries:
        if e.get("duplicate_of"):
            continue
        if e.get("walled"):
            e.update(read=[], no_text=[], text=None, summary=None)
            continue
        if e["_path"] and Path(e["_path"]).suffix.lower() in WORD_FILES and not e.get("word"):
            e["word"] = f"{WORD}/{_safe(e['name'], words)}"
            shutil.copyfile(e["_path"], out / e["word"])
        if e["not_read"]:
            continue
        e["read"] = sorted(e["_pages"])
        e["no_text"] = [n for n in range(1, e["pages"] + 1) if n not in e["_pages"]]
        if e["_pages"]:
            e["text"] = e.get("text") or f"{TEXT}/{_safe(e['name'], taken)}.txt"
            body = "".join(page_block(e["name"], n, e["_pages"][n]) for n in e["read"])
            (out / e["text"]).write_text(body, encoding="utf-8")
    originals = {e["name"]: e for e in entries if not e.get("duplicate_of")}
    for e in entries:
        if e.get("duplicate_of"):
            first = originals.get(e["duplicate_of"]) or {}
            e.update(
                {
                    k: first.get(k)
                    for k in ("read", "no_text", "text", "summary", "pages", "walled", "word")
                    if k in first
                }
            )


def firm_timezone(customer_yaml: Path | None) -> str | None:
    """The firm's clock, ``business_hours.timezone`` in its customer.yaml; None when not authored, unreadable or
    not a zone (never a guessed one)."""
    from zoneinfo import ZoneInfo

    from jobs import seat_config  # pyright: ignore[reportMissingImports] - the jobs runner

    try:
        doc = seat_config.load(customer_yaml, encoding="utf-8", on_missing="none") if customer_yaml else None
        hours = doc.get("business_hours") if isinstance(doc, dict) else None
        name = hours.get("timezone") if isinstance(hours, dict) else None
        return str(ZoneInfo(name.strip())) if isinstance(name, str) and name.strip() else None
    except Exception:  # noqa: BLE001 - no readable zone: the index says null
        return None


def seat_customer_yaml(seat: Any) -> Path | None:
    """The seat's authored config in the checkout it is reached from (the file its config is applied from)."""
    repo, slug = getattr(seat, "repo", None), getattr(seat, "slug", None)
    return Path(repo) / "operator" / "customers" / str(slug) / "customer.yaml" if repo is not None and slug else None


def write_index(out: Path, matter: str, entries: list[dict[str, Any]], record: dict[str, Any]) -> None:
    """index.json (with ``timezone``: the firm's clock, record ``_timezone``, for dating what was written) and
    record.json."""
    files = [{k: v for k, v in e.items() if not k.startswith("_")} for e in entries]
    pages_read = {e["sha256"]: len(e["read"]) for e in entries if e["sha256"] and not e.get("duplicate_of")}
    body = json.dumps({"matter": matter, "timezone": record.get("_timezone"), "files": files, "pages_read": pages_read}, indent=1)  # fmt: skip
    (out / INDEX).write_text(body, encoding="utf-8")
    shown = {k: v for k, v in record.items() if not k.startswith("_")}
    (out / RECORD).write_text(json.dumps(shown, indent=1), encoding="utf-8")


# ---- the summaries ---------------------------------------------------------------------------------------


def _chunks(text: str) -> list[str]:
    """A file's text in pieces of at most SUMMARY_CHARS, cut at a page head."""
    out, held = [], ""
    for p in re.split(r"(?m)^(?==== .+ \| page \d+ ===$)", text):
        if held and len(held) + len(p) > SUMMARY_CHARS:
            out.append(held)
            held = ""
        held += p
    return [*out, held] if held else out


def checked(text: str, entry: dict[str, Any]) -> str:
    """Only the summary lines that cite one of this file's pages read, and whose every number and date is on
    that page (documents/cited.py ``holds``, the claim check's own rule)."""
    from packs.law_ca.documents.cited import holds

    kept = []
    for line in text.splitlines():
        m = _CITE.search(line)
        page = entry["_pages"].get(int(m["page"])) if m and m["file"].strip() == entry["name"].strip() else None
        if page is not None and all(holds(v, page) for v in _FIGURE.findall(line[: m.start()])):  # type: ignore[union-attr]
            kept.append(line.rstrip())
    return "\n".join(kept) + ("\n" if kept else "")


def _summary_cost(purse: Purse, model: str, brief: str, pieces: list[str]) -> float:
    return purse.project(model, chars=sum(map(len, pieces)) + len(brief) * len(pieces), images=0, items=len(pieces),
                         max_tokens=SUMMARY_MAX_TOKENS, batch=True)  # fmt: skip


def summarize(reader: Reader, out: Path, cache: Path, entries: list[dict[str, Any]], model: str, window: float) -> bool:  # fmt: skip
    """summary/<file>.md for each long file: from the cache, else one batched call per piece while the ceiling
    holds. True when a batch is still processing."""
    from jobs.limits import LimitHold  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.llm import Item  # pyright: ignore[reportMissingImports] - the jobs runner

    brief = BRIEF.read_text(encoding="utf-8")
    key = hashlib.sha256(f"{brief}\n{model}".encode()).hexdigest()[:12]
    (out / SUMMARY).mkdir(parents=True, exist_ok=True)
    (cache / SUMMARY).mkdir(parents=True, exist_ok=True)
    todo: dict[str, tuple[dict[str, Any], Path, list[str]]] = {}
    planned = 0.0
    for e in entries:
        if not e.get("text") or e.get("duplicate_of") or e.get("walled"):
            continue
        text = (out / e["text"]).read_text(encoding="utf-8")
        if len(text) < SUMMARY_MIN_CHARS:
            continue
        part = "-" + hashlib.sha256(json.dumps(e["read"]).encode()).hexdigest()[:8] if e["no_text"] else ""
        kept = cache / SUMMARY / f"{e['sha256']}-{key}{part}.md"
        if kept.is_file():
            e["summary"] = _place(out, e, kept)
            continue
        pieces = _chunks(text)
        cost = _summary_cost(reader.purse, model, brief, pieces)
        if reader.purse.fits(planned + cost):
            todo[e["sha256"]], planned = (e, kept, pieces), planned + cost
    if not todo:
        return False
    answers: dict[str, str] = {}
    items = [Item(f"s{sha[:20]}-{i}", [{"role": "user", "content": [{"type": "text", "text": f"File: {e['name']}\n\n{p}"}]}])
             for sha, (e, _k, pieces) in todo.items() for i, p in enumerate(pieces)]  # fmt: skip
    reader.purse.shapes[DIGEST] = (model, 0, SUMMARY_MAX_TOKENS, len(brief) + SUMMARY_CHARS)

    def on_result(item: Any, result: Any, error: str | None) -> None:
        if item.custom_id in reader.answered:
            return
        reader.answered.add(item.custom_id)
        reader.purse.settle(DIGEST)  # its cost is the ledger's row (Purse.spent)
        if result is not None and error is None:
            if result.stop_reason in ("end_turn", "stop_sequence"):
                answers[item.custom_id] = result.text

    try:
        summary = reader.door(window, batched=True).batch_call(
            DIGEST, items, on_result, model=model, system=brief, max_tokens=SUMMARY_MAX_TOKENS, batch_dir=reader.batch_dir)  # fmt: skip
    except LimitHold:
        return False
    if not summary.timed_out:
        reader.collected(DIGEST)
    for sha, (e, kept, pieces) in todo.items():
        got = [answers.get(f"s{sha[:20]}-{i}") for i in range(len(pieces))]
        text = checked("\n".join(g for g in got if g), e) if all(g is not None for g in got) else ""
        if text.strip():
            kept.write_text(text, encoding="utf-8")
            e["summary"] = _place(out, e, kept)
    return bool(summary.timed_out)


def _place(out: Path, entry: dict[str, Any], kept: Path) -> str | None:
    """The kept summary (keyed on the file's bytes) placed for this entry: each cite named as this entry is
    named, then checked against this entry's pages again; None when no line holds."""
    lines = []
    for line in kept.read_text(encoding="utf-8").splitlines():
        m = _CITE.search(line)
        lines.append(f"{line[: m.start()]}({entry['name']}, page {m['page']})" if m else line)
    text = checked("\n".join(lines), entry)
    if not text.strip():
        return None
    rel = f"{SUMMARY}/{Path(str(entry['text'])).stem}.md"
    (out / rel).write_text(text, encoding="utf-8")
    return rel
