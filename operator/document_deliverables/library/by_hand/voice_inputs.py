"""The voice a client workspace's drafting task writes in, laid out beside its examples (2026-12-10).

The same selection as the seat's drafting kind (operator_connector_sdk.library.voice, called there from
runners/tasks/tasks/drafting/attorney_voice.py), from the same seat stores, for the attorney the task's files
and rules were chosen for (library_choice.decide, op_matter_attorney's ``whose``):

* the firm's baseline: its own finished documents of each kind of set the library holds for this kind;
* the attorney's own: that attorney's finished documents of it, the wording rules that name them, and the
  preferences they recorded about their own work (by the roster's emails for them).

THE FILES. library_choice lays out one tier per kind of set in examples/ (the attorney's own where there are
any): the files a draft is held to. The voice needs the firm's baseline beside them, so every final of both
layers is written to ``examples/voice/`` (a subfolder: the format checks and the brief's list read only
examples/ itself), and ``examples/voice.txt`` is the voice as the drafter is told it (voice.brief, the
seat's words), for the brief.
``examples/voice.json`` is the record: the attorney, each kind of set's code and the ids in each layer.
Ids, digests and codes only in the record; never a document's or a preference's words.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import document_deliverables
from document_deliverables.coordinator.scripts import LEDGER_HEAD
from document_deliverables.support import firm_rules

#: The examples folder's voice subfolder, its brief and its record.
FOLDER, TEXT, RECORD = "voice", "voice.txt", "voice.json"

#: Every accepted example of one kind, with its file id and digest (the library script's shape, plus ids).
VOICE_SCRIPT = (
    LEDGER_HEAD
    + """
def blob(e):
    return {"data": word(e), "attorney": e.get("attorney"), "set_type": e.get("set_type"),
            "file_id": e.get("file_id"), "sha256": e.get("sha256"), "accepted_at": e.get("accepted_at")}
print("@@SEAT@@" + json.dumps({"ok": True, "examples": [blob(e) for e in entries() if e["contract"] == EXAMPLE]}))
"""
)


def _word(value: object, default: str) -> str:
    kept = "".join(c if c.isalnum() or c in " -" else " " for c in str(value or "")).split()
    return " ".join(kept) or default


def _rules(wording_json: bytes, kind: str, name: str | None, variant: str | None = None) -> list[dict[str, Any]]:
    """The wording rules in scope for a document of ``kind`` (and ``variant``) for ``name``: the seat's own selection
    (tasks/wording_rules_store.applicable), as the seat kind's voice reads them (attorney_voice.in_scope)."""
    from tasks import wording_rules_store  # pyright: ignore[reportMissingImports] - the task runner, stdlib only

    try:
        doc = json.loads(wording_json.decode("utf-8")) if wording_json.strip() else {}
    except (UnicodeDecodeError, ValueError):
        doc = {}
    rules = [r for r in (doc.get("rules") if isinstance(doc, dict) else None) or [] if isinstance(r, dict)]
    return wording_rules_store.applicable(rules, kind, name, firm_rules.reader_of(kind, variant))


def _emails(roster_json: bytes, name: str | None) -> tuple[str, ...]:
    from operator_connector_sdk.library import roster  # pyright: ignore[reportMissingImports] - the tasks venv's

    found = roster.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() and name else None
    person = found.by_name(name) if found is not None and found.status == roster.OK else None
    return person.emails if person is not None else ()


def select(
    kind: str,
    whose: dict[str, Any],
    examples: list[dict[str, Any]],
    roster_json: bytes,
    wording_json: bytes,
    read: Any,
    variant: str | None = None,
) -> dict[str, Any]:
    """Each kind of set's voice for the task (``{set type or "": Voice}``), the preferences and the attorney's
    name. Preferences that cannot be trusted are left out, the finals and rules laid all the same, and
    ``not_read`` says so (``preferences_unusable``): a voice the seat cannot give in full never stops a task.
    ``read(rel)`` gives a spec store file's bytes, None when it is absent."""
    from operator_connector_sdk.library import voice  # pyright: ignore[reportMissingImports] - the tasks venv's

    key, name = whose.get("key") or None, whose.get("name") or None
    prefs = voice.preferences_from(read, _emails(roster_json, name)) if key else voice.Prefs(voice.PREFS_NONE)
    not_read = {"not_read": "preferences_unusable"} if prefs.status == voice.PREFS_UNUSABLE else {}
    prefs = voice.Prefs(voice.PREFS_NONE) if not_read else prefs
    rules = _rules(wording_json, kind, name, variant)
    voices = {
        st or "": voice.select(examples, st, key, rules, prefs.items)
        for st in dict.fromkeys(e.get("set_type") for e in examples)
    } or {"": voice.select([], None, key, rules, prefs.items)}
    return {"voices": voices, "prefs": prefs.items, "name": name, **not_read}


def lay_out(examples_dir: Path, chosen: dict[str, Any], examples: list[dict[str, Any]]) -> dict[str, Any]:
    """Write ``examples/voice/``, ``voice.txt`` and ``voice.json`` from :func:`select`'s answer; the counts."""
    from operator_connector_sdk.library import voice  # pyright: ignore[reportMissingImports] - the tasks venv's

    folder = Path(examples_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    by_id = {str(e.get("file_id")): e for e in examples}
    labels: dict[str, str] = {}
    voices: dict[str, Any] = chosen["voices"]
    for st, v in voices.items():
        for layer, whose_word in (("own", _word(v.attorney, "attorney")), ("firm", "firm")):
            for n, fid in enumerate(getattr(v, layer).finals, 1):
                name = f"{_word(st, 'any set')} - {whose_word} - {n}.docx"
                (folder / name).write_bytes(base64.b64decode(by_id[fid]["data"]))
                labels[fid] = f"examples/{FOLDER}/{name}"
    said = [(_word(st, "this document"), v) for st, v in voices.items()]
    text = voice.brief(said, chosen["name"], labels, chosen["prefs"])
    (Path(examples_dir) / TEXT).write_text(text + "\n" if text else "", encoding="utf-8")
    record = {st: {**v.to_json(), **({"not_read": chosen["not_read"]} if chosen.get("not_read") else {})}
              for st, v in voices.items()}  # fmt: skip
    (Path(examples_dir) / RECORD).write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
    return {"ok": True, "finals": len(labels), "codes": sorted({v.code for v in voices.values()})}


class VoiceOps:
    """The voice's seat op; mixed into RealSeat (seat_calls.py), which supplies ``_root``, ``_payload`` and
    ``_read_file``."""

    def voice_stores(self, kind: str) -> dict[str, Any] | None:
        """What the voice is chosen from, read from the seat once: the kind's accepted examples, the roster,
        the wording rules and a reader of the spec store; None when the library could not be read. A dropped
        connection (no answer at all) raises SeatUnreachable, as the library read does: a wait, never "not read"."""
        from document_deliverables.seat.calls.seat_calls import SPECS  # the seat's spec store, named once there
        from document_deliverables.seat.calls.seat_errors import SeatUnreachable

        got = self._payload(self._root(["python3", "-I", "-c", VOICE_SCRIPT, SPECS, kind]).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no voice from the seat")
        if not got.get("ok"):
            return None
        return {
            "examples": list(got.get("examples") or []),
            "roster": self._read_file(firm_rules.roster_path()) or b"",  # type: ignore[attr-defined]
            "wording": self._read_file(f"{SPECS}/classes/work_product/wording.json") or b"",  # type: ignore[attr-defined]
            "read": lambda rel: self._read_file(f"{SPECS}/{rel}"),  # type: ignore[attr-defined]
        }

    def op_voice(self, kind: str, whose: dict[str, Any], dest: str) -> dict[str, Any]:
        """The task's voice, laid out in ``dest`` (its examples folder). ``kind`` may be a library slot's name
        (``demand_letter.pre_suit``): its files are the slot's, its rules its kind's and variant's, as op_rules
        reads them."""
        got = self.voice_stores(kind)
        if got is None:
            return {"ok": False, "error": "voice_not_read"}
        bare, variant = firm_rules.kind_of(kind)
        chosen = select(bare, whose, got["examples"], got["roster"], got["wording"], got["read"], variant)
        return lay_out(Path(dest), chosen, got["examples"])


def proof(stores: Any, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """For each attorney on the firm's roster, and for no attorney (the firm's own), each kind and kind of set:
    which finals, rules and preferences make up the voice, as counts and ids only. ``stores(kind)`` is
    :meth:`VoiceOps.voice_stores`. No document's or preference's words are read into the answer."""
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports]
    from operator_connector_sdk.library.caller import attorney_key  # pyright: ignore[reportMissingImports]

    from document_deliverables.support.row_home import KIND_OF  # the one list of drafting kinds

    out: list[dict[str, Any]] = []
    for kind in kinds or tuple(KIND_OF):
        got = stores(kind)
        if got is None:
            out.append({"kind": kind, "error": "library_not_read"})
            continue
        found = roster_mod.parse(got["roster"].decode("utf-8", "replace")) if got["roster"].strip() else None
        people = [p.name for p in found.attorneys] if found is not None and found.status == roster_mod.OK else []
        for name in [None, *people]:
            whose = {"key": attorney_key(name) or None, "name": name}
            chosen = select(kind, whose, got["examples"], got["roster"], got["wording"], got["read"])
            for st, v in chosen["voices"].items():
                row: dict[str, Any] = {"kind": kind, "set_type": st or None, "attorney": name, "code": v.code}
                row |= {"not_read": chosen["not_read"]} if chosen.get("not_read") else {}
                for layer in ("firm", "own"):
                    lay = getattr(v, layer)
                    row[layer] = {
                        "finals": len(lay.finals),
                        "final_ids": list(lay.finals),
                        "rules": len(lay.rules),
                        "rule_ids": list(lay.rules),
                        "preferences": len(lay.preferences),
                    }
                out.append(row)
    return out


def main(argv: list[str] | None = None) -> int:
    """``python3 -m document_deliverables.library.by_hand.voice_inputs --seat hermes-<slug> [--kind <class> ...]``: the $0 proof,
    one JSON line per attorney, kind and kind of set, read from the seat as the workspace reads it."""
    import argparse

    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.support.row_home import KIND_OF

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--seat", required=True)
    ap.add_argument("--kind", action="append", choices=tuple(KIND_OF))
    ap.add_argument("--repo", default=str(Path(document_deliverables.__file__).resolve().parent.parent.parent))
    args = ap.parse_args(argv)

    seat = RealSeat(args.seat, Path(args.repo), log=lambda _m: None)  # RealSeat mixes in VoiceOps
    for row in proof(seat.voice_stores, tuple(args.kind or KIND_OF)):
        print(json.dumps(row, sort_keys=True))
    return 0


__all__ = ["FOLDER", "RECORD", "TEXT", "VOICE_SCRIPT", "VoiceOps", "lay_out", "main", "proof", "select"]

if __name__ == "__main__":
    raise SystemExit(main())
