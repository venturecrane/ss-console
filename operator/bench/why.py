"""``python -m bench why --case <id> --cases-dir <dir>``: what each finding of code's own checks on one saved case rested
on, told by structure alone, so that whoever may not read the client's papers can still tell whose fault it is.

    CASE <case> route=<> request=<source> recovery=<step> <facts of the case>
    CHECK <case> <property> <what it says> rests_on=<what the row never kept>|nothing_lacking
    FINDING <case> <property> <code> times=<n> file=<n> type=<ext> <facts>

``rests_on`` is found out, not guessed: the check is run again as if the older route had kept that thing, and it then
sends nothing back (bench/unshown.py). Such a finding is the bench's, not the document's. ``nothing_lacking`` is a
finding on what the case really holds: the control is wrong about delivered work, or the document has the fault.

Codes, ids of properties, counts, booleans and plain file types are printed. A file is told by its place in the result.
A name, a path, a quote and the control's own sentence never are: any of them may hold a client's words. No model is
called, and none can be: it is a rehearsal, and the reader given to the checks holds no answer.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from bench import replay
from bench import saved_fill as fill
from bench import unshown as un
from bench.case import CASE_ID, Case, CaseRefused, load_case, read_json
from bench.ports import CaseMail, CasePractice, NotSaved
from bench.run import rehearsing
from bench.save import Quiet, file_type
from bench.saved_row import page_count
from bench.slots import SET, load
from control import checklist as cl
from control import checklist_run as cr
from control import code_items
from control.items import code_inputs as code
from control.items import code_look, code_result, code_words
from control.items import reasoning_inputs as given
from control.ports import Clock, Ports
from control.reasoners.scripted import Scripted
from workrunner.standins.clock import ManualClock
from workrunner_adapters.lead_spend import projects_dir

#: The control says what is wrong in a sentence, which may name a file. Each is told by the part of it that never
#: changes. ``test_why`` holds every one to the control's own source, so a sentence said another way is seen there.
SAID = (
    ("result.json is missing", "no_result"),
    ("The result's form is not one of", "form_not_known"),
    ("Papers to file are named in files", "form_and_files_differ"),
    ("files is not a list of entries", "files_not_a_list"),
    ("The result says it is acts", "no_acts"),
    ("The result has no matter", "no_matter"),
    ("The result has no reply", "no_reply"),
    ("This file cannot be read at the path", "file_not_readable"),
    ("This file is outside the request", "file_outside_the_row"),
    ("This file is empty", "file_empty"),
    ("A file is named without a folder", "name_has_a_folder_or_no_type"),
    ("Two files have this name", "two_files_of_one_name"),
    ("The file it says it revises is not on", "revised_file_not_listed"),
    ("is the same type of file", "revised_file_of_another_type"),
    ("It does not say which copy of the live", "no_base_sha256"),
    ("has changed since this was made from it", "base_is_not_the_live_copy"),
    ("It is the live file with nothing changed", "nothing_changed"),
    ("The matter has a file of this name", "name_of_a_live_file"),
    ("The result says it is a revision and no", "revision_of_no_file"),
    ("It does not say which folder it goes", "folder_not_given"),
    ("The file it should lie beside is not", "folder_beside_no_file"),
    ("The matter has no such folder", "folder_not_listed"),
    ("It names no folder", "folder_names_none"),
    ("The matter already has this folder", "folder_of_that_name_elsewhere"),
    ("Its earlier copy, or what this thread", "earlier_copy_in_another_folder"),
    ("The matter already holds this, as", "copy_of_a_live_file"),
    ("The build record does not know this", "file_not_in_build_record"),
    ("It is not recorded which paper this", "no_starting_paper"),
    ("The copy on the matter that this", "revised_copy_not_fetched"),
    ("Not as the example has it", "not_laid_out_as_its_start"),
    ("Nobody has read this page", "page_with_no_words"),
    ("This page is labelled as another", "labelled_as_another_person"),
    ("This page bears a birth date", "birth_date_not_the_clients"),
    ("This page follows another person", "follows_another_persons_page"),
    ("patient_of_record gives that person", "patient_of_record_not_in_form"),
    ("Nothing can be read from this file", "nothing_readable"),
    ("The reply does not name", "reply_names_not_this_file"),
    ("The reply does not say how many", "reply_counts_no_exhibits"),
)
Facts = dict[str, Any]


def said_code(why: str) -> str:
    return next((c for part, c in SAID if part in why), "another_finding")


# -- the facts each check rests on -----------------------------------------------------------------------------


def _type(name: str) -> str:
    return file_type(Path(name)) if Path(name).suffix else "none"


def _live(ctx: cr.Ctx) -> dict[str, Any]:
    return code.live(ctx)


def _of_form(ctx: cr.Ctx, n: int, p: code.Piece | None) -> Facts:
    f = ctx.files[n]
    names = [x.name.casefold() for x in ctx.files]
    return {"readable": bool(f.sha256), "slash_in_name": "/" in f.name, "same_name": names.count(f.name.casefold())}


def _of_revision(ctx: cr.Ctx, n: int, p: code.Piece | None) -> Facts:
    if p is None:
        return {}
    live, base = _live(ctx), str(p.entry.get("base_sha256") or "")
    held = live.get(p.revises)
    out: Facts = {"revises": bool(p.revises), "exhibit": p.paper.exhibit, "listed": len(live)}
    if p.revises:
        fetched = [i for i, _ in code_result._fetched(ctx.row_home)]
        out |= {"revised_listed": held is not None, "revised_type": _type(held.name) if held else "none",
                "base_known": bool(base), "revised_fetched": p.revises in fetched, "is_base": p.filed.sha256 == base}  # fmt: skip
    else:
        same = [f for f in live.values() if f.name.casefold() == p.name.casefold()]
        size = p.filed.path.stat().st_size
        out |= {"live_of_this_name": len(same), "of_this_size_too": sum(f.size == size for f in same),
                "copy_asked": bool(p.entry.get("copy_asked"))}  # fmt: skip
    return out


def _of_folder(ctx: cr.Ctx, n: int, p: code.Piece | None) -> Facts:
    if p is None:
        return {}
    live = _live(ctx)
    folders = {f.folder_id: f for f in ctx.ports.practice.folders(code.matter_id(ctx))}
    where = p.entry.get("folder")
    where = where if isinstance(where, dict) else {}
    target, _why = code_result._target(where, folders, live)
    stem, family = code_result._stem(p.name), code_result._family(p.name)
    same = [f for f in live.values() if code_result._stem(f.name) == stem]
    like = [f for f in live.values() if code_result._family(f.name) == family]
    return {
        "given_by": "+".join(sorted({"id", "path", "same_as"} & set(where))) or "nothing",
        "folder_listed": target in folders, "asked": bool(where.get("asked")),
        "same_name": len(same), "same_name_folders": len({f.folder_id for f in same}),
        "same_name_types": "+".join(sorted({_type(f.name) for f in same})) or "none",
        "like_name": len(like), "like_name_folders": len({f.folder_id for f in like}),
        "words_in_like_name": len(family.split()), "in_this_folder": sum(f.folder_id == target for f in live.values()),
    }  # fmt: skip


def _of_layout(ctx: cr.Ctx, n: int, p: code.Piece | None) -> Facts:
    if p is None:
        return {}
    said = code.built(ctx).get(p.name) or {}
    start = code_look._start(ctx, p, said)
    out: Facts = {"revises": bool(p.revises), "examples": len(p.paper.examples), "start": start is not None}
    if start is None:
        return out
    out["start_is_a_base"] = Path(str(said.get("starting") or "")).parent.name == "base"
    firm, mine = code_look._look(start.read_bytes()), code_look._look(p.data())
    if firm is None or mine is None:
        return out | {"start_readable": firm is not None, "file_readable": mine is not None}
    wrong = [place for place, _ in code_look._broken(mine, firm)]
    setups = sum(place.startswith("page setup") for place in wrong)
    return out | {
        "page_setups": len(mine.pages), "start_page_setups": len(firm.pages), "page_setups_not_its": setups,
        "paragraphs": len(mine.paragraphs), "paragraphs_in_other_letters": len(wrong) - setups,
        "letters": len(mine.letters), "start_letters": len(firm.letters), "letters_not_its": len(mine.letters - firm.letters),
    }  # fmt: skip


def _of_pages(ctx: cr.Ctx, n: int, p: code.Piece | None) -> Facts:
    if p is None:
        return {}
    pdf = p.data()[:5] == b"%PDF-"
    read = given.pack(ctx).readings(ctx.row_home)(p.data()) if pdf else []
    pages = code_words._pages_of(p, read)
    path = ctx.row_home / "case-files" / "clients.json"
    held = given._json(path, "clients") if path.is_file() else None
    clients = [c for c in held if isinstance(c, dict)] if isinstance(held, list) else []
    return {
        "exhibit": p.paper.exhibit, "pages": page_count(p.filed.path) if pdf else len(pages),
        "pages_with_no_words": sum(not given.words_on(t) for t in pages), "readings_kept": sum(bool(t.strip()) for t in read),
        "readings_in_prepared": sum(bool(t.strip()) for t in un.in_prepared(ctx.row_home, p.data())),
        "readings_of_other_bytes": un.of_other_bytes(ctx.row_home, (f.sha256 for f in ctx.files)),
        "clients_kept": path.is_file(), "clients": len(clients), "with_birth_date": sum(bool(c.get("birth_date")) for c in clients),
        "patient_of_record": bool(p.entry.get("patient_of_record")),
    }  # fmt: skip


#: By the check's own function, never by its property's name.
FACTS: dict[Any, Callable[[cr.Ctx, int, code.Piece | None], Facts]] = {
    code_items.result_form: _of_form,
    code_items.revision_base: _of_revision,
    code_items.folder: _of_folder,
    code_items.layout: _of_layout,
    code_items.other_persons_page: _of_pages,
}


def _facts(row: cl.Property, ctx: cr.Ctx, n: int) -> Facts:
    """What the check looked at for the result's nth file. What cannot be worked out is told by its type of error."""
    tell = FACTS.get(cl.built(row))
    if tell is None:
        return {}
    try:
        name = ctx.files[n].name
        return tell(ctx, n, next((p for p in code.pieces(ctx) if p.name == name), None))
    except NotSaved as exc:
        return {"facts": f"not_kept:{replay.code(str(exc))}"}
    except Exception as exc:  # noqa: BLE001 - its words may be a client's
        return {"facts": f"raised:{type(exc).__name__}"}


# -- one case --------------------------------------------------------------------------------------------------


def _told(facts: Facts) -> str:
    plain = {True: "yes", False: "no"}
    return " ".join(f"{k}={plain[v] if isinstance(v, bool) else v}" for k, v in facts.items())


def _findings(case: Case, row: cl.Property, ctx: cr.Ctx, said: list[cr.Found]) -> list[str]:
    names = [f.name for f in ctx.files]
    counted = Counter(
        (said_code(f.why) if f.status == "broken" else f"{f.status}:{replay.code(f.code)}", f.file or f.item)
        for f in said
        if f.status != "met"
    )
    out = []
    for (what, file), times in counted.items():
        n = names.index(file) if file in names else None
        of = "file=none" if n is None else f"file={n + 1} type={_type(file)} {_told(_facts(row, ctx, n))}"
        out.append(f"FINDING {case.id} {row.id} {what} times={times} {of}".rstrip())
    return out


class _Looks:
    """The checks of one case, each on a fresh copy of its row home."""

    def __init__(self, case: Case, made: Path) -> None:
        self.case, self.made, self.clock = case, made, ManualClock(made / "clock.db", start=case.as_of)
        self.home = self.lay("as-saved")

    def lay(self, name: str) -> Path:
        return replay.laid(self.case, self.made / name)

    def ctx(self) -> cr.Ctx:
        clock: Clock = self.clock
        kept = self.home.parent
        ports = Ports(CasePractice(self.case.folder, clock, kept), CaseMail(self.case, clock, kept), Scripted([], clock), clock)  # fmt: skip
        return cr.load_work(self.home, ports, read_json(self.home / "row.json"))

    def rests_on(self, row: cl.Property) -> list[str]:
        """Each thing the row never kept with which the check sends nothing back."""
        assert self.case.document is not None
        ways = {g: v for g, v in un.VARIED.items() if g in self.case.document.gaps}
        ways |= {name: never.vary for name, never in un.never_kept(self.case).items()}
        out = []
        for name, vary in ways.items():
            home = self.lay(f"{row.id}-{name}")
            vary(home)
            got = un.alone(row, self.case, home, self.clock)
            if un.clean(got) or (got[1] and name in un.VARIED):  # it now asks for the copy the case has not
                out.append(name)
        return out

    def told(self, row: cl.Property) -> list[str]:
        said, missing = un.alone(row, self.case, self.home, self.clock)
        if not isinstance(said, list):
            what = un.NO_READ if missing else f"stopped:{replay.code(str(said))}"
            return [f"CHECK {self.case.id} {row.id} {what}"]
        if all(f.status == "met" for f in said):
            return []
        what, more = "not_verified", ""
        if un.sends_back(said):
            what, more = "sends_back", f" rests_on={','.join(self.rests_on(row)) or 'nothing_lacking'}"
        return [f"CHECK {self.case.id} {row.id} {what}{more}", *_findings(self.case, row, self.ctx(), said)]


def _of_case(case: Case, ctx: cr.Ctx, monitor: Path, sessions: Path) -> str:
    """The case, and how far the way to its request goes now, while its row is there."""
    assert case.document is not None
    raw, doc = read_json(case.folder / "case.json"), case.document
    row, recovery = Path(str(raw.get("source_home") or "")), "row_is_gone"
    seen: Facts = {}
    if raw.get("source_home") and row.is_dir():
        got = fill.request(row, monitor, sessions)
        recovery, seen = got.step, {f"request_seen_{k}": got.seen[k] for k in ("whole", "part", "shell")}
        seen["conversation_kept"] = (row / "conversation").is_file()
    matters = read_json(case.folder / "matter.json")["matters"]
    facts = {
        "route": doc.route, "request": doc.sources.get("request_text", "unknown"), "recovery": recovery, **seen,
        "starting": doc.sources.get("starting_example") or "none", "gaps": ",".join(doc.gaps) or "none",
        "form": replay.code(str(ctx.result.get("form"))), "matter": bool(code.matter_id(ctx)), "reply": bool(ctx.reply.strip()),
        "files": len(ctx.files), "types": "+".join(_type(f.name) for f in ctx.files) or "none",
        "listed": sum(len(m.get("files") or []) for m in matters), "folders": sum(len(m.get("folders") or []) for m in matters),
        "its_own_files_listed": doc.sources.get("its_own_files_listed", "not_told"),
    }  # fmt: skip
    return f"CASE {case.id} {_told(facts)}"


def why(case: Case, monitor: Path, sessions: Path) -> list[str]:
    with (
        rehearsing(),
        tempfile.TemporaryDirectory(prefix="bench-why-") as made,
        open(os.devnull, "w", encoding="utf-8") as nowhere,
        contextlib.redirect_stdout(nowhere),  # what a check prints may be a client's words
        contextlib.redirect_stderr(nowhere),
    ):
        looks = _Looks(case, Path(made))
        mine = [r for r in cl.load().properties if r.check == cl.CODE and r.when not in (cl.READING, cl.ACTED)]
        lines = [_of_case(case, looks.ctx(), monitor, sessions)]
        for row in mine:
            if cl.built(row) is not None:
                lines += looks.told(row)
        return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = Quiet(prog="bench why")
    parser.add_argument("why", choices=["why"])
    parser.add_argument("--case", required=True)
    parser.add_argument("--cases-dir", type=Path, required=True)
    parser.add_argument("--monitor", type=Path, default=Path.home() / "state" / "monitor")
    parser.add_argument("--sessions", type=Path, default=projects_dir())
    args = parser.parse_args(argv)
    try:
        if not CASE_ID.fullmatch(args.case) or not (args.cases_dir / args.case / "case.json").is_file():
            raise CaseRefused("no_such_case")
        case = load_case(args.cases_dir / args.case, {s.slot: s for s in load(SET)})
        if case.document is None:
            raise CaseRefused("not_a_document_case")
        lines = why(case, args.monitor, args.sessions)
    except CaseRefused as exc:
        lines = [f"REFUSED why {replay.code(str(exc))}"]
    except Exception as exc:  # noqa: BLE001 - its own words may be a client's: only the type is told
        lines = [f"REFUSED why raised:{type(exc).__name__}"]
    print(*lines, sep="\n")
    return 1 if lines[0].startswith("REFUSED") else 0


__all__ = ["SAID", "main", "said_code", "why"]
