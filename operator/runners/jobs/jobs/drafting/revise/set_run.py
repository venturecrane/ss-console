"""`jobs draft <job_dir>` for a revision of EVERY filed discovery response of a
request: the firm's standing rules made in each filed document, as new versions
of the same files.

WHY (2026-11-21). An attorney replied in a discovery draft's thread "apply all
new rules to the already prepared responses". The request had filed three
documents (form, special, production), later jobs had re-filed into the same
file ids, and the revise runner edited ONE filed draft, so the broker sent the
reply to a fresh draft instead. The broker now names every filed draft of the
request once, by file id, from the newest delivery proof of each
(``revise.units``); this runs today's revise stages once per unit.

The graph::

    destination -> facts (the attorney the rules are scoped by; $0)
      -> revise-rules (the rules in force, frozen; each a checklist item whose
         source is its rule id) -> revise-base (per unit, under
         ``data/units/<k>/``: the file AS IT IS NOW downloaded by id, its version
         pinned, proven to write back element for element, its responses pinned
         to their request numbers, against the served set when one is kept)
      -> revise-estimate (every unit's calls priced under REVISE_CAP_USD before
         the first) -> revise-values (per unit in scope: the model names values,
         never words) -> revise-render (per unit: code writes the firm's exact
         phrases, the edit made IN the file and proven, the format check)
      -> manifest -> file

WHICH DOCUMENTS: the set types the request names as the documents to change,
or every one when it names none; a set named only in an aside or as where
something already is does not count (``set_units.in_scope``); which responses and which phrase: the model's
values, checked by code (``rules.check``). Nothing staff wrote changes except
where a rule's value lands; a rule that would contradict a response is a
conflict, named in the job's notes (``data/revise-set-notes.md``), never applied.

ALL OR NOTHING BEFORE FILING: every unit is edited, proven and format-checked
before the first upload; one failure fails the job with nothing filed. A file
staff saved again since its base was read is read again, the same values made
on the new version and proven again, never written over (:meth:`_rebase`).
Once uploads start, ``versions.json`` records each unit done, and a resume
files the rest.

It never transcribes or digests the matter file. A change that asks for an
answer written from the records reads the delivering job's records, or, when
those were wiped, pulls the matter's file again and reads its text layer, at $0
(``write_asks``).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from operator_connector_sdk.library import readers

from ... import firm_wording, proof_mode
from ...limits import CAP_SETTING, LimitHold
from ...proof.readback import remote_sha
from ...demand import deliver
from .. import review as review_mod, rules_uncoded
from ..outcome import DraftingFailed, DraftingHold, Verdict
from ..rulebook import hook as rule_hook, left_notes
from ..served import stop_note
from ..paper import carry, target as tg
from . import book_run as br, checklist as ck, exhibits_run, fetch_filed, rules as rules_mod, set_units as su
from . import staff_kept, versions
from .run import ReviseRun

STAGES = (
    "destination",
    "facts",
    "revise-rules",
    "revise-base",
    "revise-exhibits",
    "revise-estimate",
    "revise-values",
    "revise-render",
    "manifest",
)
NOTES = "revise-set-notes.md"
#: How many times a file staff keeps saving is read again before the job holds.
REBASES = 2


class ReviseSetRun(ReviseRun):
    def __init__(self, job_dir: Path, **kw: Any) -> None:
        super().__init__(job_dir, **kw)
        if "units" not in self.revise:
            raise DraftingFailed("unexpected: ReviseSetRun on a revise block without units")
        self.units: list[dict[str, Any]] = self.revise["units"]
        # What an exhibit build already spent raises the revision's cap by as much (``exhibits_run``).
        exhibits_run.resume_cap(self)

    # ---- plumbing ---------------------------------------------------------------
    def _udir(self, k: int) -> Path:
        d = self.data / "units" / f"{k:02d}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _ujson(self, k: int, name: str) -> Any:
        p = self._udir(k) / name
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    def _uwrite(self, k: int, name: str, obj: Any) -> None:
        tmp = self._udir(k) / f".{name}.tmp"
        tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
        tmp.replace(self._udir(k) / name)

    def _rules_in_force(self) -> list[dict[str, Any]]:
        return list(self._json("rules-in-force.json")["rules"])

    def _unit_rules(self, k: int, doc: tg.Document) -> list[dict[str, Any]]:
        """The rules in force that bind document ``k``: its own set type's."""
        return firm_wording.covering(
            self._rules_in_force(), self.cls, self._hint(k) or doc.set_type or None
        )  # the plan's set type first

    def _scoped(self) -> list[int]:
        return [k for k in range(len(self.units)) if (self._ujson(k, "base.json") or {}).get("in_scope")]

    def _doc(self, k: int) -> tg.Document:
        return tg.read((self._udir(k) / "base.md").read_text(encoding="utf-8"), self._hint(k))

    def _hint(self, k: int) -> str | None:
        """The kind unit ``k`` was delivered as: read only for a bare interrogatory heading."""
        return self.units[k].get("set_type") or None

    def _version(self, file_id: str) -> str:
        return str((self.seat.file_meta(self.job.file_to_id, file_id) or {}).get("versionId") or "")

    # ---- stages -----------------------------------------------------------------
    def _rules(self) -> None:
        """The rules in force for discovery responses, frozen; each one a
        checklist item sourced by its rule id. None the firm wrote words for: held."""
        firm_wording.freeze_or_hold(
            self.data, self.cls, self._json("facts.json"), DraftingHold, readers.reader_for(self.cls)
        )
        # Every rule the job froze: each document takes only its set type's (``_unit_rules``).
        frozen = firm_wording.frozen(self.data)
        # The firm-rules stage applies rules with or without quoted words: none is set aside.
        can, cannot = (frozen, []) if br.on(self) else rules_mod.writable(frozen)
        self._write("rules-in-force.json", {"rules": can, "without_wording": [r["rule_id"] for r in cannot]})
        self._write("checklist.json", {"items": [i.to_dict() for i in ck.rule_items(can)]})
        if not can and not br.on(self):
            raise DraftingHold(
                "revise_unchanged: no new versions were filed, because no standing rule of the firm's for "
                "discovery responses gives the exact wording to use"
                + (f" ({len(cannot)} rule(s) state what to do without the words)" if cannot else "")
            )

    def _fetch(self, k: int) -> str:
        """Unit ``k``'s file as it is now, to ``filed.docx``: the version pinned."""
        u = self.units[k]
        fetch_filed.registered_word(u["name"], u["name"])  # a .pdf unit is never saved as filed.docx
        for _ in range(2):  # the version read on both sides of the download is the one pinned
            before = self._version(u["file_id"])
            # However the firm last saved it, opened as Word (``fetch_filed``).
            fetch_filed.fetch(self.seat, self.job.file_to_id, u["file_id"], self._udir(k) / "filed.docx", u["name"])
            fetch_filed.word_only(self._udir(k) / "filed.docx", u["name"])
            if before and before == self._version(u["file_id"]):
                return before
        raise DraftingFailed(f"stage_unfinished: revise-base: {u['name']} kept changing while it was read")

    def _base_unit(self, k: int) -> None:
        u = self.units[k]
        d = self._udir(k)
        before = self._fetch(k)
        try:
            md, doc = su.read_base(d / "filed.docx", d, self._hint(k))
        except su.BaseUnproven as exc:
            raise tg.held("unread", f"{u['name']}: {exc}") from None
        paper = self._paper(k, doc)
        if doc.is_index:
            (d / "base.md").write_text(md, encoding="utf-8")  # its lines follow its production document's
            self._keep_index(k, u, before, paper)
            return
        if u["set_type"] and doc.set_type != u["set_type"]:
            raise tg.held(
                "structure_change",
                f"{u['name']} is headed as {doc.set_type or 'mixed'} responses, delivered as {u['set_type']}",
            )
        served = su.served_numbers(su.prior_records(self.data), u["name"], doc.set_type)
        off = tg.numbered_as_served(doc, served)
        if off:
            raise tg.held("structure_change", f"{u['name']}: {off[0]}")
        (d / "base.md").write_text(md, encoding="utf-8")
        sha = fetch_filed.matter_sha(d / "filed.docx")
        prev = self._ujson(k, "base.json") or {}
        self._uwrite(
            k,
            "base.json",
            {
                "file_id": u["file_id"],
                "name": u["name"],
                "version": before,
                "sha256": sha,
                "set_type": doc.set_type,
                "numbers": doc.numbers,
                "served_pinned": served is not None,
                "newer_than_delivery": sha != u["sha256"],
                "in_scope": prev.get("in_scope", True),
                "rebased": int(prev.get("rebased") or 0),
                **paper,
                **({"paired": prev["paired"]} if "paired" in prev else {}),
            },
        )

    def _paper(self, k: int, doc: tg.Document) -> dict[str, Any]:
        """Unit ``k``'s file as the paper reader reads it (``carry.read_filed``):
        the parts holding Word tracked changes. Where it reads, the two readings
        must name the same responses: a file they read apart is one code cannot
        vouch for, held when the unit is in scope (``_base``)."""
        got = carry.read_filed(self._udir(k) / "filed.docx")
        if got.numbers is not None and list(got.numbers) != doc.numbers:
            return {"unread": "the paper reader and the response reader read different responses"}
        return {"revised": list(got.revised)} if got.revised else {}

    def _keep_index(self, k: int, u: dict[str, Any], version: str, paper: dict[str, Any]) -> None:
        """A delivered file that is only an Index of Exhibits: never a failure of
        the request (2026-11-23: 4 of 7 real requests failed on one). It is kept
        as filed; its lines are not revised yet, and the notes say so."""
        sha = fetch_filed.matter_sha(self._udir(k) / "filed.docx")
        kept = {x: v for x, v in (self._ujson(k, "base.json") or {}).items() if x in ("paired", "rebased")}
        self._uwrite(
            k,
            "base.json",
            {"file_id": u["file_id"], "name": u["name"], "version": version, "sha256": sha, "set_type": "",
             "index": True, "numbers": [], "in_scope": False, "newer_than_delivery": sha != u["sha256"], **paper,
             **kept},
        )  # fmt: skip

    def _base(self) -> None:
        for k in range(len(self.units)):
            self._base_unit(k)
        bases = [self._ujson(k, "base.json") for k in range(len(self.units))]
        kinds = [b["set_type"] for b in bases]
        flags = [on and not b.get("index") for on, b in zip(su.in_scope(self.job.request_text, kinds), bases)]
        for k, on in enumerate(flags):
            self._uwrite(k, "base.json", {**self._ujson(k, "base.json"), "in_scope": on})
        if br.on(self):
            br.pair_indexes(self)
            br.notes_base(self)
        if not any(flags):
            raise DraftingHold(
                "revise_unchanged: no new versions were filed, because the request names no kind of response "
                "this request filed"
            )
        unread = [
            f"{self.units[k]['name']}: {b['unread']}" for k, b in enumerate(bases) if flags[k] and b.get("unread")
        ]
        if unread:
            raise tg.held("unread", "; ".join(unread))
        self._uncoded()
        self.log(f"  base: {len(self.units)} filed document(s), {sum(flags)} in scope")

    def _uncoded(self) -> None:
        """A document in scope carrying a firm rule no code applies yet stops
        the change before anything is paid, as a first draft stops
        (``rules_uncoded.before_spend``; 2026-12-02: the change side had no such
        stop, so a changed document went back without the rule). The same
        ending, ``rule_uncoded``: SMD finishes it, the firm is told nothing new."""
        types = [str(self._ujson(k, "base.json").get("set_type") or "") for k in self._scoped()]
        planned = SimpleNamespace(
            data=self.data, firm=self.firm, units=lambda: [SimpleNamespace(variant=t) for t in types]
        )
        try:
            rules_uncoded.before_spend(planned)
        except DraftingFailed as exc:
            stop_note(self.job.job_dir, self.data, str(exc), served_shape=False)
            raise

    def _exhibits(self) -> None:
        """A production response with no Index of Exhibits: the first draft's
        exhibit build, priced before any read under its own limit; a hold is
        recorded and the revision goes on as without it (``exhibits_run``)."""
        if exhibits_run.wanted(self):
            exhibits_run.build(self)

    def _estimate_set(self) -> None:
        if br.on(self):
            chars = br.estimate(self)
        else:
            docs = {k: self._doc(k) for k in self._scoped()}
            unit_rules = {k: self._unit_rules(k, d) for k, d in docs.items()}
            chars = sum(rules_mod.plan_chars(unit_rules[k], d) for k, d in docs.items() if unit_rules[k])
        try:
            self._project(chars, "the set revision", calls=2 * len(self._scoped()), documents=len(self._scoped()))
        except LimitHold as exc:
            if exc.setting != CAP_SETTING:
                raise
            raise tg.held("over_cap", "the change costs more than the job's cap") from None

    def _values(self) -> None:
        if br.on(self):
            br.values(self)
            return
        ask = self._ask(self.firm.model("audit"))
        for k in self._scoped():
            if (self._udir(k) / "values.json").is_file():
                continue  # a resume: this document's values are already read
            doc = self._doc(k)
            rules = self._unit_rules(k, doc)
            try:
                # No rule binds this document's set type: nothing to ask, nothing changes.
                values, conflicts = rules_mod.ask_values(rules, doc, ask) if rules else ([], [])
            except rules_mod.ValuesRefused as exc:
                raise DraftingFailed(
                    f"revise_unchecked: the rule values for {self.units[k]['name']} were refused by code after "
                    f"its retry: {exc}"[:480]
                ) from None
            tmp = self._udir(k) / ".values.json.tmp"
            tmp.write_text(rules_mod.to_json(values, conflicts), encoding="utf-8")
            tmp.replace(self._udir(k) / "values.json")

    def _render_unit(self, k: int) -> dict[str, Any]:
        d = self._udir(k)
        br.readable(self, k)  # a staff save read again mid-job that the two readers read apart
        values, _conflicts = rules_mod.from_json((d / "values.json").read_text(encoding="utf-8"))
        # The firm's rules stage: a no-op unless phrase_book switches it on for revisions.
        base = rule_hook.at_revise(self, k, (d / "base.md").read_text(encoding="utf-8"), self._hint(k))
        try:
            rec = rules_mod.revise_one(
                base,
                d / "filed.docx",
                values,
                d / "out" / self.units[k]["name"],
                self.cls,
                self._fmt(),
                self._hint(k),
                tuple((self._ujson(k, "base.json") or {}).get("revised") or ()),
            )
        except su.Refused as exc:
            raise DraftingFailed(f"{exc.code}: {self.units[k]['name']}: {exc.why}; nothing was filed") from None
        if rec["out"]:
            blob = Path(rec["out"]).read_bytes()
            rec.update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
        rec["base_sha256"] = (self._ujson(k, "base.json") or {}).get("sha256")  # what it was built on (``_stale``)
        self._uwrite(k, "render.json", rec)
        return rec

    def _render_set(self) -> None:
        recs = br.render_set(self) if br.on(self) else {k: self._render_unit(k) for k in self._scoped()}
        self._write_notes()
        if not any(r["out"] for r in recs.values()):
            why = [s for r in recs.values() for s in r["skipped"]] + [
                f"{c.request} ({c.rule}): would contradict the response as written" for c in self._conflicts()
            ]
            raise DraftingHold(
                "revise_unchanged: no new versions were filed, because no filed response would change: "
                + ("; ".join(why) or "no rule applies to any response")[:400]
            )

    def _conflicts(self) -> list[rules_mod.Conflict]:
        out: list[rules_mod.Conflict] = []
        for k in self._scoped():
            p = self._udir(k) / "values.json"
            if p.is_file():
                out += rules_mod.from_json(p.read_text(encoding="utf-8"))[1]
        return out

    def _write_notes(self) -> None:
        """The job's notes: per document what changed, what was left and why."""
        if br.on(self):
            self._atomic(NOTES, br.notes(self))
            return
        lines = ["# The firm's standing rules, made in the filed responses", ""]
        left = self._json("rules-in-force.json").get("without_wording") or []
        if left:
            lines += [f"Not applied (the rule gives no exact words to write): {', '.join(left)}.", ""]
        for k, u in enumerate(self.units):
            base, rec = self._ujson(k, "base.json") or {}, self._ujson(k, "render.json") or {}
            lines.append(f"## {u['name']}")
            if base.get("index"):
                lines += ["An index of exhibits; left as filed (its lines are not revised in this version).", ""]
                continue
            if not base.get("in_scope"):
                lines += ["Not in this request's scope; left as filed.", ""]
                continue
            lines.append(f"Responses changed: {', '.join(rec.get('changed') or []) or 'none'}.")
            if base.get("newer_than_delivery"):
                lines.append("Revised on the version as the firm last saved it, not as delivered.")
            p = self._udir(k) / "values.json"
            for c in rules_mod.from_json(p.read_text(encoding="utf-8"))[1] if p.is_file() else []:
                lines.append(f"- Response {c.request}: rule {c.rule} not applied; it would contradict it ({c.why}).")
            lines += [f"- {s}" for s in rec.get("skipped") or []] + [""]
        self._atomic(NOTES, "\n".join(lines).rstrip() + "\n")

    def _changed_units(self) -> list[int]:
        return [k for k in range(len(self.units)) if (self._ujson(k, "render.json") or {}).get("out")]

    def _manifest_set(self) -> None:
        files = [("draft", Path(self._ujson(k, "render.json")["out"])) for k in self._changed_units()]
        deliver.write_manifest(deliver.out_dir(self.data), "", files)

    # ---- filing ----------------------------------------------------------------
    def _rebase(self, k: int, sent: dict[str, Any]) -> None:
        """A unit staff saved since its base was read, before its upload: read
        again, the same values made on the new version and proven again."""
        for _ in range(REBASES):
            base = self._ujson(k, "base.json")
            if sent.get(f"unit-{k}", {}).get("sent") or self._version(self.units[k]["file_id"]) == base["version"]:
                return
            self.log(f"  {self.units[k]['name']} was saved again since it was read: reading it again")
            prev = self._udir(k) / staff_kept.PREV_MD  # the version the plan was first made on
            if not prev.is_file():
                shutil.copyfile(self._udir(k) / "base.md", prev)
            self._base_unit(k)
            self._uwrite(k, "base.json", {**self._ujson(k, "base.json"), "rebased": int(base.get("rebased") or 0) + 1})
            self._rerender(k)
        if self._version(self.units[k]["file_id"]) != self._ujson(k, "base.json")["version"]:
            raise DraftingHold(
                f"filing_refused: {self.units[k]['name']} kept changing while the revision was made; nothing "
                "more was written"
            )

    def _rerender(self, k: int) -> None:
        if br.on(self):
            br.rebase(self, k)  # the stage's plan made again on the new version, never replayed on it
        else:
            self._render_unit(k)

    def _made_on(self, k: int, field: str, on: int) -> bool:
        """Unit ``k``'s output was made on unit ``on``'s base as it is now. A
        record written before the fingerprint was kept (a job in flight across
        that release) was made on the base it was written after: the stages
        never write a base again on resume, only ``_rebase`` does."""
        rec, b = self._ujson(k, "render.json") or {}, self._udir(on) / "base.json"
        if field in rec:
            return rec[field] == (self._ujson(on, "base.json") or {}).get("sha256")
        r = self._udir(k) / "render.json"
        return not b.is_file() or r.stat().st_mtime_ns >= b.stat().st_mtime_ns

    def _stale(self, k: int) -> bool:
        """Unit ``k``'s output was built on another base than ``base.json`` now
        holds. P0 (review, 2026-12-02): ``_rebase`` writes the new base before
        the new version is rendered, so a stop between the two left output made
        on the OLD base, and the resume filed it over the staff's save. An index
        file is stale too when its production document's base moved since it
        was rendered (a stop between the two renders of a rebase)."""
        if not self._ujson(k, "render.json"):
            return False
        if br.on(self) and not br.firm_checked(self._ujson(k, "render.json")):
            return True  # made by a release before the firm's-words check: made again (``rulebook.hook.FIRM_CHECK``)
        p = (self._ujson(k, "base.json") or {}).get("paired")
        return not self._made_on(k, "base_sha256", k) or (
            isinstance(p, int) and not self._made_on(k, "paired_base_sha256", p)
        )

    def _at_firm(self, sent: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """(the units filed and read back, the units sent but never read back):
        ``versions.json`` marks a unit ``sent`` before its send runs, so only
        ``proven`` says the firm has it."""
        recs = [(f"unit {k:02d}", sent.get(f"unit-{k}") or {}) for k in range(len(self.units))]
        done = tuple(u for u, r in recs if r.get("proven"))
        return done, tuple(u for u, r in recs if r.get("sent") and not r.get("proven"))

    def _plan(self) -> list[dict[str, Any]]:
        p = self.data / "versions.json"
        sent = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        try:
            for k in range(len(self.units)):
                if not sent.get(f"unit-{k}", {}).get("sent") and self._stale(k):
                    self.log(f"  {self.units[k]['name']}: its output was made on an earlier version: made again")
                    self._rerender(k)
            for k in self._changed_units():
                self._rebase(k, sent)  # every unit before the first upload: all or nothing
            if br.on(self):
                br.stage_left(self)  # a rebase ran the stage again: still nothing it was asked is left
        except tg.Held as exc:  # a resume past a partial upload: the hold names what is already at the firm
            done, maybe = self._at_firm(sent)
            if not (done or maybe) or exc.filed or exc.maybe:
                raise
            raise tg.held(exc.reason, exc.why, done, maybe) from None
        held = [
            f"unit {k:02d} response(s) {', '.join(h)}"
            for k in range(len(self.units))
            if (h := (self._ujson(k, "render.json") or {}).get("held_for_smd"))
        ]
        if held:  # a change would lose an edit staff saved mid-job (``staff_kept``): SMD's, nothing more filed
            raise tg.held("staff_edit", "; ".join(held), *self._at_firm(sent))
        exhibits_run.index(self)  # from the responses as rendered last, any rebase included
        self._write_notes()
        plan = []
        for k in self._changed_units():
            base, rec, u = self._ujson(k, "base.json"), self._ujson(k, "render.json"), self.units[k]
            plan.append(
                {
                    "key": f"unit-{k}",
                    "role": "draft",
                    "file_id": u["file_id"],
                    "folder_id": u["folder_id"],
                    "name": u["name"],
                    "local_path": rec["out"],
                    "sha256": rec["sha256"],
                    "bytes": rec["bytes"],
                    "base_sha256": base["sha256"],
                    "base_version": base["version"],
                }
            )
        notes = br.notes_plan(self, (self.data / NOTES).read_text(encoding="utf-8")) if plan and br.on(self) else None
        return [*plan, notes] if notes else plan

    def _base_moved(self, plan: list[dict[str, Any]]) -> None:
        """Every unit not yet sent is read again by id just before the first
        upload: one saved since the revision's base was read (a later version or
        other bytes) holds the whole filing, so no unit is filed beside a save of
        another (2026-12-02: the attorney saved a new version a minute after the
        job read its base). The per-file compare-and-stop (``versions``) checks
        only the file it is about to send, after the ones before it were filed."""
        p = self.data / "versions.json"
        sent = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        moved = []
        for e in plan:
            if e["role"] != "draft" or (sent.get(e["key"]) or {}).get("sent"):
                continue
            vid = self._version(e["file_id"])
            cur = remote_sha(self.seat, self.job.file_to_id, e["file_id"], self.data / "readback")
            if (vid and vid != e["base_version"]) or (cur is not None and cur != e["base_sha256"]):
                moved.append(e["name"])
        if moved:
            raise tg.held("revise_base_moved", "; ".join(moved), *self._at_firm(sent))

    def _file(self) -> Verdict:
        plan = self._plan()
        built = exhibits_run.manifest(self)  # the exhibit PDFs and the Index this revision built, if any
        files = [{"name": p["name"], "size": p["bytes"], "role": p["role"]} for p in [*built, *plan]]
        if proof_mode.active():
            return Verdict(proof_mode.OUTCOME, stage="file", files=files)
        self._base_moved(plan)
        # New files first, so the responses that cite them are never filed without them.
        added = exhibits_run.file(self)
        proven: list[dict[str, Any]] = []
        for folder in dict.fromkeys(p["folder_id"] for p in plan):
            group = [p for p in plan if p["folder_id"] == folder]
            proven += versions.file_versions(
                self.seat, self.job.file_to_id, group, self.data, self.log, folder_id=folder
            )
        by_id = {p["file_id"]: p for p in proven}
        proven = [by_id[p["file_id"]] for p in plan]
        proof = {
            "readback": "confirmed",
            "folder_id": self.revise["folder_id"],
            # The new files too, so a later revision pairs the index and never builds again.
            "files": [*added, *proven],
            "review": "passed",
            "review_model": review_mod.model_for(self.firm),
            "mode": "revise",
            "revise_of": self.revise["prior_job_id"],
            "documents": len(self.units),
        }
        # Exhibits held first (SMD paged), then changes left for SMD, then a firm rule's
        # defect or a firm rule left (``left_notes.compose``, as a first draft's verdict).
        hold = exhibits_run.held(self)
        left = left_notes.compose(br.rule_rows(self), hold, br.left_reason(self)) if br.on(self) else None
        return Verdict(
            "delivered", stage="file", folder_id=self.revise["folder_id"], files=files, proof=proof, reason=left
        )

    # ---- the walk ---------------------------------------------------------------
    def _walk(self) -> Verdict:
        if self._is_done("manifest"):
            return self._file()
        self._stage("destination", self._destination)
        self._stage("facts", self._facts)
        self._close_request()
        self._stage("revise-rules", self._rules)
        self._stage("revise-base", self._base)
        self._stage("revise-exhibits", self._exhibits)
        self._stage("revise-estimate", self._estimate_set)
        self._stage("revise-values", self._values)
        self._stage("revise-render", self._render_set)
        self._stage("manifest", self._manifest_set)
        return self._file()

    def _current(self) -> str:
        st = self._state()
        return next((s for s in STAGES if st.get(s, {}).get("status") != "done"), "file")


__all__ = ["NOTES", "STAGES", "ReviseSetRun"]
