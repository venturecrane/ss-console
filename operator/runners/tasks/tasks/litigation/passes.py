"""The three read stages over every matter, ``read_workers`` matters at once
(``workers.py``; 1 reads them one at a time, the shape before 2026-10-23).

ONE MATTER'S FAILURE DOES NOT FAIL THE TASK (2026-10-08 seat rehearsal: one
read hit its call cap and the whole run failed with four matters unread).
A read that raises is recorded ``unread.json`` on that matter with a coded
reason; the stage moves on; the gates refuse the list while any matter is
unread, so the task HOLDS at the end with every other matter read. A limit
(the task's cap, the month's budget) is not one matter's failure: it stops
the run.

Every artifact a resume trusts is per matter (``m/<id>/readN.json``), so a
resume re-reads only what did not finish.
"""

from __future__ import annotations

from typing import Any

from ..limits import LimitHold
from . import fetch as fetch_mod, gates, manifest, parity, read, update, vocab, workers
from .tools import MatterContext, ReadIncomplete, dump

UNREAD = "unread.json"
#: Settlement-scan hits the audit is asked to resolve, newest first.
MAX_HITS = 20


def unread(r: Any, mid: str) -> dict[str, Any] | None:
    return r._mjson(mid, UNREAD)


def _mark_unread(r: Any, mid: str, stage: str, exc: BaseException) -> None:
    code = "read_incomplete" if isinstance(exc, ReadIncomplete) else f"read_error ({type(exc).__name__})"
    dump(r._mfile(mid, UNREAD), {"stage": stage, "reason": f"{code}: {str(exc)[:300]}"})
    r.log(f"[{stage}] a matter could not be read ({code.split(' ')[0]}); continuing with the others")


def _each(r: Any, stage: str, wants: Any, one: Any) -> None:
    width = int(r.firm.get("read_workers"))
    if width > 1:
        _each_parallel(r, stage, wants, one, width)
        return
    prog = r._reading(stage, audit=(stage == "read3"))
    for m in r._matters():
        mid, p = m["id"], r._plan()[m["id"]]
        if not wants(p):
            continue
        prog.step()
        if r._mfile(mid, f"{stage}.json").is_file() or unread(r, mid):
            continue
        try:
            one(m, mid, p)
        except LimitHold:
            raise
        except Exception as exc:  # noqa: BLE001 - one matter's failure is recorded on that matter; the run goes on
            _mark_unread(r, mid, stage, exc)


def _each_parallel(r: Any, stage: str, wants: Any, one: Any, width: int) -> None:
    """``_each`` with ``width`` matters at once. Every artifact is the matter's
    own file, so the order matters finish in changes nothing downstream (the
    gates, parity and the book read the files, in inventory order)."""
    prog = r._reading(stage, audit=(stage == "read3"))
    plan, todo = r._plan(), []
    for m in r._matters():
        mid, p = m["id"], plan[m["id"]]
        if not wants(p):
            continue
        if r._mfile(mid, f"{stage}.json").is_file() or unread(r, mid):
            prog.step()
            continue
        todo.append((m, mid, p))

    def run_one(m: dict[str, Any], mid: str, p: dict[str, Any]) -> None:
        prog.step()
        try:
            one(m, mid, p)
        except LimitHold:
            raise
        except Exception as exc:  # noqa: BLE001 - one matter's failure is recorded on that matter; the run goes on
            _mark_unread(r, mid, stage, exc)

    workers.in_parallel(r, todo, run_one, width)


def _noted_misses(r: Any, stage: str, missed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The verdicts code could not apply, said in the run's log as well as the
    pass's record: a check that changed nothing must not read as one that agreed."""
    if missed:
        r.log(f"[{stage}] {len(missed)} verdicts could not be applied; see unmatched_verdicts")
    return missed


def read1(r: Any) -> None:
    def one(m: dict[str, Any], mid: str, p: dict[str, Any]) -> None:
        ctx = r._ctx(mid)
        if p.get("mode") == update.MODE:
            prior = manifest.load_prior(r.state, mid) or {}
            enforcing = r.events_enforced
            raw = read.read_raw(
                r.doorway,
                r.firm,
                ctx,
                r._header(m),
                p["read_groups"],
                r._listing(ctx, mid),
                r.today,
                extra="\nCURRENT VALUES (on the list now):\n" + read.for_model(prior, ctx),
                tail=update.TAIL if enforcing else update.TAIL_OBSERVE,
                enforcing=enforcing,
            )
            res = (
                update.overlay(ctx, prior, raw, p["read_groups"], r.today)
                if enforcing
                else read.to_state(ctx, raw, p["read_groups"], r.today)
            )
            merged, log = update.guard(
                prior,
                read.merge(prior, res, p["read_groups"]),
                p["read_groups"],
                p["trigger_files"],
                texts(r, mid),
                today=r.today,
                enforcing=enforcing,
            )
            dump(
                r._mfile(mid, "read1.json"),
                {"groups": p["read_groups"], "result": res, "guarded": merged, "update": log},
            )
            return
        res = read.pass1(
            r.doorway, r.firm, ctx, r._header(m), p["read_groups"], r._listing(ctx, mid), r.today, r.events_enforced
        )
        dump(r._mfile(mid, "read1.json"), {"groups": p["read_groups"], "result": res})

    _each(r, "read1", lambda p: bool(p["read_groups"]), one)


def read2(r: Any) -> None:
    def one(m: dict[str, Any], mid: str, p: dict[str, Any]) -> None:
        r1 = r._mjson(mid, "read1.json")
        ctx = r._ctx(mid)
        if p.get("mode") == update.MODE:
            merged = r1["guarded"]
            changed = r1["update"]["changed"]
            if not changed:  # nothing changed: nothing to check, no call
                dump(r._mfile(mid, "read2.json"), {"result": merged, "overturns": [], "verdicts": []})
                return
            got = read.check_pass(
                r.doorway,
                r.firm,
                ctx,
                "verify",
                r._header(m),
                merged,
                r._listing(ctx, mid),
                r.today,
                update.check_scope(changed),
                groups=p["read_groups"] or None,
                enforcing=r.events_enforced,
            )
            missed: list[dict[str, Any]] = []
            log = read.apply_verdicts(ctx, merged, got["verdicts"], "verify", r.today, missed, r.events_enforced)
            merged, again = reguard(r, mid, p, merged)
            rec = {
                "result": merged,
                "overturns": log,
                "verdicts": got["verdicts"],
                "unmatched_verdicts": _noted_misses(r, "read2", missed),
                "update": again,
            }
            dump(r._mfile(mid, "read2.json"), rec)
            return
        merged = read.merge(manifest.load_prior(r.state, mid), r1["result"], r1["groups"])
        got = read.check_pass(
            r.doorway,
            r.firm,
            ctx,
            "verify",
            r._header(m),
            merged,
            r._listing(ctx, mid),
            r.today,
            "",
            groups=p["read_groups"] or None,
            enforcing=r.events_enforced,
        )
        missed = []
        log = read.apply_verdicts(ctx, merged, got["verdicts"], "verify", r.today, missed, r.events_enforced)
        rec = {
            "result": merged,
            "overturns": log,
            "verdicts": got["verdicts"],
            "unmatched_verdicts": _noted_misses(r, "read2", missed),
        }
        dump(r._mfile(mid, "read2.json"), rec)

    _each(r, "read2", lambda p: bool(p["read_groups"]), one)


def reguard(r: Any, mid: str, p: dict[str, Any], result: dict[str, Any]) -> tuple[dict[str, Any], dict]:
    """An update's checks may correct values, never drop or rewrite one that
    no arrived document carries: the code guard runs again on their output
    (2026-10-09 replay: a verify that replaced a whole discovery list dropped
    thirteen older sets the arrived documents never mentioned)."""
    prior = manifest.load_prior(r.state, mid) or {}
    return update.guard(
        prior, result, p["read_groups"], p["trigger_files"], texts(r, mid), today=r.today, enforcing=r.events_enforced
    )


def after_read2(r: Any, mid: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    r2 = r._mjson(mid, "read2.json")
    if r2 is not None:
        return r2["result"], r2["overturns"]
    return manifest.load_prior(r.state, mid), []


def texts(r: Any, mid: str) -> dict[str, str]:
    """``{file_id: extracted text}`` for the files this run fetched."""
    d = fetch_mod.matter_dir(r.data, mid) / "txt"
    return {p.stem: p.read_text(encoding="utf-8", errors="replace") for p in d.glob("*.txt")} if d.is_dir() else {}


def settlement_hits(r: Any, ctx: MatterContext, mid: str, result: dict[str, Any]) -> list[str]:
    """The hits the audit resolves: an open matter's settlement-scan hits,
    newest first, at most ``MAX_HITS`` (the gate checks exactly these)."""
    if (result.get("case_status") or {}).get("value") not in vocab.OPEN_STATUSES:
        return []
    hits = [h for h in gates.settlement_hits(texts(r, mid), r.firm) if h in ctx.by_id]
    return sorted(hits, key=lambda h: ctx.by_id[h])[:MAX_HITS]  # doc numbers run newest first


def audit_extra(r: Any, ctx: MatterContext, mid: str, result: dict[str, Any], audit: str) -> tuple[str, list[str]]:
    prior = manifest.load_prior(r.state, mid)
    if audit == "all" or prior is None:
        scope = "AUDIT: every value in the result."
    else:
        changed = [c["path"] for c in parity.compare(prior, result, moved_files=set(), overturns=[], today=r.today)]
        scope = "AUDIT these values (changed since the last list): " + ("; ".join(changed) or "none")
    hits = settlement_hits(r, ctx, mid, result)
    refs = [f"[doc {ctx.by_id[h]}]" for h in hits]
    extra = scope + ("\nSETTLEMENT-SCAN HITS to resolve in settlement_reviewed: " + ", ".join(refs) if refs else "")
    return extra, hits


def read3(r: Any) -> None:
    def one(m: dict[str, Any], mid: str, p: dict[str, Any]) -> None:
        result, log = after_read2(r, mid)
        if result is None:
            return
        ctx = r._ctx(mid)
        extra, hits = audit_extra(r, ctx, mid, result, p["audit"])
        if p.get("mode") == update.MODE:
            hits = [h for h in hits if h in set(p["trigger_files"])]
            extra = "AUDIT: only the settlement-scan hits below." + (
                "\nSETTLEMENT-SCAN HITS to resolve in settlement_reviewed: "
                + ", ".join(f"[doc {ctx.by_id[h]}]" for h in hits)
                if hits
                else "none"
            )
            if not hits:
                extra = "none"
        if extra.endswith("none") and not hits:
            rec = {"result": result, "overturns": log, "settlement_reviewed": [], "hits_asked": []}
            dump(r._mfile(mid, "read3.json"), rec)
            return
        got = read.check_pass(
            r.doorway,
            r.firm,
            ctx,
            "audit",
            r._header(m),
            result,
            r._listing(ctx, mid),
            r.today,
            extra,
            groups=p["read_groups"] or None,
            enforcing=r.events_enforced,
        )
        missed: list[dict[str, Any]] = []
        log = log + read.apply_verdicts(ctx, result, got["verdicts"], "audit", r.today, missed, r.events_enforced)
        if p.get("mode") == update.MODE:
            result, _again = reguard(r, mid, p, result)
        reviewed = [
            {"file_id": (ctx.source(x.get("doc")) or {}).get("file_id"), "finding": x.get("finding")}
            for x in got["settlement_reviewed"]
            if isinstance(x, dict)
        ]
        rec = {
            "result": result,
            "overturns": log,
            "settlement_reviewed": reviewed,
            "hits_asked": hits,
            "unmatched_verdicts": _noted_misses(r, "read3", missed),
        }
        dump(r._mfile(mid, "read3.json"), rec)

    def wants(p: dict[str, Any]) -> bool:
        return bool(p["read_groups"]) or p["audit"] == "all"

    _each(r, "read3", wants, one)


def unread_matters(r: Any) -> list[dict[str, Any]]:
    out = []
    for m in r._matters():
        u = unread(r, m["id"])
        if u:
            out.append({"number": m["number"], "matter_id": m["id"], **u})
    return out
