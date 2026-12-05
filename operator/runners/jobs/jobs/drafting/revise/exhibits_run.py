"""A revision of production responses that builds the exhibits the first draft
would have: the exhibit PDFs and the stand-alone Index of Exhibits, filed beside
the revised responses (rule keeper R2, 2026-12-04).

WHY. 14 of 80 rule misses measured on past revisions were exhibit letters a
revision could not write: the filed base had no Index of Exhibits, so every
production phrase was left as drafted (``exhibit_unresolved``). All four such
past requests were made before the exhibit build existed (2026-12-03).

The stage (``revise-exhibits``, after ``revise-base``, before the revision's
own estimate) runs when the firm's exhibit build is on and proven, the firm
files the index on its own, and a production response in scope has no index of
its own and no paired index file (:func:`wanted`). It is the first draft's own
build, through one small adapter (:class:`_Adapter`) over a directory of its
own (``data/revise-exhibits``):

1. the delivery folder is read: an index or exhibit files there that the
   request did not name were filed by hand, and the exhibits hold before any
   spend (:func:`_folder_guard`);
2. the file the index is laid in is resolved (``library_pick.pick_base``) and
   the matter's file pulled again at $0 (``write_asks.read_file``, the scope
   step); the firm's table places each document (``exhibit_plan.run``);
3. the readings are priced BEFORE any is paid (``exhibit_stage.price``) under
   the first draft's exhibit limit, never the revision's $10 cap; over it, the
   exhibits hold and the revision is delivered as without them;
4. every page decided, built and checked (``exhibit_stage.stage``).

A hold never takes the revision down: ``exhibit_hold: <why>`` leads the
delivered reason, SMD is paged by work health and the firm is told nothing new.

After the build, the stage reads the exhibit table as the document's index
(:func:`region`), a letter a response newly names with no built PDF is refused
and that response left as filed (:func:`refuse`, ``exhibit_unresolved``), and
after the final render the Index is written from the letters the responses
cite (:func:`index`). Filing (:func:`file`): the PDFs and the index as new files
in the delivery folder through ``filing.file_into_folder`` with their own send
record, before the response versions, never sent twice.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ... import filing
from .. import exhibit_change, exhibit_index as xi, exhibit_plan as xp, exhibit_stage as S, exhibits as X
from .. import response_scope
from ..outcome import DraftingFailed, DraftingHold
from ..paper import target as tg
from ..rulebook import makers
from . import index_fix, write_asks

#: The stage's own directory under the job's data.
DIR = "revise-exhibits"
#: Which unit it builds for and what the build spent (the revision's cap is raised by it).
STATE = "exhibits-run.json"
#: The exhibits' and the index's own send record (``filing.SendRecord``).
DELIVERY = "delivery.json"
#: The files to file, made after the final render.
MANIFEST = "index-manifest.json"
#: The production document's final markdown, written by its render (``book_run.render``).
FINAL = "final.md"
INDEX_DIR = "index"
#: The region of an index already in the delivery folder that pairs by name.
HAND = "hand-index.md"
#: The responses a letter with no built file left as filed, by unit (:func:`refuse`).
REFUSED = "refused.json"
_INDEX_NAME = re.compile(r"\bindex\s+of\s+exhibits\b", re.I)
_INDEX_LETTER = re.compile(r"^\s*EXHIBIT\s+([A-Z]{1,2})\b", re.M | re.I)
_EXHIBIT_NAME = re.compile(r"^\s*exhibits?\s+[A-Z]{1,2}\b", re.I)


#: The one scope unit the build places documents for.
UNITS = [{"key": "", "variant": xp.PRODUCTION}]


def pull(run: Any) -> Path:
    """The matter's file pulled again at $0 into the stage's directory and
    scoped: ``facts.json`` (the job's), ``corpus.json``, ``raw/``,
    ``extracted.jsonl`` and ``scope.json``. Returns that directory. The one
    seam a $0 rehearsal stands in for; both calls are by module attribute
    (``write_asks.read_file``, ``response_scope.scope``), never imported names."""
    d = exdir(run)
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(run.data) / "facts.json", d / "facts.json")
    write_asks.read_file(run, d)
    response_scope.scope(d, run.firm.data, [dict(u) for u in UNITS])
    return d


def exdir(run: Any) -> Path:
    return Path(run.data) / DIR


def _state(run: Any) -> dict[str, Any]:
    got = X._read(exdir(run) / STATE)
    return got if isinstance(got, dict) else {}


def _save(run: Any, st: dict[str, Any]) -> None:
    X._atomic(exdir(run) / STATE, st)


# ---- when it runs ---------------------------------------------------------------------------
def production_unit(run: Any) -> int | None:
    """The first production document in scope with no index of its own and no
    paired index file; None when there is none."""
    bases = [run._ujson(j, "base.json") or {} for j in range(len(run.units))]
    paired = {b.get("paired") for b in bases if b.get("index")}
    for k in run._scoped():
        if bases[k].get("set_type") != xp.PRODUCTION or k in paired:
            continue
        if run._doc(k).index is None:
            return k
    return None


def wanted(run: Any) -> bool:
    """The firm's exhibit build is on and proven, it files the index on its own,
    the firm-rules stage is on for revisions (its grid writes the letters), and
    a production response has no index (module docstring)."""
    from . import book_run as br

    firm = run.firm.data
    return br.on(run) and S.on(firm) and xp.index_alone(firm) and production_unit(run) is not None


def active(run: Any) -> int | None:
    """The unit whose exhibits were built (none held, at least one file); else None."""
    rec = S.built_record(exdir(run))
    k = _state(run).get("unit")
    if not isinstance(rec, dict) or rec.get("hold") or not rec.get("built") or not isinstance(k, int):
        return None
    return k


def held(run: Any) -> str | None:
    """``exhibit_hold: <why>`` when the stage held the exhibits."""
    return S.held(exdir(run)) if exdir(run).is_dir() else None


def built_letters(run: Any) -> set[str]:
    rec = S.built_record(exdir(run)) or {}
    return {str(b["letter"]) for b in rec.get("built") or [] if Path(str(b.get("path") or "")).is_file()}


# ---- the cap ----------------------------------------------------------------------------------
def _exhibit_cap(run: Any) -> float:
    """The first draft's exhibit limit: SMD's own cap for this job when it set
    one, else the firm's exhibit job cap, else its per-job cap."""
    if getattr(run.job, "cap_cents", None) is not None:
        return float(run.job.cap_cents) / 100
    return xp.job_cap(run.firm.data) or float(run.firm.data["budget"]["per_job_cap_usd"])


def _raise_cap(run: Any, spent: float) -> None:
    run.limits = run.limits.with_cap(float(run.limits.cap_usd) + spent)
    run.budget.cap_usd = run.limits.cap_usd


def resume_cap(run: Any) -> None:
    """A later process of the job: the revision's cap raised by what the exhibit
    build spent, so the exhibit part never holds the revision over its cap."""
    st = _state(run)
    if "spent_usd" not in st:
        if "spent_before" not in st or S.built_record(exdir(run)) is None:
            return
        st["spent_usd"] = round(max(0.0, float(run.budget.refresh()) - float(st["spent_before"])), 4)
        _save(run, st)
    _raise_cap(run, float(st["spent_usd"]))


# ---- the build --------------------------------------------------------------------------------
class _Adapter:
    """What ``exhibit_stage.price`` and ``stage`` read, over the stage's own
    directory: the job dir is that directory too, so the job's envelope is
    never marked as a first draft's exhibit job (``lane_proof.lane_key``).
    ``limits`` is the run's own, so every paid call's check reads the cap set."""

    def __init__(self, run: Any, d: Path) -> None:
        self._run, self.data, self.firm, self.log = run, d, run.firm, run.log
        self.pricing, self.budget, self.doorway = run.pricing, run.budget, run.doorway
        self.job = SimpleNamespace(job_dir=d, matter_id=run.job.matter_id, cap_cents=None)

    @property
    def limits(self) -> Any:
        return self._run.limits

    @limits.setter
    def limits(self, value: Any) -> None:
        self._run.limits = value

    def _json(self, name: str) -> Any:
        return json.loads((self.data / name).read_text(encoding="utf-8"))


def _folder(run: Any, k: int) -> str:
    return str(run.units[k].get("folder_id") or run.revise.get("folder_id") or "")


def _hand_region(run: Any, k: int, names: dict[str, int]) -> str | None:
    """The Index of Exhibits of a file in the delivery folder named as production
    document ``k``'s stand-alone index (``exhibit_index.alone_name``, the pairing
    by name of ``index_fix._by_name``), as an index region; None when there is
    no such file or it cannot be read as a Word index."""
    from . import fetch_filed, prior

    name = xi.alone_name(str(run.units[k].get("name") or ""))
    row = filing.file_row(run.seat, run.job.file_to_id, _folder(run, k), name) if name in names else None
    if row is None:
        return None
    dest = exdir(run) / "hand-index.docx"
    try:
        fetch_filed.fetch(run.seat, run.job.file_to_id, str(row["id"]), dest, name)
        fetch_filed.word_only(dest, name)
        doc = tg.read(prior.docx_to_md(dest))
    except Exception:  # noqa: BLE001 - an index that cannot be read pairs nothing (the guard holds)
        return None
    if doc.index is None or not doc.index.blocks:
        return None
    lines = [doc.blocks[i] for i in doc.index.blocks]
    return "\n" + "\n\n".join(["INDEX OF EXHIBITS", *lines]) + "\n"


def _folder_guard(run: Any, k: int) -> str | None:
    """Why exhibits already in the delivery folder hold the build; None when
    there are none, or when an index there pairs by name (its region kept,
    nothing built: plan, Design 2)."""
    try:
        names = filing.files_in(run.seat, run.job.file_to_id, _folder(run, k))
    except Exception as exc:  # noqa: BLE001 - a folder that cannot be read is never taken as empty
        return f"the delivery folder could not be listed ({type(exc).__name__})"
    hand = _hand_region(run, k, names)
    if hand is not None:
        (exdir(run) / HAND).write_text(hand, encoding="utf-8")
        return None
    named = {str(u.get("name") or "") for u in run.units}
    if any(_INDEX_NAME.search(n) for n in names if n not in named):
        return "an index of exhibits is already in the delivery folder, filed by hand"
    if any(_EXHIBIT_NAME.match(n) for n in names if n not in named):
        return "exhibits are already in the delivery folder, filed by hand"
    return None


def build(run: Any) -> None:
    """The exhibits built for the production document (module docstring, 1-4);
    every hold recorded, never raised. A resume past a finished build is a no-op."""
    from .. import library_pick, response_cost

    d = exdir(run)
    d.mkdir(parents=True, exist_ok=True)
    if S.built_record(d) is not None or (d / HAND).is_file():
        return
    k = production_unit(run)
    if k is None:
        return
    st = _state(run)
    if not st:
        st = {"unit": k, "spent_before": round(float(run.budget.refresh()), 4)}
        _save(run, st)
    why = _folder_guard(run, k)
    if why:
        S.hold(d, why, run.log)
        return
    if (d / HAND).is_file():
        return  # the folder's own index pairs: nothing is pulled, built or filed
    try:
        library_pick.pick_base(run)  # the file the index is laid in, before anything is paid
    except (DraftingFailed, DraftingHold) as exc:
        S.hold(d, f"the index has no file to be laid in ({str(exc).split(':', 1)[0]})", run.log)
        return
    units = [dict(u) for u in UNITS]
    try:
        pull(run)
    except Exception as exc:  # noqa: BLE001 - a pull that fails is the exhibits' hold, never the revision's
        S.hold(d, f"the matter's file could not be read again ({type(exc).__name__})", run.log)
        return
    if xp.run(d, run.firm.data, units) is None:
        S.hold(d, "the firm's exhibit table placed nothing", run.log)
        return
    cap = _exhibit_cap(run)
    X._atomic(d / response_cost.FILE, {"usd": 0.0, "parts": {}, "per_job_cap_usd": cap})
    revise_limits = run.limits
    run.limits = revise_limits.with_cap(cap)
    run.budget.cap_usd = run.limits.cap_usd
    try:
        ad = _Adapter(run, d)
        S.price(ad, {"usd": 0.0}, units)
        if S.held(d) is None:
            S.stage(ad, units)
    finally:
        spent = round(max(0.0, float(run.budget.refresh()) - float(st["spent_before"])), 4)
        run.limits = revise_limits
        _raise_cap(run, spent)
        _save(run, {**st, "spent_usd": spent})


# ---- the letters ------------------------------------------------------------------------------
def region(run: Any, k: int) -> str:
    """The exhibit table as an index region after the responses of production
    document ``k``, made again from the plan file on every call, so the
    firm-rules stage names letters from it; "" when ``k`` has no built exhibits."""
    if _unit(run) != k or held(run):
        return ""
    d = exdir(run)
    if (d / HAND).is_file():
        return (d / HAND).read_text(encoding="utf-8")
    plan = xp.load(d, pages=False) if (d / xp.FILE).is_file() else None
    if not plan:
        return ""
    lines = [f"EXHIBIT {e['letter']}: {e['title']}" for e in plan["exhibits"]]
    return "\n" + "\n\n".join(["INDEX OF EXHIBITS", *lines]) + "\n"


def _unit(run: Any) -> int | None:
    """The production document this stage is for: the one it recorded, else the one it would take."""
    k = _state(run).get("unit")
    return k if isinstance(k, int) else production_unit(run)


def _allowed(run: Any, k: int) -> set[str] | None:
    """The letters a change to production document ``k`` may name: those of an
    index in the folder that paired by name, else those built (none when the
    exhibits held); None when this stage never ran for ``k`` (R1's own path)."""
    if _state(run).get("unit") != k:
        return None
    hand = exdir(run) / HAND
    if hand.is_file():
        return set(_INDEX_LETTER.findall(hand.read_text(encoding="utf-8")))
    return built_letters(run) if active(run) == k else set()


def refuse(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any],
           applied: Any = ()) -> None:  # fmt: skip
    """A response the change makes name an exhibit letter that has no built PDF
    stays as filed: its change is dropped and the notes name the letter
    (``exhibit_unresolved``). A letter the filed response already named is not
    this change's."""
    have = _allowed(run, k)
    if have is None:
        return
    by, rows, kept = doc.by_number(), [], []
    for n in list(bodies):
        if n not in by:
            continue
        before = index_fix.letters(doc.text_of(by[n]))
        bad = sorted(index_fix.letters("\n\n".join(bodies[n])) - before - have)
        if bad:
            del bodies[n]
            plan["why_changed"].pop(n, None)
            word = "Exhibit" if len(bad) == 1 else "Exhibits"
            rows.append([n, makers.EXHIBIT, f"{word} {', '.join(bad)} has no built file"])
            # the rule that wrote the letter: the delivered reason counts it as that rule's row left
            kept.append([n, makers.EXHIBIT, next((a.source for a in applied if a.item == n), "rule:")])
    plan["left"] += rows
    X._atomic(exdir(run) / REFUSED, {**(X._read(exdir(run) / REFUSED) or {}), f"{k:02d}": kept})


def refused(run: Any) -> list[tuple[str, str, str, str]]:
    """Every response :func:`refuse` left as filed, as ``book_run.rule_rows``
    rows (document, item, ``exhibit_unresolved``, the rule that wrote the letter)."""
    got = X._read(exdir(run) / REFUSED) if exdir(run).is_dir() else None
    if not isinstance(got, dict):
        return []
    return [(f"unit {key}", str(n), str(why), str(src)) for key, rows in sorted(got.items()) for n, why, src in rows]


# ---- the index, after the final render ---------------------------------------------------------
def _row(role: str, path: Path) -> dict[str, Any]:
    blob = Path(path).read_bytes()
    return {"role": role, "name": Path(path).name, "local_path": str(path),
            "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}  # fmt: skip


def _lay_index(run: Any, md: str, out: Path) -> Path:
    """The index laid out in the file the revision's responses resolve to, and format-checked."""
    from .. import finish, library_pick

    made_in = library_pick.pick_base(run)
    out.parent.mkdir(parents=True, exist_ok=True)
    return finish.lay_alone_index(md, out, run.cls, run._fmt(), run.paper(), made_in, run.firm.data["attachments"])


def index(run: Any) -> None:
    """The Index of Exhibits written from the letters the final responses cite
    (``exhibit_change.index_rows``: no PDF built twice), laid out, and the files
    to file kept (:data:`MANIFEST`). Once any of them was sent, the kept
    manifest stands: what was sent is never made again."""
    k = active(run)
    if k is None:
        return
    d = exdir(run)
    if filing.SendRecord.load(d / DELIVERY).ours():
        return
    unit = d / INDEX_DIR
    unit.mkdir(parents=True, exist_ok=True)
    final = run._udir(k) / FINAL
    md = (final if final.is_file() else run._udir(k) / "base.md").read_text(encoding="utf-8")
    try:
        _md, rows = exhibit_change.index_rows(d, md, run.firm.data, unit)
    except exhibit_change.Stopped as exc:
        if exc.code == "exhibit_not_cited":  # no response names an exhibit: nothing to attach
            (unit / xi.RECORD).unlink(missing_ok=True)
            X._atomic(d / MANIFEST, {"rows": []})
            return
        what = str(exc).split(": ", 1)[1]
        code = "exhibit_missing" if exc.code == "exhibit_cited_empty" else "stage_unfinished"
        raise DraftingFailed(f"{code}: {what}; nothing was filed"[:480]) from None
    alone = next((p for role, p in rows if role == "exhibit_index"), None)
    if alone is None or not alone.is_file():
        raise DraftingFailed(
            "stage_unfinished: revise-exhibits: the Index of Exhibits was not written; nothing was filed"
        )
    name = xi.alone_name(str(run.units[k]["name"]))
    path = _lay_index(run, alone.read_text(encoding="utf-8"), d / "out" / name)
    out = [_row("exhibit", p) for role, p in rows if role == "exhibit"] + [_row("draft", path)]
    X._atomic(d / MANIFEST, {"rows": out})


def manifest(run: Any) -> list[dict[str, Any]]:
    """The exhibits and the index to file, in that order; [] when none."""
    if active(run) is None:
        return []
    got = X._read(exdir(run) / MANIFEST)
    return list(got.get("rows") or []) if isinstance(got, dict) else []


def notes_unit(run: Any) -> tuple[str, dict[str, Any]] | None:
    """The notes' section for the index: every document in every exhibit, and
    every document left out with its reason (``exhibit_index.notes``)."""
    k = active(run)
    if k is None or not manifest(run):
        return None
    lines = xi.notes(exdir(run) / INDEX_DIR)
    if not lines:
        return None
    return xi.alone_name(str(run.units[k]["name"])), {"kept": "\n".join("- " + x for x in lines)}


# ---- filing ------------------------------------------------------------------------------------
def file(run: Any) -> list[dict[str, Any]]:
    """The exhibits and the index into the delivery folder as new files, before
    the response versions: an intent written before each send, read back by
    size and hash, never sent again. Returns their proof rows."""
    from . import versions

    rows = manifest(run)
    if not rows:
        return []
    k = active(run)
    assert k is not None
    d, matter = exdir(run), run.job.file_to_id
    folder = str(run.units[k].get("folder_id") or run.revise["folder_id"])
    rec = filing.SendRecord.load(d / DELIVERY)
    proven = {str(f.get("name")): f for f in rec.files() if f.get("proven")}
    if not all(proven.get(m["name"], {}).get("sha256") == m["sha256"] for m in rows):
        present, ours = filing.files_in(run.seat, matter, folder), rec.ours()
        clash = [m["name"] for m in rows if m["name"] in present and m["name"] not in ours]
        if clash:
            raise DraftingHold(
                f"filing_refused: a file named {clash[0]!r} is already in the delivery folder and this revision did "
                "not send it; nothing was filed"
            )
        rec.doc.setdefault("folder_id", folder)
        rec.save()
        got = filing.file_into_folder(run.seat, matter, folder, rows, rec, run.log, d / "readback",
                                      tries=versions.TRIES, pause=versions.PAUSE_SECONDS)  # fmt: skip
        _filed(got)
        proven = {str(f.get("name")): f for f in filing.SendRecord.load(d / DELIVERY).files() if f.get("proven")}
    return [{"name": m["name"], "file_id": str(proven[m["name"]]["file_id"]), "size": m["bytes"],
             "sha256": m["sha256"], "role": m["role"]} for m in rows]  # fmt: skip


def _filed(got: filing.Filed) -> None:
    if got.status == "ok":
        return
    if got.status == "held":
        raise DraftingHold(
            "filing_refused: an exhibit's send did not finish and is not proven on the matter; nothing more was sent"
        )
    if got.status == "unproven" and got.rc == 1:
        raise DraftingFailed("readback_mismatch: exhibit: a filed exhibit's bytes by id are not ours")
    raise DraftingFailed(f"stage_unfinished: file: the exhibits and the index did not read back as ours ({got.status})")


__all__ = ["DELIVERY", "DIR", "FINAL", "HAND", "MANIFEST", "REFUSED", "STATE", "active", "build", "built_letters",
           "exdir", "file", "held", "index", "manifest", "notes_unit", "production_unit", "pull", "refuse",
           "refused", "region", "resume_cap", "wanted"]  # fmt: skip
