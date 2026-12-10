"""A kept case holds its request and documents beside its miss.json, in piece 0's scorer's layout.

    python -m workrunner_adapters.case_keep one <lane> <job> [--cases ~/cases]   (ops-case-save, on a save)
    python -m workrunner_adapters.case_keep all [--cases ~/cases]                (the back-fill)

Runs ON THE FIRM'S WORKSPACE ONLY (Law 15): it reads the firm's seat with the workspace's own seat token
(``OPS_SEAT_APP`` and its token) through the work runner's seat calls (seat_calls ``RealSeat``), and the
client's words and documents go into ``~/cases/<lane>/<job>/`` on the workspace's own volume and nowhere
else (never ``~/work``, which the nightly tidy slims). Without a seat of its own it refuses (exit 2), so it
never runs on smd-ops or a laptop.

WHY (2026-12-10). ops-triage saves a miss with its codes alone (``ops-triage`` ``save``), so the 62 kept
cases were miss.json and nothing else, and piece 0's scorer (handover_score.py) had nothing to run on.

What a case gets, from the job's own record on the seat (seat_cases ``case_job``) and the matter:

* ``request.txt``: the firm's request, the envelope's ``request_text``;
* ``prior.docx``: for a revision, the delivered document the job read (its ``filed.docx``);
* ``wrong-1.docx``: the Word file the job made (its upload manifest's row), the result that missed;
* ``final.docx``: the document as the firm has it now, by the file id the revision named or the job filed
  (seat_calls ``pull_files``), only once it differs from both the prior and the job's result: until then
  there is no firm final yet;
* ``label-wrong-1.json``, written by CODE from the evidence (the coordinator, 2026-12-10): a case exists
  because the firm corrected or replaced what was filed, so the job's filed result is the wrong one. The
  label is ``firm_correction`` with the firm's own words when a later job revises the same file (its request
  text), else ``replaced_by_firm_final`` with both sha256s; with neither yet it waits
  (``label_waits_on_final``). A person checks the score; nobody writes a label. One already there is kept.

A job of several documents (a set of units) is a case per unit, ``units/<file id>/``, each document keyed
by the file id it was filed as (or, for a revision, the delivered file of its name), with the prior read in
its own unit folder.

THE IDS ARE THE RECORD; THE COPIES ARE A CACHE (the seat session, 2026-12-10). ``refs.json`` records what
each document was read from: the job (lane and id, on the seat), the matter id, the request's message id,
and for the final its file id, version id and sha256; every piece's sha256. A document missing from the
folder (a tidy, a lost volume) is read again by those ids, here and by the scorer before it scores, and
must be the same bytes: one that has changed since is pending ``final_moved`` or ``document_moved``, never
swapped in, so a cleanup can never break a case or quietly change its answer key.

What cannot be kept yet is recorded in ``pending.json``, ``{"pending": {<piece>: <code>}}``, codes only; the
scorer counts such a case ``pending`` (by code), never failed. Keeping again is idempotent: a piece already
kept is never fetched again, the seat is asked only for what is missing, and ``pending.json`` is written
again from what the case holds. One line of counts, never a name, an id or a word of a request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from base64 import b64decode
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_cases import CASE_LANES

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
CASES = Path.home() / "cases"


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _miss(case: Path) -> tuple[str, str]:
    try:
        doc = json.loads((case / "miss.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    doc = doc if isinstance(doc, dict) else {}
    return str(doc.get("lane") or case.parent.name), str(doc.get("job") or case.name)


def _wrongs(case: Path) -> list[Path]:
    return sorted(case.glob("wrong*.docx"))


def _documents_kept(case: Path) -> bool:
    """Every document the case needs is in its folder (a prior only where its ids record one), labelled."""
    need = ["request.txt", "final.docx", *(["prior.docx"] if "prior" in _refs(case) else [])]
    wrongs = _wrongs(case)
    labelled = all((case / f"label-{w.stem}.json").is_file() for w in wrongs)
    return all((case / n).is_file() for n in need) and bool(wrongs) and labelled


def _final_ids(envelope: dict[str, Any], filed_ids: list[dict[str, Any]]) -> list[str]:
    """The file ids whose current bytes are the firm's final: the revision's delivered files, else the
    files the job filed."""
    revise = envelope.get("revise")
    if isinstance(revise, dict) and revise:
        return sorted(_delivered(revise))
    return sorted({str(r.get("file_id")) for r in filed_ids if isinstance(r, dict) and r.get("file_id")})


def _delivered(revise: Any) -> dict[str, str]:
    """A revision's delivered files, file id -> name (seat_revise ``delivered_of``)."""
    if not isinstance(revise, dict) or not revise:
        return {}
    from workrunner_adapters.seat_revise import delivered_of

    return delivered_of(revise)


def _refs(case: Path) -> dict[str, Any]:
    try:
        got = json.loads((case / "refs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _put(case: Path, refs: dict[str, Any], piece: str, name: str, data: bytes, source: dict[str, str]) -> str:
    """``name`` written from ``data`` and its source recorded, or "document_moved" when the ids record a
    different document (the record is never swapped for whatever the source holds now)."""
    sha = _sha(data)
    known = (refs.get(piece) or {}).get("sha256")
    if known and known != sha:
        return "document_moved"
    _write(case / name, data)
    refs[piece] = {**source, "sha256": sha}
    return ""


def _final(case: Path, seat: SeatCall, refs: dict[str, Any], ids: list[str]) -> str:
    """``final.docx`` read by file id from the matter, or the code it is pending on ("" when kept). Once
    recorded, the final is that file at those bytes: a later edit is ``final_moved``, never taken."""
    known = refs.get("final") or {}
    ids = [str(known["file_id"])] if known.get("file_id") else ids
    matter = str(refs.get("matter_id") or "")
    if len(ids) != 1 or not matter:
        return "no_firm_final" if not ids else "several_documents"
    fetch = case / ".fetch"
    shutil.rmtree(fetch, ignore_errors=True)
    fetch.mkdir()
    try:
        got = seat("pull_files", {"matter_id": matter, "files": {ids[0]: "current.docx"}, "dest": str(fetch)})
        current = fetch / "current.docx"
        if not got.get("ok") or not current.is_file():
            return "final_not_read"
        data = current.read_bytes()
        if known.get("sha256"):
            if _sha(data) != known["sha256"]:
                return "final_moved"
            _write(case / "final.docx", data)
            return ""
        others = {(refs.get(k) or {}).get("sha256") for k in ("prior", "wrong-1")}
        others |= {_sha(p.read_bytes()) for p in (case / "prior.docx", *_wrongs(case)) if p.is_file()}
        if _sha(data) in others:
            return "no_firm_final"  # the matter still holds the prior or the job's own result
        meta = seat("read_sha", {"matter_id": matter, "file_id": ids[0]})
        if not meta.get("ok") or meta.get("sha256") != _sha(data):
            return "final_not_read"  # the file changed between the two reads: read it again next time
        return _put(
            case, refs, "final", "final.docx", data, {"file_id": ids[0], "version": str(meta.get("version") or "")}
        )
    finally:
        shutil.rmtree(fetch, ignore_errors=True)


@dataclass(frozen=True)
class Unit:
    """One document of a job: its folder's key ("" for a job of one document), what it was made from and
    made as, and the file ids whose current bytes are the firm's final of it."""

    key: str
    prior: bytes | None
    made: bytes | None
    final_ids: tuple[str, ...]


def _rows(got: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [r for r in got.get(key) or [] if isinstance(r, dict) and r.get("data")]


def units_of(got: dict[str, Any], env: dict[str, Any]) -> list[Unit]:
    """The job's documents, one unit each. A job of one document is one unit, kept in the case's own
    folder; a set of several is a unit per document, keyed by the file id it was filed as (or, for a
    revision, the delivered file of its name), each beside the prior read in its own unit folder."""
    filed, made, ids = _rows(got, "filed"), _rows(got, "made"), list(got.get("filed_ids") or [])
    bytes_of = lambda r: b64decode(r["data"])  # noqa: E731 - one decode, named where it is read
    if len(made) <= 1 and len(filed) <= 1:
        one = Unit("", bytes_of(filed[0]) if filed else None, bytes_of(made[0]) if made else None, ())
        return [Unit("", one.prior, one.made, tuple(_final_ids(env, ids)))]
    delivered = {name: fid for fid, name in _delivered(env.get("revise")).items()}
    out = []
    for n, m in enumerate(made, start=1):
        data = bytes_of(m)
        fid = next((str(r["file_id"]) for r in ids if isinstance(r, dict) and r.get("file_id") and
                    (r.get("sha256") == _sha(data) or r.get("name") == m["name"])), "")  # fmt: skip
        fid = fid or delivered.get(str(m["name"]), "")
        homes = [f for f in filed if str(m.get("dir") or "").startswith(str(f.get("dir") or "\0"))]
        prior = bytes_of(max(homes, key=lambda f: len(str(f.get("dir") or "")))) if homes else None
        out.append(Unit(fid or f"unit-{n}", prior, data, (fid,) if fid else ()))
    return out


def _correction(got: dict[str, Any], unit: Unit) -> str:
    """The firm's correction of this document in its own words: the earliest later job that revises one of
    its files (seat_cases ``corrections``), or "" when there is none."""
    mine = set(unit.final_ids)
    fixes = [c for c in got.get("corrections") or [] if isinstance(c, dict) and mine & set(_delivered(c.get("revise")))]
    fixes.sort(key=lambda c: float(c.get("at") or 0))
    return " ".join(str(fixes[0].get("request_text") or "").split()) if fixes else ""


def _label(folder: Path, words: str) -> str:
    """``label-wrong-1.json`` written by code from the evidence, or the code it waits on ("" when there).

    A case exists because the firm corrected or replaced what was filed, so the job's own result is the
    wrong one: its label names the firm's correction in its own words when there is one, else that the
    firm's final replaced it, with both documents' sha256. A label already there is never rewritten."""
    wrong, label = folder / "wrong-1.docx", folder / "label-wrong-1.json"
    if label.is_file() or not wrong.is_file():
        return ""
    doc: dict[str, str]
    if words:
        doc = {"code": "firm_correction", "words": words, "wrong_sha256": _sha(wrong.read_bytes())}
    elif (folder / "final.docx").is_file():
        doc = {"code": "replaced_by_firm_final", "wrong_sha256": _sha(wrong.read_bytes()),
               "final_sha256": _sha((folder / "final.docx").read_bytes())}  # fmt: skip
    else:
        return "label_waits_on_final"
    _write(label, json.dumps(doc, sort_keys=True).encode())
    return ""


def _keep_unit(folder: Path, seat: SeatCall, got: dict[str, Any], env: dict[str, Any], unit: Unit) -> dict[str, str]:
    """One document's case in ``folder``: every missing piece kept, read by the ids it records."""
    folder.mkdir(parents=True, exist_ok=True)
    refs = _refs(folder)
    refs.update({k: v for k, v in got.get("ids", {}).items() if k not in refs})
    seat_job = {"from": "seat_job"}
    pending: dict[str, str] = {}
    if not (folder / "request.txt").is_file():
        text = str(env.get("request_text") or "").strip()
        why = _put(folder, refs, "request", "request.txt", text.encode("utf-8"), seat_job) if text else ""
        if why or not text:
            pending["request"] = why or "request_text_missing"
    if env.get("revise") and not (folder / "prior.docx").is_file():
        why = _put(folder, refs, "prior", "prior.docx", unit.prior, seat_job) if unit.prior else "no_prior"
        if why:
            pending["prior"] = why
    if not _wrongs(folder):
        why = _put(folder, refs, "wrong-1", "wrong-1.docx", unit.made, seat_job) if unit.made else ""
        if why or not unit.made:
            pending["wrong-1" if why else "wrong"] = why or "no_job_result"
    if not (folder / "final.docx").is_file():
        why = _final(folder, seat, refs, list(unit.final_ids))
        if why:
            pending["final"] = why
    why = _label(folder, _correction(got, unit))
    if why:
        pending["label-wrong-1"] = why
    _write(folder / "refs.json", json.dumps(refs, indent=1, sort_keys=True).encode())
    return pending


def _record(folder: Path, pending: dict[str, str]) -> None:
    if pending:
        _write(folder / "pending.json", json.dumps({"pending": pending}, sort_keys=True).encode())
    else:
        (folder / "pending.json").unlink(missing_ok=True)


def _folders(case: Path) -> list[Path]:
    """The case's document folders: its own, or one per unit (``units/<file id>/``)."""
    keys = _refs(case).get("units")
    return [case / "units" / str(k) for k in keys] if isinstance(keys, list) and keys else [case]


def keep(case: Path, seat: SeatCall) -> dict[str, str]:
    """Keep what the case can hold now; returns what it is still pending on (each folder's pending.json
    holds its own), prefixed by the unit's key for a case of several documents."""
    lane, job = _miss(case)
    if lane not in CASE_LANES:
        _record(case, {"case": "lane_not_kept"})
        return {"case": "lane_not_kept"}
    folders = _folders(case)
    if all(_documents_kept(f) for f in folders):
        for f in folders:
            _record(f, {})
        return {}
    got = seat("case_job", {"lane": lane, "job": job})
    if not got.get("ok"):
        _record(case, {"case": str(got.get("error") or "seat_unread")})
        return {"case": str(got.get("error") or "seat_unread")}
    raw = got.get("envelope")
    env: dict[str, Any] = raw if isinstance(raw, dict) else {}
    got["ids"] = {"lane": lane, "job": job, "matter_id": str(env.get("matter_id") or ""),
                  "request_ref": str(env.get("message_ref") or "")}  # fmt: skip
    units = units_of(got, env)
    out: dict[str, str] = {}
    if units[0].key:  # several documents: a case per unit, keyed by its file id
        top = {**_refs(case), **got["ids"], "units": [u.key for u in units]}
        _write(case / "refs.json", json.dumps(top, indent=1, sort_keys=True).encode())
        _record(case, {})
        for u in units:
            pending = _keep_unit(case / "units" / u.key, seat, got, env, u)
            _record(case / "units" / u.key, pending)
            out.update({f"{u.key}/{k}": v for k, v in pending.items()})
        return out
    pending = _keep_unit(case, seat, got, env, units[0])
    _record(case, pending)
    return pending


def back_fill(cases: Path, seat: SeatCall) -> Counter[str]:
    """Every kept case under ``cases`` (``<lane>/<job>/miss.json``), kept; counts only."""
    counts: Counter[str] = Counter()
    for miss in sorted(cases.glob("*/*/miss.json")):
        counts["cases"] += 1
        try:
            pending = keep(miss.parent, seat)
        except Exception:  # noqa: BLE001 - one case that cannot be kept never stops the others; it is counted
            counts["errors"] += 1
            continue
        counts["pending" if pending else "complete"] += 1
        for code in sorted(set(pending.values())):
            counts[f"pending_{code}"] += 1
    return counts


def line(c: Counter[str]) -> str:
    head = ("cases", "complete", "pending", "errors")
    rest = sorted(k for k in c if k.startswith("pending_"))
    return "CASE_KEEP " + " ".join(f"{k}={c[k]}" for k in (*head, *rest))


def workspace_seat() -> SeatCall | None:
    """The workspace's own seat, or None when this is not a workspace: no seat app of its own (smd-ops and a
    laptop have none; ops-case-keep exports the workspace's seat token beside it)."""
    app = os.environ.get("OPS_SEAT_APP", "")
    if not app.startswith("hermes-"):
        return None
    from workrunner_adapters.seat_calls import RealSeat

    return RealSeat(app, Path(__file__).resolve().parents[2], log=lambda _line: None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.case_keep")
    ap.add_argument("what", choices=("one", "all"))
    ap.add_argument("lane", nargs="?")
    ap.add_argument("job", nargs="?")
    ap.add_argument("--cases", default=str(CASES))
    a = ap.parse_args(argv)
    seat = workspace_seat()
    if seat is None:
        print("CASE_KEEP REFUSED not_a_workspace")
        return 2
    cases = Path(a.cases)
    if a.what == "one":
        case = cases / str(a.lane) / str(a.job)
        if not (a.lane and a.job and (case / "miss.json").is_file()):
            print("CASE_KEEP REFUSED no_case")
            return 2
        pending = keep(case, seat)
        print(line(Counter({"cases": 1, "pending" if pending else "complete": 1,
                            **{f"pending_{c}": 1 for c in set(pending.values())}})))  # fmt: skip
        return 0
    print(line(back_fill(cases, seat)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
