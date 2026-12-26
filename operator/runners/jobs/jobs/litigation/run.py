"""`jobs litigate <job_dir>`: one litigation status job, resumable.

    inventory -> diff -> fetch -> extract -> read1 -> read2 -> read3
      -> gates -> parity -> book -> review -> file -> report

Every stage records itself in ``data/state.json``; a resume skips finished
stages, and the per-matter reads resume per matter (``data/m/<id>/readN.json``).
The run's "today" is frozen on the first attempt, so a resume judges dates the
way the first attempt did. The lane's state on the volume (``manifest.py``) is
written by ``report``, after the workbook is read back, and by one other
writer: ``baseline final`` (``finalload.py``), the last step of a hand finish,
which loads a delivered job's ``final.json`` per field group (cited groups
only, newer state wins, a dry run first, counts read back). ``review``
(2026-10-13, proven delivery) re-reads the built file's bytes against the data
it was built from before anything is filed (``review.py``).
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import re
import traceback
from pathlib import Path
from typing import Any, Callable

from .. import limits as limits_mod, proof_mode, request_size
from . import (
    extract as extract_mod,
    fetch as fetch_mod,
    firm as firm_mod,
    gates,
    inventory,
    job as job_mod,
)
from . import (
    answers,
    carry,
    defstatus,
    finalload,
    manifest,
    notinfile,
    parity,
    passes,
    read,
    seedcheck,
    statusshadow,
    update,
    vocab,
)
from .. import textcache
from ..matter import store as page_store_mod
from .progress import Progress
from . import stage as stage_mod
from .bookstages import DISCOVERY_AS_LAST_READ, PER_CASE_ROLE, PRINTOUT_ROLE, BookStages  # noqa: F401 - re-exported for tests and callers that import these from run
from .runbase import RunBase
from .outcome import REASON, LitigationFailed, LitigationHold, Verdict
from .tools import MatterContext, ReadIncomplete, dump

STAGES = (
    "inventory",
    "diff",
    "fetch",
    "extract",
    "screen",
    "read1",
    "read2",
    "read3",
    "gates",
    "parity",
    "book",
    "review",
    "file",
    "report",
)

#: The court-paper columns a person may name. A request that names one of
#: these and no discovery is a court-only list.
_COURT_WORDS = re.compile(r"\b(complaint|summons|serv(ed|ice)|answer(s|ed)?|default)\b", re.I)
_DISCOVERY_WORD = re.compile(r"\bdiscovery\b", re.I)


def court_only(trigger: str, request_text: str, discovery_rx: list[re.Pattern[str]]) -> bool:
    """True when a person's request names court-paper columns and no discovery.

    2026-10-23: an attorney asked for complaint filed, service and answers on every
    litigation file; the run read discovery on 152 matters he did not ask
    about. A court-only run neither reads the discovery group nor shows a
    Discovery tab; the stored discovery values stand untouched for the next
    list that asks. The weekday list (scheduled) and a request that names no
    columns at all read everything, as before: the cron's scheduled text names
    no column. 2026-10-29: a scheduled run whose text ROOT authored (the
    broker allows only root to) is read by the same words test, so SMD can
    send the firm a court-only list nobody emailed for. ``trigger`` is kept
    for the callers' shape."""
    del trigger
    if not _COURT_WORDS.search(request_text or ""):
        return False
    text = request_text or ""
    return not (_DISCOVERY_WORD.search(text) or any(rx.search(text) for rx in discovery_rx))


class LitigationRun(BookStages, RunBase):
    def __init__(
        self,
        job_dir: Path,
        *,
        inputs_dir: str | None = None,
        pricing: str | None = None,
        state_dir: str | Path | None = None,
        seat_factory: Callable[[], Any] | None = None,
        client: Any = None,
        log: Callable[[str], None] = print,
        today: Callable[[], dt.date] | None = None,
        readback_pause: float | None = None,
        textcache_dir: str | Path | None = None,
    ) -> None:
        self.job = job_mod.load(job_dir)
        self.firm = firm_mod.load(inputs_dir)
        self.data = self.job.data
        self.data.mkdir(parents=True, exist_ok=True)
        self.state = manifest.state_dir(state_dir)
        self.log = log
        self._open_paid(pricing=pricing, client=client, log=log)
        self._seat_factory, self._seat = seat_factory, None
        self.today = self._frozen_today(today)
        self.events_enforced = self._frozen_events_mode()
        self.readback_pause = readback_pause
        # Paid text is reused across jobs (``textcache.py``): read before
        # extract, written after; a held job keeps what it paid to read.
        self.cache = textcache.TextCache(
            textcache_dir,
            method_version=textcache.method_version(self.firm.model("transcription")),
            job_id=self.job.job_id,
            log=log,
        )
        # Each page a model read, by its own key (``matter/store``), beside the
        # whole-file entries: on when the seat names the store (``matter/store.ENV``).
        self.page_store = page_store_mod.PageStore(
            self.cache.root if page_store_mod.enabled() else None,
            lane="litigation",
            log=log,
            record_to=self.job.job_dir / page_store_mod.RECORD,
        )

    # ---- stages -----------------------------------------------------------------------
    def _inventory(self) -> None:
        inv = inventory.build(
            self.seat, self.firm, self.job, self.data, self.log, manifest.tracked(self.state), self._number_of
        )
        dump(self.data / "inventory.json", inv)

    def _number_of(self, mid: str) -> str:
        """A matter's number as the last list stored it; its id when none did."""
        return str((manifest.load_prior(self.state, mid) or {}).get("number") or mid)

    def _matters(self) -> list[dict[str, Any]]:
        return list(self._json("inventory.json")["matters"])

    def _diff(self) -> None:
        plan = {}
        for m in self._matters():
            mid = m["id"]
            files = inventory.files_of(self.data, mid)
            p = manifest.plan_matter(
                files,
                manifest.load_prior(self.state, mid),
                manifest.load_manifest(self.state, mid),
                self.firm,
                self.today,
            )
            moved = manifest.diff(manifest.current_manifest(files), manifest.load_manifest(self.state, mid))
            plan[mid] = {
                **p,
                "moved": moved["new"] + moved["changed"],
                "newest": manifest.newest_emails(files, int(self.firm.get("email_recent_n"))),
            }
        dump(self.data / "plan.json", plan)

    def _court_only(self) -> bool:
        return court_only(self.job.trigger, self.job.request_text, self.firm.discovery_rx)

    def _plan(self) -> dict[str, Any]:
        plan = self._json("plan.json")
        if self._court_only():  # filtered on every read, so a resumed job's stored plan obeys it too
            for p in plan.values():
                p["read_groups"] = [g for g in p["read_groups"] if g != vocab.GROUP_DISCOVERY]
        return plan

    def _active(self) -> list[str]:
        """Matters this run opens documents for: a read, an audit, or new mail
        the screen must read first (an update with only unscreened emails has
        no read groups yet; skipping it left the screen nothing to read)."""
        return [
            mid
            for mid, p in self._plan().items()
            if p["read_groups"] or p["audit"] == "all" or p.get("unscreened") or p.get("seed_files")
        ]

    @staticmethod
    def _fetch_ids(p: dict[str, Any]) -> list[str]:
        """The candidates, the seed values' source files (``seedcheck``: their
        text decides whether a seed group is read again), and, for an update
        that will be read in full for a seed gap, the matter's whole list."""
        whole = (p.get("full_candidates") or []) if p.get("seed_fresh") else []
        return list(dict.fromkeys([*p["candidates"], *(p.get("seed_files") or []), *whole]))

    def _fetch(self) -> None:
        filled = self._fill_from_cache()
        self._disk_preflight()
        report, retry = {}, []
        for mid in self._active():
            p = self._plan()[mid]
            files = inventory.files_of(self.data, mid)
            r = fetch_mod.fetch_matter(self.seat, mid, files, self._fetch_ids(p), self.data, self.log)
            fetch_mod.index_downloads(self.cache, self.data, mid, files)
            report[mid] = {**r, "cached": filled.get(mid, 0)}
            retry += r["retry"]
        fetch_mod.write_report(self.data, report)
        if retry:
            raise LitigationFailed(f"fetch_unfinished: {len(retry)} files are not fetched for a reason a retry can fix")

    def _extract(self) -> None:
        summary = {}
        self._heal_cached()
        rows_by = {mid: list(fetch_mod.pulled(self.data, mid).values()) for mid in self._active()}
        total = sum(1 for rows in rows_by.values() for r in rows if extract_mod._extractable(r))
        self._progress = Progress(self.log, "extract", total, "docs", every=20)
        for mid, rows in rows_by.items():
            recs = extract_mod.extract_matter(
                fetch_mod.matter_dir(self.data, mid),
                rows,
                self._ocr,
                self._progress,
                concurrency=int(self.firm.get("concurrency")),
                cache=self.cache,
            )
            summary[mid] = {
                "ok": sum(1 for r in recs if r.get("ok")),
                "failed": [r["file_id"] for r in recs if not r.get("ok")],
            }
        extract_mod.write_summary(self.data, summary)
        self._progress.finish()

    def _ctx(self, mid: str) -> MatterContext:
        integ = {r["file_id"]: r["problem"] for r in (self._fetch_report().get(mid) or {}).get("integrity") or []}
        return MatterContext(
            mid,
            inventory.files_of(self.data, mid),
            self.data,
            int(self.firm.get("chunk_chars")),
            seat=self.seat,
            ocr=self._ocr,
            log=self.log,
            integrity=integ,
            cache=self.cache,
        )

    def _fetch_report(self) -> dict[str, Any]:
        p = self.data / "fetch.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def _header(self, m: dict[str, Any]) -> str:
        return f"{m['number']} {m['title']}".strip()

    def _listing(self, ctx: MatterContext, mid: str) -> str:
        p = self._plan()[mid]
        return read.file_list(
            ctx,
            p["candidates"],
            p["newest"],
            int(self.firm.get("context_chars")),
            int(self.firm.get("doc_context_chars")),
        )

    def _screen(self) -> None:
        update.screen(self, lambda mid: passes.texts(self, mid))
        seedcheck.settle_all(self, self._text_of)

    def _read1(self) -> None:
        passes.read1(self)

    def _read2(self) -> None:
        passes.read2(self)

    def _read3(self) -> None:
        passes.read3(self)

    # ---- assemble, gate, parity -------------------------------------------------------------
    def _integrity(self, mid: str) -> list[dict[str, Any]]:
        names = {str(f["id"]): manifest.full_name(f) for f in inventory.files_of(self.data, mid)}
        recs = [dict(r) for r in (self._fetch_report().get(mid) or {}).get("integrity") or []]
        for r in extract_mod.failures(fetch_mod.matter_dir(self.data, mid)):
            recs.append(
                {
                    "file_id": r["file_id"],
                    "name": names.get(r["file_id"], r.get("name")),
                    "problem": str(r.get("problem")).split(":")[0],
                }
            )
        for r in recs:
            r["name"] = names.get(str(r["file_id"]), r.get("name"))
        return list({r["file_id"]: r for r in recs}.values())

    @staticmethod
    def integrity_flag(rec: dict[str, Any]) -> str:
        if rec.get("problem") == fetch_mod.MISSING:
            return f"The file entry '{rec['name']}' exists in Smokeball but its content is missing; it could not be checked."
        if rec.get("problem") == fetch_mod.REFUSED:
            return f"Smokeball would not open the file '{rec['name']}' (deleted or restricted since it was listed); it could not be checked."
        return f"The file '{rec['name']}' could not be read; it could not be checked."

    def final(self, m: dict[str, Any]) -> dict[str, Any] | None:
        mid = m["id"]
        r3 = self._mjson(mid, "read3.json")
        result, log = (r3["result"], r3["overturns"]) if r3 else passes.after_read2(self, mid)
        if result is None:
            return None
        result = copy.deepcopy(result)
        for d in result.get("defendants") or []:
            d.pop("shadow", None)  # the shadow record is never the list's (``statusshadow``)
        answers.repick_court(result, self.today)
        # A value the gates would refuse prints "Not in file", never holds the
        # list; the last list's supported value comes back through the carry.
        files, saved = self._file_sets(mid)
        result["matter_id"] = mid
        cleared = notinfile.settle_one(
            result,
            today=self.today,
            files=files,
            saved=saved,
            text_of=self._text_of,
            discovery=not self._court_only(),
            statuses=False,
        )
        self._carry(mid, result)
        # Every derived status from the events as they now stand. A stored
        # no-answer status beside a note stating a default, dismissal or answer
        # prints the note's status (``defstatus``, 2026-11-02).
        log = [*log, *defstatus.settle(result, self.today)]
        result = finalload.dashless(result)
        out = {
            **result,
            "matter_id": mid,
            "number": m["number"],
            "title": m["title"],
            "responsible": m.get("responsible") or "",
        }
        out["integrity"] = self._integrity(mid)
        flags = list(out.get("matter_flags") or [])
        flags += [self.integrity_flag(r) for r in out["integrity"] if self.integrity_flag(r) not in flags]
        out["matter_flags"] = flags
        out["settlement_reviewed"] = (r3 or {}).get("settlement_reviewed") or []
        out["overturns"] = log
        if cleared:  # written only when something was cleared: a clean matter is unchanged
            out["not_in_file"] = cleared
        return out

    def _file_sets(self, mid: str) -> tuple[dict[str, set[str]], dict[str, dict[str, set[str]]]]:
        """``({mid: file ids on the matter}, {mid: {file id: its saved days}})``, the gates' shape."""
        fs = inventory.files_of(self.data, mid)
        saved = {str(f["id"]): {str(f.get(k) or "")[:10] for k in ("created", "modified")} for f in fs}
        return {mid: {str(f["id"]) for f in fs}}, {mid: saved}

    def _carry(self, mid: str, result: dict[str, Any]) -> list[str]:
        """The last list's values this read left empty, kept (``carry.py``)."""
        p = self._plan().get(mid) or {}
        files, saved = self._file_sets(mid)
        return carry.carry_forward(
            manifest.load_prior(self.state, mid),
            result,
            moved=set(p.get("moved") or []),
            on_matter=files[mid],
            saved=saved[mid],
            unsupported=self._unsupported(p),
            text_of=lambda fid: self._text_of(mid, fid),
            today=self.today,
        )

    def _finals(self) -> list[dict[str, Any]]:
        return [f for f in (self.final(m) for m in self._matters()) if f is not None]

    def _text_of(self, mid: str, fid: str) -> str | None:
        return fetch_mod.cached_text(self.data, mid, fid)

    def _gates(self) -> None:
        ms = self._finals()
        files, saved, hits = {}, {}, {}
        for m in self._matters():
            f1, s1 = self._file_sets(m["id"])
            files.update(f1)
            saved.update(s1)
            hits[m["id"]] = list((self._mjson(m["id"], "read3.json") or {}).get("hits_asked") or [])
        disc = not self._court_only()  # a court-only list is not judged on discovery it did not read
        # What a carry brought back, or a matter with no responsible person,
        # settled as in ``final``; the list goes out with "Not in file" there.
        late = notinfile.settle(ms, today=self.today, files=files, saved=saved, text_of=self._text_of, discovery=disc)
        dump(self.data / "final.json", ms)
        g = gates.run(ms, today=self.today, files=files, saved=saved, text_of=self._text_of, hits=hits, discovery=disc)
        cleared = [{"number": m["number"], **r} for m in ms for r in m.get("not_in_file") or []] + late
        if cleared:
            g["not_in_file"] = cleared
        # A matter whose Smokeball stage could not be read is off this list, by
        # name; the rest of the list goes out. A matter the last list carried
        # that this one does not is named with why (``stage.py``).
        inv = self._json("inventory.json")
        for note, key in ((stage_mod.UNREADABLE, "stage_unreadable"), (stage_mod.LEFT, "left_scope")):
            if inv.get(key):
                g["notes"][note] = [(x["number"], x["why"]) for x in inv[key]]
        unread = passes.unread_matters(self)
        if unread:  # every other matter was read; the list holds until these are
            g["issues"]["matter could not be read"] = [(u["number"], u["stage"], u["reason"][:120]) for u in unread]
            g["passed"] = False
        dump(self.data / "gates.json", g)
        if not self.events_enforced:
            statusshadow.record(self, ms, g, files, saved, hits, disc)
        if not g["passed"]:
            raise LitigationHold(
                "gate_refused: the gates refused the list: "
                + "; ".join(f"{k} ({len(v)})" for k, v in g["issues"].items())[:400]
            )

    @staticmethod
    def _unsupported(p: dict[str, Any]) -> set[tuple[str, str]]:
        """The seed values this run read again because their source's text
        did not carry their date (``seedcheck.settle``)."""
        left = set(p.get("seed_unresolved") or [])
        return {(fid, d) for g, pairs in (p.get("seed_soft") or {}).items() if g in left for fid, d in pairs}

    def _parity(self) -> None:
        changes, held = {}, []
        for m in self._json("final.json"):
            mid = m["matter_id"]
            p = self._plan()[mid]
            if not p["read_groups"] and p["audit"] != "all":
                continue
            cs = parity.compare(
                manifest.load_prior(self.state, mid),
                m,
                moved_files=set(p["moved"]),
                overturns=m.get("overturns") or [],
                today=self.today,
                unsupported=self._unsupported(p),
                on_matter={str(f["id"]) for f in inventory.files_of(self.data, mid)},
            )
            if self._court_only():  # discovery was not read and is not on this list
                cs = [c for c in cs if not c["path"].startswith(vocab.DISCOVERY_PATHS)]
            changes[mid] = cs
            held += [(m["number"], c["path"]) for c in parity.unexplained(cs)]
        dump(self.data / "changes.json", changes)
        if held:
            raise LitigationHold(
                f"parity_hold: {len(held)} values changed from the last list with no document cited: "
                + "; ".join(f"{n} {p}" for n, p in held)[:350]
            )

    def _flags_new(self) -> int:
        n = 0
        for m in self._json("final.json"):
            prior = manifest.load_prior(self.state, m["matter_id"]) or {}
            old = set(prior.get("matter_flags") or []) | {
                f for d in prior.get("defendants") or [] for f in d.get("flags") or []
            }
            new = set(m.get("matter_flags") or []) | {
                f for d in m.get("defendants") or [] for f in d.get("flags") or []
            }
            n += len(new - old)
        return n

    def _report(self) -> None:
        flags = self._flags_new()
        for m in self._json("final.json"):
            mid = m["matter_id"]
            keep = {k: v for k, v in m.items() if k not in ("overturns", "responsible", "integrity", "not_in_file")}
            keep["provenance"] = {
                "job_id": self.job.job_id,
                "read_at": self.today.isoformat(),
                "two_pass": False,
                "read": (self._plan().get(mid) or {}).get("mode") or "full",
            }
            files = inventory.files_of(self.data, mid)
            # A court-only list did not read discovery: its papers stay
            # unconsumed for the next list that asks (``manifest.commit``).
            hold = (
                manifest.files_for_groups(files, self.firm, self.today, [vocab.GROUP_DISCOVERY])
                if self._court_only()
                else set()
            )
            manifest.commit(self.state, mid, keep, files, hold=hold)
        statusshadow.commit_events(self)
        self._put("flags_new", flags)

    def _walk(self) -> Verdict:
        for name, fn in zip(
            STAGES,
            (
                self._inventory,
                self._diff,
                self._fetch,
                self._extract,
                self._screen,
                self._read1,
                self._read2,
                self._read3,
                self._gates,
                self._parity,
                self._book,
                self._review,
                self._file,
                self._report,
            ),
        ):
            if name == "file" and proof_mode.active():  # a proof run stops here (proof_mode.py)
                return Verdict(
                    proof_mode.OUTCOME,
                    stage="file",
                    flags_new=self._flags_new(),
                    files=[
                        {"role": role, "name": out.name, "size": out.stat().st_size}
                        for role, out in (
                            ("workbook", self._out()),
                            (PER_CASE_ROLE, self._per_case_out()),
                            (PRINTOUT_ROLE, self._printout_out()),
                        )
                    ],
                )
            self._stage(name, fn)
            if name == "inventory" and not self._matters():
                raise LitigationHold("scope_empty: no open litigation matters are in this job's scope")
        filed = self._json("filed.json")
        both = self._filed()
        return Verdict(
            "delivered",
            stage="report",
            files=[{"role": role, **{k: f[k] for k in ("name", "size", "sha256", "file_id")}} for role, f in both],
            folder_id=filed["folder_id"],
            flags_new=int(self._state().get("flags_new") or 0),
            proof={
                "readback": "confirmed",
                "files": [{k: f[k] for k in ("name", "file_id", "size", "sha256")} for _, f in both],
                "review": str(self._state().get("review_status") or "code_only"),
                "review_cents": 0,
                "review_model": "",
                **self._printout_alerts(),
            },
        )

    def _current(self) -> str:
        st = self._state()
        return next((s for s in STAGES if st.get(s, {}).get("status") != "done"), "report")

    def run(self) -> Verdict:
        try:
            v = self._walk()
        except limits_mod.LimitHold as hold:
            v = Verdict("failed", stage=self._current(), reason=f"limit: {hold.reason}")
        except request_size.RequestTooLarge as exc:  # our machinery's: failed, resumable, SMD told, the firm not
            v = Verdict("failed", stage=self._current(), reason=str(exc))
        except LitigationHold as h:
            v = Verdict("held", stage=self._current(), reason=str(h))
        except LitigationFailed as exc:
            v = Verdict("failed", stage=self._current(), reason=str(exc))
        except ReadIncomplete as exc:
            v = Verdict("failed", stage=self._current(), reason=f"read_incomplete: {exc}")
        except inventory.InventoryError as exc:
            v = Verdict("failed", stage=self._current(), reason=f"inventory_unreadable: {exc}")
        except Exception as exc:  # noqa: BLE001 - the verdict carries a sentence; the trace goes to the log
            self.log(traceback.format_exc())
            v = Verdict(
                "failed",
                stage=self._current(),
                reason=f"unexpected: {type(exc).__name__} at {self._current()}: {str(exc)[:300]}",
            )
        if v.reason and not REASON.match(v.reason):
            v.reason = f"unexpected: {v.reason}"
        v.cents = int(round(self.budget.refresh() * 100))
        if (self.data / "inventory.json").is_file():
            v.matters_total = len(self._matters())
        if (self.data / "plan.json").is_file():
            v.matters_reread = sum(1 for p in self._plan().values() if p["read_groups"])
        return v
