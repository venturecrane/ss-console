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
from typing import Any, Callable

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
def ceiling(run: Any, priced_usd: float, start: float) -> Callable[[], None]:
    """Raises ``ReadFailed`` (``over_price``) once the job has spent more since
    ``start`` (:func:`started`) than the exhibits' own price: the readings never
    reach into what the responses were priced at. WHY (release review
    2026-12-02): the readers checked only the job's cap, so readings that ran
    past their price spent the responses' budget and held the whole job."""

    def check() -> None:
        spent = float(run.budget.refresh()) - start
        if spent > priced_usd:
            raise R.ReadFailed("over_price", f"the readings spent {spent:.2f} USD of the exhibits' {priced_usd:.2f}")

    return check


def started(run: Any, data: Path, priced: dict[str, Any]) -> float:
    """The job's spend when the exhibit stage first ran, recorded in the price
    file once and read back on every later run. WHY (release re-read
    2026-12-02): a stage restarted after a crash or a release pause took a
    fresh start, so it could spend the exhibits' whole price a second time.
    Recorded at the stage's first run, not at pricing: the responses' own
    transcription is paid between the two, and is not the exhibits' spend."""
    if isinstance(priced.get("start_usd"), (int, float)):
        return float(priced["start_usd"])
    start = float(run.budget.refresh())
    X._atomic(Path(data) / PRICE, {**priced, "start_usd": start})
    return start


def _readers(run: Any, check: Callable[[], None] | None = None) -> R.Readers:
    from ..stages import whose_page

    return R.Readers(
        run.data, run.doorway, X.sources(run.data),
        read_model=run.firm.model("transcription"), kind_model=run.firm.model("transcription"),
        look_model=whose_page.DEFAULT_MODEL, firm=str((run.firm.data.get("firm") or {}).get("display_name") or "the firm"),
        matter_id=run.job.matter_id, record_to=run.job.job_dir / "page_store.json", log=run.log, ceiling=check,
    )  # fmt: skip


def counts(rows: list[dict[str, Any]], stored: int) -> dict[str, int]:
    """The most paid readings the stage can make from the code read: a picture
    read of each page with no usable text (less those already read), a kind for
    each and for each typed page code asks about, and a whose-page look for each
    of those and each unconfirmed page code would keep (:func:`unsure`); kinds
    and looks counted as often as each may be asked (``exhibit_reads.TRIES``),
    so the price is an upper bound."""
    need = [r for r in rows if r.get("needs_read") and not r.get("unbuildable")]
    unsure = [r for r in rows if not r.get("needs_read") and _unsure(r)]
    asked = [r for r in rows if r.get("read") and not r.get("needs_read")]
    return {"reads": max(0, len(need) - stored), "kinds": R.TRIES * (len(need) + len(asked)),
            "looks": R.TRIES * (len(need) + len(unsure))}  # fmt: skip


def _unsure(r: dict[str, Any]) -> bool:
    """A page the whose-page look must see: not settled as the client's or
    another person's, and one code would keep, whatever kind it was given.
    WHY (re-read 2026-12-02): only kind ``record`` was looked at, so another
    patient's chart page whose fax header names the firm (``firm_paper``) or
    carries letter words (``correspondence``) was kept on that label unlooked."""
    return r["whose"] == "unconfirmed" and r["kind"] not in X.LEAVE_OUT and not r.get("unbuildable")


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
    unread = X.cannot_read(rows)
    if unread:
        hold(data, unread, run.log)
        return None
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
    """A page code still calls a record takes the kind reader's kind, marked
    ``by_model`` when that takes it out (left out and named, and counted by
    :func:`_lost`). Who sent or received the page never changes its kind:
    WHY (review 2026-12-02) a provider's record page addressed or faxed to the
    firm was called the firm's paper and dropped without a word."""
    for r in rows:
        a = answers.get((r["id"], int(r["page"])))
        if a is None:
            continue
        r["kind"] = KIND_OF[a["kind"]]
        if r["kind"] != "record":
            r["by_model"] = True


def _whose(rows: list[dict[str, Any]], subjects: dict[R.Key, str]) -> None:
    for r in rows:
        s = subjects.get((r["id"], int(r["page"])))
        if s is not None:
            r["whose"] = WHOSE_OF.get(s, "unconfirmed")


def _lost(rows: list[dict[str, Any]]) -> str | None:
    """The first exhibit that lost more than ``LOST_SHARE`` of the pages of the
    documents in it that name the client. Every left-out page of such a
    document counts, whatever it was left out as, except what code left out on
    the page's own words or bytes (``exhibits.certain``). WHY (review
    2026-12-02): only "another person's" pages counted, so a client document
    emptied by a misread kind or a firm-addressed stamp passed with no hold."""
    mine = {r["id"] for r in rows if r.get("names_client") or r["whose"] == "client"}
    per: dict[str, Counter[str]] = {}
    for r in rows:
        if r["id"] not in mine:
            continue
        if r["decision"] in X.KEPT:
            per.setdefault(r["letter"], Counter())["kept"] += 1
        elif r["decision"] != "needs_read" and not X.certain(r):
            per.setdefault(r["letter"], Counter())["lost"] += 1
    for letter, c in sorted(per.items()):
        if c["lost"] > LOST_SHARE * (c["lost"] + c["kept"]):
            return f"Exhibit {letter} would lose {c['lost']} of the {c['lost'] + c['kept']} pages of its documents"
    return None


def _readings(
    run: Any, rows: list[dict[str, Any]], facts: dict[str, Any], usd: float, start: float
) -> list[dict[str, Any]]:
    """The code read with every paid reading applied: picture text, kind, whose
    page; every paid call first checks the exhibits' own price (:func:`ceiling`)."""
    readers = _readers(run, ceiling(run, usd, start))
    need = [(r["id"], int(r["page"])) for r in rows if r.get("needs_read") and not r.get("unbuildable")]
    if need:
        rows = X.read_pages(run.data, run.firm.data, facts, readers.read(need))
    asked = [(r["id"], int(r["page"])) for r in rows
             if r["kind"] == "record" and r.get("read")]  # fmt: skip
    if asked:
        _kinds(rows, readers.kinds(asked))
    unsure = [(r["id"], int(r["page"])) for r in rows if not r.get("needs_read") and _unsure(r)]
    if unsure:
        _whose(rows, readers.looks(unsure, str(facts.get("client_name") or ""), X.P.client(facts)[2]))
    return rows


def stage(run: Any, units: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Read, decide, build and check; a hold is recorded, never raised. A job
    with no price (its scope ran before the switch was on, or before the lane
    was proven) is held and pays for nothing: nothing was priced or added to
    its estimate. WHY (re-read 2026-12-02): it returned None, and with the
    firm's rule stop lifted the responses went out with the name-placed Index
    and no exhibits, no hold and no page to SMD."""
    from ..limits import LimitHold

    data = Path(run.data)
    if not wanted(data, run.firm.data, units) or held(data):
        return None
    priced = X._read(data / PRICE)
    if not isinstance(priced, dict):
        hold(data, "the exhibits were not priced at scope", run.log)
        return None
    facts = run._json("facts.json")
    try:
        if _joint(facts):
            raise Held("a matter with more than one client")
        rows = X.read_pages(data, run.firm.data, facts)
        unread = X.cannot_read(rows)
        if unread:
            raise Held(unread)
        usd, start = float(priced.get("usd") or 0.0), started(run, data, priced)
        rows = X.decide(data, _readings(run, rows, facts, usd, start), run.firm.data)
        still = sum(r["decision"] == "needs_read" for r in rows)
        if still:
            raise Held(f"{still} page(s) still need a read")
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
    except Exception as exc:  # noqa: BLE001 - the exhibits never take the responses down: any error is SMD's hold
        hold(data, f"the exhibit stage stopped on {type(exc).__name__}", run.log)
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
#: A left-out class (``exhibits.class_of``) as the attorney notes print it: the
#: reply's words (``workspace_broker/delivered_exhibits.LEFT_WORDS``), so the
#: notes and the reply agree; ``tests`` pin the two maps equal. "other" is
#: never printed this way (another person's pages are named by place).
#: A kept page's review class (``exhibits.review_class``) as the notes name it:
#: code keeps these and names them, never leaves them out (comparison with the
#: hand-corrected sets, 2026-12-02).
REVIEW_WORDS = {
    "unconfirmed": "pages not confirmed as the client's",
    "correspondence": "letters and other correspondence",
    "firm_paper": "pages naming the firm (letterhead, requests, firm paper)",
    "request_letter": "the firm's records request letters",
    "settlement_statement": "settlement statements",
    "invoice": "invoices",
    "lien": "lien notices",
    "unknown": "pages the reader could not name",
    "cover": "pages read as cover sheets",
    "authorization": "pages read as authorizations",
    "vendor_index": "pages read as an index",
    "recorded_statement": "pages read as a recorded statement",
    "question_answer": "question-and-answer pages inside a record",
}
LEFT_WORDS = {
    "cover": "fax and vendor cover sheets",
    "request_letter": "the firm's records request letters",
    "authorization": "signed authorizations",
    "vendor_index": "vendor index pages",
    "blank": "blank pages",
    "duplicate": "duplicate copies",
    "firm_paper": "letters and papers sent to or by the firm",
    "correspondence": "insurer and other correspondence",
    "recorded_statement": "recorded statements",
    "invoice": "invoices",
    "vendor_invoice": "records vendor invoices",
    "settlement_statement": "settlement statements",
    "word_file": "Word files, which cannot be attached as PDF pages",
    "removed": "documents you asked to take out",
    "other": "another person's pages",
}


def delivery(data: Path, rows: list[dict[str, Any]], built: list[dict[str, Any]]) -> dict[str, Any]:
    """The exhibits as the delivered reply words them, with no names and no page
    text: each built exhibit's documents and pages; pages left out, by class;
    pages kept and named for review; another person's documents and pages by
    exhibit letter and position; the Index's letters with nothing in them.
    ``by_letter`` keeps the left-out and review counts per exhibit, so the
    reply counts only the exhibits filed (:func:`reply`)."""
    placed = xp.load(Path(data), pages=False) or {"exhibits": []}
    position = {(e["letter"], str(f["id"])): i for e in placed["exhibits"] for i, f in enumerate(e["files"], 1)}
    kept_docs = {r["id"] for r in rows if r["decision"] in X.KEPT}
    gone = [r for r in rows if r["decision"] not in X.KEPT and r["whose"] != "other"]
    left = Counter(X.class_of(r) for r in gone)
    by_letter: dict[str, dict[str, Any]] = {}
    for r in gone:
        c = by_letter.setdefault(str(r["letter"]), {"left_out": {}, "review": 0})["left_out"]
        c[X.class_of(r)] = c.get(X.class_of(r), 0) + 1
    for r in rows:
        if r["decision"] == "keep_named":
            by_letter.setdefault(str(r["letter"]), {"left_out": {}, "review": 0})["review"] += 1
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
        "by_letter": dict(sorted(by_letter.items())),
    }


# ---- filing -----------------------------------------------------------------------------
def manifest_rows(data: Path, listed: set[str]) -> list[tuple[str, Path]]:
    """``("exhibit", path)`` for each exhibit an index lists, in letter order.
    A listed letter with no built file is ``index_unpaired``, a failure: the
    responses are already rendered with that Index, and an Index must never
    claim exhibits that are not filed (re-read 2026-12-02). The stage holds on
    any page still needing a read before it builds, so ``exhibits.buildable``
    and the exhibits an index may list are the same set; this guards a file
    gone from disk between build and filing. A built exhibit no response
    produces from is not listed and not filed. The letters filed are recorded."""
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
        left = ", ".join(f"{n} {LEFT_WORDS.get(c, c.replace('_', ' '))}" for c, n in sorted(s["left_out"].items()))
        review = ", ".join(
            f"{n} {REVIEW_WORDS.get(c, c.replace('_', ' '))}" for c, n in (s.get("review_by") or {}).items()
        )
        out.append(f"Exhibit {s['letter']}: {kept or 'no page kept'}" + (f"; pages left out: {left}" if left else "")
                   + (f"; kept for your review: {review}" if review else ""))  # fmt: skip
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
    per = {k: v for k, v in (d.pop("by_letter", None) or {}).items() if k in filed}
    left: Counter[str] = Counter()
    for v in per.values():
        left.update(v["left_out"])
    d["left_out"], d["review"] = dict(sorted(left.items())), sum(int(v["review"]) for v in per.values())
    return d


def built_record(data: Path) -> dict[str, Any] | None:
    rec = X._read(Path(data) / X.BUILT)
    return rec if isinstance(rec, dict) else None


__all__ = ["HELD_MAP", "HELD_PLAN", "KIND_OF", "LOST_SHARE", "MAX_EXHIBIT_BYTES", "PRICE", "WHOSE_OF", "Held",
           "built_record", "counts", "delivery", "held", "hold", "manifest_rows", "price", "stage", "wanted"]  # fmt: skip
