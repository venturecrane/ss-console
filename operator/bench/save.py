"""Past requests made into bench cases, ON the client's ops workspace, by its ops user (bench/saved_row.py reads the
row, bench/replay.py runs the case):

    python -m bench list <root> --out <dir>              one line per row home, to pick from
    python -m bench classify <row> <slot> --out <dir>    which slot a row fills, as whoever read the task decided
    python -m bench save <row home> [--slot <slot>] --out <dir>

A CASE NEVER LEAVES THE WORKSPACE AND NEITHER DOES A WORD OF IT. These print row codes, slots, dates, counts, plain
file types and sha256s. No name, subject, text or path is printed, nor any error's own words, and a folder whose name
is not a row code is told by a hash. Which kind of document a row is, is never worked out here.

A row is saved once it was delivered, for its retention: the workspace removes a delivered row 30 days after
(ops-machine/bin/ops-sweep, by its ``.DELIVERED``). A case has no such mark, so the sweep passes it by: it says when its
row was delivered and when it was saved, and names the row home it came from, and ``python -m bench prune`` removes it
once that is gone (bench/prune.py). ``--known-bad <why code>`` saves a result that was found wrong, delivered or not,
for the slots that wait for one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from bench import replay
from bench import saved_fill as fill
from bench import saved_mail as sm
from bench import saved_row as sr
from bench.case import ANSWERS, CASE_ID, CODE, DELIVERED, HOME, CaseRefused, epoch, load_case
from bench.slots import SET, Slot, load
from control import checklist as cl
from workrunner_adapters.lead_spend import projects_dir
from workrunner_adapters.seat_home import write_whole

VERBS = ("save", "list", "classify")
PAIRS = "pairs.json"
#: A row's code as the seat makes one: a ULID, or a run of hex. Any other folder name may be somebody's word for the
#: work, and is told by its hash.
ROW = re.compile(r"[0-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{26}|(?=.*\d)[0-9a-f][0-9a-f-]{7,39}")
#: A kind as the Library's folders are named. Any other name is told by its hash too.
KIND = re.compile(r"[a-z0-9][a-z0-9_-]{0,59}")
#: File types by name. The end of any other name ("J.Bell") may be a person's, and is not said.
_TYPES = frozenset(
    "csv doc docx eml heic htm html jpeg jpg json msg pdf png pptx rtf tif tiff txt xls xlsx zip".split()
)
READERS, CATCHES = ["code", "checker", "supervisor"], ["send_back", "hold"]


# -- what may be printed ---------------------------------------------------------------------------------------


def row_code(name: str) -> str:
    return name if ROW.fullmatch(name) else f"sha-{hashlib.sha256(name.encode()).hexdigest()[:12]}"


def case_id(name: str) -> str:
    return row_code(name).lower()


def kinds(names: Sequence[str]) -> str:
    return ",".join(n if KIND.fullmatch(n) else row_code(f"/{n}") for n in names) or "none"


def file_type(file: Path) -> str:
    ext = file.suffix.lower()[1:]
    return ext if ext in _TYPES else "other"


def types(files: Sequence[Path]) -> str:
    got = Counter(file_type(f) for f in files)
    return ",".join(f"{k}:{n}" for k, n in sorted(got.items())) or "none"


# -- list and classify -----------------------------------------------------------------------------------------


def _pairs(out: Path) -> dict[str, str]:
    held = sr.read(out / PAIRS, {})
    return {str(k): str(v) for k, v in held.items()} if isinstance(held, dict) else {}


def _saved(out: Path) -> set[str]:
    """The rows there is a case of, by their codes."""
    held = (sr.read(p, {}) for p in out.glob("*/case.json")) if out.is_dir() else ()
    return {row_code(str(c.get("row"))) for c in held if isinstance(c, dict) and c.get("row")}


def list_rows(root: Path, out: Path) -> list[str]:
    if not root.is_dir():
        raise sr.NotSavable("no_such_folder")
    pairs, there, lines = _pairs(out), _saved(out), []
    for home in sr.rows(root):
        code, at, files = row_code(home.name), sr.delivered(home), sr.result_files(home)
        state = f"delivered {at[:10]}" if at else "open -"
        case = "yes" if code in there else "no"
        lines.append(
            f"ROW {code} {sr.route(home)} {state} files={len(files)} types={types(files)} "
            f"kinds={kinds(sr.shelf_kinds(home))} case={case} slot={pairs.get(code, '-')}"
        )
    return [*lines, f"ROWS {len(lines)}"]


def classify(row: str, slot: str, out: Path, slots: dict[str, Slot]) -> list[str]:
    _document_slot(slot, slots)
    code = row if row.startswith("sha-") else row_code(row)
    _private(out)
    write_whole(out / PAIRS, json.dumps({**_pairs(out), code: slot}, indent=1, sort_keys=True))
    return [f"PAIRED {code} {slot}"]


def _document_slot(name: str | None, slots: dict[str, Slot]) -> Slot:
    slot = slots.get(str(name))
    if slot is None:
        raise sr.NotSavable("no_such_slot" if name else "no_slot_given_or_classified")
    if slot.klass == "control":
        raise sr.NotSavable("slot_is_not_a_documents")
    return slot


# -- save ------------------------------------------------------------------------------------------------------


def _private(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)


def _where(home: Path, out: Path) -> None:
    """A case holds a client's own papers: never inside the row, which is swept, nor in a checkout, which is pushed."""
    to = out.resolve()
    if to.is_relative_to(home.resolve()):
        raise sr.NotSavable("out_is_inside_the_row")
    if any((p / ".git").exists() for p in (to, *to.parents)):
        raise sr.NotSavable("out_is_in_a_checkout")


def _handed(path: Path | None, kind: type, code: str) -> Any:
    """What a person handed in beside the row; a file that is not that is refused, never left out."""
    if path is None:
        return None
    got = sr.read(path)
    if not isinstance(got, kind):
        raise sr.NotSavable(code)
    return got


def _settings(row: sr.Row, handed: dict[str, Any] | None) -> dict[str, Any]:
    """What the workspace lets the control's readers be and spend: its own authored ``control`` object, or a file of
    the same form where it has none yet."""
    if handed is None:
        from control.live import workspace

        try:
            own = workspace.of_this_workspace()
        except Exception as exc:
            raise sr.NotSavable("settings_unreadable") from exc
        if own is None:
            raise sr.NotSavable("no_settings")
        handed = {"pack": own.pack, "checker": dict(own.checker), "limits": asdict(own.limits),
                  "supervisor": {"model_key": own.supervisor_model, **asdict(own.supervisor)}}  # fmt: skip
    out = {k: handed.get(k) for k in ("pack", "checker", "supervisor", "limits")}
    out |= {k: row.row[k] for k in ("pack", "checker") if row.row.get(k)}  # what this very row was read with
    if not all(out.values()):
        raise sr.NotSavable("settings_incomplete")
    return out


def _expect(properties: Sequence[str]) -> list[dict[str, Any]] | None:
    """What a known-bad result must be caught on; None: anything that stops it."""
    if set(properties) - {p.id for p in cl.load().properties}:
        raise sr.NotSavable("no_such_property")
    return [{"property": p, "outcome_in": CATCHES, "by_in": READERS} for p in properties] or None


class _Save:
    def __init__(self, args: argparse.Namespace, slots: dict[str, Slot]) -> None:
        home = args.row_home
        if home.is_symlink() or not home.is_dir():
            raise sr.NotSavable("not_a_row_home")
        self.home, self.out = home.resolve(), args.out
        _where(self.home, self.out)
        self.slot = _document_slot(args.slot or _pairs(self.out).get(row_code(self.home.name)), slots)
        self.slots, self.bad, self.starting = slots, args.known_bad, args.starting
        if self.bad is not None and not CODE.fullmatch(self.bad):
            raise sr.NotSavable("known_bad_is_not_a_code")
        if self.bad is None and args.property:
            raise sr.NotSavable("a_property_is_for_a_known_bad")
        self.expect = _expect(args.property)
        self.id = args.case or case_id(self.home.name)
        if not CASE_ID.fullmatch(self.id):
            raise sr.NotSavable("bad_case_id")
        if (self.out / self.id).exists():
            raise sr.NotSavable("case_exists")
        self.mail = _handed(args.mail, dict, "mail_unreadable")
        self.profile = _handed(args.profile, list, "profile_unreadable")
        self.handed = _handed(args.settings, dict, "settings_unreadable")
        self.monitor, self.sessions = args.monitor, args.sessions

    def __call__(self) -> list[str]:
        if self.bad is None and sr.route(self.home) and not sr.delivered(self.home):
            raise sr.NotSavable("not_delivered")
        if (self.bad is None) != (self.slot.klass != "read"):
            raise sr.NotSavable("slot_is_for_a_known_bad" if self.bad is None else "slot_is_not_for_a_known_bad")
        row = sr.take(self.home, self.slot.kind, self.starting)
        settings, files = _settings(row, self.handed), sr.taken(row)
        size = sum(p.stat().st_size for p in files)
        _private(self.out)
        if shutil.disk_usage(self.out).free < 2 * size:
            raise sr.NotSavable("no_room")
        with tempfile.TemporaryDirectory(prefix=".saving-", dir=self.out) as made:
            folder = Path(made) / self.id
            answers = self._write(row, settings, files, folder)
            load_case(folder, self.slots)  # a case that would be refused is not left behind
            _own_only(folder)
            folder.rename(self.out / self.id)
        return self._told(row, len(files), size, answers)

    # -- the case --

    def _write(self, row: sr.Row, settings: dict[str, Any], files: list[Path], folder: Path) -> int:
        into = folder / HOME
        into.mkdir(parents=True)
        sr.copy(files, row.home, into)
        self._hand_in(row, into)
        finished = [{"name": f"{n:02d}-{Path(f['name']).name}", "path": f["path"]} for n, f in enumerate(row.result.get("files") or [], 1)]  # fmt: skip
        stub, key = [_put(into / f["path"], folder / "stub" / f["name"]) for f in finished], None
        if self.bad is None:
            key = self._key(row, into, folder, finished)
        claimed = str(row.row.get("claimed_at") or "") or self._latest(into, row)
        threads = row.row.get("conversation_ids") or []
        conversation = str(threads[0]) if threads else f"conversation-{self.id}"
        mail = sm.mail(into, conversation, claimed)
        times = [epoch(m["received_at"]) for m in (mail["request"], *mail["thread"])]
        as_of = max([*times, epoch(claimed), epoch(row.delivered_at) if row.delivered_at else 0.0])
        lines = {"claimed_at": claimed, "conversation_ids": threads or [conversation]}
        _json(into / "row.json", {**row.row, **lines, "pack": settings["pack"], "checker": settings["checker"]})
        _json(into / "result.json", row.result)
        _json(into / "build.json", row.build)
        _json(folder / "mail.json", mail)
        _json(folder / "matter.json", sm.matter(row, into))
        answers = replay.kept_answers(row.home) if (row.home / "control").is_dir() else {}
        _json(folder / ANSWERS, answers)
        _json(folder / "case.json", {
            "case": self.id, "slot": self.slot.slot, "class": "control" if any(answers.values()) else "read",
            "as_of": sr.iso(as_of), "expect": self.expect, "key": key,
            "stub": {"lead_result": None, "verdicts": None, "source": f"row {row_code(row.home.name)}", "files": stub},
            "row": row.home.name, "source_home": str(row.home), "route": row.route, "delivered_at": row.delivered_at, "saved_at": sr.iso(time.time()),
            "known_bad": self.bad, "settings": settings, "gaps": sorted(set(row.gaps)),
            "shelf_kinds": row.shelf_kinds, "sources": row.sources,
        })  # fmt: skip
        return sum(map(len, answers.values()))

    def _hand_in(self, row: sr.Row, into: Path) -> None:
        """What delivery removed from the row: as a person read it again, else from what the workspace still keeps."""
        texts, source = self._request(row)
        if texts:
            for rel, text in texts.items():
                (into / rel).parent.mkdir(parents=True, exist_ok=True)
                (into / rel).write_text(text, encoding="utf-8")
            self._filled(row, "request_text", source)
        if row.route == sr.OLD:
            fill.asked(row.result["files"], [m["text"] for m in sm.messages(into)])
        if self.profile is not None:
            _json(into / sr.PROFILE, self.profile)
            self._filled(row, "profile_lines", "by_hand")
        elif "profile_lines" in row.gaps and (lines := fill.profile(row)) is not None:
            _json(into / sr.PROFILE, lines)
            self._filled(row, "profile_lines", "rules_laid" if lines else "none_laid")

    def _request(self, row: sr.Row) -> tuple[dict[Path, str], str]:
        if self.mail is not None:
            try:
                return dict(zip((sr.REQUEST, sr.THREAD), sm.heads(self.mail), strict=True)), "by_hand"
            except (KeyError, TypeError, AttributeError):
                raise sr.NotSavable("mail_unreadable") from None
        if "request_text" not in row.gaps:
            return {}, ""
        got = fill.request(row.home, self.monitor, self.sessions)
        row.sources["request_recovery"] = got.step
        return got.texts, "lead_session"

    @staticmethod
    def _filled(row: sr.Row, gap: str, source: str) -> None:
        row.gaps, row.sources[gap] = [g for g in row.gaps if g != gap], source

    @staticmethod
    def _latest(into: Path, row: sr.Row) -> str:
        """An old row keeps no time of its claim: the newest message its lead had read stands for it."""
        found = []
        for m in sm.messages(into):
            try:
                found.append(epoch(m["received_at"]))
            except ValueError:
                continue
        return sr.iso(max(found)) if found else row.delivered_at or sr.iso(time.time())

    @staticmethod
    def _key(row: sr.Row, into: Path, folder: Path, finished: list[dict[str, str]]) -> dict[str, Any]:
        """What was really filed and sent."""
        files = [_put(into / f["path"], folder / "key" / f["name"]) for f in finished]
        (folder / "key").mkdir(exist_ok=True)
        (folder / "key" / "reply.txt").write_text(row.reply, encoding="utf-8")
        for name in (sr.FINISH_FILED, sr.SENT):  # the finish's own two records, as they stand
            if (row.home / sr.FINISH_HOME / name).is_file():
                _put(row.home / sr.FINISH_HOME / name, folder / "key" / name)
        recorded = row.filed_shas is not None
        return {"origin": DELIVERED, "filing_recorded": recorded, "reply": "key/reply.txt",
                "files": [{"path": f"key/{f['name']}", "sha256": f["sha256"]} for f in files]}  # fmt: skip

    def _told(self, row: sr.Row, files: int, size: int, answers: int) -> list[str]:
        filed = "unknown" if row.filed_shas is None else str(len(row.filed_shas))
        at = row.delivered_at[:10] if row.delivered_at else "-"
        request = row.sources["request_text"]
        if request == "not_kept" and (step := row.sources.get("request_recovery")):
            request = f"{request}:{step}"
        kept = [sr.sha(row.home / f["path"]) for f in row.result.get("files") or []]
        return [
            f"SAVED {self.id} row={row_code(row.home.name)} slot={self.slot.slot} route={row.route} delivered={at} "
            f"files={files} bytes={size} finished={len(kept)} filed={filed} answers={answers} "
            f"kinds={kinds(row.shelf_kinds)} request={request} gaps={','.join(sorted(set(row.gaps))) or 'none'}",
            *(f"SHA {self.id} {s}" for s in kept),
        ]


def _put(source: Path, target: Path) -> dict[str, str]:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return {"name": target.name, "sha256": sr.sha(target)}


def _json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")


def _own_only(folder: Path) -> None:
    for path in (folder, *folder.rglob("*")):
        os.chmod(path, 0o700 if path.is_dir() else 0o600)


# -- the command -----------------------------------------------------------------------------------------------


class Quiet(argparse.ArgumentParser):
    """A wrong command line may hold a client's words, and argparse would say them back."""

    def error(self, message: str) -> Any:
        self.exit(2, "bench: wrong arguments; see docs/runbooks/operator/proof-bench.md\n")


def _parser() -> argparse.ArgumentParser:
    verbs = (parser := Quiet(prog="bench")).add_subparsers(dest="command", required=True, parser_class=Quiet)
    save, rows, pair = (verbs.add_parser(v) for v in VERBS)
    save.add_argument("row_home", type=Path)
    save.add_argument("--slot", help="as classified, when it is not given")
    save.add_argument("--case", help="the case's id; the row's code when it is not given")
    save.add_argument("--known-bad", metavar="WHY_CODE")
    save.add_argument("--property", action="append", default=[], help="what a known-bad result must be caught on")
    save.add_argument("--mail", type=Path, help="mail.json of the thread, for a row that no longer has it")
    save.add_argument("--monitor", type=Path, default=Path.home() / "state" / "monitor", help="the leads' folders")
    save.add_argument("--sessions", type=Path, default=projects_dir(), help="the leads' own sessions")
    save.add_argument("--profile", type=Path, help="profile.json, for a row that no longer has it")
    save.add_argument("--starting", default="", help="the library paper an old row's document began as")
    save.add_argument("--settings", type=Path, help="the control's settings, where the workspace has none")
    rows.add_argument("root", type=Path)
    pair.add_argument("row")
    pair.add_argument("slot")
    for verb in (save, rows, pair):
        verb.add_argument("--out", type=Path, required=True)
        verb.add_argument("--set", type=Path, default=SET)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    slots = {s.slot: s for s in load(args.set)}
    act: dict[str, Callable[[], list[str]]] = {
        "save": lambda: _Save(args, slots)(),
        "list": lambda: list_rows(args.root, args.out),
        "classify": lambda: classify(args.row, args.slot, args.out, slots),
    }
    try:
        lines = act[args.command]()
    except (sr.NotSavable, CaseRefused) as exc:
        lines = [f"REFUSED {args.command} {replay.code(str(exc))}"]
    except Exception as exc:  # noqa: BLE001 - its own words may be a client's: only the type is told
        lines = [f"REFUSED {args.command} raised:{type(exc).__name__}"]
    print(*lines, sep="\n")
    return 1 if lines[0].startswith("REFUSED") else 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["VERBS", "Quiet", "case_id", "file_type", "list_rows", "main", "row_code"]
