"""What code decides about a demand before anything is paid, over a folder: one copy for both routes.

The demand lane's run (``run.py``) and the work runner's demand kind (``packs/law_ca/kinds/demand_letter``)
make the same free decisions in the same order, from the same modules (run.py's free stages, lifted here on
2026-12-09 so neither route keeps its own copy):

1. the matter record read in full, or the job stops (``check_facts``, ``facts_unread``);
2. each file's text extracted and the printed emails walled by sender and recipient (``preflight.run``);
3. the premise: a carrier identified, coverage not denied in writing, not settled or filed (``premise.run``,
   with the firm's phrase lists and domains, ``premise_settings``); a failed premise is the Coverage Posture
   Report and no demand;
4. pre-suit or litigation, read off the file; a file that does not say is a stop (``variant_of``,
   ``demand_kind_unclear``);
5. who signs: the attorney the request names, else the responsible attorney (``choose_signer``,
   ``require_signature``);
6. the demand figure from the request's own words, or the policy limits (``figure_of``).

``run.py`` calls 1, 3 and 4 as its stages always did (each recorded in its state file), and
``library_pick.select`` calls 5 and 6. ``lay_out`` runs all six over a folder a pull (or a rehearsal's
``corpus_from_folder``) filled, and writes ``laid_out.json``: the decisions, the record's fields, each file's
text and what is held out, every path relative to the folder, so an agent's copy of it reads the same. A
stop is written there as its code and sentence (``stop``), never raised: the kind's first step turns it into
the declared stop. Nothing here reads a model or spends anything.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from operator_connector_sdk.library import roster as roster_mod

from . import facts as facts_mod
from . import house, house_crabtree, preflight, premise, pull, terms
from .outcome import (
    DEMAND_KIND_UNCLEAR,
    FACTS_UNREAD,
    FIGURE_UNCLEAR,
    NO_SIGNATURE,
    NOT_AN_ATTORNEY,
    DemandFailed,
    DemandHold,
    coded,
)
from .signers import signer_for, who_signs

LAYOUT = "laid_out.json"
#: The lay-out's own version: the kind refuses one it does not read.
VERSION = 1
#: Where a file a machine must transcribe is copied, inside the folder, for the agent's copy to reach it.
SCAN = "scan"


# -- the decisions, one copy for both routes -----------------------------------------------------------


def check_facts(facts: dict[str, Any]) -> None:
    """The matter record read in full, or the job stops before anything is read or paid."""
    errs = facts_mod.blocking_errors(facts)
    if errs:
        raise DemandFailed(
            coded(
                FACTS_UNREAD,
                "the matter record could not be read in full, so the privilege wall and the "
                "letter's names cannot be checked: " + "; ".join(errs)[:400],
            )
        )


def premise_settings(firm: Any) -> dict[str, Any]:
    """The firm's premise phrase lists, its signature line and its domains, as ``premise`` reads them."""
    return {
        **firm.data["premise"],
        "_firm_signature": firm.data["format"]["firm_signature"],
        "_firm_domains": list(firm.firm_domains),
    }


def variant_of(decision: dict[str, Any]) -> str:
    """``pre_suit`` or ``litigation`` as the file shows it; anything else stops before anything is paid."""
    variant = decision.get("variant") or {}
    name = variant.get("variant")
    if name not in ("pre_suit", "litigation"):
        raise DemandHold(
            coded(DEMAND_KIND_UNCLEAR, "the file does not say whether this is a pre-suit or a litigation demand: ")
            + "; ".join(variant.get("evidence") or ["no evidence either way"])[:300]
            + ". Nothing was spent."
        )
    return str(name)


def choose_signer(
    firm: Any, responsible: str | None, request: str, roster: roster_mod.Roster
) -> tuple[str | None, bool, dict[str, str] | None]:
    """``(who, named by the request, their signature row)``. Someone the roster does not list as an attorney
    stops the job; a signature row of None is ``require_signature``'s to stop on, after the caller's own
    checks (``library_pick.select`` checks the attorney's format between the two)."""
    who, named = who_signs(firm, responsible, request, roster)
    signs = signer_for(firm, who, roster)
    if roster.status == roster_mod.OK and not roster.is_attorney(who):
        raise DemandHold(
            coded(
                NOT_AN_ATTORNEY,
                f"the {'requested' if named else 'responsible'} attorney ({who or 'none on the matter'}) is not an attorney on the firm's roster; "
                "a demand is never signed for someone who is not. Nothing was spent.",
            )
        )
    return who, named, signs


def require_signature(signs: dict[str, str] | None, who: str | None, named: bool) -> dict[str, str]:
    """The signature row, or the job stops: a demand is never signed for an attorney not mapped."""
    if not signs:
        raise DemandHold(
            coded(
                NO_SIGNATURE,
                f"no signature is authored for the {'requested' if named else 'responsible'} attorney ({who or 'none on the matter'}); "
                "a demand is never signed for an attorney who has not been mapped. Nothing was spent.",
            )
        )
    return signs


def figure_of(request: str) -> int | None:
    """The demand figure the request names, in cents, or None (the policy limits); two figures stop."""
    try:
        return terms.demand_figure(request)
    except terms.FigureUnclear as exc:
        raise DemandHold(
            coded(FIGURE_UNCLEAR, f"{exc}; which one is the demand is the attorney's call. Nothing was spent.")
        ) from None


# -- a folder as the matter: the rehearsal's pull ------------------------------------------------------


def _file_row(src: Path, path: Path) -> dict[str, Any]:
    rel = path.relative_to(src)
    folder = "/" + rel.parent.as_posix() if rel.parent != Path(".") else "/(root)"
    data = path.read_bytes()
    return {
        "id": "doc-" + hashlib.sha256(rel.as_posix().encode("utf-8")).hexdigest()[:12],
        "name": path.name,
        "ext": path.suffix.lower(),
        "folderId": folder,
        "folder": folder,
        "path": str(path),
        "ok": True,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def corpus_from_folder(src: Path, data: Path, firm: Any, client: set[str]) -> dict[str, Any]:
    """The pull over a folder of the matter's files (a rehearsal's, never the firm's system): the firm's own
    selection, then every saved email walled or kept by its parties (``pull.split_emails``), as ``pull.run``
    leaves the seat's. Writes corpus.json, walled.json and pull-report.json in ``data``."""
    data.mkdir(parents=True, exist_ok=True)
    listed = [_file_row(src, p) for p in sorted(src.rglob("*")) if p.is_file()]
    folders = {str(r["folderId"]): str(r["folder"]) for r in listed}
    rows = pull.select(listed, folders, firm)
    mail = pull.split_emails(rows, data, firm, client)
    files = [{**r, "kind": "file"} for r in rows if r["ext"] != ".msg"]
    corpus = files + mail["kept"]
    report = {
        "listed": len(listed),
        "selected": len(rows),
        "emails_kept": sum(1 for k in mail["kept"] if k["kind"] == "email_body"),
        "emails_walled": [{"name": w["name"], "reason": w["reason"]} for w in mail["walled"]],
        "emails_unreadable": mail["unreadable"],
    }
    (data / "corpus.json").write_text(json.dumps(corpus, indent=1), encoding="utf-8")
    (data / "walled.json").write_text(json.dumps(mail["walled"], indent=1), encoding="utf-8")
    (data / "pull-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


# -- the lay-out ---------------------------------------------------------------------------------------


def _relative(data: Path, path: Any) -> str | None:
    if not path:
        return None
    try:
        return Path(str(path)).resolve().relative_to(data.resolve()).as_posix()
    except ValueError:
        return None


def _documents(data: Path) -> list[dict[str, Any]]:
    """Each file the wall kept, with its text and the pages a machine must transcribe; a file with pages to
    transcribe is copied under ``scan/`` so the agent's copy of the folder holds it."""
    rows = [json.loads(line) for line in (data / "extracted.jsonl").read_text(encoding="utf-8").splitlines() if line]
    out = []
    for r in rows:
        doc = {k: r.get(k) for k in ("id", "name", "folder", "kind", "pages", "transcribe", "unextractable")}
        doc["text"] = _relative(data, r.get("text_path"))
        if r.get("transcribe") and r.get("source_path"):
            dest = data / SCAN / f"{r['id']}{Path(str(r['source_path'])).suffix.lower()}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(r["source_path"]), dest)
            doc["source"] = dest.relative_to(data).as_posix()
        out.append(doc)
    return out


def _walled(data: Path) -> list[dict[str, Any]]:
    p = data / "walled.json"
    rows = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    return [{"id": w.get("id"), "name": w.get("name"), "reason": w.get("reason"), "text": _relative(data, w.get("text_path"))} for w in rows]  # fmt: skip


def _addressee(variant: str | None, facts: dict[str, Any]) -> str | None:
    """Who the demand goes to, from the matter record: defense counsel of record in litigation (only when the
    record names exactly one), the carrier pre-suit. None is a highlighted blank in the letter."""
    if variant == "litigation":
        counsel = list(facts.get("defense_counsel") or [])
        return counsel[0] if len(counsel) == 1 else None
    return facts.get("insurer") or None


def record_fields(
    facts: dict[str, Any], variant: str | None, signs: dict[str, str] | None, figure: Any
) -> dict[str, Any]:
    """The values code writes where the letter's tokens stand, each from the matter record or the request;
    None where the record holds none (a highlighted blank)."""
    return {
        "client": facts.get("client_name") or None,
        "date_of_loss": facts.get("date_of_loss") or None,
        "claim_number": facts.get("claim_number") or None,
        "carrier": facts.get("insurer") or None,
        "addressee": _addressee(variant, facts),
        "signer": (signs or {}).get("signer") or None,
        "figure": house_crabtree.figure_text(figure),
    }


def names(firm: Any, matter_number: str, job_id: str, date_stamp: str, client: str) -> dict[str, str]:
    """Every file's name, code-given: the firm's own templates, and the demand's house name."""
    ctx = {"date": date_stamp, "matter_number": matter_number, "job": job_id[-6:]}
    d = firm.data["delivery"]
    demand = house.out_name(client)
    return {
        "folder": d["folder_template"].format(**ctx),
        "gap_audit": d["gap_audit_name_template"].format(**ctx),
        "coverage_report": d["coverage_report_name_template"].format(**ctx),
        "demand": demand,
        "attorney_notes": f"{Path(demand).stem} - attorney notes.docx",
    }


def _decide(out: dict[str, Any], firm: Any, facts: dict[str, Any], request: str, roster: roster_mod.Roster) -> None:
    """Steps 4 to 6 for a job that asks for the demand; each stop raises."""
    variant = variant_of({"variant": out["variant_evidence"]})
    who, named, signs = choose_signer(firm, facts.get("responsible_attorney"), request, roster)
    signs = require_signature(signs, who, named)
    figure = figure_of(request)
    out.update(variant=variant, signer={"who": who, "named": named, **signs}, figure_cents=figure)
    out["record"] = record_fields(facts, variant, signs, figure)


def lay_out(
    data: Path,
    *,
    firm: Any,
    facts: dict[str, Any],
    request: str,
    roster: roster_mod.Roster,
    job: dict[str, str],
    wants: tuple[str, ...],
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Steps 1 to 6 over ``data`` (corpus.json and walled.json already there), written to laid_out.json.

    ``job``: ``matter_number``, ``job_id``, ``pulled_on`` (the gap audit's "as of" date, ISO), ``today`` (the
    drafting date in words) and ``stamp`` (the files' date). ``wants``: the deliverables asked for."""
    out: dict[str, Any] = {"version": VERSION, "pulled_on": job["pulled_on"], "today": job["today"]}
    out.update(wants=list(wants), stop=None, coverage_md=None, variant=None, signer=None, figure_cents=None)
    out["record"] = record_fields(facts, None, None, None)
    out["names"] = names(firm, job["matter_number"], job["job_id"], job["stamp"], str(facts.get("client_name") or ""))
    out["domains"] = {"firm": list(firm.firm_domains), "consumer": list(firm.consumer_domains)}
    out["client_emails"] = sorted(set(facts.get("client_emails") or []))
    try:
        check_facts(facts)
        report = preflight.run(data, firm, facts, log)
        out["unread"] = report["unextractable"]
        holder = SimpleNamespace(matter_number=job["matter_number"])
        decision = premise.run(data, holder, facts, premise_settings(firm), job["today"])
        out["premise"] = {k: decision[k] for k in ("passed", "gates", "premise_facts")}
        out["variant_evidence"] = decision["variant"]
        out["documents"], out["walled"] = _documents(data), _walled(data)
        if not decision["passed"]:
            out["coverage_md"] = (data / "coverage-report.md").read_text(encoding="utf-8")
        elif "demand" in wants:
            _decide(out, firm, facts, request, roster)
    except (DemandHold, DemandFailed) as exc:
        said = str(exc)
        out["stop"] = {"code": said.split(":", 1)[0], "said": said}
    tmp = data / f".{LAYOUT}.tmp"
    tmp.write_text(json.dumps(out, indent=1), encoding="utf-8")
    tmp.replace(data / LAYOUT)
    return out


__all__ = [
    "LAYOUT",
    "check_facts",
    "choose_signer",
    "corpus_from_folder",
    "figure_of",
    "lay_out",
    "names",
    "premise_settings",
    "record_fields",
    "require_signature",
    "variant_of",
]
