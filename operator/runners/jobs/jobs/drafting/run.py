"""`jobs draft <job_dir>`: one drafting job, pull to read-back, resumable.

The graph, per class::

    facts -> destination -> exemplar (the firm's own file, exemplar_gate.py)
      -> pull (privilege wall) -> preflight -> estimate
      -> [discovery responses: find the served sets in the file (served_find.py; SMD's hand
         served.json overrides), then plan from them (served.py); their stops end the job here;
         then scope, and the estimate over what its sets read (response_scope.py, response_cost.py)]
      -> transcribe -> digest (cited; a response job: each set's capped pack instead)
      -> [mediation brief: howell table] -> [court classes: caption read, record diff + corrections]
      -> per document (finish.py; one per set a discovery request names):
         compose -> audit -> repair -> reaudit -> final pass -> defined terms -> gate
         -> attach / reserve -> render -> [pleading paper, when asked] -> format check
      -> attorney notes from the final documents -> independent review (review.py)
      -> manifest -> file

    The attorney's OWN attached sets (placing.py): facts -> destination -> pull
      -> preflight -> caption -> each set placed verbatim in the caption
      -> [pleading paper] -> format check -> notes -> review -> manifest -> file

Every stage records itself in ``data/state.json``; a resume skips finished
stages and every paid stage resumes from its own artifacts. The run's dates are
frozen on the first attempt and the files rendered ONCE, so a resume after a
short read-back files the same bytes.

Reused from the demand job, read-only, where the code is kind-agnostic (and
pinned by ``tests/test_drafting_demand_contract.py``): ``facts``, ``pull``,
``preflight``, ``transcribe``, ``summarize``, ``finalpass``, ``quotefix``,
``gate.strip_names``, ``deliver`` (manifest, plain render, upload), and the
draft helpers in ``compose.py``. The demand-shaped parts (its job envelope, its
firm config, its drafter, its gate sources) have drafting's own copies here.

Outcomes (the drafting ledger, the same edges as demand's):

* ``delivered``: the document and its attorney notes passed the independent
  review, are on the matter, and were read back by file id, size and sha256;
  the verdict carries the ``proof`` block the daemon requires (2026-10-13).
* ``held``: the FILE or the REQUEST needs a person, nothing was filed: the
  matter id does not carry the number asked for, the destination is neither
  the matter nor an authored rehearsal matter, the file has nothing to draft
  from, privileged text reached the draft, or a same-named folder is already
  on the matter. Final; the reply relays the reason.
* ``failed``: OUR machinery (a read that did not finish, a limit, a truncated
  or unfinished stage, a gate or format refusal of our own output, a short
  read-back): resumable, no client message, SMD alerted. ``review_held``
  (the review found a MUST-FIX; SMD redoes or releases it) and
  ``readback_mismatch`` (the bytes on the matter are not ours) are failures
  of this kind too.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .. import firm_wording, limits as limits_mod, paid, proof_mode, request_additions, request_size, stop_request
from ..filing import EXIT_MARKED, EXIT_PRE_FLAG, EXIT_SEND_UNKNOWN
from ..demand import deliver, preflight, pull, summarize, transcribe
from ..demand.firm import DemandFirm
from operator_connector_sdk.library import readers

from ..attorneys.seat import roster_for
from ..matter import store as page_store_mod
from ..proof import readback as readback_mod, review as proof_review
from . import (
    attorney_voice,
    caption as caption_mod,
    caption_stage,
    compose,
    exemplar_gate,
    exhibit_stage,
    firm as firm_mod,
    firm_rules,
    howell,
    job as job_mod,
    library_pick,
    repair_guard,
    response_scope,
    review as review_mod,
    review_first,
    served as served_mod,
)
from .evidence_lane import CHARGES_LINE, EvidenceLane
from .folder import TITLES as TITLES, date_stamp
from .forms import lane_hook as form_hook
from .placing import Placing
from .rulebook import left_notes
from .run_ask import DoorwayAsk
from .run_free import RESPONSE as RESPONSE, FreeStages
from .served_plan import DiscoveryPlan
from .outcome import REASON, DraftingFailed, DraftingHold, Verdict


CHUNK_CHARS = 120_000
CONCURRENCY = 4
#: state.json and the job-level artifacts are written one at a time (units draft at once).
_STATE_LOCK = threading.RLock()
DIGEST_MAX_TOKENS = 64_000
SHORT = "stage_unfinished: file: the read-back is short after its retries; the files may still be materializing"
#: The digest compose reads, condensed under this many characters (about 400K
#: tokens, under demand's 2M-character lever): with the house style, the
#: skeleton, one exemplar and the context, the compose request stays under
#: compose.COMPOSE_INPUT_MAX_CHARS, which compose asserts before any call.
DIGEST_BUDGET_CHARS = 1_600_000
COURT_CLASSES = ("mediation_brief", "discovery_set", "discovery_response")
CHARGES_CLASSES = ("mediation_brief", "memo")
CONDENSE_PROMPT = (
    "Condense these record digests to about the target length. Keep every citation exactly as written, every "
    "date, figure and name; drop repetition only. Never add a fact. Time window: {{WINDOW}}."
)


def demand_view(firm: firm_mod.DraftingFirm) -> DemandFirm:
    """The drafting inputs in the shape demand's kind-agnostic stages read
    (pull's selection and privilege wall, preflight's estimate). The levers are
    drafting's own constants; premise scanning is a demand concept and is
    empty; condense is estimated at the digest rate (an over-estimate)."""
    b = firm.data["budget"]
    return DemandFirm(
        root=firm.root,
        data={
            "firm": firm.data["firm"],
            "privilege": firm.data["privilege"],
            "selection": firm.data["selection"],
            "budget": {**b, "usd_per_million_condense_chars": b["usd_per_million_chars"]},
            "premise": {"scan": {}},
            "levers": {
                "chunk_chars": CHUNK_CHARS,
                "concurrency": CONCURRENCY,
                "digest_max_tokens": DIGEST_MAX_TOKENS,
                "compose_max_tokens": DIGEST_MAX_TOKENS,
                "digest_budget_chars": DIGEST_BUDGET_CHARS,
            },
        },
    )


def rules_for_job(run: Any) -> dict[str, Any]:
    """The firm's layout rules this job follows. None for a revision: it edits
    the attorney's accepted file, and only as he asked (``revise/inplace.py``)."""
    return {} if run.job.revise else firm_rules.start(run)


#: What a cap hold calls the cost cap SMD set for this one job (the envelope's
#: ``cap_cents``). The firm's guard keeps its own words.
JOB_CAP_LABEL = "the cost cap SMD set for this job"
#: The refusal of a job whose SMD cap is above the firm's ``per_job_cap_usd``:
#: a per-job cap only lowers the firm's, so the job runs nothing and SMD resubmits (not under proceed).
CAP_OVER_FIRM = (
    "per_job_cap_usd: the cost cap SMD set for this job is above the firm's per-job cost cap; "
    "the package was not started"
)


class DraftingRun(EvidenceLane, Placing, DiscoveryPlan, FreeStages, DoorwayAsk):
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
        reexec: Callable[[], None] | None = None,
    ) -> None:
        #: Replaces this process with a fresh one on the same job (the CLI's
        #: os.execv); None in tests and dry runs. See ``_walk``.
        self.reexec = reexec
        self.job = job_mod.load(job_dir)
        self.firm = firm_mod.load(inputs_dir)
        self.dview = demand_view(self.firm)
        self.cls = self.job.document_class
        self.data = self.job.data
        self.data.mkdir(parents=True, exist_ok=True)
        self.log = log
        b = self.firm.data["budget"]
        firm_cap = float(b["per_job_cap_usd"])
        #: Set when SMD's per-job cap is above the firm's: ``run`` refuses before anything is paid.
        self.cap_over_firm = self.job.cap_cents is not None and self.job.cap_cents / 100 > firm_cap
        smd_cap = self.job.cap_cents is not None and not self.cap_over_firm
        session = paid.open_session(
            self.data,
            paid.Caps(
                cap_usd=self.job.cap_cents / 100 if smd_cap else firm_cap,
                cap_label=JOB_CAP_LABEL if smd_cap else "the job's cost cap",
                monthly_budget_usd=float(b["monthly_budget_usd"]),
                usd_per_scanned_page=float(b["usd_per_scanned_page"]),
                month_cents_used=self.job.month_cents_used,
            ),
            pricing=pricing,
            usd_per_million_chars=float(b["usd_per_million_chars"]),
            client=client,
            log=log,
            before_request=lambda stage: self.limits.check_each_call(self.budget.refresh(), stage),
        )
        self.pricing, self.budget, self.limits, self.doorway = (
            session.pricing,
            session.budget,
            session.limits,
            session.doorway,
        )
        # A job whose exhibits were priced in runs under the firm's exhibit job cap (exhibit_stage.py).
        exhibit_stage.resume_cap(self)
        self._seat_factory, self._seat = seat_factory, None
        self.date_stamp = self._frozen_date(today())
        self.readback_pause = readback_pause
        self.notes: list[str] = []
        #: What the note with the document says about the rules (firm_rules.py).
        self.rule_notes: list[str] = []
        #: The firm's installed layout rules this job follows (firm_rules.py). Laid
        #: when the request door closes (``_close_request``): which paper the rules
        #: are proven on is the request's to say, so it is read behind the door too.
        self.rule_layout: dict[str, Any] = {}
        self._door_closed = False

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

    def _put(self, key: str, value: Any) -> None:
        # Units draft at once (finish.UNITS_AT_ONCE): one read-modify-write of state.json at a time.
        with _STATE_LOCK:
            st = self._state()
            st[key] = value
            tmp = self.data / "state.json.tmp"
            tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
            tmp.replace(self.data / "state.json")

    def _done(self, stage: str, **info: Any) -> None:
        self._put(stage, {"status": "done", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info})

    def _close_request(self) -> None:
        """From here the request is read, so it stops taking additions; what was
        added before this is in the job file (``request_additions.py``). Called
        before the first stage that reads the request on every path of the walk
        (a stage that decides from it what to draft, on which parties, on which
        paper); once per process, a second call changes nothing.

        2026-12-04 (review DC1): a discovery set's plan was frozen from the
        request before the door closed, so "also requests for admission" was
        answered as reaching the job and never drafted. The suite holds every
        walk to it (``tests/conftest.py``, ``RequestBehindTheDoor``).

        A door this process cannot open (2026-11-24: a root-made lock, mode 0640)
        is a named, resumable failure: every paid stage is kept, and the next
        attempt opens it because the daemon hands the job dir to the child first."""
        if self._door_closed:
            return
        try:
            request_additions.close_door(self.job.job_dir)
        except request_additions.DoorUnopenable as exc:
            raise DraftingFailed(f"request_door_unopenable: {exc.strerror}; resume keeps the paid stages") from None
        self.job = job_mod.load(self.job.job_dir)
        self._door_closed = True
        self.rule_layout = rules_for_job(self)

    def _exemplar(self, who: Any) -> None:
        """The firm's own file for this class, or the job stops here, before
        anything is paid (exemplar_gate.py). Asked on every attempt, because it
        costs nothing and a file withdrawn since the last attempt must stop the
        job here, not at render after the spend; a stop leaves the stage not
        done, so the job is reported at it."""
        passed = self._is_done("exemplar")
        # Past the gate before: a stage after it is done, and may have been paid
        # for. Read from what is done, never from where the job now stands, which
        # a failed gate sets back to "exemplar" on the next attempt.
        before = {"facts", "destination", "exemplar"}
        resumed = any(
            isinstance(v, dict) and v.get("status") == "done" and k not in before for k, v in self._state().items()
        )
        try:
            exemplar_gate.require(self, who, tail=exemplar_gate.ON_RESUME if resumed else exemplar_gate.BEFORE_SPEND)
        except DraftingFailed:
            self._put("exemplar", {"status": "failed", "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
            raise
        if not passed:
            self._done("exemplar")

    def _is_done(self, stage: str) -> bool:
        return self._state().get(stage, {}).get("status") == "done"

    def _frozen_date(self, t: time.struct_time) -> str:
        stamp = self._state().get("date")
        if not stamp:
            stamp = date_stamp(t)
            self._put("date", stamp)
        return str(stamp)

    def _json(self, name: str) -> Any:
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def _atomic(self, name: str, text: str) -> None:
        """Every artifact a resume trusts is written whole or not at all."""
        with _STATE_LOCK:
            tmp = self.data / f".{name}.tmp"
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.data / name)

    def _write(self, name: str, obj: Any) -> None:
        self._atomic(name, json.dumps(obj, indent=1))

    def _stage(self, name: str, fn: Callable[[], Any]) -> None:
        if self._is_done(name):
            return
        stop_request.check(name)  # the Machine-stop checkpoint: every earlier stage is on disk
        t0 = time.time()
        # The stage now running, for the daemon's progress note (drafting/progress.py).
        self._put("current", {"stage": name, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0))})
        self.log(f"[{name}] start")
        fn()
        self._done(name, seconds=round(time.time() - t0, 1))

    @property
    def _title(self) -> str:
        return TITLES[self.cls]

    # ---- paid stages -----------------------------------------------------------------
    def _digest(self) -> str:
        p = self.data / "digest.md"
        if p.is_file():
            return p.read_text(encoding="utf-8")
        chunks = summarize.build_chunks(summarize.corpus_files(self.data), CHUNK_CHARS)
        s = summarize.Summarizer(
            self.data,
            self.doorway,
            self.firm.model("digest"),
            self.firm.prompt(self.cls, "digest"),
            DIGEST_MAX_TOKENS,
            CONCURRENCY,
            self.log,
        )
        out = summarize.condense(
            s.run(chunks),
            DIGEST_BUDGET_CHARS,
            self.doorway,
            self.firm.model("digest"),
            CONDENSE_PROMPT,
            CONCURRENCY,
            self.log,
        )
        self._atomic("digest.md", out)
        return out

    def _packs(self) -> str:
        p = self.data / "digest.md"
        if not p.is_file():
            plan = self._state()["units"]
            self._atomic("digest.md", response_scope.write_packs(self.data, plan, self._json("facts.json")))
        return p.read_text(encoding="utf-8")

    def _howell(self) -> None:
        try:
            rows, notes = howell.extract(self.data, self.doorway, self.firm.model("digest"), CONCURRENCY, self.log)
        except howell.ExtractionError as exc:
            raise compose.DraftingError(f"howell: {exc}") from None
        unmatched: list[str] = []
        table = howell.build(rows, self._json("facts.json").get("medicals") or [], unmatched)
        notes += [f"not on the Medicals tab, left out of the charges table: {u}" for u in unmatched]
        self._write("howell.json", {"table": table, "notes": notes})

    def _caption(self) -> None:
        try:
            out = caption_stage.run(
                self.data,
                self.doorway,
                self.firm,
                self.seat,
                self.job.matter_id,
                self._json("facts.json"),
                self.job.requester,
                self.log,
                roster=roster_for(self),  # the job's one roster read (attorneys/seat.py)
                request=self.job.request_text,  # a party it names that the caption omits: read the next document
            )
        except caption_mod.RecordUnreadable as exc:
            raise DraftingFailed(f"record_unreadable: the matter record's caption fields: {exc}") from None
        self._write("caption.json", out)

    def _context(self) -> list[str]:
        f = self._json("facts.json")
        rec = [
            f"{label}: {f.get(key)}"
            for key, label in (
                ("client_name", "client"),
                ("matter_number", "matter number"),
                ("date_of_loss", "date of loss"),
                ("responsible_attorney", "responsible attorney"),
            )
            if f.get(key)
        ]
        out = [
            "THE MATTER RECORD (structured fields read by code; cite as 'matter record'):\n"
            + "\n".join(f"- {r}" for r in rec)
        ]
        if (self.data / "caption.json").is_file():
            out += caption_stage.context(self._json("caption.json"))
        table = self._json("howell.json")["table"] if (self.data / "howell.json").is_file() else []
        if table and self.evidence.ledger:
            out.append(CHARGES_LINE)
        elif table:
            out.append(
                "THE CHARGES TABLE (computed by code from the bills, EOBs, liens, ledgers and the Medicals tab; "
                "each cell names its source document; paid is the Howell figure; place it and use its figures "
                "exactly; never compute a figure it does not carry; a {{NOT IN RECORD}} cell stays a marker):\n\n"
                + howell.markdown(table)
            )
        return out

    def _corpus_text(self) -> str:
        return "\n".join(
            Path(r["text_path"]).read_text(encoding="utf-8", errors="replace")
            for r in summarize.corpus_files(self.data)
        )

    def _file(self) -> Verdict:
        stop_request.check_smd("file")  # SMD stopped it: nothing reaches the matter
        manifest = json.loads((deliver.out_dir(self.data) / "upload_manifest.json").read_text(encoding="utf-8"))
        if proof_mode.active():  # a proof run stops here: the rendered files stay under out/ (proof_mode.py)
            return Verdict(
                proof_mode.OUTCOME,
                stage="file",
                files=[{"name": m["name"], "size": m["bytes"], "role": m.get("role")} for m in manifest],
            )
        # The ledger path's first briefs stop here for SMD (review_first.py).
        released = review_first.gate(
            self.evidence.review_first, self.job.ledger_releases, self.job.job_dir, self.data, manifest
        )
        form_released = form_hook.first_set_gate(self, manifest)  # the first form set, too (forms/lane_hook.py)
        kw = {} if self.readback_pause is None else {"pause": self.readback_pause}
        rec = deliver.file_to_matter(self.data, self.seat, self.job.file_to_id, self.log, **kw)
        if rec["exit"] == 1 and str(rec.get("said") or "").startswith("readback_mismatch:"):
            raise DraftingFailed(str(rec["said"]))  # the upload stage's sha read-back: not our bytes
        if rec["exit"] == 1:
            raise DraftingHold(f"filing_refused: {rec.get('said') or 'the upload stage refused'}")
        # A send of unknown outcome, or a record older than the sent flag: a person
        # reads the folder, so neither is a short read-back (review 2026-12-04).
        if rec["exit"] == EXIT_SEND_UNKNOWN:
            raise DraftingFailed(f"filing_send_unknown: {deliver.unresolved(rec['exit'])}")
        if rec["exit"] == EXIT_MARKED:  # a mark of ours left in a Word file: nothing was filed (filing.marked)
            raise DraftingFailed(deliver.marked_reason(rec))
        if rec["exit"] == EXIT_PRE_FLAG:
            raise DraftingFailed(f"filing_record_predates: {deliver.unresolved(rec['exit'])}")
        if rec["exit"] != 0:
            raise DraftingFailed(SHORT)
        # Proven, not claimed (2026-10-13): every filed file downloaded by id
        # and its sha256 compared with the bytes built.
        try:
            proof = deliver.prove(self.data, self.seat, self.job.file_to_id, rec, manifest, self.log, **kw)
        except readback_mod.ReadbackMismatch as exc:
            raise DraftingFailed(f"readback_mismatch: {exc.name}: {exc.why}") from None
        except readback_mod.ReadbackShort:
            raise DraftingFailed(SHORT) from None
        rv = review_mod.load(self.data) or {}
        proof.update(review="released" if rv.get("released") else "passed", review_model=str(rv.get("model") or ""))
        rows = self.served_outcomes()
        if rows is not None:
            # Every served set, filed or being prepared by us: what the
            # delivered reply lists (served.py).
            served_mod.write_outcomes(self.data, rows)
        return Verdict(
            "delivered",
            stage="file",
            # Exhibits held first (SMD paged, its code read by the hourly triage), then a set already
            # drafted on the matter (named in the reply), then a firm rule's defect or a firm rule left
            # (``rulebook/left_notes``; the triage names every code it carries, review F1).
            reason=left_notes.compose(
                left_notes.kept(self.data), exhibit_stage.held(self.data), served_mod.prior_reason(rows or [])
            ),
            folder_id=str(rec.get("folder_id")),
            files=[{"name": m["name"], "size": m["bytes"], "role": m.get("role")} for m in manifest],
            proof=proof,
            smd_released=released or form_released,
            smd_released_class=form_hook.FORM_SET if form_released else "",
            served_sets=rows or [],
        )

    def _walk(self) -> Verdict:
        if self._is_done("manifest"):
            return self._file()
        self._stage("facts", self._facts)
        self._check_facts()
        self._stage("destination", self._destination)
        f = self._json("facts.json")
        reader = readers.reader_for(self.cls)  # the registry's reader of this class
        firm_wording.freeze_or_hold(self.data, self.cls, f, DraftingHold, reader)  # before anything is paid
        who = library_pick.matter_attorney_or_stop(self)  # who signs is settled before anything is paid, too
        self._exemplar(who)
        self._stage(
            "pull",
            lambda: pull.run(
                self.seat,
                self.job.matter_id,
                self.dview,
                set(f.get("client_emails") or []),
                self.data,
                self.log,
                progress=True,  # the pull's n of N, for the progress note (drafting/progress.py)
            ),
        )
        self._stage("preflight", self._preflight)
        if self.placing():
            # The attorney's own sets: no transcription, no digest, no compose.
            # The caption is read off the court's paper; his text is placed as
            # it is (placing.py). The caption read looks for every party the request names.
            self._close_request()
            self._stage("caption", self._caption)
            self._place_finish()
            return self._file()
        self._before_the_read()
        transcribing = not self._is_done("transcribe")
        self._stage(
            "transcribe",
            lambda: transcribe.run(
                self.data,
                self.doorway,
                self.firm.model("transcription"),
                self.log,
                CONCURRENCY,
                matter_id=self.job.matter_id,
                lane="drafting",
                record_to=self.job.job_dir / page_store_mod.RECORD,
            ),  # fmt: skip
        )
        if transcribing and self.reexec is not None:
            # Reading page images grows the heap far past what the rest of the
            # job needs, and the process does not give it back: a 1,083-page
            # file was killed at its 1 GiB cap while rendering, long after the
            # images were done with. Every stage so far is on disk, so a fresh process picks up
            # at the next one with none of that heap.
            self.log("  transcription done; continuing in a fresh process")
            self.reexec()
        client = set(f.get("client_emails") or [])
        self._stage("wall-transcribed", lambda: preflight.wall_printed_emails(self.data, self.dview, client, self.log))
        if self.evidence.ledger:
            # The evidence-first path (evidence_lane.py): the whole file read
            # into verified facts; digest.md is the fact index's text.
            digest = self.evidence_digest()
        elif self.cls == RESPONSE:
            # PR3 hook: no whole-file digest; each unit composes from its own pack,
            # after the exhibit PDFs are built (exhibit_stage.py), so no response cites a page left out.
            self._exhibits()
            digest = self._packs()
        else:
            digest = self._digest()
        # Measured, never refused: digest cites spanning a block of pages
        # rather than the fact's own page (summarize.cite_widths).
        self._done("summarize", **summarize.cite_widths(digest))
        # What a repair is checked against, read while no repair is waiting (repair_guard).
        self._stage("repair_index", lambda: repair_guard.prebuild(self.data, digest, self._corpus_text(), self.log))
        if self.cls in CHARGES_CLASSES:
            self._stage("howell", self._howell)
        # The caption read looks for every party the request names, and compose reads all of it.
        self._close_request()
        if self.cls in COURT_CLASSES:
            self._stage("caption", self._caption)
        # Behind the door: a request naming another attorney takes that attorney's rules (attorney_voice.py).
        attorney_voice.refreeze_for_named(self, self._state())
        firm_wording.refresh(self.data, self._state())  # a rule recorded since the job froze, before it drafts
        self._finish(digest)
        return self._file()

    def run(self) -> Verdict:
        try:
            if self.cap_over_firm and not self.limits.lifted:  # no cap binds under limits.mode: proceed
                raise limits_mod.LimitHold(limits_mod.CAP_SETTING, CAP_OVER_FIRM)
            v = self._walk()
        except limits_mod.LimitHold as hold:
            v = Verdict("failed", stage=hold.setting, reason=f"limit: {hold.reason}")
        except request_size.RequestTooLarge as exc:  # our machinery's: failed, resumable, SMD told, the firm not
            v = Verdict("failed", stage=self._at(), reason=str(exc))
        except DraftingHold as h:
            v = Verdict("held", stage=self._at(), reason=str(h))
        except DraftingFailed as exc:
            v = Verdict("failed", stage=self._at(), reason=str(exc))
        except compose.DraftingError as exc:
            v = Verdict("failed", stage=self._at(), reason=f"stage_unfinished: {self._at()}: {exc}")
        except Exception as exc:  # noqa: BLE001 - the verdict carries a sentence; the trace goes to the log
            self.log(traceback.format_exc())
            v = Verdict(
                "failed",
                stage=self._at(),
                reason=f"unexpected: {type(exc).__name__} at {self._at()}: {str(exc)[:300]}",
            )
        if v.reason and not REASON.match(v.reason):  # a missed code is still never client text first
            v.reason = f"unexpected: {v.reason}"
        v.document_class = self.cls
        v.dollars = round(self.budget.refresh(), 4)
        if v.proof is not None:
            v.proof["review_cents"] = proof_review.stage_cents(self.budget.by_stage)
        if (self.data / "caption.json").is_file():
            cap = self._json("caption.json")
            v.caption_discrepancies = cap["discrepancies"]
            v.caption_corrections = list(cap.get("corrections") or [])
            v.caption_restore_incomplete = list(cap.get("restore_incomplete") or [])
            if v.caption_restore_incomplete and v.outcome != "held":
                # SMD's alarm: a delivered reply never relays the reason; a held
                # one does, so a held job carries it in its own field only.
                lost = "caption_restore_incomplete: " + "; ".join(v.caption_restore_incomplete)
                v.reason = f"{lost} | {v.reason}" if v.reason else lost
        v.markers = list(self._state().get("render", {}).get("markers") or [])
        if (self.data / "preflight.json").is_file():
            e = self._json("preflight.json")
            v.documents, v.pages = int(e["documents"]), int(e["estimate"]["pages"])
        return v

    def _at(self) -> str:
        """``_current`` for a verdict: a stage reader that itself raises names no
        stage, so the job still ends failed with its reason, never uncaught."""
        try:
            return self._current()
        except Exception:  # noqa: BLE001 - the reason already carries the error
            return "unknown"

    def _current(self) -> str:
        mid = ("evidence-extract", "evidence-verify", "evidence-images", "index") if self.evidence.ledger else ()
        plan = ("find", "plan", "scope") if self.cls in served_mod.PLANNED_CLASSES else ()
        head = (
            "facts",
            "destination",
            "exemplar",
            "pull",
            "preflight",
            *plan,
            "transcribe",
            *mid,
            "summarize",
            "howell",
            "caption",
        )
        st = self._state()
        skip = {"howell"} if self.cls not in CHARGES_CLASSES else set()
        skip |= {"caption"} if self.cls not in COURT_CLASSES else set()
        order = [s for s in head if s not in skip]
        for u in self.units() if "units" in st else []:
            # The ledger path's audit is the source check (evidence_lane.py).
            audited = ("check",) if self.evidence.ledger else ("audit",)
            per_unit = ("placed",) if self.placing() else ("compose", *audited, "finalpass", "gate", "rendered")
            order += [u.stage(s) for s in per_unit]
        order += ["review", "manifest"]
        later = order[order.index("exemplar") + 1 :]
        if "exemplar" not in st and any(st.get(s, {}).get("status") == "done" for s in later):
            order.remove("exemplar")  # a job written before the gate existed: past it, never at it
        return next((s for s in order if st.get(s, {}).get("status") != "done"), "file")
