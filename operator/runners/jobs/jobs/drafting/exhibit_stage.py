"""The exhibit build inside a response job: priced at scope, read and built before drafting.

WHY (plan 2026-12-01, "The design"). The firm asked for the exhibit PDFs with
every response to requests for production. ``exhibits`` decides every page at
$0; this module is the job's side of it:

* :func:`price` (at the scope stage, before anything is paid): the code read,
  then an upper bound on the paid readings (``exhibit_reads.price``) added to
  the job's own estimate (``response_cost.add_exhibits``). When the job with
  the exhibits would pass the firm's limits and the job without them would
  not, the exhibits are held and nothing is spent on them (Example 7).
* :func:`stage` (after transcription, before the units are drafted, so no
  response cites a document the build left out): the paid readings, the
  decision, the build and the check.

Every decision is code: a model reading returns a value from a closed list
and :data:`KIND_OF` / :data:`WHOSE_OF` say what it means.

A hold (:func:`hold`) never takes the responses down. The exhibit plan and the
page map are set aside, so every reader of ``exhibit_plan.load`` sees a job
with no exhibit table: the responses are drafted and filed as for a firm with
none, and the index is not written. The delivered verdict carries
``exhibit_hold: <why>`` (``outcome``), SMD is paged by work health, and the
attorney notes say no exhibits are attached (``endings.FIRM_MESSAGES``).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import exhibit_plan as xp, exhibit_reads as R, exhibits as X
from .outcome import DraftingFailed

HOLD = X.HOLD
#: The price and its page counts, written at scope (``response_cost`` holds the sum).
PRICE = "exhibits-price.json"
#: Where a held job's plan and page map go: kept for SMD, read by nothing.
HELD_PLAN, HELD_MAP = "exhibits.held.json", "exhibit_pages.held.json"
#: An exhibit that loses more than this share of the pages of the documents it
#: still holds is held, never filed: a check against a decision that strips the
#: client's own records. GUESS, not measured: on the seven hand-corrected sets
#: 752 of 11,023 pages came out and most of them as whole documents.
LOST_SHARE = 0.5
#: An exhibit file larger than this is held, never split. 412 MB was accepted
#: by the firm's document system on 2026-12-01 (measured); its limit is unknown.
MAX_EXHIBIT_BYTES = 420_000_000
#: The kind reader's answer, as the page's kind (``exhibits.decision_of``).
KIND_OF = {
    "record": "record", "bill": "record", "imaging": "record", "lien": "lien", "cover": "cover",
    "request_letter": "request_letter", "authorization": "authorization", "vendor_index": "vendor_index",
    "blank": "blank", "correspondence": "correspondence", "recorded_statement": "recorded_statement",
    "invoice": "invoice", "settlement_statement": "settlement_statement", "unknown": "unknown",
}  # fmt: skip
#: The whose-page look's subject, as the page's ``whose``: only a page shown to
#: be another person's leaves; both, none and unreadable stay unconfirmed (kept, named).
WHOSE_OF = {"client": "client", "other": "other", "both": "unconfirmed", "none": "unconfirmed",
            "unreadable": "unconfirmed"}  # fmt: skip


class Held(Exception):
    """The exhibits cannot be completed: ``why`` is the hold's sentence after the code."""


# ---- when it runs ---------------------------------------------------------------------------
#: The lane-proof key of a response job that builds its exhibits (``lane_proof.lane_key``).
KEY = "document-drafter.discovery_response_exhibits"


def proven(run_dir: Path | None = None) -> bool:
    """The exhibit build may run on this seat: a proof run, or its key proven
    (``lane-proofs.yaml``). Until then a firm with the switch on gets what it
    gets today, and its ``rules_without_code`` entry still stops the job."""
    from .. import lane_proof, proof_mode, seat_layout

    if proof_mode.active():
        return True
    return lane_proof.load(Path(run_dir or seat_layout.JOBS_RUN)).is_proven(KEY)


def on(firm_data: dict[str, Any] | None) -> bool:
    """The firm switched the build on and this seat may run it."""
    return X.enabled(firm_data) and proven()


def wanted(data: Path, firm_data: dict[str, Any] | None, units: list[dict[str, Any]]) -> bool:
    return (on(firm_data) and xp.load(Path(data), pages=False) is not None
            and any(u.get("variant") == xp.PRODUCTION for u in units))  # fmt: skip


def mark_envelope(job_dir: Path) -> None:
    """The job's envelope says ``exhibits``, so ``lane_proof.lane_key`` reads
    this path's key for the proof result. Never raises."""
    p = Path(job_dir) / "envelope.json"
    try:
        env = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(env, dict) and env.get("exhibits") is not True:
            X._atomic(p, {**env, "exhibits": True})
    except (OSError, ValueError):
        pass


def held(data: Path) -> str | None:
    """The hold's reason (``exhibit_hold: ...``) when the exhibits were held."""
    rec = X._read(Path(data) / X.BUILT)
    return str(rec["hold"]) if isinstance(rec, dict) and rec.get("hold") else None


def reason(data: Path, other: str | None) -> str | None:
    """A delivered verdict's reason: the exhibits' hold first (SMD's), then ``other``."""
    return "; ".join(x for x in (held(data), other) if x) or None


def hold(data: Path, why: str, log: Any = print) -> str:
    """Set the plan aside and record the hold; returns the reason."""
    data = Path(data)
    for src, dst in ((xp.FILE, HELD_PLAN), (X.PAGE_MAP, HELD_MAP)):
        if (data / src).is_file():
            (data / src).replace(data / dst)
    reason = f"{HOLD}: {why}"
    X._atomic(data / X.BUILT, {"built": [], "hold": reason, "summary": []})
    log(f"  exhibits held: {why}")
    return reason


def _joint(facts: dict[str, Any]) -> bool:
    return len([n for n in facts.get("client_names") or [] if str(n).strip()]) > 1


# ---- the price, at scope ------------------------------------------------------------------
def _readers(run: Any) -> R.Readers:
    from ..stages import whose_page

    return R.Readers(
        run.data, run.doorway, X.sources(run.data),
        read_model=run.firm.model("transcription"), kind_model=run.firm.model("transcription"),
        look_model=whose_page.DEFAULT_MODEL, firm=str((run.firm.data.get("firm") or {}).get("display_name") or "the firm"),
        matter_id=run.job.matter_id, record_to=run.job.job_dir / "page_store.json", log=run.log,
    )  # fmt: skip


def counts(rows: list[dict[str, Any]], stored: int) -> dict[str, int]:
    """The most paid readings the stage can make from the code read: a picture
    read of each page with no usable text (less those already read), a kind for
    each, and a whose-page look for each of those and each unconfirmed record page."""
    need = [r for r in rows if r.get("needs_read") and not r.get("unbuildable")]
    unsure = [r for r in rows if not r.get("needs_read") and r["whose"] == "unconfirmed" and r["kind"] == "record"
              and not r.get("unbuildable")]  # fmt: skip
    return {"reads": max(0, len(need) - stored), "kinds": len(need), "looks": len(need) + len(unsure)}


def price(run: Any, est: dict[str, Any], units: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The exhibits' price added to the job's estimate, or the exhibits held
    when the firm's limits would hold the job with them and not without them."""
    from ..limits import LimitHold
    from ..stages import whose_page
    from . import response_cost

    data = Path(run.data)
    if not wanted(data, run.firm.data, units) or held(data):
        return None
    mark_envelope(run.job.job_dir)
    facts = run._json("facts.json")
    if _joint(facts):
        hold(data, "a matter with more than one client", run.log)
        return None
    rows = X.read_pages(data, run.firm.data, facts)
    need = [(r["id"], int(r["page"])) for r in rows if r.get("needs_read") and not r.get("unbuildable")]
    n = counts(rows, len(_readers(run).stored(need)) if need else 0)
    model = run.firm.model("transcription")
    priced = R.price(run.pricing, float(run.limits.usd_per_scanned_page), whose_page.DEFAULT_MODEL, model, **n)
    X._atomic(data / PRICE, priced)
    spent = run.budget.refresh()
    try:
        run.limits.check_before_paid(projected_usd=max(0.0, float(est["usd"]) + priced["usd"] - spent),
                                     spent_usd=spent, stage="the exhibits")  # fmt: skip
    except LimitHold as h:
        try:
            run.limits.check_before_paid(projected_usd=max(0.0, float(est["usd"]) - spent), spent_usd=spent,
                                         stage="the first paid stage")  # fmt: skip
        except LimitHold:
            return priced  # the job itself is over: the estimate stage holds it, as without exhibits
        hold(data, f"over the cap before spend ({priced['usd']:.2f} USD for the exhibits; {h.setting})", run.log)
        return None
    response_cost.add_exhibits(data, priced, run.log)
    return priced


# ---- the stage, before drafting ----------------------------------------------------------
def _kinds(rows: list[dict[str, Any]], answers: dict[R.Key, dict[str, str]]) -> None:
    """A read page code still calls a record takes the kind reader's kind; a
    page the firm sent or received is the firm's paper (a lien stays named)."""
    for r in rows:
        a = answers.get((r["id"], int(r["page"])))
        if a is None:
            continue
        kind = KIND_OF[a["kind"]]
        if "firm" in (a["sender"], a["addressee"]) and kind != "lien":
            kind = "firm_paper"
        r["kind"] = kind


def _whose(rows: list[dict[str, Any]], subjects: dict[R.Key, str]) -> None:
    for r in rows:
        s = subjects.get((r["id"], int(r["page"])))
        if s is not None:
            r["whose"] = WHOSE_OF.get(s, "unconfirmed")


def _lost(rows: list[dict[str, Any]]) -> str | None:
    """The first exhibit that lost more than ``LOST_SHARE`` of the record pages
    of the documents it still holds to "another person's page". Paperwork,
    blank and repeated pages are expected losses and not counted; a document
    with no page kept is another person's whole document, named in the reply."""
    kept_docs = {r["id"] for r in rows if r["decision"] in X.KEPT}
    per: dict[str, Counter[str]] = {}
    for r in rows:
        if r["id"] not in kept_docs:
            continue
        if r["decision"] in X.KEPT:
            per.setdefault(r["letter"], Counter())["kept"] += 1
        elif r["whose"] == "other":
            per.setdefault(r["letter"], Counter())["lost"] += 1
    for letter, c in sorted(per.items()):
        if c["lost"] > LOST_SHARE * (c["lost"] + c["kept"]):
            return f"Exhibit {letter} would lose {c['lost']} of the {c['lost'] + c['kept']} pages of its documents"
    return None


def _read_checked(texts: dict[R.Key, str]) -> None:
    from ..matter import readable

    bad = [k for k, t in texts.items() if not t.strip() or readable.garbled(t)]
    if bad:
        raise Held(f"{len(bad)} page read(s) came back empty or garbled")


def _readings(run: Any, rows: list[dict[str, Any]], facts: dict[str, Any]) -> list[dict[str, Any]]:
    """The code read with every paid reading applied: picture text, kind, whose page."""
    readers = _readers(run)
    need = [(r["id"], int(r["page"])) for r in rows if r.get("needs_read") and not r.get("unbuildable")]
    if need:
        texts = readers.read(need)
        _read_checked({k: texts[k] for k in need})
        rows = X.read_pages(run.data, run.firm.data, facts, texts)
        scans = [(r["id"], int(r["page"])) for r in rows if r.get("read") and r["kind"] == "record"]
        _kinds(rows, readers.kinds(scans) if scans else {})
    unsure = [(r["id"], int(r["page"])) for r in rows
              if r["whose"] == "unconfirmed" and r["kind"] == "record" and not r.get("unbuildable")]  # fmt: skip
    if unsure:
        _whose(rows, readers.looks(unsure, str(facts.get("client_name") or ""), X.P.client(facts)[2]))
    return rows


def stage(run: Any, units: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Read, decide, build and check; a hold is recorded, never raised."""
    from ..limits import LimitHold

    data = Path(run.data)
    if not wanted(data, run.firm.data, units) or held(data):
        return None
    facts = run._json("facts.json")
    try:
        if _joint(facts):
            raise Held("a matter with more than one client")
        rows = _readings(run, X.read_pages(data, run.firm.data, facts), facts)
        rows = X.decide(data, rows, run.firm.data)
        lost = _lost(rows)
        if lost:
            raise Held(lost)
        built = X.build(data, data / X.OUT_DIR)
        miss = X.check(data, built)
        if miss:
            raise Held(miss.split(": ", 1)[1])
        big = [b for b in built if Path(b["path"]).stat().st_size > MAX_EXHIBIT_BYTES]
        if big:
            raise Held(f"Exhibit {big[0]['letter']} is larger than the upload size this lane files")
    except R.ReadFailed as exc:
        hold(data, f"{exc.code}: {exc}", run.log)
        return None
    except LimitHold as exc:
        hold(data, f"over the cap during the readings ({exc.setting})", run.log)
        return None
    except Held as exc:
        hold(data, str(exc), run.log)
        return None
    rec = {
        "built": built,
        "hold": None,
        "summary": X.summary(data, rows, built),
        "delivery": delivery(data, rows, built),
    }
    X._atomic(data / X.BUILT, rec)
    run.log(f"  exhibits built: {', '.join(b['letter'] for b in built) or 'none'}")
    return rec


# ---- what the reply says ----------------------------------------------------------------
def delivery(data: Path, rows: list[dict[str, Any]], built: list[dict[str, Any]]) -> dict[str, Any]:
    """The exhibits as the delivered reply words them, with no names and no page
    text: each built exhibit's documents and pages; pages left out, by class;
    pages kept and named for review; another person's documents and pages by
    exhibit letter and position; the Index's letters with nothing in them."""
    placed = xp.load(Path(data), pages=False) or {"exhibits": []}
    position = {(e["letter"], str(f["id"])): i for e in placed["exhibits"] for i, f in enumerate(e["files"], 1)}
    kept_docs = {r["id"] for r in rows if r["decision"] in X.KEPT}
    left = Counter(X.class_of(r) for r in rows if r["decision"] not in X.KEPT and r["whose"] != "other")
    others: dict[tuple[str, str], int] = Counter((r["letter"], r["id"]) for r in rows if r["whose"] == "other"
                                                 and r["decision"] not in X.KEPT)  # fmt: skip
    return {
        "exhibits": [
            {
                "letter": b["letter"],
                "documents": len(b["documents"]),
                "pages": sum(len(d["pages"]) for d in b["documents"]),
            }
            for b in built
        ],  # fmt: skip
        "left_out": dict(sorted(left.items())),
        "review": sum(r["decision"] == "keep_named" for r in rows),
        "other": [
            {"letter": k[0], "position": position.get(k, 0), "pages": n, "whole": k[1] not in kept_docs}
            for k, n in sorted(others.items(), key=lambda kv: (kv[0][0], position.get(kv[0], 0)))
        ],  # fmt: skip
        "none": [e["letter"] for e in placed["exhibits"] if e["letter"] not in {b["letter"] for b in built}],
    }


# ---- filing -----------------------------------------------------------------------------
def manifest_rows(data: Path, listed: set[str]) -> list[tuple[str, Path]]:
    """``("exhibit", path)`` for each exhibit an index lists, in letter order.
    A listed letter with no built file is ``index_unpaired`` (the index would
    claim an exhibit that is not there); a built exhibit no response produces
    from is not listed and not filed. The letters filed are recorded."""
    data = Path(data)
    rec = X._read(data / X.BUILT)
    if not isinstance(rec, dict) or rec.get("hold") or not rec.get("built"):
        return []
    made = {str(b["letter"]): Path(b["path"]) for b in rec["built"]}
    if not listed <= set(made) or any(not made[x].is_file() for x in listed):
        raise DraftingFailed(f"index_unpaired: the index lists {sorted(listed)}, the exhibits built are {sorted(made)}")
    X._atomic(data / X.BUILT, {**rec, "filed": sorted(listed)})
    return [("exhibit", made[x]) for x in sorted(listed)]


def notes(data: Path, variant: str | None) -> list[str]:
    """The attorney notes' exhibit lines for a production unit: the hold's line,
    or each built exhibit's kept pages and what was left out of it, by document."""
    from .endings import FIRM_MESSAGES

    if variant != xp.PRODUCTION:
        return []
    if held(data):
        return [FIRM_MESSAGES["exhibit_hold"].format(item="The exhibits")]
    rec = built_record(data)
    if not rec or not rec.get("summary"):
        return []
    placed = xp.load(Path(data), pages=False) or {"exhibits": []}
    name = {str(f["id"]): str(f.get("name") or f["id"]) for e in placed["exhibits"] for f in e["files"]}
    out = []
    for s in rec["summary"]:
        kept = "; ".join(f"{name.get(d['id'], d['id'])}, pages {d['kept']}" for d in s["documents"] if d["kept"])
        left = ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in sorted(s["left_out"].items()))
        out.append(f"Exhibit {s['letter']}: {kept or 'no page kept'}" + (f"; pages left out: {left}" if left else "")
                   + (f"; {s['review']} pages kept for your review" if s.get("review") else ""))  # fmt: skip
    return out


def reply(data: Path) -> dict[str, Any] | None:
    """The delivery block the broker's reply words (``delivered_matter``): the
    exhibits filed, never one built and not filed; None when none were filed."""
    rec = built_record(data)
    if not rec or rec.get("hold") or not rec.get("filed") or not isinstance(rec.get("delivery"), dict):
        return None
    filed = set(rec["filed"])
    d = dict(rec["delivery"])
    d["exhibits"] = [e for e in d.get("exhibits") or [] if e["letter"] in filed]
    d["other"] = [o for o in d.get("other") or [] if o["whole"] or o["letter"] in filed]
    return d


def built_record(data: Path) -> dict[str, Any] | None:
    rec = X._read(Path(data) / X.BUILT)
    return rec if isinstance(rec, dict) else None


__all__ = ["HELD_MAP", "HELD_PLAN", "KIND_OF", "LOST_SHARE", "MAX_EXHIBIT_BYTES", "PRICE", "WHOSE_OF", "Held",
           "built_record", "counts", "delivery", "held", "hold", "manifest_rows", "price", "stage", "wanted"]  # fmt: skip
