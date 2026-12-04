"""The pleadings and parties chart (``pleadings_chart``): the job's half. A
mixin on ``DraftingRun``, beside ``placing.Placing``; ``chart_rows`` and
``pleadings/`` hold the pure parts.

The walk, after the shared head (facts, destination, the firm's own file
before any spend, ``exemplar_gate``; the pull and its privilege wall;
preflight)::

    estimate -> transcribe -> wall-transcribed -> pleadings (the read, code's
    check, the ledger) -> chart (rows, laid in the firm's chart file, read back
    cell for cell) -> manifest -> file

No compose, audit, repair or model review: the model returns values; code
checks each on its cited page and lays every cell. The proof's review is
``code_only``.

**Endings.** Delivered, with each value not found named once in the reply
(the ``NOT IN RECORD`` markers) and asked of no one. A court paper the pull
could not read whose name fits what was not found fails the job for SMD
(``record_unreadable``): a value is never "not found" because its paper was
unreadable. No pleading at all is held for SMD (``pleadings_none``), the firm
told nothing. A read that does not finish inside its cap fails for SMD.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from ..demand import deliver
from . import base_lay, brief_base, chart_rows, exemplar_gate, library_pick
from .finish import Finish
from .outcome import DraftingFailed, DraftingHold, Verdict
from .pleadings import check as check_mod, ledger as ledger_mod, read as read_mod
from .pleadings.check import COMPLAINT, CROSS, DOE_AMENDMENT
from .revise.layout import paper_of

CLS = chart_rows.CLS
CHART_FILE = "chart.json"
#: The words a file name must carry to be the unreadable paper of a missing value.
KIND_WORDS = {
    COMPLAINT: ("complaint",),
    CROSS: ("cross", "complaint"),
    DOE_AMENDMENT: ("amendment",),
}
COUNSEL_PAPER = re.compile(r"(?i)substitut|appearance|association|proof\s+of\s+service|\bpos\b")
NO_PLEADING = "pleadings_none: no complaint or cross-complaint was found in the file; nothing was filed"
#: A pleading the read named that code could not stand on its own pages: held for SMD.
UNCONFIRMED = "pleadings_unconfirmed"


def unread_names(data: Path) -> list[str]:
    """The files the pull selected and could not read: never absent, only unread."""
    p = data / "pull-report.json"
    report = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    names = [str(x) for k in ("absent_from_storage", "refused_by_smokeball") for x in report.get(k) or []]
    names += [str(r.get("name")) for r in read_mod.wall_passed(data) if r.get("unextractable")]
    return names


def _named(names: list[str], need: tuple[str, ...]) -> list[str]:
    from .caption_read import words

    return [n for n in names if set(need) <= set(words(n))]


def unread_for(data: Path, led: ledger_mod.Ledger) -> list[str]:
    """Unreadable files whose names fit a pleading of any kind, whatever the
    ledger found (a pleading never read is a row silently left off), or a
    value the chart did not find."""
    names = unread_names(data)
    out = [n for n in names if any(_named([n], need) for need in KIND_WORDS.values())]
    for p in led.pleadings:
        gap = any(x.startswith(f"{p.title}:") for x in led.missing)
        if gap:
            out += _named(names, KIND_WORDS.get(p.kind, KIND_WORDS[p.family]))
    if any(x.endswith(("counsel firm", "attorney")) for x in led.missing):
        out += [n for n in names if COUNSEL_PAPER.search(n)]
    return list(dict.fromkeys(out))


def _unreadable(names: list[str]) -> DraftingFailed:
    return DraftingFailed(
        f"record_unreadable: {len(names)} court paper(s) in the file could not be read: " + "; ".join(names[:5])
    )


#: The chart's stages after the shared head, in order.
CHART_STAGES = ("transcribe", "wall-transcribed", "pleadings", "chart", "manifest")


class Charts(Finish):
    if TYPE_CHECKING:  # what DraftingRun (run.py) supplies beyond Finish's list

        def _write(self, name: str, obj: Any) -> None: ...
        def _stage(self, name: str, fn: Callable[[], Any]) -> None: ...
        def _estimate(self) -> None: ...
        def _read_file(self, f: dict[str, Any]) -> None: ...
        def _close_request(self) -> None: ...
        def _file(self) -> Verdict: ...

    def charting(self) -> bool:
        return self.cls == CLS

    def chart_walk(self, f: dict[str, Any]) -> Verdict:
        """The chart's walk after the shared head (pull, preflight): no digest, no
        compose; code checks the read. The firm's own chart file, or a stop before
        any spend; the door closes before the request is read."""
        self.chart_base()
        self._estimate()
        self._read_file(f)
        self._close_request()
        self._chart_finish()
        return self._file()

    def chart_current(self) -> str:
        """The first chart stage not done (``run._current``)."""
        st = self._state()
        order = ("facts", "destination", "exemplar", "pull", "preflight", *CHART_STAGES)
        return next((s for s in order if st.get(s, {}).get("status") != "done"), "file")

    def chart_base(self) -> Any:
        """The firm's own chart file, marked for the memo plan, or the job stops
        here, before anything is paid. A styles file would lay SMD's own table
        look in the firm's styles, a starter by another name, so it is refused
        like no file at all (``exemplar_gate``)."""
        made_in = library_pick.pick_base(self)
        if made_in.held is None:
            raise exemplar_gate.refused(self.cls, exemplar_gate.BASE)
        return made_in

    def _chart_ledger(self) -> None:
        """The read, code's check of every cite, and the ledger, kept as the
        chart's rows (``chart.json``); a resume after this pays nothing more."""
        ctx = read_mod.context(self)
        try:
            raw = read_mod.read(self, ctx)
        except read_mod.ReadIncomplete as exc:
            raise DraftingFailed(f"stage_unfinished: pleadings: {exc}") from None
        got = check_mod.checked(raw, read_mod.texts(ctx), read_mod.stamp_reader(self, ctx))
        if not got.pleadings:
            unread = _named(unread_names(self.data), ("complaint",))
            raise _unreadable(unread) if unread else DraftingHold(NO_PLEADING)
        led = ledger_mod.build(got)
        unread = unread_for(self.data, led)
        if unread:
            raise _unreadable(unread)
        if got.lost:
            raise DraftingHold(f"{UNCONFIRMED}: " + "; ".join(got.lost)[:300])
        self._write(CHART_FILE, {**chart_rows.tables(led).to_json(), "notes": led.notes})

    def _chart_date(self) -> str:
        d = dt.datetime.strptime(self.date_stamp, "%m-%d-%y").date()
        return f"{d.month}/{d.day}/{d.year}"

    def _chart_render(self) -> None:
        """The chart laid in the firm's own chart file, then read back cell for cell."""
        t = chart_rows.Tables.from_json(self._json(CHART_FILE))
        self.chart_base()
        fmt, _paper, made_in = library_pick.ranked(self)
        assert made_in.held is not None  # chart_base refused a file with none
        base = brief_base.load_base(*made_in.held, self.cls)
        front = chart_rows.front_of(base.slots, self.job.matter_number, self._chart_date())
        dest = deliver.out_dir(self.data) / self._names()["draft"]
        path, report, _laid, _checked = base_lay.lay_out(
            chart_rows.markdown(t, front), dest, self.cls, fmt, paper_of(base.bytes), made_in.held, made_in.rules
        )
        wrong = chart_rows.read_back(path.read_bytes(), t)
        if wrong:
            path.unlink(missing_ok=True)
            raise DraftingFailed("format_check: the chart does not read back as its rows: " + "; ".join(wrong)[:400])
        self._write(
            "rendered.json",
            {"path": str(path), "paper": paper_of(base.bytes), "render_report": report.get("notes", [])},
        )

    def _chart_markers(self) -> list[dict[str, str]]:
        """Each value not found, once: what the reply names, asking nothing."""
        return [{"kind": "NOT IN RECORD", "text": x} for x in self._json(CHART_FILE)["missing"]]

    def _chart_finish(self) -> None:
        self._stage("pleadings", self._chart_ledger)
        self._stage("chart", self._chart_render)
        if self._is_done("manifest"):
            return
        out, nm = deliver.out_dir(self.data), self._names()
        deliver.write_manifest(out, nm["folder"], [("draft", Path(self._json("rendered.json")["path"]))])
        self._done("manifest")
        self._done("render", markers=self._chart_markers())


def chart_proof(proof: dict[str, Any]) -> None:
    """A chart is checked by code alone: no model review ran."""
    proof.update(review="code_only", review_model="")


__all__ = ["CHART_FILE", "CHART_STAGES", "CLS", "NO_PLEADING", "Charts", "chart_proof", "unread_for", "unread_names"]
