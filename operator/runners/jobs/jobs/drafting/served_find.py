"""Discovery responses: the Operator finds the served sets itself (the ``find`` stage).

WHY (2026-11-20). "Draft responses to the discovery on matter N" names no set;
until this stage SMD named every one by hand (``served_cli``). The sets are in
the matter file, so code finds them there, after preflight and before the plan,
and writes the SAME ``served.json`` the hand command writes: ``served.frozen``
and everything downstream are unchanged. A ``served.json`` already in the job
directory is SMD's and is the override: the stage then does nothing.

What code decides, and what the one model call per set returns:

1. **Candidates, by code only**, from ``extracted.jsonl``'s first two pages: a
   file with an asking-party line (PROPOUNDING, REQUESTING or DEMANDING PARTY,
   measured on 2026-11-20: half the real sets say REQUESTING) and a RESPONDING
   PARTY line and a title from the closed list; or a page that reads as the
   Judicial Council form (``DISC-001`` and "Page N of 8"), which types the file
   form interrogatories before any title (the form's body names requests for
   admission). A file SMD wrote (``served_papers.ours_written``) is never a
   no-text scan. Byte copies (the same sha256 in a second folder) are one
   candidate, and so are copies with other bytes (an emailed copy) that code
   reads as one set: type, set number, asking party, and requests alike
   (``fold_copies``; the discovery folder's copy is kept). A no-text file
   whose NAME reads as discovery is listed only.
2. A candidate whose title reads RESPONSE(S) TO / ANSWERS TO is a response
   paper: ours (our client responding) answers a served set; the other side's
   is its answer to OUR discovery and is ignored. A set our client propounded
   is not served on us and is dropped before any call, and so is a form set
   code shows is our side's (``served_formset.ours_form``).
3. One capped call per served candidate (``FIND_MAX`` sets, ``FIND_CAP_USD``)
   returns ONLY values (``VALUE_KEYS``); code checks each against the page:
   the type is code's own title match, each party is on the page, the set
   number is on a SET line, the responding party is our client, the date is
   on the page, and the requests sliced by code number one unbroken run of N
   (labelled "<label> NO. n" or a bare unbroken "n." run under the section
   heading) with N the call's count: 1..N, or a later set that continues an
   earlier set's numbering (26..50 for a Set Two after Set One's 1..25), its
   ``first_number`` (``served.run_start``). A form set carries no request text: its ``source`` is
   the file, its checked numbers the form reader's, and the values its text
   layer cannot hold (drawn, not typed) are ``served_formset.py``'s; text sets
   are read first, so a form's asking party can come from those served with it.
4. A served set answered by a later response paper of ours (same type, number
   and asking party) that shows it was SERVED (``served_papers.was_served``) is
   dropped; a draft never answers. A set still owed whose only draft on the
   matter is one an earlier Operator job delivered for that same served set
   (type, number and asking party) is named with it and not drafted again
   (``with_priors``, 2026-11-23); any other draft of a set still owed (a hand
   "DRAFT ... Responses to <kind>, Set <n>", another party's, a second one),
   or a delivered draft of every Operator set, stops ``served_prior_draft``. A form set the read says our client propounded is
   dropped; one whose read does not name our client as responding stops.

5. **Held, not stopped (2026-11-30).** A paper the finder cannot settle (a
   read that does not check, a kind outside the list, two papers under one
   label, a response of ours it cannot pair or date, a hand draft of one set, a
   paper from another case, a page shaped like a set it cannot read, a scan)
   is HELD for SMD (``served_holds``): written as an SMD set with its plain
   reason, and the job drafts the rest. Only job-wide stops remain.

Every stop is a FAILED job before any large spend (``served.FIND_STOPS``),
resumable once SMD writes ``served.json`` with the CLI; the firm hears only its
acknowledgment. ``found-report.json`` (job dir) lists every candidate, why,
and its ``verdict`` (draft, held with its reason, not ours, copy). Runbook: ``docs/runbooks/operator/drafting-served-sets.md``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import amended, parties, provenance, served_earlier as earlier
from . import served as served_mod, served_holds as holds
from .served import OTHER, SET_TYPES, ServedSet, found_drafted_by
from .served_earlier import Delivered as Delivered, delivered_drafts as delivered_drafts
from . import served_formset as formset, served_papers as papers
from .served_docs import EXCERPT_CHARS as EXCERPT_CHARS, Doc, docs as docs, other_side as other_side
from .served_fold import _DISCOVERY_FOLDER, fold_copies as fold_copies, prior_drafts as prior_drafts
from .served_fold import with_priors as with_priors
from .served_holds import Stop as Stop
from .served_slice import RESPONDING as _RESPONDING, slice_requests as _slice
from .served_page import WORD_EXTS as WORD_EXTS, _ASKING, _value, classify as classify
from .served_page import date_on_page as date_on_page, is_form as is_form, norm as norm, on_page as on_page
from .served_page import ours as ours, response_type as response_type, set_numbers as set_numbers
from .served_page import title_type as title_type

REPORT = "found-report.json"
#: The attorney-note line for every paper the finder left unanswered and could not type.
UNREAD = "the Operator could not read what kind of paper this is; it was not answered"
#: The ledger's stage name for the finder's calls (the budget sums by it).
STAGE = "served-find"
#: At most this many served candidates are read; more goes to SMD (``served_many``):
#: a matter with more is unusual enough that a person should look.
FIND_MAX = 12
#: The stage's hard dollar cap, every call checked against it BEFORE it is made:
#: a dozen reads of 12,000 characters cost well under this; a stage that would
#: pass it is reading something it should not, so SMD looks (``served_many``).
FIND_CAP_USD = 0.50
MAX_TOKENS = 600
VALUE_KEYS = ("set_type", "set_number", "propounding_party", "responding_party", "request_count", "date_served")
SYSTEM = (
    "You read one discovery paper served in a lawsuit: its first pages and its last page. Return ONLY a JSON "
    'object with exactly these keys: "set_type" (one of ' + ", ".join([*SET_TYPES, OTHER, "not_a_set"]) + "), "
    '"set_number" (a whole number), "propounding_party" and "responding_party" (each copied exactly as the paper '
    'names it), "request_count" (how many numbered requests or interrogatories it carries; for a form, how many '
    'are checked), "date_served" (YYYY-MM-DD from its proof of service, or null). No other text.'
)


@dataclass
class Found:
    """What one finder pass decided: the report rows and the sets it keeps."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    keep: list[ServedSet] = field(default_factory=list)
    dates: list[str | None] = field(default_factory=list)
    #: Who drafts a found form set: the firm's answer (``forms.lane_hook.by_operator``).
    form_by_operator: bool = False
    #: The served sets a later served response of ours answers, with that response (``amended.py``).
    answered: list[tuple[ServedSet, Doc]] = field(default_factory=list)
    #: Lines for the attorney notes (``attorney_lines``): files left out, earlier papers of ours.
    notes: list[str] = field(default_factory=list)
    #: What the job knows of our side (``provenance.Evidence``): a paper is ours only on its strong evidence.
    ev: provenance.Evidence | None = None
    #: Every paper with both party lines (``sort_docs``), and the ids that ended on a
    #: strong reason other than a kept set: the final pass's inputs (``_account``).
    lined: list[Doc] = field(default_factory=list)
    settled: set[str] = field(default_factory=set)

    def note(self, doc: Doc | None, kind: str, kept: bool, why: str, **more: Any) -> None:
        head = {"id": doc.id, "name": doc.name, "folder": doc.folder, "copies": doc.copies} if doc else {}
        self.rows.append({**head, "kind": kind, "kept": kept, "why": why, **more})
        if doc and kind in ("served", "other_set") and not kept:  # a copy, ours by its party lines, not asked for
            self.settled.add(doc.id)

    #: Each held set's source -> (the code it would have stopped on, the technical detail).
    why: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Our client's side from the file's party lines (``served_formset.role``), for a bare "Plaintiff".
    our_role: str = ""
    docs: dict[str, Doc] = field(default_factory=dict)

    def held(self, s: ServedSet, reason: str, code: str, detail: str = "") -> ServedSet:
        """``s`` held for SMD, its reason recorded once for the report, the notes and an all-held stop."""
        d = self.docs.get(s.source)
        s = holds.hold(s, reason, d.name if d else "")
        self.why.setdefault(s.source, (code, detail))
        return s

    def add_held(self, d: Doc, kind: str | None, reason: str, code: str, detail: str, row: str = "served") -> None:
        """A paper held before or instead of its read: kept as an SMD set, listed in the report."""
        self.docs.setdefault(d.id, d)
        self.keep.append(self.held(holds.paper_set(d, kind, reason), reason, code, detail))
        self.dates.append(d.listed)
        self.note(d, row, True, detail, set_type=kind, verdict="held", held=reason)


# ---- the requests, sliced and numbered by code ----------------------------------------------


def slice_requests(d: Doc, kind: str) -> tuple[str, str]:
    """``served_slice.slice_requests`` over one document's pages."""
    return _slice(d.pages, kind)


# ---- the one call per served set, and code's checks of what it returned ---------------------


def parse_values(raw: str, form: bool = False) -> dict[str, Any] | None:
    """The read's values in the closed shape, else None. A form's set number,
    count and parties may be missing (``served_formset.lenient``)."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        got = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    if not isinstance(got, dict) or set(got) != set(VALUE_KEYS):
        return None
    got = formset.lenient(got) if form else got
    whole = all(formset.whole(got[k]) or (form and got[k] is None) for k in ("set_number", "request_count"))
    strs = all(isinstance(got[k], str) for k in ("set_type", "propounding_party", "responding_party"))
    date_ok = got["date_served"] is None or isinstance(got["date_served"], str)
    return got if whole and strs and date_ok else None


def _check_common(d: Doc, kind: str, v: dict[str, Any]) -> str:
    """Why a returned value is not on the page ("" when every value checks)."""
    if v["set_type"] != kind:
        return f"the read says {v['set_type']!r} and the title reads {kind!r}"
    sets_on_page = holds.page_sets(d) if kind != "form_interrogatories" else set(set_numbers(d.text))
    if v["set_number"] is not None and (kind != "form_interrogatories" or sets_on_page):
        if v["set_number"] not in sets_on_page:
            return f"set number {v['set_number']} is on no SET line of the paper"
    if v["date_served"] is not None and not date_on_page(v["date_served"], d.text):
        return f"date served {v['date_served']!r} is not on the paper"
    return ""


def _answering(named: str, clients: list[str], our_role: str) -> str:
    """The responding party as our client: the name itself when it is ours, our
    one client for a bare role word the record confirms (``served_holds.confirm``); "" otherwise."""
    return named if ours(named, clients) else holds.confirm(named, clients, our_role)


def _check_parties(d: Doc, v: dict[str, Any], clients: list[str], our_role: str = "") -> tuple[str, str]:
    """(why a party does not check, the plain reason); ("", "") when both check."""
    for k in ("propounding_party", "responding_party"):
        if not on_page(v[k], d.text):
            return f"{k} {v[k][:80]!r} is not on the paper", holds.CHECK
    if not _answering(v["responding_party"], clients, our_role):
        why = f"the responding party {v['responding_party'][:80]!r} is not our client on this matter"
        return why, holds.generic_reason(v["responding_party"], our_role) or holds.NOT_OURS
    return "", ""


def _form_parties(
    d: Doc, v: dict[str, Any], clients: list[str], other_side: list[str], peers: list[formset.Peer], our_role: str = ""
) -> tuple[str, str, str]:
    """A form set's (asking, answering, where the values came from): the form's
    own text when the value is on it. The read's responding party, when it
    names one, must be our client (a bare role word only as ``_answering``
    confirms it; else held: never a default); one it leaves empty (the form's
    fill-ins are drawn, not text) is the one client the record names. An asking
    party not on the text comes from the text sets served with the form, else
    the record (``served_formset.asking``). A set our client propounded is
    dropped before this (``read_set``)."""
    named = v["responding_party"].strip()
    mine = _answering(named, clients, our_role) if named else formset.answering(clients)
    if not mine:
        raise Stop("served_ambiguous", f"{d.name!r}: the read cannot establish our client as the responding party "
                   f"({named[:80]!r})", holds.generic_reason(named, our_role) or holds.NOT_OURS)  # fmt: skip
    asking = v["propounding_party"] if on_page(v["propounding_party"], d.text) else ""
    answering = mine
    if asking:
        return asking, answering, "page" if on_page(named, d.text) else "record"
    try:
        mates = formset.filing(peers, [v["date_served"], d.listed])
        asking, src = formset.asking(v["propounding_party"].strip(), mates, other_side)
    except formset.Unresolved as exc:
        raise Stop("served_ambiguous", f"{d.name!r}: {exc}", holds.FORM) from None
    return asking, answering, src


@dataclass
class Reader:
    """The finder's injectable pieces: the call, and what it has cost so far."""

    ask: Callable[[str], str]
    spent: Callable[[], float] = lambda: 0.0
    next_cost: Callable[[int], float] = lambda _chars: 0.0
    calls: int = 0

    def read(self, d: Doc, form: bool = False) -> dict[str, Any]:
        text = d.excerpt()
        cost = self.next_cost(len(text) + len(SYSTEM))
        if self.spent() + cost > FIND_CAP_USD:
            raise Stop("served_many", f"reading {d.name!r} would pass the finder's {FIND_CAP_USD:.2f} USD cap")
        self.calls += 1
        got = parse_values(self.ask(text), form)
        if got is None:
            raise Stop("served_ambiguous", f"the read of {d.name!r} did not return its values in the closed shape",
                       holds.READ)  # fmt: skip
        return got


def read_set(
    d: Doc,
    kind: str,
    reader: Reader,
    clients: list[str],
    other_side: list[str],
    ctx: formset.Context | None = None,
    peers: list[formset.Peer] | None = None,
    our_role: str = "",
) -> tuple[ServedSet | None, dict]:
    """One served candidate, read and checked: the set (None: our client
    propounded it, so it is not served on us), and its report extras. A value
    that does not check raises ``Stop`` with its plain reason: the paper is held."""
    v = reader.read(d, form=kind == "form_interrogatories")
    why = _check_common(d, kind, v)
    if why:
        raise Stop("served_ambiguous", f"{d.name!r}: {why}", holds.CHECK)
    drafted = found_drafted_by(kind)
    if kind == "form_interrogatories":
        if ours(v["propounding_party"], clients):
            return None, {"values": v}
        return _form_set(d, v, clients, other_side, ctx or formset.Context(), peers or [], our_role)
    why, plain = _check_parties(d, v, clients, our_role)
    if why:
        raise Stop("served_ambiguous", f"{d.name!r}: {why}", plain)
    text, style = slice_requests(d, kind)
    found = served_mod.numbering(text)
    n, extra = v["set_number"], {}
    twice = holds.contradiction(d)
    if twice:  # a title and a SET line that disagree: settled here by the numbering, else after every read
        got = holds.by_first(twice[0], found)
        n = got or n
        how = "its requests are numbered from above 1, so it is not Set One" if got else ""
        extra["two_set_numbers"] = {"numbers": twice[0], "lines": twice[1], "settled_by": how}
    first = served_mod.run_start(found, v["request_count"], n)
    if first is None:
        raise Stop("served_unnumbered", f"{d.name!r}: the read counts {v['request_count']} requests and the text "
                   f"numbers {found[:6]}{'...' if len(found) > 6 else ''} ({style or 'no numbered requests'})",
                   holds.UNNUMBERED)  # fmt: skip
    responding = _answering(v["responding_party"], clients, our_role)
    if responding != v["responding_party"]:
        extra["responding_confirmed"] = f"{v['responding_party']!r}: our one client, by the record's {our_role} role"
    s = ServedSet(kind, n, v["propounding_party"], responding, v["request_count"], text,
                  drafted, source=d.id, first_number=first)  # fmt: skip
    return s, {"values": v, "numbered_as": style, **extra}


def _form_set(
    d: Doc, v: dict, clients: list[str], other: list[str], ctx: formset.Context, peers: list, our_role: str = ""
) -> tuple:
    asking, answering, src = _form_parties(d, v, clients, other, peers, our_role)
    try:
        n, count, extra = formset.resolve(d.name, d.path, v, set_numbers(d.text), ctx)
    except formset.Unresolved as exc:
        raise Stop("served_ambiguous", f"{d.name!r}: {exc}", holds.FORM) from None
    # A count no source holds: the set is held for SMD (``served_formset.HELD``); the job drafts the rest.
    s = ServedSet("form_interrogatories", n, asking, answering, count, "", formset.drafter(count), source=d.id,
                  held=holds.FORM_COUNT if count is None else "")  # fmt: skip
    return s, {"values": v, "party_source": src, **extra}


# ---- the walk ---------------------------------------------------------------------------------


#: The kinds of set the attorney's request names as what to draft; empty: every
#: unanswered set. A kind named in passing never narrows (``served_papers.draft_kinds``).
request_kinds = papers.draft_kinds


@dataclass
class Sorted:
    served: list[tuple[Doc, str]] = field(default_factory=list)
    responses: list[tuple[Doc, str, int, str]] = field(default_factory=list)
    scans: list[Doc] = field(default_factory=list)
    others: list[Doc] = field(default_factory=list)
    drafts: list[earlier.Earlier] = field(default_factory=list)
    #: Served responses of ours code cannot pair (no SET line or asking party): (doc, kind, numbers, asking).
    unpaired: list[tuple[Doc, str, list[int], str]] = field(default_factory=list)
    #: Papers code classified as none whose first page reads as a served set: (doc, kind, reason).
    unread: list[tuple[Doc, str | None, str]] = field(default_factory=list)


def _response(f: Found, d: Doc, kind: str | None, clients: list[str], out: Sorted) -> None:
    head = d.first
    responding, asking, nums = _value(_RESPONDING, head), _value(_ASKING, head), set_numbers(head)
    if responding and not ours(responding, clients):
        f.note(d, "response", False, "the other side's response to our client's discovery; ignored", set_type=kind)
        f.settled.add(d.id)
        return
    # Ours and answering nothing only on strong evidence and with no proof of
    # service on it; anything else is held by the final pass (``_account``).
    strong = (
        provenance.whose(d.name, d.folder, head, ev=f.ev, doc_id=d.id, ext=d.ext, sha=d.sha).side == provenance.OURS
    )
    if strong and not papers.has_proof(d.text):
        f.settled.add(d.id)
    if not kind:
        f.note(d, "response", False, "our side's paper, not a served set; its kind is not read")
        f.notes += [f'"{d.name}": {UNREAD}.'] if d.id in f.settled else []
        return
    if not papers.was_served(d.name, d.text):
        why = "a draft by its name" if papers.draft_name(d.name) else "no proof of service or dated signature"
        f.note(d, "response", False, f"{why}: not served, so it answers nothing", set_type=kind)
        out.drafts.append(earlier.Earlier(d.name, kind, nums[0] if nums else None, asking))
        return
    if not (asking and nums):
        # Unpaired: every served set of its kind it could answer is held (``_unpaired``), never a whole-job stop.
        f.note(d, "response", False, "a response paper whose set number or asking party code cannot read; the "
               "sets of its kind it could answer are held", set_type=kind)  # fmt: skip
        f.settled.add(d.id)
        out.unpaired.append((d, kind, nums, asking))
        return
    out.responses.append((d, kind, nums[0], asking))


def sort_docs(f: Found, all_docs: list[Doc], clients: list[str]) -> Sorted:
    """Every document by code's own reading; a set our client propounded is dropped here."""
    out = Sorted()
    f.ev = ev = f.ev or provenance.Evidence(tuple(clients))
    f.docs = {d.id: d for d in all_docs}
    lines = [x for d in all_docs for x in (_value(_RESPONDING, d.first), _value(_ASKING, d.first)) if ours(x, clients)]
    f.our_role = formset.role(lines)
    ours_folders: set[str] = set()
    f.lined = [d for d in all_docs if _ASKING.search(d.first) and _RESPONDING.search(d.first)]
    for d in all_docs:
        what, kind = classify(d, ev)
        if what == "response":
            _response(f, d, kind, clients, out)
        elif what == "served" and kind:
            asking = _value(_ASKING, d.first)
            if asking and ours(asking, clients):
                f.note(d, "served", False, "propounded by our client: not served on us", set_type=kind)
                if provenance.one_client(asking, clients):  # else a near name ("... TRUST"): held (``_account``)
                    ours_folders.add(d.folder)
                else:
                    f.settled.discard(d.id)
            else:
                out.served.append((d, kind))
        elif what == "other_set":
            out.others.append(d)
        elif what == "scan":
            out.scans.append(d)
        elif got := holds.unread_paper(d):  # a page shaped like a served set code cannot read: held, not skipped
            out.unread.append((d, *got))
    out.served = fold_copies(f, _drop_our_forms(f, out.served, clients, ours_folders))
    return out


def _drop_our_forms(
    f: Found, served: list[tuple[Doc, str]], clients: list[str], ours_folders: set[str]
) -> list[tuple[Doc, str]]:
    """A form set OUR side propounded is not served on us (``served_formset.ours_form``):
    out before forms are counted, folded or numbered."""
    texts = {d.folder for d, k in served if k != "form_interrogatories"}
    keep = []
    for d, kind in served:
        why = kind == "form_interrogatories" and formset.ours_form(
            d.name, d.folder, our_role=f.our_role, ours_folders=ours_folders, served_folders=texts
        )
        if why:
            f.note(d, "served", False, f"our side's form set ({why}): not served on us", set_type=kind)
        else:
            keep.append((d, kind))
    return keep


def _narrow(f: Found, got: Sorted, kinds: list[str]) -> None:
    if not kinds:
        return
    for d, k in [x for x in got.served if x[1] not in kinds]:
        f.note(d, "served", False, f"the request names {', '.join(kinds)}, not this kind", set_type=k)
        if title_type(d.first) != k:  # a kind guessed from its name or a garbled title: held (``_account``)
            f.settled.discard(d.id)
    got.served = [x for x in got.served if x[1] in kinds]
    got.unread = [x for x in got.unread if not x[1] or x[1] in kinds]
    # Our served responses to a kind the request does not name answer nothing here, by the request.
    f.settled.update(r[0].id for r in got.responses if r[1] not in kinds)


def _hold_unreadable(f: Found, got: Sorted, data: Path, names: list[str]) -> None:
    """Before any read, each paper code cannot settle is held, never a stop and
    never dropped: a kind outside the list, a paper from another case, a page
    shaped like a set code cannot read, a scan (``served_holds``)."""
    for d in got.others:  # never ours on strong evidence (that is a response paper)
        f.add_held(d, None, holds.OTHER_KIND, "served_other_set", "a served set of a kind outside the list",
                   row="other_set")  # fmt: skip
    matter = holds.matter_cases(data, list(f.docs.values()))
    for d, kind in list(got.served):
        why = holds.foreign(d, matter, names)
        if why:
            got.served.remove((d, kind))
            f.add_held(d, kind, why, "served_ambiguous", "its case number is not this matter's")
    for d, kind, why in got.unread:
        f.add_held(
            d, kind, why, "served_other_set", "read by code as no served set, though its first page reads as one"
        )
    for d in got.scans:
        code = "served_scan" if _DISCOVERY_FOLDER.search(d.folder) else "served_none"
        f.add_held(d, None, holds.SCAN, code, "its name reads as discovery and its first pages have no text; not read",
                   row="scan")  # fmt: skip


def _before_spend(f: Found, got: Sorted, kinds: list[str]) -> None:
    """Every stop code can call before a single read is paid for."""
    if not got.served:
        if any(s.held for s in f.keep):  # only held papers: never a job with nothing to draft
            raise Stop(*(holds.all_held(f.keep, f.why) or ("served_none", "")))
        what = f"none of the kinds the request names ({', '.join(kinds)})" if kinds else "no served set"
        raise Stop("served_none", f"the matter file holds {what} code can find")
    if len(got.served) > FIND_MAX:
        raise Stop("served_many", f"{len(got.served)} served sets found; the finder reads at most {FIND_MAX}")


def _read_all(
    f: Found, got: Sorted, reader: Reader, clients: list[str], other_side: list[str], form_drafts: set[int]
) -> None:
    ctx = formset.Context.of([k for _d, k in got.served], [r[1] for r in got.responses], form_drafts)
    peers: list[formset.Peer] = []
    kept: list[tuple[int, ServedSet, str | None, Doc, dict]] = []
    # Text sets first: a form's asking party may come from the sets served with it.
    order = sorted(enumerate(got.served), key=lambda x: x[1][1] == "form_interrogatories")
    for i, (d, kind) in order:
        try:
            s, extra = read_set(d, kind, reader, clients, other_side, ctx, peers, f.our_role)
        except Stop as exc:
            if not exc.plain:  # served_many, the dollar cap: the job
                raise
            kept.append((i, f.held(holds.paper_set(d, kind, exc.plain), exc.plain, exc.code, exc.why), d.listed, d, {}))
            f.note(d, "served", True, exc.why, set_type=kind, verdict="held", held=exc.plain)
            continue
        if s is None:
            f.note(d, "served", False, "propounded by our client (the read): not served on us", set_type=kind)
            continue
        when = extra["values"]["date_served"]
        if s.held:  # a form whose checks no source read (``served_formset.HELD``)
            s = f.held(s, s.held, "served_ambiguous", str(extra.get(formset.HELD) or ""))
        elif kind != "form_interrogatories":
            peers.append(
                formset.peer(s.propounding_party, s.label.removeprefix("Responses to "), [when, d.listed], d.text)
            )
        kept.append((i, s, when or d.listed, d, extra))
        f.note(d, "served", True, "served on our client", set_type=kind, label=s.label, **extra)
    kept = holds.two_numbers(f, kept)
    for _i, s, when, _d, _e in sorted(holds.one_label(f, kept), key=lambda x: x[0]):  # the matter file's order
        f.keep.append(formset.switched(s, f.form_by_operator))
        f.dates.append(when)


def _answered(f: Found, got: Sorted) -> None:
    """Drop each served set a later response paper of ours answers (a held set too)."""
    keep: list[ServedSet] = []
    dates: list[str | None] = []
    for s, when in zip(f.keep, f.dates):
        hits = [
            r
            for r in got.responses
            if (r[1], r[2]) == (s.set_type, s.set_number) and parties.same(r[3], s.propounding_party)
        ]
        later = [r for r in hits if when and r[0].listed and r[0].listed > when]
        if hits and not later and (not when or any(not r[0].listed for r in hits)):
            s = f.held(s, holds.UNDATED.format(name=hits[0][0].name), "served_ambiguous",
                       f"a response paper to {s.label} has no date code can compare")  # fmt: skip
            f.settled.update(r[0].id for r in hits)
        elif later:
            f.note(later[0][0], "response", True, f"answers {s.label}, served {when}; that set is dropped")
            f.answered.append((s, later[0][0]))
            f.settled.update(r[0].id for r in later)
            continue
        keep.append(s)
        dates.append(when)
    f.keep, f.dates = keep, dates
    for d, kind, nums, asking in got.unpaired:  # a response of ours code cannot pair holds every set it could answer
        for j, s in enumerate(f.keep):
            if (
                s.set_type == kind
                and (not nums or s.set_number in nums)
                and (not asking or parties.same(asking, s.propounding_party))
            ):
                f.keep[j] = f.held(s, holds.UNPAIRED.format(name=d.name), "served_ambiguous",
                                   f"the response paper {d.name!r} cannot be paired: no SET line or asking party")  # fmt: skip


def find(
    data: Path,
    job_dir: Path,
    request: str,
    reader: Reader,
    *,
    clients: list[str],
    other_side: list[str] | None = None,
    title: str = "Discovery Responses",
    form_by_operator: bool = False,
    firm: provenance.OurFirm | None = None,
    ledger_dir: Path | None = None,
) -> Found | None:
    """The served sets, found and written as ``served.json``; None (nothing
    done) when the hand file is already there. Raises ``Stop`` on every stop;
    ``found-report.json`` is written either way. ``ledger_dir`` is the job
    directory whose sibling jobs hold our filing records (default ``job_dir``;
    the $0 replay passes the saved job's, so it classifies as the seat does)."""
    if (Path(job_dir) / served_mod.FILE).exists():
        return None
    ledger = Path(ledger_dir or job_dir)
    f = Found(form_by_operator=form_by_operator)
    stop: Stop | None = None
    try:
        f.ev = earlier.evidence(clients, firm, ledger)
        _walk(f, data, request, reader, list(clients), list(other_side or []), title, ledger)
    except Stop as exc:
        stop = exc
        raise
    finally:
        _report(job_dir, f, stop, reader)
    _atomic(Path(job_dir) / served_mod.FILE, served_mod.to_file(f.keep))
    return f


def candidates(f: Found, data: Path, request: str, clients: list[str], other: list[str] | None = None) -> Sorted:
    """The code half up to the first read: sorted, narrowed, the papers code
    cannot settle held, and every before-spend stop raised. ``got.served`` is
    exactly what will be read."""
    kinds = request_kinds(request)
    got = sort_docs(f, docs(data), clients)
    _narrow(f, got, kinds)
    if papers.asks_amended(request) and not (got.responses and amended.proven()):
        # Amended, further or supplemental responses are drafted only from a served
        # response of ours and only where the amended lane is proven (amended.py);
        # otherwise they are SMD's, before any read.
        raise Stop("served_amended", "the request asks for amended, further or supplemental responses")
    _hold_unreadable(f, got, data, [*clients, *other_side(data), *(other or [])])
    _before_spend(f, got, kinds)
    return got


def planned_reads(
    data: Path, request: str, clients: list[str], firm: provenance.OurFirm | None = None, ledger_dir: Path | None = None
) -> list[str]:
    """The excerpt of every read the finder would make, in order; empty when
    code stops before any read (the replay lists every call it needs at once).
    The same evidence as ``find`` (``ledger_dir``: the saved job's directory)."""
    f = Found(ev=earlier.evidence(clients, firm, ledger_dir))
    try:
        return [d.excerpt() for d, _k in candidates(f, data, request, list(clients)).served]
    except Stop:
        return []


def _walk(
    f: Found,
    data: Path,
    request: str,
    reader: Reader,
    clients: list[str],
    other: list[str],
    title: str,
    ledger: Path | None = None,
) -> None:
    got = candidates(f, data, request, clients, other)
    prior = prior_drafts(data, title)
    _read_all(f, got, reader, clients, other, {n for k, n in prior if k == "form_interrogatories"})
    _answered(f, got)
    if _amended(f, data, request):
        return _account(f, amended_lane=True)
    if not f.keep:
        raise Stop("served_none", "every served set in the matter file is answered by a later response of ours")
    delivered = earlier.delivered_drafts(ledger) if ledger is not None else []
    f.keep = with_priors(f, prior, delivered)
    ready = [j for j, s in enumerate(f.keep) if not s.held]  # a held set is SMD's: no earlier paper is routed to it
    done, notes = earlier.apply([f.keep[j] for j in ready], got.drafts, delivered)
    for j, s in zip(ready, done):
        f.keep[j] = s
    f.notes += notes
    _account(f)
    f.notes += holds.unserved_notes(f.keep, [s for s, _d in f.answered], f.docs)
    f.notes += [holds.note_line(f.docs[s.source].name if s.source in f.docs else s.label, s.held)
                for s in f.keep if s.held]  # fmt: skip
    if got_ := holds.all_held(f.keep, f.why):  # never a job with nothing to draft
        raise Stop(*got_)


def _account(f: Found, amended_lane: bool = False) -> None:
    """The backstop (2026-11-24): every paper with both party lines ends as a kept
    served set, a response that answers a served set read here, ours on strong
    evidence with no proof of service on it, or a paper settled by its own party
    lines or the request (``Found.note``). Anything else is held for SMD with an
    attorney note naming it: never a silent drop. The amended lane, whose sets
    are the answered ones, still stops (``served_other_set``)."""
    done = {s.source for s in f.keep} | {s.source for s, _d in f.answered} | f.settled
    loose = [d for d in f.lined if d.id not in done]
    if loose and amended_lane:
        for d in loose:
            f.note(d, "other_set", False, "a paper the finder could not account for; held")
            f.notes.append(f'"{d.name}": {UNREAD}.')
        names = ", ".join(repr(d.name) for d in loose)
        raise Stop("served_other_set", f"papers the finder could not account for: {names} "
                   '(record each as a served set, or as type "other", drafted by smd)')  # fmt: skip
    for d in loose:
        f.add_held(d, None, holds.LOOSE, "served_other_set", "a paper the finder could not account for",
                   row="other_set")  # fmt: skip


def _amended(f: Found, data: Path, request: str) -> bool:
    """Amended responses (``amended.py``): the request asks for them, or every set
    it names is answered by a served response of ours and a later letter from the
    other side is in the pull. The job then drafts the answered sets; the
    letters are read in the next step (``served_plan``). A stop is ``served_amended``;
    a served set held on the way stops it too (the amended lane drafts no held set).
    A held paper that is no served set (a scan, a kind outside the list:
    ``served_holds.NOT_A_SET``) neither keeps the lane from drafting nor stops it:
    it is named in the attorney notes."""
    letters = amended.find_letters(data, f.answered) if f.answered else []
    verdict = amended.decide(request, any(not s.held for s in f.keep), f.answered, letters)
    if verdict == amended.NOT:
        return False
    if verdict != amended.AMENDED:
        raise Stop("served_amended", verdict)
    if got := holds.all_held([s for s in f.keep if s.held and not holds.not_a_set(s.held)], f.why):
        raise Stop(*got)
    f.notes += [holds.note_line(s.paper or s.label, s.held) for s in f.keep if s.held]
    amended.write(data, f.answered, letters, "asked" if papers.asks_amended(request) else "file")
    f.keep, f.dates = amended.keep_sets(f.answered), [d.listed for _s, d in f.answered]
    for d in letters:
        f.note(d, "letter", True, "the other side's meet-and-confer letter: read for the amended responses")
    return True


def _report(job_dir: Path, f: Found, stop: Stop | None, reader: Reader) -> None:
    held = {s.source: s.held for s in f.keep if s.held}
    for r in f.rows:  # one verdict per paper: draft, held (with its plain reason), not ours, copy
        if r.get("id") in held and r.get("kept") and r["kind"] in ("served", "other_set", "scan"):
            r.update(verdict="held", held=held[r["id"]])
        r.setdefault("verdict", "draft" if r.get("kept") and r["kind"] == "served" else "not ours")
    doc = {
        "stop": stop.code if stop else None,
        "reason": str(stop) if stop else None,
        "reads": reader.calls,
        "spent_usd": round(reader.spent(), 4),
        "planned": [s.label for s in f.keep] if not stop else [],
        "candidates": f.rows,
        "attorney_notes": f.notes,
    }
    _atomic(Path(job_dir) / REPORT, json.dumps(doc, indent=1))


def _atomic(p: Path, text: str) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)
