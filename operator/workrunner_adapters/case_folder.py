"""A medical chronology rehearsed on a saved case folder, nothing filed anywhere, and the run scored.

    python -m workrunner_adapters.rehearse_job --kind medical_chronology --case <folder>
        --out <dir> --state <dir> [--worker-cmd "<command>"] [--cap-usd N] [--pages-left N]

The case folder:

    request.txt        the request's words
    client.json        {"matter", "name", "birth_date": "YYYY-MM-DD"}; a joint matter instead lists
                       "clients": [{"name", "birth_date", "other_names"}] and ``--client <name>`` runs one,
                       the others its co-clients (their pages theirs, left out of its chronology)
    records/           instead of matter/: records laid out before (a manifest.json beside its page files)
    matter/            the matter's files (PDF, or a photo of a record); each file's id is its name,
                       or the part before the first space when the name is "<id> <name>" as a pull lays it out
                       and ``id_prefixed`` is true in client.json
    delivered/         an update: the delivered chronology (.docx) as the firm has it
    covered.json       an update: {"covered": [file ids every delivered chronology covers]}
    library/base/, library/examples/, rules.txt   the firm's library and rules (optional)

The Doorway is the seat driver's in shape (chron_doorway.py): ``library``,
``records`` (the manifest built here by the same code, chron_records.py),
``covered``, ``delivered``, ``cut_pages``, ``firm_base``, ``examples``,
``rules``; filing copies each document into ``<out>/filed/`` and reads it back.
Nothing reaches a seat, a matter or a mailbox.

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.

The score (``<out>/score.json``, also printed): counts and codes only, never
record text:

- pages: files, pages, pages with a text layer, image pages, files unread by code;
- pages_read, entries written (one per visit, the kind's ``check`` result) and rows written, and how many rows came from a
  page image (its ``cite`` result);
- left_out: pages left out, by code (the kind's ``whose`` result);
- value_checks: by outcome (the kind's ``cite`` result);
- citations: how many the rows make and how many resolve to a file and page in the records;
- cost and wall seconds, in all and per page read.

A run also writes ``<out>/visits.json``: each visit the
cut made (id, date, facility), every page it reads and every page a citation of it may name, as [file, page],
and its entry as checked, so a scorer matches the key's visits by their pages, never by an id.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

from workrunner.core import intake, spend, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.standins.clock import SystemClock
from workrunner.ports.worker import Worker
from workrunner.standins.kit import standin_ports
from workrunner_adapters import chron_pages, chron_records
from workrunner_adapters.rehearse_job import PACK_KINDS, FolderDoorway, library_counts
from workrunner_adapters.worker_cli import CliWorker
from workrunner_adapters.paid_guard import refuse_on_client_key

KIND = "medical_chronology"


def plain_id(name: str) -> tuple[str, str]:
    return name, name


class CaseDoorway(FolderDoorway):
    """The case folder as the firm's system: the chronology's reads, filing into ``<out>/filed``."""

    def __init__(self, *, matter: str, folders: dict[str, Path], filed: Path, state_dir: Path, tools: Any) -> None:
        super().__init__(matter=matter, folders=folders, filed=filed, state_dir=state_dir)
        self.tools = tools
        #: ``model_route`` (chron_doorway.py): None, agent sessions; a replay (chron_replay.py) sets direct calls.
        self.route: dict[str, Any] | None = None
        #: Pictures this folder could not render (``page_unrenderable``): the job names each page in its notes.
        self.unrenderable = 0

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "model_route" and self.route is not None:
            return dict(self.route)
        if query.get("matter") != self.matter:
            raise KeyError(f"no read {target!r} for matter {query.get('matter')!r}")
        if target == "library":
            return library_counts(self.folders)
        records, cuts, file = self.folders["records"], self.filed.parent / "cuts", str(query.get("file") or "")
        if target == "cut_pages" and isinstance(query.get("pieces"), list):
            pieces = list(query["pieces"])  # an exhibit of one provider's records (chron_doorway.py)
            return chron_pages.made(lambda: chron_pages.cut_files(records, cuts, pieces, self.tools))
        if target == "cut_pages":
            pages = [int(p) for p in query.get("pages") or []]
            return chron_pages.made(lambda: chron_pages.cut_pages(records, cuts, file, pages, self.tools))
        if target == "page_image":
            page = query.get("page")
            try:
                return chron_pages.made(lambda: chron_pages.page_image(records, cuts, file, page, self.tools))
            except chron_records.ReadRefused as exc:
                if chron_records.UNRENDERABLE in str(exc):
                    self.unrenderable += 1  # counted, so a replay that lost its sources says so (readiness_sweep)
                raise
        if target == "delivered_unchanged":
            return super().read(target, query)  # the rehearsal's own answer (rehearse_job.FolderDoorway)
        if target not in self.folders:
            raise KeyError(f"no read {target!r} for matter {self.matter!r}")
        return {"path": str(self.folders[target])}


def lay_out_case(case: Path, out: Path, tools: Any) -> tuple[dict[str, Path], dict[str, Any], dict[str, Any]]:
    """The case's folders as the kind reads them; the client; the records' counts."""
    client = json.loads((case / "client.json").read_text(encoding="utf-8"))
    ids = chron_records.split_id if client.get("id_prefixed") else plain_id
    records = out / "records"
    if (case / "records" / chron_records.MANIFEST).is_file():
        counts = laid_out_before(case, records)
    else:
        counts = chron_records.lay_out(case / "matter", records, tools, ids=ids)
    folders: dict[str, Path] = {"records": records}
    for key, rel in (("firm_base", "library/base"), ("examples", "library/examples")):
        folders[key] = case / rel if (case / rel).is_dir() else out / f"no-{key}"
        folders[key].mkdir(parents=True, exist_ok=True)
    rules = case / "rules.txt"
    if not rules.is_file():
        rules = out / "rules.txt"
        rules.write_text("The firm has recorded no rules for this kind of document.\n", encoding="utf-8")
    folders["rules"] = rules
    if (case / "delivered").is_dir():
        folders["delivered"] = case / "delivered"
        folders["covered"] = case / "covered.json"
    return folders, client, counts


def laid_out_before(case: Path, records: Path) -> dict[str, Any]:
    """A case whose records were laid out before (``records/manifest.json`` beside its page files, as a job's
    inputs/records are kept, or as the fictional fixture is): the manifest is used as it is, its folders
    linked in, and a page's picture is made from where the lay-out put its file (its kept ``.index.json``: a
    pulled ``<file id> <name>``, an email's attachment) while it is there, else ``matter/<file>``, or the
    fixture's ``<stem>/`` folder."""
    records.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(case / "records" / chron_records.MANIFEST, records / chron_records.MANIFEST)
    for entry in (case / "records").iterdir():
        if entry.name not in (chron_records.MANIFEST, chron_records.INDEX):
            (records / entry.name).symlink_to(entry.resolve())
    sources = case / "matter" if (case / "matter").is_dir() else records / "records"
    kept = case / "records" / chron_records.INDEX  # where the lay-out put each file, kept beside its manifest
    saved = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else None
    chron_pages.index_laid_out(records, sources, saved if isinstance(saved, dict) else None)
    return chron_records.counts_of(json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8")))


class CaseError(ValueError):
    """The case folder does not name the client to run."""


def chosen(client: dict[str, Any], name: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The client to run and the matter's other clients: ``name`` picks one of a joint matter's ``clients``
    (case, spacing aside); a case of one client is that client, with none other."""
    listed = [c for c in client.get("clients") or [] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    if not listed:
        if name is not None and " ".join(name.split()).casefold() != " ".join(str(client["name"]).split()).casefold():
            raise CaseError(f"client.json names no client {name!r}")
        return client, []
    want = " ".join((name or "").split()).casefold()
    match = [c for c in listed if " ".join(c["name"].split()).casefold() == want]
    if len(match) != 1:
        raise CaseError(f"--client must name one of client.json's clients: {[c['name'] for c in listed]}")
    others = [c for c in listed if c is not match[0]]
    return {**match[0], "matter": client["matter"]}, others


def client_inputs(client: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    """The kind's client inputs: name, birth date, other names, and on a joint matter its co-clients."""
    out: dict[str, Any] = {"client_name": client["name"]}
    if client.get("birth_date"):
        out["client_birth_date"] = client["birth_date"]
    if client.get("other_names"):
        out["client_other_names"] = list(client["other_names"])
    if others:
        out["co_clients"] = [{k: c[k] for k in ("name", "birth_date", "other_names") if c.get(k)} for c in others]
    return out


def visits_record(results: dict[str, Any]) -> list[dict[str, Any]]:
    """Each visit the cut made, its pages and its entry as measured (``visits.json``): the ``measure`` step's,
    which a repair round may have changed, else the ``check`` step's."""
    cut = results.get("visits") or {}
    texts = (results.get("measure") or results.get("check") or {}).get("entry_texts") or {}
    return [
        {
            "vid": v["vid"],
            "date": v["date"],
            "facility": v["facility"],
            "pages": v["pages"],
            "cited": v["cited"],
            "entry": texts.get(v["vid"]),
        }  # fmt: skip
        for v in cut.get("visits") or []
    ]


def _results(conn: Any, job_id: int) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT step, result_json FROM step_results WHERE job_id = ? ORDER BY generation", (job_id,)
    ).fetchall()
    return {str(step): json.loads(value) for step, value in rows}


def _by(rows: list[Any], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        if isinstance(r, dict):
            code = str(r.get(key) or r.get("code") or "none")
            out[code] = out.get(code, 0) + 1
    return out


def _rows(results: dict[str, Any]) -> list[dict[str, Any]]:
    """The chronology's rows as the kind's ``cite`` step settled them (packs/law_ca/chronology/finish.py)."""
    rows = (results.get("cite") or {}).get("rows")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def score(records: Path, results: dict[str, Any], counts: dict[str, Any], usage: int, wall: float) -> dict[str, Any]:
    """The run as counts and codes only."""
    manifest = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))
    pages_of = {(f["file"], p["page"]) for f in manifest["files"] for p in f["pages"]}
    pages_of |= {(f["file_id"], p["page"]) for f in manifest["files"] for p in f["pages"] if f.get("file_id")}
    whose = results.get("whose") or {}
    rows = _rows(results)
    cites = [c for r in rows for c in r.get("cites") or [] if isinstance(c, dict)]
    resolving = sum(1 for c in cites if (str(c.get("file")), c.get("page")) in pages_of)
    filed = results.get("file") or {}
    read = int(filed.get("pages_read") or 0)
    checks = (results.get("cite") or {}).get("checks")
    return {
        "pages": {**counts, "text_pages": counts["pages"] - counts["image_pages"]},
        "unread_by_code": _by(list(manifest.get("not_read") or []), "why"),
        "pages_read": read,
        "entries": len((results.get("measure") or results.get("check") or {}).get("entries") or []),
        "rows": len(rows),
        "rows_from_images": sum(1 for r in rows if r.get("from_image")),
        "left_out": _by(list(whose.get("left_out") or []), "code"),
        "value_checks": _by(list(checks if isinstance(checks, list) else []), "outcome"),
        "citations": {"made": len(cites), "resolve": resolving},
        "filed": filed.get("filed", 0),
        "exhibits": len(filed.get("exhibits") or []),
        "set_aside": len(filed.get("set_aside") or []),
        "usage_micros": usage,
        "wall_s": round(wall, 1),
        "usage_micros_per_page": round(usage / read) if read else None,
        "wall_s_per_page": round(wall / read, 2) if read else None,
    }


def run_case(args: argparse.Namespace, tools: Any = None, worker: Worker | None = None) -> dict[str, Any]:
    started = time.monotonic()
    out, state, case = Path(args.out), Path(args.state), Path(args.case)
    tools = tools or chron_records.Poppler()
    folders, client, counts = lay_out_case(case, out, tools)
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway = CaseDoorway(
        matter=client["matter"], folders=folders, filed=out / "filed", state_dir=state, tools=tools
    )
    if worker is None:  # the real agent: a model run, refused where it bills the firm's key
        refuse_on_client_key("rehearse_job --kind medical_chronology --case")
        worker = CliWorker(args.worker_cmd)
    ports.worker = worker
    st = store.Store(state / "state.db")
    registry = Registry([PACK_KINDS])
    if registry.get(KIND) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    one, others = chosen(client, getattr(args, "client", None))
    inputs: dict[str, Any] = {
        "matter": client["matter"],
        "ask": (case / "request.txt").read_text(encoding="utf-8").strip(),
        "pages_left": int(args.pages_left),
        **client_inputs(one, others),
    }
    if int(getattr(args, "approved_pages", 0) or 0) > 0:
        inputs["allowance_approved_pages"] = int(args.approved_pages)
    if "delivered" in folders:
        inputs["revise"] = True
    job_id = intake.submit(
        st, registry, kind=KIND, inputs=inputs, routine_id="rehearsal", reply_to="requester",
        now=SystemClock().now(), cost_cap_micros=int(args.cap_usd * 1_000_000),
    )  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        deadline = time.monotonic() + args.timeout_s
        while time.monotonic() < deadline:
            runner.tick()
            if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
                break
            if runner.sessions:
                runner.wait_io(0.5)
    finally:
        runner.close()
    row = store.job(st.conn, job_id)
    wait = st.conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()
    helped = st.conn.execute(
        "SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)
    ).fetchone()
    line = {
        "ending": {"state": row["state"], "question": wait[0] if wait else None, "help": helped[0] if helped else None},
        **score(
            folders["records"],
            _results(st.conn, job_id),
            counts,
            spend.spend_of(st.conn, job_id),
            time.monotonic() - started,
        ),
    }
    (out / "score.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
    record = visits_record(_results(st.conn, job_id))
    (out / "visits.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    shutil.rmtree(out / "cuts", ignore_errors=True)
    return line
