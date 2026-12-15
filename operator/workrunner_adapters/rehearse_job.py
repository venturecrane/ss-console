"""Run one whole discovery-responses job on the real runner, with the agent program as the worker.

    python -m workrunner_adapters.rehearse_job --src <matter files dir> --base <firm base .docx>
        [--examples <dir>] --rules <rules file> --ask "<words>" --matter <number>
        --out <dir> --state <dir> [--worker-cmd "<command>"] [--cap-usd <n>]

The real runner: the Registry over the law pack's kinds, a Doorway over the
given folders whose filing copies each document into ``<out>/filed/`` and
reads it back, the file stand-in responder, and the agent program
(worker_cli.py). The matter folder is laid out in ``<out>/matter/``: every
file under --src, and every PDF or Word file attached to a saved email there
(.eml with the standard library, .msg with extract-msg when it is installed),
so a paper that came only by email is on the matter too.

A matter's documents asked for by a colleague are rehearsed with ``--kind matter_documents --src <dir>
[--index <listing.json>] --ask-file <email text> --matter <number>`` (records_rehearsal.py), nothing sent.

A demand and its gap audit are rehearsed with ``--kind demand_letter --src <dir> --firm <demand inputs>
--facts <matter record .json> --ask "<words>" --matter <number> [--base ... --examples ... --rules ...]``
(demand_rehearsal.py): the lay-out in the jobs runner's own code, then the kind, nothing sent.

A request is planned (the request planner's ``work_order`` kind) with ``--kind work_order --src <dir>
[--index <listing.json>] --ask-file <email text> --matter <number> [--parties <party records.json>]
[--page-store <saved page store>] --key <key.json>`` (order_rehearsal.py), scored against the hand-finished sets; nothing sent.

A medical chronology is rehearsed on a saved case folder instead (``--kind
medical_chronology --case <folder>``, case_folder.py), and scored.

Prints ONE JSON line of codes and counts, never document text: the ending,
each document made (set type and number, request count, highlighted count),
the check's findings by code, whether a revision ran, usage, wall time, and
what laying out the matter skipped.

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.
"""

from __future__ import annotations

import argparse
import email
import email.policy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from workrunner.core import intake, kept, spend, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.errors import NotSupported
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters import doc_pages, form_sets
from workrunner_adapters.accounts import MachineAccounts
from workrunner_adapters.names import fit_name
from workrunner_adapters.worker_cli import CliWorker
from workrunner_adapters.paid_guard import refuse_on_client_key

PACK_KINDS = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "kinds"
KIND = "discovery_responses"
PAPERS = (".pdf", ".docx", ".doc", ".txt", ".rtf")


# -- the matter folder ------------------------------------------------------------------------------


def _attachments_eml(path: Path) -> list[tuple[str, bytes]]:
    message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    out = []
    for part in message.walk():
        name, data = part.get_filename(), part.get_payload(decode=True)
        if name and isinstance(data, bytes):
            out.append((name, data))
    return out


def _attachments_msg(path: Path) -> list[tuple[str, bytes]] | None:
    try:
        import extract_msg  # pyright: ignore[reportMissingImports] - optional: CI imports this module without it
    except ImportError:
        return None
    message = extract_msg.openMsg(str(path))
    try:
        found = [
            (getattr(a, "longFilename", None) or getattr(a, "shortFilename", None), a.data) for a in message.attachments
        ]
        return [(str(n), d) for n, d in found if n and isinstance(d, bytes)]
    finally:
        message.close()


def lay_out_matter(src: Path, dest: Path) -> dict[str, Any]:
    """Copy the matter's files and the papers attached to its saved emails; count what was left out, by type."""
    counts: dict[str, Any] = {"files": 0, "attachments": 0, "msg_skipped": 0, "skipped_by_type": {}}
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = path.relative_to(src)
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / rel)
        counts["files"] += 1
        if path.suffix.lower() not in (".eml", ".msg"):
            continue
        try:
            found = _attachments_eml(path) if path.suffix.lower() == ".eml" else _attachments_msg(path)
        except Exception:  # noqa: BLE001 - one unreadable email is counted; the rest of the matter is laid out
            found = []
            _skip(counts, f"unreadable {path.suffix.lower()}")
        if found is None:
            counts["msg_skipped"] += 1
            continue
        for name, data in found:
            if Path(name).suffix.lower() in PAPERS:
                target = fit_name(dest / rel.parent, f"{path.stem} - {Path(name).name}")
                target.write_bytes(data)
                counts["attachments"] += 1
            else:
                _skip(counts, f"attachment {Path(name).suffix.lower() or '(none)'}")
    return counts


def _skip(counts: dict[str, Any], kind: str) -> None:
    counts["skipped_by_type"][kind] = counts["skipped_by_type"].get(kind, 0) + 1


# -- the Doorway: the folders as the firm's system, filing into out/filed ---------------------------


def base_from_examples(base: Path, examples: Path) -> None:
    """No base given: the newest of the examples (by time, then name) is copied in as the base, as the seat lays
    out a kind whose library holds examples and no base (seat_calls.py ``op_library``)."""
    if any(p.suffix.lower() == ".docx" for p in base.iterdir()):
        return
    found = [p for p in examples.iterdir() if p.suffix.lower() == ".docx"] if examples.is_dir() else []
    if found:
        newest = max(found, key=lambda p: (p.stat().st_mtime, p.name))
        shutil.copy2(newest, base / newest.name)


def library_counts(folders: dict[str, Path], attorney: str | None = None) -> dict[str, Any]:
    """How many accepted bases and finished examples the run was given, and how many of the firm's served court
    forms and whether one is on the revision the filler fills (form_sets.py): the kind's ``library`` step reads it."""

    def count(key: str) -> int:
        folder = folders.get(key)
        return sum(1 for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder and folder.is_dir() else 0

    return {
        "base": count("firm_base"),
        "examples": count("examples"),
        **form_sets.counts(folders.get(form_sets.FOLDER), attorney),  # ``attorney``: the job's, by printed name
    }


class FolderDoorway:
    def __init__(
        self, *, matter: str, folders: dict[str, Path], filed: Path, state_dir: Path, attorney: str | None = None
    ) -> None:
        self.matter, self.folders, self.filed, self.state_dir = matter, folders, filed, state_dir
        self.receipts = filed / "receipts.json"
        #: The job's responsible attorney by name, for the court form's attorney block (form_sets.py).
        self.attorney = attorney

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library" and query.get("matter") == self.matter:
            return library_counts(self.folders, self.attorney)
        if target == form_sets.TARGET and query.get("matter") == self.matter:
            # The court's form interrogatories, filled on the firm's own served copy as the seat's doorway fills them.
            return form_sets.serve(query, self.folders, self.filed.parent / "forms", self.attorney)
        if target in doc_pages.TARGETS and query.get("matter") == self.matter:
            # A revision's exhibit pages, cut as the seat's doorway cuts them (doc_pages.py).
            tools = getattr(self, "tools", None) or doc_pages.default_tools()
            return doc_pages.serve(target, query, self.folders, self.filed.parent / "cuts", tools)
        if target == "delivered_unchanged" and query.get("matter") == self.matter and "delivered" in self.folders:
            # A rehearsal's delivered files are the folder it was given, which nothing changes while it runs:
            # only a name the folder lacks is unknown (documents/job.py ``_file`` reads this before filing).
            have = {p.name for p in self.folders["delivered"].iterdir() if p.is_file()}
            return {"changed": [], "unknown": [n for n in query.get("files") or [] if n not in have]}
        if query.get("matter") != self.matter or target not in self.folders:
            raise KeyError(f"no read {target!r} for matter {query.get('matter')!r}")
        return {"path": str(self.folders[target])}

    def _held(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "file_document":
            raise NotSupported(f"this Doorway files documents only, not {verb}")
        data = kept.read_kept(self.state_dir, spend.parse_call_idem_key(idem_key)[0], payload)
        self.filed.mkdir(parents=True, exist_ok=True)
        (self.filed / Path(str(payload["name"])).name).write_bytes(data)
        held = self._held()
        # What a revision's filing carries beside the document (the file it replaces, a note's role) is kept
        # with the receipt and read back with it, as a receiver that files in place would.
        extra = {k: payload[k] for k in ("revises", "role", "beside", form_sets.FINGERPRINT) if k in payload}
        held[idem_key] = {"name": Path(str(payload["name"])).name, **extra}
        self.receipts.write_text(json.dumps(held, indent=1))
        return held[idem_key]

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return self._held().get(idem_key)

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """What is filed now, in the payload's own terms, so the runner compares it with what it sent."""
        data = (self.filed / str(receipt["name"])).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        extra = {k: receipt[k] for k in ("revises", "role", "beside", form_sets.FINGERPRINT) if k in receipt}
        return {"name": receipt["name"], "sha256": sha, "size": len(data), "matter": self.matter, **extra}


# -- the run ----------------------------------------------------------------------------------------


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        state = str(store.job(st.conn, job_id)["state"])
        if state not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(0.5)
    raise TimeoutError("the job did not end in time")


def _results(conn: Any, job_id: int) -> dict[str, Any]:
    return {
        str(step): json.loads(value)
        for step, value in conn.execute("SELECT step, result_json FROM step_results WHERE job_id = ?", (job_id,))
    }


def report(conn: Any, job_id: int, started: float, laid_out: dict[str, Any]) -> dict[str, Any]:
    """The run as codes and counts only."""
    row = store.job(conn, job_id)
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)
    ).fetchone()
    results = _results(conn, job_id)
    final = results.get("check") or results.get("draft") or {}
    documents = list((final.get("result") or {}).get("documents") or [])
    findings: dict[str, int] = {}
    # A held job has no check result: its first findings are what the check step kept before it stopped.
    kept = conn.execute("SELECT value_json FROM checkpoints WHERE job_id = ? AND step = 'check'", (job_id,)).fetchone()
    first = final.get("findings") if "check" in results else (json.loads(kept[0]) or {}).get("findings") if kept else []
    for f in first or []:
        findings[f["code"]] = findings.get(f["code"], 0) + 1
    # What the recheck left for the attorney, filed in the note beside the documents.
    noted: dict[str, int] = {}
    for f in (results.get("check") or {}).get("noted") or []:
        noted[f["code"]] = noted.get(f["code"], 0) + 1
    refused: dict[str, int] = {}
    for (reply,) in conn.execute("SELECT reply_json FROM calls WHERE job_id = ? AND reply_json IS NOT NULL", (job_id,)):
        # A settled call keeps the whole ModelReply wire (spend._settle): a work run's reply is its content.
        content = (json.loads(reply) or {}).get("content")
        result = content.get("result") if isinstance(content, dict) else None
        for code in (result.get("refused") if isinstance(result, dict) else None) or []:
            refused[code] = refused.get(code, 0) + 1
    keys = ("set_type", "set_number", "request_count", "highlighted")
    return {
        "refused": refused,
        "ending": {"state": row["state"], "question": wait[0] if wait else None, "help": helped[0] if helped else None},
        "documents": [{k: d.get(k) for k in keys} for d in documents],
        "filed": (results.get("file") or {}).get("filed", 0),
        "findings_first_check": findings,
        "noted": noted,
        "revised": bool(final.get("revised")),
        "usage_micros": spend.spend_of(conn, job_id),
        "wall_s": round(time.monotonic() - started, 1),
        "matter_laid_out": laid_out,
        **({"revision": revision_report(results)} if json.loads(row["inputs_json"]).get("revise") else {}),
    }


def revision_report(results: dict[str, Any]) -> dict[str, Any]:
    """A revision's report, codes and counts only, from the revise path's own step results: each change made
    (its file, target and part, from a result's ``changes``), the proof that nothing else changed (a result's
    ``proof``), and the delivered exhibits touched (a result's ``touched``, documents/revise/exhibits.py)."""
    changed, proof, touched = [], None, []
    for result in results.values():
        if not isinstance(result, dict):
            continue
        for c in result.get("changes") or []:
            if isinstance(c, dict):
                changed.append({k: c.get(k) for k in ("file", "target", "part", "kind")})
        proof = result.get("proof", proof)
        touched += [str(x) for x in result.get("touched") or []]
    return {"changed": changed, "proof": proof, "exhibits_touched": sorted(set(touched))}


def run_job(args: argparse.Namespace) -> dict[str, Any]:
    started = time.monotonic()
    out, state = Path(args.out), Path(args.state)
    laid_out = lay_out_matter(Path(args.src), out / "matter")
    examples = Path(args.examples) if args.examples else out / "no-examples"
    examples.mkdir(parents=True, exist_ok=True)
    base = out / "base"
    base.mkdir(parents=True, exist_ok=True)
    if args.base:
        shutil.copy2(args.base, base / Path(args.base).name)
    base_from_examples(base, examples)
    folders = {"matter_files": out / "matter", "firm_base": base, "examples": examples, "rules": Path(args.rules)}
    if args.delivered:
        folders["delivered"] = Path(args.delivered)
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    if args.forms:  # the firm's served court forms as the seat lays them out (form_sets.py ``write_stocked``)
        folders[form_sets.FOLDER] = Path(args.forms)
    ports.doorway = FolderDoorway(
        matter=args.matter, folders=folders, filed=out / "filed", state_dir=state, attorney=args.attorney
    )
    # The default agent runs through the ops machine's claude shim: when the Machine has accounts to
    # move between, a run that meets one's limit goes on the next (accounts.py). A given command is
    # run as written, on nothing but itself.
    # Only when asked (--move-accounts): a rehearsal must not drift onto the account a client's
    # hand-finishing runs on because another ran out.
    accounts = MachineAccounts.detect() if args.move_accounts and not args.worker_cmd else None
    refuse_on_client_key("rehearse_job")  # the agent's run would bill the firm's key on a client workspace
    ports.worker = CliWorker(args.worker_cmd, accounts=accounts)
    st = store.Store(state / "state.db")
    registry = Registry([PACK_KINDS])
    if registry.get(args.kind) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    job_id = intake.submit(
        st,
        registry,
        kind=args.kind,
        inputs={"matter": args.matter, "ask": args.ask, **({"revise": True} if args.delivered else {})},
        routine_id="rehearsal",
        reply_to="requester",
        now=SystemClock().now(),
        cost_cap_micros=int(args.cap_usd * 1_000_000),
    )
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + args.timeout_s)
    finally:
        runner.close()
    return report(st.conn, job_id, started, laid_out)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.rehearse_job")
    ap.add_argument("--src", default=None, help="the matter's files")
    ap.add_argument("--base", default=None, help="the firm's base document (.docx)")
    ap.add_argument("--case", default=None, help="a medical chronology's saved case folder (case_folder.py)")
    ap.add_argument("--pages-left", type=int, default=100_000, help="a chronology's pages left in the cycle")
    ap.add_argument("--approved-pages", type=int, default=0, help="a chronology's overage pages SMD approved")
    ap.add_argument("--kind", default=KIND, help="the law pack's kind to rehearse (packs/law_ca/kinds/<kind>)")
    ap.add_argument("--client", default=None, help="a chronology case's client to run, on a joint matter")
    ap.add_argument("--delivered", default=None, help="a revision: the documents the firm already has")
    ap.add_argument("--examples", default=None, help="a folder of the firm's finished documents of the kind")
    ap.add_argument("--rules", default=None, help="the firm's recorded rules, as a text file")
    ap.add_argument(
        "--forms", default=None, help="discovery_set: the firm's served court forms, laid out (form_sets.py)"
    )
    ap.add_argument("--attorney", default=None, help="discovery_set: the matter's responsible attorney, by name")
    ap.add_argument("--ask", default=None)
    ap.add_argument("--index", default=None, help="matter_documents: the matter's listing (records_rehearsal.py)")
    ap.add_argument("--ask-file", default=None, help="matter_documents: the request email's text, as a file")
    ap.add_argument("--subject", default=None, help="matter_documents: the request email's subject")
    ap.add_argument("--firm", default=None, help="demand_letter: the demand inputs (demand-firm.yaml's folder)")
    ap.add_argument("--facts", default=None, help="demand_letter: the matter record's fields, as JSON")
    ap.add_argument("--roster", default=None, help="demand_letter: the firm's attorney roster folder")
    ap.add_argument("--wants", default=None, help="demand_letter: gap_audit, demand, or both (the default)")
    ap.add_argument("--matter", default=None)
    ap.add_argument("--parties", default=None, help="work_order: the matter's party records (order_rehearsal.py)")
    ap.add_argument("--key", default=None, help="work_order: the answer key, the hand-finished sets")
    ap.add_argument("--asked-kind", default="discovery_set", help="work_order: the kind the seat job is")
    ap.add_argument("--page-store", default=None, help="work_order: a saved copy of the seat's page store, read only")
    ap.add_argument("--out", required=True, help="an empty folder: the matter laid out, and what is filed")
    ap.add_argument("--state", required=True, help="an empty folder for the runner's state")
    ap.add_argument("--worker-cmd", default=None, help="run this instead of the default agent command")
    ap.add_argument("--cap-usd", type=float, default=20.0, help="the job's cost cap")
    ap.add_argument("--move-accounts", action="store_true", help="on a usage limit, go on to the next account")
    ap.add_argument("--timeout-s", type=float, default=6 * 3600.0)
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if args.case:
        from workrunner_adapters import case_folder  # the chronology's case, scored; nothing filed anywhere

        line = case_folder.run_case(args)
        print(json.dumps(line, sort_keys=True))
        return 0 if line["ending"]["state"] == "finished" else 1
    if args.kind == "demand_letter":
        from workrunner_adapters import demand_rehearsal  # the lay-out in the jobs runner's code; nothing sent

        need = [f"--{k}" for k in ("src", "firm", "facts", "ask", "matter") if getattr(args, k) is None]
        if need:
            parser.error(f"the arguments are required for demand_letter: {', '.join(need)}")
        line = demand_rehearsal.run(args, PACK_KINDS)
        print(json.dumps(line, sort_keys=True))
        return 0 if line["ending"]["state"] == "finished" else 1
    if args.kind == "matter_documents":
        from workrunner_adapters import records_rehearsal  # a matter's documents, named; nothing sent anywhere

        need = [f"--{k.replace('_', '-')}" for k in ("src", "ask_file", "matter") if getattr(args, k) is None]
        if need:
            parser.error(f"the arguments are required for matter_documents: {', '.join(need)}")
        line = records_rehearsal.run(args, PACK_KINDS)
        print(json.dumps(line, sort_keys=True))
        return 0 if line["ending"]["state"] == "finished" else 1
    if args.kind == "work_order":
        from workrunner_adapters import order_rehearsal  # the request planned and scored; nothing sent anywhere

        need = [f"--{k.replace('_', '-')}" for k in ("src", "ask_file", "matter") if getattr(args, k) is None]
        if need:
            parser.error(f"the arguments are required for work_order: {', '.join(need)}")
        line = order_rehearsal.run(args, PACK_KINDS)
        print(json.dumps(line, sort_keys=True))
        return 0 if line.get("score", {}).get("met", line["ending"]["state"] == "finished") else 1
    missing = [f"--{k}" for k in ("src", "base", "rules", "ask", "matter") if getattr(args, k) is None]
    if missing:
        parser.error(f"the arguments are required without --case: {', '.join(missing)}")
    line = run_job(args)
    print(json.dumps(line, sort_keys=True))
    if line["matter_laid_out"]["msg_skipped"]:
        print(
            f"msg_skipped: {line['matter_laid_out']['msg_skipped']} .msg emails not opened: install extract-msg",
            file=sys.stderr,
        )
    return 0 if line["ending"]["state"] == "finished" else 1


if __name__ == "__main__":
    raise SystemExit(main())
