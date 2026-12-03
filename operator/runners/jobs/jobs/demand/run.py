"""`jobs demand <job_dir>`: one demand job, pull to read-back, resumable.

The one committed run command the 2026-09-24 incident asked for (build item 3),
in place of a session re-assembling the steps from memory notes. Every stage
records itself in ``data/state.json`` when it finishes; a resume skips the
finished ones, and every paid stage also resumes from its own artifacts, so
a stop costs only the call in flight. The run's dates are frozen in the state
file on the first attempt, and the files are rendered ONCE (a recorded stage
whose manifest a resume reuses), so a resume after a short read-back can never
send a second, differently-dated copy onto the firm's matter.

Outcomes, as the daemon records them in the demand ledger:

* ``delivered``  the files passed the independent review (``review.py``),
  are on the matter, and were read back by file id, size and sha256. Either
  the deliverables, or (premise failed) the coverage report. The verdict
  carries the ``proof`` block the daemon requires (2026-10-13).
* ``held``       a person must look, and nothing was filed: the matter record
  could not be read, the destination is not the matter (nor an authored
  rehearsal matter), the letter still carries invented or miscalculated facts
  after two repairs, its RE block contradicts the matter record, the drafting
  gate or the format check refused, or the upload refused. A held job is
  FINAL: the ledger has no held -> running edge, so a person reads the reason
  and asks again.
* ``failed``     resumable: a limit stopped it (the pre-paid estimate over the
  cap or the month's budget, or spend reaching either during a stage), the pull
  could not finish, a call failed, or the read-back was short. Also the two
  proven-delivery outcomes, each paging SMD: ``review_held:`` (the review
  found a MUST-FIX; nothing was filed; a ``redo`` reviews again, an SMD
  release files with the findings in the notes) and ``readback_mismatch:``
  (the bytes on the matter are not the bytes built).

Spend: the estimate is checked after the free preflight, BEFORE anything is
paid (on a resume, against what is left to spend), then every paid call checks
the cap and the month's budget through the doorway's hook (``limits.py``).
A job stopped at the cap stays ``failed``, never ``held``: held is final, and
the free stages are recorded done, so a resume goes straight back to the
estimate. SMD says yes to one such job with ``cost_approval.py``, which widens
the cap for that job alone; the month's budget binds as the firm set it.
"""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from operator_connector_sdk.library import readers

from .. import firm_wording, limits as limits_mod, paid, proof_mode, request_size
from ..matter import store as page_store_mod
from ..proof import review as proof_review
from . import (
    asked,
    batching,
    cost_approval,
    crosscheck,
    deliver,
    draft,
    facts as facts_mod,
    finalpass,
    firm as firm_mod,
    firm_text,
    format_check,
    gapaudit,
    gate,
    job as job_mod,
    library_pick,
    preflight,
    premise,
    pull,
    quotefix,
    review as review_mod,
    review_stage,
    summarize,
    transcribe,
    vendor,
)
from . import outcome as oc
from .outcome import DemandFailed, DemandHold, GateQuotesLeft, Verdict

MAX_REPAIRS = 2
FINAL = "draft-final.md"  # the letter after the final audit pass; what is gated and rendered
#: The reason code a final pass that could not place a finding fails with. Work
#: health lists a failure by its reason's first word, so the code names the
#: stage ("failed (final_pass_unsettled)"), never an article ("failed (the)").
FINAL_PASS_UNSETTLED = "final_pass_unsettled"


#: The drafting gate's privilege-and-wall gate. A refusal there means text from
#: behind the wall reached the letter: the attorney must see it, so it holds.
WALL_GATE = "[1]"


class DemandRun:
    def __init__(
        self,
        job_dir: Path,
        *,
        inputs_dir: str | None = None,
        pricing: str | None = None,
        seat_factory: Callable[[], Any] | None = None,
        client: Any = None,
        log: Callable[[str], None] = print,
        today: Callable[[], time.struct_time] = time.localtime,
        readback_pause: float | None = None,
        vendor_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.job = job_mod.load(job_dir)
        self.firm = firm_mod.load(inputs_dir)
        self.data = self.job.data
        self.data.mkdir(parents=True, exist_ok=True)
        self.log = log
        b = self.firm.data["budget"]
        session = paid.open_session(
            self.data,
            paid.Caps(
                # The firm's cap, widened for THIS job alone by what SMD approved
                # after it stopped there (``cost_approval.py``); the month binds as set.
                cap_usd=float(b["per_job_cap_usd"]) + cost_approval.approved_usd(self.job.job_dir),
                monthly_budget_usd=float(b["monthly_budget_usd"]),
                usd_per_scanned_page=float(b["usd_per_scanned_page"]),
                month_cents_used=self.job.month_cents_used,
            ),
            pricing=pricing,
            usd_per_million_chars=float(b["usd_per_million_chars"]),
            client=client,
            log=log,
            before_request=lambda stage: self.limits.check_each_call(self.budget.refresh(), stage),
            before_batch=self._before_batch,
        )
        self.pricing, self.budget, self.limits, self.doorway = (
            session.pricing,
            session.budget,
            session.limits,
            session.doorway,
        )
        self._seat_factory = seat_factory
        self._seat: Any = None
        self.date_stamp, self.long_date = self._frozen_dates(today())
        self.readback_pause = readback_pause
        self._repairs: dict[str, list[str]] = {}
        #: The reference file the demand is written in (``library_pick``), set with the format.
        self._reference: Path | None = None
        self.vendor_factory = vendor_factory or vendor.from_env

    # ---- plumbing ------------------------------------------------------------------
    @property
    def seat(self) -> Any:
        if self._seat is None:
            if self._seat_factory is None:
                from ..seat import open_seat

                self._seat = open_seat(self.job.slug)
            else:
                self._seat = self._seat_factory()
        return self._seat

    def _state(self) -> dict[str, Any]:
        p = self.data / "state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def _put(self, key: str, value: Any, *, drop: bool = False) -> None:
        """Set a mark, or with ``drop`` forget it so the stage runs again on its new input."""
        st = self._state()
        st.pop(key, None) if drop else st.__setitem__(key, value)
        tmp = self.data / "state.json.tmp"
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        tmp.replace(self.data / "state.json")

    def _done(self, stage: str, **info: Any) -> None:
        self._put(stage, {"status": "done", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info})

    def _is_done(self, stage: str) -> bool:
        return self._state().get(stage, {}).get("status") == "done"

    def _frozen_dates(self, t: time.struct_time) -> tuple[str, str]:
        """The first attempt's dates, forever: a resume on another day must not
        rename the folder or the files it already sent (review of #3074)."""
        dates = self._state().get("dates")
        if not dates:
            dates = {
                "stamp": time.strftime("%m-%d-%y", t),
                "long": f"{time.strftime('%B', t)} {t.tm_mday}, {t.tm_year}",
            }
            self._put("dates", dates)
        return str(dates["stamp"]), str(dates["long"])

    def _json(self, name: str) -> Any:
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def _stage(self, name: str, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` unless the state file says it finished; log its wall time."""
        if self._is_done(name):
            return None
        t0 = time.time()
        self.log(f"[{name}] start")
        out = fn()
        secs = round(time.time() - t0, 1)
        self._done(name, seconds=secs)
        self.log(f"[{name}] done in {secs}s")
        return out

    @property
    def _workers(self) -> int:
        return int(self.firm.get("levers", "concurrency"))

    @property
    def _author(self) -> str:
        return str(self.firm.get("firm", "display_name"))

    # ---- free stages -----------------------------------------------------------------
    def _facts(self) -> None:
        f = facts_mod.read(self.seat, self.job.matter_id)
        (self.data / "facts.json").write_text(json.dumps(f, indent=1), encoding="utf-8")
        self._check_facts()  # before the stage is marked done, so a resume reads the matter again

    def _check_facts(self) -> None:
        errs = facts_mod.blocking_errors(self._json("facts.json"))
        if errs:
            raise DemandFailed(
                oc.coded(
                    oc.FACTS_UNREAD,
                    "the matter record could not be read in full, so the privilege wall and the "
                    "letter's names cannot be checked: " + "; ".join(errs)[:400],
                )
            )

    def _destination(self) -> None:
        """The matter read is the matter asked for, and the matter filed to is
        either it or an authored rehearsal matter, each by number read by id."""
        job = self.job
        if facts_mod.matter_number(self.seat, job.matter_id) != job.matter_number:
            raise DemandHold(
                oc.coded(
                    oc.MATTER_MISMATCH,
                    f"the matter id does not carry matter number {job.matter_number}; nothing was read or filed",
                )
            )
        if job.file_to_id == job.matter_id:
            return
        if job.file_to_number not in set(self.firm.get("delivery", "rehearsal_matters")):
            raise DemandHold(
                oc.coded(
                    oc.FILE_TO_UNAUTHORED,
                    f"the job files to matter {job.file_to_number}, which is neither the matter it reads "
                    "nor an authored rehearsal matter; refused",
                )
            )
        if facts_mod.matter_number(self.seat, job.file_to_id) != job.file_to_number:
            raise DemandHold(
                oc.coded(
                    oc.DESTINATION_MISMATCH,
                    f"the filing destination's id does not carry matter number {job.file_to_number}; refused",
                )
            )

    def _pull(self) -> None:
        f = self._json("facts.json")
        pull.run(self.seat, self.job.matter_id, self.firm, set(f.get("client_emails") or []), self.data, self.log)

    def _estimate(self) -> None:
        if self.job.allowance_remaining is not None and self.job.allowance_remaining <= 0 and not self.budget.refresh():
            raise limits_mod.LimitHold(
                "demand_allowance_per_cycle",
                "demand_allowance_per_cycle: this cycle's demands are used, counting the ones in progress; "
                "nothing was spent",
            )
        est = self._json("preflight.json")["estimate"]
        spent = self.budget.refresh()
        try:
            self.limits.check_before_paid(
                projected_usd=max(0.0, float(est["usd"]) - spent), spent_usd=spent, stage="the first paid stage"
            )
        except limits_mod.LimitHold as hold:
            raise limits_mod.LimitHold(
                hold.setting,
                f"{hold.reason} (estimate before anything was paid: {est['pages']:,} pages, "
                f"{est['characters']:,} characters, {est['transcription_pages']:,} pages to transcribe, "
                f"{est['usd']:.2f} USD)",
            ) from None

    # ---- paid stages -----------------------------------------------------------------
    def _batching(self) -> None:
        """The firm's batch-queue levers against this job's estimate (``batching.py``)."""
        est = float(self._json("preflight.json")["estimate"]["usd"])
        self.doorway.batch_stages = batching.stages(self.firm.data["levers"], est)
        if self.doorway.batch_stages:
            self.log(f"batch queue for {', '.join(sorted(self.doorway.batch_stages))}: half price, each round waits")

    def _before_batch(self, stage: str, items: int, chars: int) -> None:
        cost = batching.projected_usd(self.firm.data["budget"], self.pricing.batch_multiplier, stage, items, chars)
        self.limits.check_before_paid(projected_usd=cost, spent_usd=self.budget.refresh(), stage=stage, batch=True)

    def _digest(self) -> str:
        return summarize.digest(self.data, self.doorway, self.firm, self._workers, self.log)

    def _matter_fields(self) -> list[str]:
        f = self._json("facts.json")
        fields = [
            f"{label}: {f.get(key)}"
            for key, label in (
                ("client_name", "client"),
                ("matter_number", "matter number"),
                ("insurer", "other side's insurer"),
                ("date_of_loss", "date of loss"),
                ("signer", "responsible attorney, the default signer"),
            )
            if f.get(key)
        ]
        return [*fields, *library_pick.decided(self.firm), f"today's date, the drafting date: {self.long_date}"]

    def _drafter(self) -> draft.Drafter:
        decision = self._json("premise.json")
        return draft.Drafter(
            self.data,
            self.doorway,
            self.firm,
            self.job.request_text,
            decision["premise_facts"],
            self.log,
            matter_fields=self._matter_fields(),
        )

    def _corpus_text(self) -> str:
        return "\n".join(
            Path(r["text_path"]).read_text(encoding="utf-8", errors="replace")
            for r in summarize.corpus_files(self.data)
        )

    def _audit_loop(self, d: draft.Drafter, digest: str) -> tuple[int, dict[str, Any]]:
        """Audit, repair, re-audit, up to MAX_REPAIRS times while the letter
        still carries invented or miscalculated facts or an unfound quotation.
        Returns the final version and its audit."""
        corpus = self._corpus_text()
        version = 1
        result = d.audit(version, digest, corpus)
        while draft.blocking_findings(result) and version <= MAX_REPAIRS:
            d.repair(digest, version)
            version += 1
            result = d.audit(version, digest, corpus)
        return asked.apply(d, self.data, digest, corpus, version, result, self.log)

    def _demand_checks(self, version: int, result: dict[str, Any]) -> list[str]:
        """Every check between the final audit and the render. Findings the
        repairs left are settled in code (finalpass.py: an invented statement
        removed, a miscalculated figure flagged), never filed and never a stop;
        holds only on what a person at the firm must decide. Returns what the
        attorney notes must carry."""
        md, settled = self._final_pass(version)
        cc = crosscheck.check(md, self._json("facts.json"), deliver.front_keys(self.firm))
        if cc["mismatches"]:
            raise DemandHold(
                oc.coded(oc.RE_BLOCK_MISMATCH, "the letter's RE block contradicts the matter record: ")
                + "; ".join(cc["mismatches"])
            )
        g, md = self._gate("gate.json", md, self.data / FINAL)
        audit_md = (self.data / f"audit-v{version}.md").read_text(encoding="utf-8")
        # Firm-facing words only: the review holds on the system's own
        # vocabulary (a stage, a check's label) in anything the firm reads.
        ft = firm_text
        notes = [ft.NOTE_PART_SUPPORT.format(item=x) for x in draft.finding_text(audit_md, ("DRIFTS",))]
        notes += [ft.NOTE_SETTLED.format(item=x) for x in settled]
        cited = finalpass.authorities_cited(md)
        if cited:  # law is the attorney's to confirm; the file is not expected to contain it
            notes.append(ft.NOTE_AUTHORITIES.format(items="; ".join(cited)))
        notes += [ft.NOTE_UNCHECKED.format(item=x) for x in cc["unchecked"]]
        notes += [ft.NOTE_WALLED.format(reason=w["reason"], name=w["name"]) for w in self._walled()]
        notes += [ft.NOTE_QUOTE_LETTER.format(item=x) for x in g.get("repairs") or []]
        return notes + [ft.NOTE_QUOTE_WARNING.format(item=w) for w in g["warnings"]]

    def _final_pass(self, version: int) -> tuple[str, list[str]]:
        """``draft-final.md`` from the last draft and its audit, once: a resume
        (or the gate's quote repair, which rewrites it) keeps the same file."""
        out, rec = self.data / FINAL, self.data / "final-pass.json"
        if out.is_file() and rec.is_file() and int(self._json("final-pass.json").get("version") or 0) == version:
            return out.read_text(encoding="utf-8"), list(self._json("final-pass.json")["notes"])
        if rec.is_file():
            # a later draft (an asked repair): the letter is settled and gated again
            self.log(f"  final pass: draft v{version} replaces v{self._json('final-pass.json').get('version')}")
            self._put("gate.json", None, drop=True)
        md = (self.data / f"draft-v{version}.md").read_text(encoding="utf-8")
        audit_md = (self.data / f"audit-v{version}.md").read_text(encoding="utf-8")
        try:
            md, notes = finalpass.settle(md, audit_md, format_check.dialect(self.job.request_text))
        except finalpass.Unlocated as exc:
            raise DemandFailed(
                f"{FINAL_PASS_UNSETTLED}: the final audit pass could not settle a finding: {exc}"
            ) from None
        tmp = self.data / f".{FINAL}.tmp"
        tmp.write_text(md, encoding="utf-8")
        tmp.replace(out)
        rec.write_text(json.dumps({"version": version, "notes": notes, **finalpass.summary(notes)}, indent=1))
        self.log(f"  final audit pass: {finalpass.summary(notes)}")
        return md, notes

    def _walled(self) -> list[dict[str, Any]]:
        p = self.data / "walled.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []

    def _wall_section(self) -> str:
        """Code-authored, so over-walling is visible: every document the wall
        held out, by name and reason. The attorney can clear any of them."""
        rows = self._walled()
        head = "\n\n" + firm_text.WALL_HEAD.format(count=len(rows)) + "\n\n"
        if not rows:
            return head + firm_text.WALL_NONE + "\n"
        lines = [firm_text.WALL_TABLE_HEAD, "|---|---|"]
        lines += [f"| {str(w['name']).replace('|', '/')} | {w['reason']} |" for w in rows]
        return head + firm_text.WALL_LEAD + "\n\n" + "\n".join(lines) + "\n"

    def _gate(self, name: str, md: str, path: Path | None = None) -> tuple[dict[str, Any], str]:
        """Gate ``md``; on a quote finding, repair deterministically and gate
        again (``quotefix.py``). Returns the passing result and the text that
        passed (written back to ``path`` when given). Done only once PASSED, so
        a resume re-runs repair and gate and never a paid stage. A refusal of
        quotes alone that survives the repair is ``failed`` (resumable); any
        other refusal holds."""
        what = {"gate.json": "the letter", "gate-gap-audit.json": "the gap audit"}.get(name, "the coverage report")
        if self._is_done(name):
            done = self._json(name)
            self._repairs[what] = list(done.get("repairs") or [])
            return done, (path.read_text(encoding="utf-8") if path else md)
        g = gate.run(self.data, self.firm, md, name=name)
        log: list[str] = []
        if not g["passed"] and quotefix.quote_findings(g["refusals"]):
            md, log = quotefix.repair(md, g["refusals"], quotefix.source_texts(self.data, self.firm))
            if path is not None:
                tmp = path.with_name(f".{path.name}.tmp")
                tmp.write_text(md, encoding="utf-8")
                tmp.replace(path)
            g = gate.run(self.data, self.firm, md, name=name)
        self._repairs.setdefault(what, []).extend(log)
        if not g["passed"]:
            if g["refusals"] and all(quotefix.quote_findings([r]) for r in g["refusals"]):
                raise GateQuotesLeft(
                    oc.coded(
                        oc.GATE_QUOTES_LEFT,
                        f"the drafting gate still finds quotations in {what} that are not in the record "
                        f"after repair: " + "; ".join(g["refusals"])[:400],
                    )
                )
            walled = any(str(r).startswith(WALL_GATE) for r in g["refusals"])
            exc, code = (DemandHold, oc.WALL_HELD) if walled else (DemandFailed, oc.GATE_REFUSED)
            raise exc(
                oc.coded(code, f"the drafting gate refused {what} ({g['disposition']}): ")
                + "; ".join(g["refusals"])[:400]
            )
        g["repairs"] = self._repairs.get(what, [])
        (self.data / name).write_text(json.dumps(g, indent=1), encoding="utf-8")
        self._done(name)
        return g, md

    # ---- render once, then file -----------------------------------------------------------
    def _render(self, build: Callable[[], list[tuple[str, Path]]], coverage: bool) -> None:
        """Render every file that will be filed, ONCE, and record the manifest.
        A resume finds the stage done and files the same bytes."""
        if self._is_done("render"):
            return
        nm = deliver.names(self.firm, self.job, self.date_stamp)
        manifest = deliver.write_manifest(deliver.out_dir(self.data), nm["folder"], build())
        self._done("render", coverage=coverage, files=[{"role": m["role"], "name": m["name"]} for m in manifest])

    def _build_deliverables(self, version: int, notes: list[str]) -> list[tuple[str, Path]]:
        out = deliver.out_dir(self.data)
        nm = deliver.names(self.firm, self.job, self.date_stamp)
        files: list[tuple[str, Path]] = []
        if self.job.wants("gap_audit"):
            gap = (self.data / "gap-audit.md").read_text(encoding="utf-8")
            gg, gap = self._gate("gate-gap-audit.json", gap, self.data / "gap-audit.md")
            # The firm's words, again, on the text as it is filed: a list
            # cached before the rule (2026-11-06) is scrubbed here, not re-bought.
            gap = gapaudit.firm_words(gap)
            if gg.get("repairs"):  # code-authored, so a changed quotation is visible
                gap += f"\n\n{firm_text.QUOTES_REPAIRED_HEAD}\n\n" + "\n".join(f"- {x}" for x in gg["repairs"]) + "\n"
            # Code-authored, after the gate: directory facts and the wall's own
            # list, not record facts.
            if (self.data / "vendor.json").is_file():
                gap += vendor.section(self._json("vendor.json"))
            gap += self._wall_section()
            review_stage.keep_md(self.data, "gap_audit", gap)
            files.append(("gap_audit", deliver.render_plain(gap, out, nm["gap_audit"], self._author)))
        if self.job.wants("demand"):
            md = (self.data / FINAL).read_text(encoding="utf-8")
            client = crosscheck.matched_client(md, self._json("facts.json"), deliver.front_keys(self.firm))
            try:
                path, end_lists, fmt_notes = deliver.render_demand(self.firm, md, out, client, self._reference)
            except deliver.FormatRefused as exc:
                raise DemandFailed(
                    oc.coded(oc.FORMAT_REFUSED, "the format check refused the demand file: ")
                    + "; ".join(exc.fails)[:400]
                ) from None
            gap_fixes = [firm_text.NOTE_QUOTE_GAP.format(item=x) for x in self._repairs.get("the gap audit") or []]
            extra = "\n".join(f"- {n}" for n in [*notes, *gap_fixes, *fmt_notes])
            notes_md = (
                firm_text.NOTES_TITLE.format(name=path.stem)
                + f"\n\n{end_lists}\n"
                + (f"\n{firm_text.NOTES_FOR_REVIEW}\n\n{extra}\n" if extra else "")
            )
            review_stage.keep_md(self.data, "attorney_notes", notes_md)
            files += [
                ("demand", path),
                (
                    "attorney_notes",
                    deliver.render_plain(notes_md, out, f"{path.stem} - attorney notes.docx", self._author),
                ),
            ]
        return files

    def _file(self) -> Verdict:
        review_stage.run_stage(self)  # nothing is filed before it passes (or SMD released it)
        manifest = json.loads((deliver.out_dir(self.data) / "upload_manifest.json").read_text(encoding="utf-8"))
        files = [{"name": m["name"], "size": m["bytes"], "role": m.get("role")} for m in manifest]
        coverage = bool(self._state().get("render", {}).get("coverage"))
        if proof_mode.active():  # a proof run stops here: the rendered files stay under out/ (proof_mode.py)
            return Verdict(proof_mode.OUTCOME, stage="file", coverage_report=coverage, files=files)
        kw = {} if self.readback_pause is None else {"pause": self.readback_pause}
        rec = deliver.file_to_matter(self.data, self.seat, self.job.file_to_id, self.log, **kw)
        if rec["exit"] == 1 and str(rec.get("said") or "").startswith("readback_mismatch:"):
            # The upload stage's own sha read-back: the bytes on the matter are
            # not ours. A failure that pages SMD, never a firm-side hold.
            raise DemandFailed(str(rec["said"]))
        if rec["exit"] == 1:
            # The matter's own state refused it (a same-named folder already
            # there): a person at the firm decides, so it holds.
            raise DemandHold(
                oc.coded(oc.FILING_REFUSED, f"filing refused: {rec.get('said') or 'the upload stage refused'}")
            )
        if rec["exit"] != 0:
            raise DemandFailed(oc.coded(oc.UPLOAD_UNFINISHED, f"file: {review_stage.SHORT}"))
        return Verdict(
            "delivered",
            stage="file",
            folder_id=str(rec.get("folder_id")),
            coverage_report=coverage,
            files=files,
            proof=review_stage.proof(self, rec, manifest, **kw),  # read back by id, size and sha256
        )

    def _coverage(self, md: str, *, gated: bool) -> Verdict:
        if gated:  # a model wrote it (compose's Section 0 path): it is checked like the letter
            _g, md = self._gate("gate-coverage.json", md)
        out = deliver.out_dir(self.data)
        nm = deliver.names(self.firm, self.job, self.date_stamp)
        if not self._is_done("render"):
            review_stage.keep_md(self.data, "coverage_report", md)
        self._render(lambda: [("coverage_report", deliver.render_plain(md, out, nm["coverage"], self._author))], True)
        return self._file()

    def _paid(self) -> Verdict:
        self._batching()
        self._stage(
            "transcribe",
            lambda: transcribe.run(
                self.data,
                self.doorway,
                self.firm.model("transcription"),
                self.log,
                self._workers,
                matter_id=self.job.matter_id,
                lane="demand",
                record_to=self.job.job_dir / page_store_mod.RECORD,
            ),  # fmt: skip
        )
        client = set(self._json("facts.json").get("client_emails") or [])
        self._stage("wall-transcribed", lambda: preflight.wall_printed_emails(self.data, self.firm, client, self.log))
        digest = self._digest()
        self._done("summarize")
        d = firm_wording.attach(self._drafter(), self.data)
        pre = self._json("preflight.json")
        walled = len(self._json("walled.json"))
        machine = self._json("transcribed.json") if (self.data / "transcribed.json").is_file() else []
        gap = d.gap_audit(digest, pre, walled, machine) if self.job.wants("gap_audit") else None
        version, notes = 0, []
        if self.job.wants("demand"):
            v1 = d.compose(digest, gap)
            if v1.lstrip().startswith(draft.COVERAGE_SENTINEL):
                return self._coverage(v1.lstrip()[len(draft.COVERAGE_SENTINEL) :], gated=True)
            version, result = self._audit_loop(d, digest)
            notes = self._demand_checks(version, result)
        if gap is not None:
            cap = int(self.firm.get("levers", "vendor_lookup_cap"))
            self._stage("vendor", lambda: vendor.run(self.data, gap, self.vendor_factory, cap, self.log))
        self._render(lambda: self._build_deliverables(version, notes), False)
        return self._file()

    def _walk(self) -> Verdict:
        if self._is_done("render"):  # a resume after rendering: file the same bytes
            # The review reads the selected format's front keys and signature:
            # a redo against the unselected firm held every numbered demand
            # and lost the house signature block (review 2026-10-17 B3).
            if (self.data / "premise.json").is_file() and self._json("premise.json").get("passed"):
                self._select_format()
            return self._file()
        self._stage("facts", self._facts)
        self._check_facts()
        self._stage("destination", self._destination)
        self._stage("pull", self._pull)
        self._stage("preflight", lambda: preflight.run(self.data, self.firm, self._json("facts.json"), self.log))
        self._estimate()
        prem = {
            **self.firm.data["premise"],
            "_firm_signature": self.firm.data["format"]["firm_signature"],
            "_firm_domains": list(self.firm.firm_domains),
        }
        self._stage("premise", lambda: premise.run(self.data, self.job, self._json("facts.json"), prem, self.long_date))
        if not self._json("premise.json")["passed"]:
            return self._coverage((self.data / "coverage-report.md").read_text(encoding="utf-8"), gated=False)
        self._select_format()
        # Frozen once the variant is read: a demand's reader is its variant's (an
        # adjuster pre-suit, defense counsel in litigation). Still before anything is paid.
        self._freeze_wording()
        return self._paid()

    def _freeze_wording(self) -> None:
        kind = firm_wording.demand_kind(self.job)
        variant = self.firm.data.get("_variant") if kind else None
        reader = readers.reader_for(kind, str(variant) if variant else None) if kind else None
        firm_wording.freeze_or_hold(self.data, kind, self._json("facts.json"), DemandHold, reader)

    def _select_format(self) -> None:
        """The demand's variant, read off the file (premise.py: a filed action
        or defense counsel of record is litigation; a carrier's claim with
        neither is pre-suit; anything in between is unclear), and the
        responsible attorney's authored signature. Before anything is paid;
        each gap holds the job and names itself."""
        if not self.job.wants("demand"):
            return
        variant = self._json("premise.json").get("variant") or {}
        name = variant.get("variant")
        if name not in ("pre_suit", "litigation"):
            raise DemandHold(
                oc.coded(
                    oc.DEMAND_KIND_UNCLEAR, "the file does not say whether this is a pre-suit or a litigation demand: "
                )
                + "; ".join(variant.get("evidence") or ["no evidence either way"])[:300]
                + ". Nothing was spent."
            )
        # Whose demand, in which format, and which file it is written in (library_pick).
        self.firm, self._reference = library_pick.select(self, name)

    def run(self) -> Verdict:
        try:
            v = self._walk()
        except limits_mod.LimitHold as hold:
            v = Verdict("failed", stage=hold.setting, reason=hold.reason)
        except request_size.RequestTooLarge as exc:  # our machinery's: failed, resumable, SMD told, the firm not
            v = Verdict("failed", stage=self._current(), reason=str(exc))
        except GateQuotesLeft as exc:
            v = Verdict("failed", stage="gate", reason=str(exc))
        except review_mod.ReviewHeld as exc:
            v = Verdict("failed", stage="review", reason=str(exc), findings=exc.findings)
        except proof_review.ReviewIncomplete as exc:
            v = Verdict("failed", stage="review", reason=f"review_unfinished: {exc}; nothing was filed")
        except DemandFailed as exc:
            v = Verdict("failed", stage=self._current(), reason=str(exc))
        except transcribe.BatchPending as exc:  # resumable: a resume collects the pages
            v = Verdict("failed", stage=self._current(), reason=oc.coded(oc.BATCH_PENDING, str(exc)))
        except DemandHold as h:
            v = Verdict("held", stage=self._current(), reason=str(h))
        except Exception as exc:  # noqa: BLE001 - the verdict carries a sentence; the trace goes to the log
            self.log(traceback.format_exc())
            v = Verdict(
                "failed", stage=self._current(), reason=oc.coded(oc.CRASHED, f"{type(exc).__name__}: {str(exc)[:300]}")
            )
        v.dollars = round(self.budget.refresh(), 4)
        if v.proof is not None:
            v.proof["review_cents"] = proof_review.stage_cents(self.budget.by_stage)
        pf = self.data / "preflight.json"
        if pf.is_file():
            e = self._json("preflight.json")
            v.documents, v.pages = int(e["documents"]), int(e["estimate"]["pages"])
        return v

    def _current(self) -> str:
        order = ("facts", "destination", "pull", "preflight", "premise", "transcribe", "summarize", "render", "review")
        st = self._state()
        return next((s for s in order if st.get(s, {}).get("status") != "done"), "file")
