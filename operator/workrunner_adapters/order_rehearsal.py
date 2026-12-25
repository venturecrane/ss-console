"""Rehearse the request planner (the ``work_order`` kind) at $0 on one real request, scored against an answer key.

    python -m workrunner_adapters.rehearse_job --kind work_order --src <matter files dir> [--index <listing.json>]
        --ask-file <the request email's text> [--subject "<subject>"] --matter <number>
        [--parties <party records.json>] [--asked-kind discovery_set] --key <key.json>
        --out <dir> --state <dir> [--worker-cmd "<command>"]

The runner, the law pack's kind and the agent program (worker_cli.py) run as on the firm's workspace; the
firm's system is a folder. ``listing`` is --index or every file under --src (``listing``);
``file_text`` is a file's text (doc_pages.file_text: a PDF's layer, a page with none as the seat's page store
holds it, --page-store a saved copy of that store read only, then the workspace store; a saved email's head and body; a .txt file as it
is); ``matter_parties`` is --parties, the matter's party records as
``{"parties": [{"name", "side": "client"|"other", "roles": [...]}]}``.
Nothing is sent, filed or asked: the kind declares no effect.

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.

THE ANSWER KEY (--key) is the hand-finished sets for the request, written down before the run:
``{"parties": ["<party as the sets name it>", ...], "sets": [{"path": "<a finished set, .docx or .txt>",
"type": "<set type>", "party": "<one of parties>"}, ...]}``. A relative path is read beside the key. The run is
scored on the parties by count and by name (records_contract.order ``same``), and the key's sets are
compared across defendants per set type: each set's text with every key party's spellings masked, word by
word against the first set of its type (difflib), so the report says how alike each set type is.

Prints ONE JSON line of codes and counts, never a name or a file's text.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import time
from pathlib import Path
from typing import Any

from records_contract import order as order_rules
from workrunner.core import intake, spend, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.errors import NotSupported
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters import doc_pages, order_pages
from workrunner_adapters.worker_cli import CliWorker
from workrunner_adapters.paid_guard import refuse_on_client_key

KIND = "work_order"
#: A set type whose sets, masked, are at least this alike across defendants is one document with the
#: party changed (planner design v2, F8: lines 2 to n may start from line 1's set).
NEAR_IDENTICAL = 0.95
MASK = "PARTYNAME"


def listing(src: Path, index: Path | None) -> list[dict[str, Any]]:
    """The matter's listing as the rehearsal serves it, each row with the path of its file under ``src``."""
    rows: list[dict[str, Any]]
    if index is None:
        files = sorted(p for p in src.rglob("*") if p.is_file())
        rows = [{"id": str(p.relative_to(src)), "name": p.name, "folder": str(p.parent.relative_to(src)).strip(".")}
                for p in files]  # fmt: skip
    else:
        rows = [dict(r) for r in json.loads(index.read_text(encoding="utf-8"))]
    for r in rows:
        rel = str(r.get("path") or Path(str(r.get("folder") or "")) / str(r["name"]))
        path = src / rel
        r["path"] = str(path)
        r.setdefault("type", path.suffix.lower().lstrip("."))
        r.setdefault("size", path.stat().st_size if path.is_file() else 0)
    return rows


class OrderDoorway:
    """The firm's system as a folder: the listing, a file's text, and the matter's party records."""

    def __init__(self, *, matter: str, rows: list[dict[str, Any]], records: dict[str, Any], out: Path,
                 store: Any = None) -> None:  # fmt: skip
        self.matter, self.out, self.records = matter, out, records
        self.rows = {str(r["id"]): r for r in rows}
        #: Where a scanned page's reading comes from (doc_pages.transcribed): a saved store, else the seat's own.
        self.store = store

    def _own(self, query: dict[str, Any]) -> None:
        if query.get("matter") != self.matter:
            raise KeyError(f"no matter {query.get('matter')!r}")

    def read(self, target: str, query: dict[str, Any]) -> Any:
        self._own(query)
        if target == "listing":
            served = self.out / "listing.json"
            served.write_text(json.dumps([{k: r[k] for k in ("id", "name", "folder")} for r in self.rows.values()]))
            return {"path": str(served)}
        if target == "file_text":
            path = Path(self.rows[str(query.get("file"))]["path"])
            tools = doc_pages.default_tools()
            return doc_pages.file_answer(doc_pages.file_text(path, self.out / "text", tools, self.store))
        if target == "matter_parties":
            return self.records
        if target == order_pages.TARGET:
            return order_pages.serve(query, [(fid, Path(r["path"])) for fid, r in self.rows.items()])
        if target == "cut_pages":
            # The planner's page read: its pages cut by listing id (packs/law_ca/work_order/page_read.py).
            pieces = [(Path(self.rows[str(p["file"])]["path"]), [int(n) for n in p["pages"]]) for p in query["pieces"]]
            return {"path": str(doc_pages.cut(pieces, self.out / "cuts", doc_pages.default_tools()))}
        if target == order_pages.KEEP:
            # The readings kept in the workspace's store under the matter, as a real job keeps them.
            files = {fid: Path(r["path"]) for fid, r in self.rows.items()}
            return order_pages.keep(query, files, self.matter, None,
                                    lambda path: doc_pages.forget(path, self.out / "text"))  # fmt: skip
        raise KeyError(f"no read {target!r}")

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported(f"the planner rehearsal performs nothing, not {verb}")

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return None

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported("the planner rehearsal performs nothing")


# -- the answer key ----------------------------------------------------------------------------------------


def set_text(path: Path) -> str:
    """A finished set's text: a text file as it is, a Word file through the jobs runner's one Word reader."""
    if path.suffix.lower() in (".txt", ".md"):
        return path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".docx":
        from jobs.matter.word import record_docx_text  # pyright: ignore[reportMissingImports] - the jobs runner

        return str(record_docx_text(path))
    raise KeyError(f"no text read for a {path.suffix or 'nameless'} file")


def _spellings(name: str) -> list[str]:
    got = order_rules.spellings(name)
    return got + ([name.split(",")[0].strip()] if len(got) > 1 else [])


def masked(text: str, names: list[str]) -> list[str]:
    """The text's words with every spelling of every key party replaced by one mark, longest first."""
    spellings = sorted({s for n in names for s in _spellings(n) if s.strip()}, key=len, reverse=True)
    for s in spellings:
        words = [re.escape(w) for w in s.split()]
        text = re.sub(r"(?<![A-Za-z0-9])" + r"\s+".join(words) + r"(?![A-Za-z0-9])", f" {MASK} ", text, flags=re.I)
    return text.split()


def alike(key: dict[str, Any], base: Path) -> dict[str, Any]:
    """Per set type with two sets or more: how alike its sets are across defendants (each against the first,
    names masked), the lowest and the mean, and whether the type is one document with the party changed."""
    names = [str(n) for n in key.get("parties") or []]
    by_type: dict[str, list[list[str]]] = {}
    for s in key.get("sets") or []:
        path = Path(str(s["path"]))
        by_type.setdefault(str(s["type"]), []).append(
            masked(set_text(path if path.is_absolute() else base / path), names)
        )
    out: dict[str, Any] = {}
    for kind, texts in sorted(by_type.items()):
        if len(texts) < 2:
            out[kind] = {"sets": len(texts), "min": None, "mean": None, "near_identical": None}
            continue
        ratios = [difflib.SequenceMatcher(None, texts[0], t, autojunk=False).ratio() for t in texts[1:]]
        low, mean = round(min(ratios), 4), round(sum(ratios) / len(ratios), 4)
        out[kind] = {"sets": len(texts), "min": low, "mean": mean, "near_identical": low >= NEAR_IDENTICAL}
    return out


def score(made: dict[str, Any] | None, key: dict[str, Any]) -> dict[str, Any]:
    """The order's parties against the key's, by count and by name (``same``), as counts and key positions."""
    want = [str(n) for n in key.get("parties") or []]
    covers = made is not None and made.get("ending") in ("planned", "not_planned")
    got = [str(p["name_as_printed"]) for p in made["parties"]] if covers and made is not None else []
    matched = [i for i, w in enumerate(want, 1) if any(order_rules.same(w, g) for g in got)]
    extra = sum(1 for g in got if not any(order_rules.same(g, w) for w in want))
    return {
        "key_parties": len(want), "order_parties": len(got), "matched": len(matched),
        "missing_positions": [i for i in range(1, len(want) + 1) if i not in matched], "extra": extra,
        "met": bool(want) and len(matched) == len(want) and extra == 0 and len(got) == len(want),
    }  # fmt: skip


# -- the run -----------------------------------------------------------------------------------------------


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(0.5)
    raise TimeoutError("the job did not end in time")


#: The order's design-D records the report counts: the Doe defendants, papers cut for room and dropped as
#: copies, email hits and unread emails, roles dropped, pages left unread.
COUNTED = ("does", "not_opened", "aliases", "email_hits", "emails_unread", "roles_dropped", "unread_pages")


def _count(value: Any) -> int:
    """A count from a list, a dict or a number; 0 for anything else."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    return len(value) if isinstance(value, (list, dict)) else 0


def report(conn: Any, job_id: int, started: float, key: dict[str, Any] | None, base: Path) -> dict[str, Any]:
    """The run as codes and counts only."""
    row = store.job(conn, job_id)
    helped = conn.execute("SELECT stop_code, tried FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,))
    seconds = conn.execute(
        "SELECT COUNT(*) FROM help_requests WHERE job_id = ? AND cleared_by = 'second'", (job_id,)
    ).fetchone()[0]
    results = {str(s): json.loads(v) for s, v in conn.execute(
        "SELECT step, result_json FROM step_results WHERE job_id = ?", (job_id,))}  # fmt: skip
    made = results.get("read")
    found = helped.fetchone()
    problems = str(found[1]).partition(": ")[2].split(", ") if found and ": " in str(found[1]) else []
    line: dict[str, Any] = {
        "ending": {"state": row["state"], "help": found[0] if found else None},
        "problems": [p for p in problems if p in order_rules.PROBLEMS],
        "sent_back": seconds,
        "order": None if made is None else {
            "ending": made["ending"], "lines": len(made["lines"]), "parties": len(made["parties"]),
            "excluded": sorted(e["reason"] for e in made["excluded"]), "opened": made["opened"],
            "reply_lines": len(made["reply_lines"]),
            # Design D's counts, where the order carries them (codes and counts only, never a name).
            **{k: _count(made.get(k)) for k in COUNTED if k in made},
        },
        "usage_micros": spend.spend_of(conn, job_id),
        "wall_s": round(time.monotonic() - started, 1),
    }  # fmt: skip
    if key is not None:
        line["score"] = score(made, key)
        line["alike"] = alike(key, base)
    return line


def _store(args: argparse.Namespace) -> Any:
    """A saved copy of the seat's page store (--page-store), read only, then the workspace's own store, as a
    real job reads them (order_pages ``chained``); None with neither: the seat's own, if this is one."""
    saved = None
    if getattr(args, "page_store", None):
        from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner

        saved = page_store.PageStore(args.page_store, lane="drafting", read_only=True, log=lambda _m: None)
    got = order_pages.chained(saved)
    return got if got.on else None


def run(args: argparse.Namespace, pack_kinds: Path) -> dict[str, Any]:
    started = time.monotonic()
    out, state = Path(args.out), Path(args.state)
    out.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    rows = listing(Path(args.src), Path(args.index) if args.index else None)
    records = json.loads(Path(args.parties).read_text(encoding="utf-8")) if args.parties else {"parties": []}
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway = OrderDoorway(matter=args.matter, rows=rows, records=records, out=out, store=_store(args))
    refuse_on_client_key("rehearse_job --kind work_order")  # the agent's run would bill the firm's key
    ports.worker = CliWorker(args.worker_cmd)
    st = store.Store(state / "state.db")
    registry = Registry([pack_kinds])
    if registry.get(KIND) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    inputs = {"matter": args.matter, "ask": Path(args.ask_file).read_text(encoding="utf-8"), "kind": args.asked_kind}
    if args.subject:
        inputs["subject"] = args.subject
    job_id = intake.submit(
        st, registry, kind=KIND, inputs=inputs, routine_id="rehearsal", reply_to="requester",
        now=SystemClock().now(), cost_cap_micros=int(args.cap_usd * 1_000_000),
    )  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + args.timeout_s)
    finally:
        runner.close()
    key_path = Path(args.key) if args.key else None
    key = json.loads(key_path.read_text(encoding="utf-8")) if key_path else None
    return report(st.conn, job_id, started, key, key_path.parent if key_path else out)


__all__ = ["NEAR_IDENTICAL", "OrderDoorway", "alike", "masked", "report", "run", "score", "set_text"]
