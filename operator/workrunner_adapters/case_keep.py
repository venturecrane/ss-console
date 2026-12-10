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
* ``label-<wrong>.json`` is NEVER written here: what a wrong result was wrong about is read by a person first
  (the hand-over design, section 7), so it stays pending ``label_not_read`` until it is.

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
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_cases import CASE_LANES

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
CASES = Path.home() / "cases"
LABEL_NOT_READ = "label_not_read"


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
    """Every document the case needs is in its folder (a prior only where its ids record one)."""
    need = ["request.txt", "final.docx", *(["prior.docx"] if "prior" in _refs(case) else [])]
    return all((case / n).is_file() for n in need) and bool(_wrongs(case))


def _labels(case: Path) -> dict[str, str]:
    return {f"label-{w.stem}": LABEL_NOT_READ for w in _wrongs(case) if not (case / f"label-{w.stem}.json").is_file()}


def _final_ids(envelope: dict[str, Any], filed_ids: list[dict[str, Any]]) -> list[str]:
    """The file ids whose current bytes are the firm's final: the revision's delivered files, else the
    files the job filed."""
    revise = envelope.get("revise")
    if isinstance(revise, dict) and revise:
        from workrunner_adapters.seat_revise import delivered_of

        return sorted(delivered_of(revise))
    return sorted({str(r.get("file_id")) for r in filed_ids if isinstance(r, dict) and r.get("file_id")})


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


def _one(rows: list[Any]) -> bytes | None | str:
    """The one document of ``rows`` as bytes, None when there is none, "several" when there are more."""
    docs = [r for r in rows if isinstance(r, dict) and r.get("data")]
    if len(docs) > 1:
        return "several"
    return b64decode(docs[0]["data"]) if docs else None


def _from_seat(case: Path, seat: SeatCall, lane: str, job: str, refs: dict[str, Any]) -> dict[str, str]:
    """Every missing piece read again by the ids the case records (its job on the seat, its files on the
    matter), and the ids recorded for a piece read the first time."""
    got = seat("case_job", {"lane": lane, "job": job})
    if not got.get("ok"):
        return {"case": str(got.get("error") or "seat_unread")}
    raw = got.get("envelope")
    env: dict[str, Any] = raw if isinstance(raw, dict) else {}
    refs.update({"lane": lane, "job": job})
    refs.setdefault("matter_id", str(env.get("matter_id") or ""))
    refs.setdefault("request_ref", str(env.get("message_ref") or ""))
    seat_job = {"from": "seat_job"}
    pending: dict[str, str] = {}
    if not (case / "request.txt").is_file():
        text = str(env.get("request_text") or "").strip()
        why = _put(case, refs, "request", "request.txt", text.encode("utf-8"), seat_job) if text else ""
        if why or not text:
            pending["request"] = why or "request_text_missing"
    prior, made = _one(list(got.get("filed") or [])), _one(list(got.get("made") or []))
    if prior == "several" or made == "several":
        return {**pending, "case": "several_documents"}
    if env.get("revise") and not (case / "prior.docx").is_file():
        why = _put(case, refs, "prior", "prior.docx", prior, seat_job) if isinstance(prior, bytes) else "no_prior"
        if why:
            pending["prior"] = why
    if not _wrongs(case):
        why = _put(case, refs, "wrong-1", "wrong-1.docx", made, seat_job) if isinstance(made, bytes) else ""
        if why or not isinstance(made, bytes):
            pending["wrong-1" if why else "wrong"] = why or "no_job_result"
    if not (case / "final.docx").is_file():
        why = _final(case, seat, refs, _final_ids(env, list(got.get("filed_ids") or [])))
        if why:
            pending["final"] = why
    return pending


def keep(case: Path, seat: SeatCall) -> dict[str, str]:
    """Keep what the case can hold now; returns (and writes to pending.json) what it is still pending on."""
    lane, job = _miss(case)
    if lane not in CASE_LANES:
        pending = {"case": "lane_not_kept"}
    elif _documents_kept(case):
        pending = {}
    else:
        refs = _refs(case)
        pending = _from_seat(case, seat, lane, job, refs)
        if refs:
            _write(case / "refs.json", json.dumps(refs, indent=1, sort_keys=True).encode())
    pending.update(_labels(case))
    if pending:
        _write(case / "pending.json", json.dumps({"pending": pending}, sort_keys=True).encode())
    else:
        (case / "pending.json").unlink(missing_ok=True)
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
