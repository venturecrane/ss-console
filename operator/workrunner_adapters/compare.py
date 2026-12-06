"""A rehearsal's reading judged against a case's key.json, item by item, as pass or fail.

Item ids are codes (file ids, request numbers, field names); a verdict never
carries document text, so a rehearsal in a client's workspace can print it.
Request text is compared after the margin rule both sides share (whitespace
collapsed here; the copy was already stripped by code), and the requests read
from a scan are counted apart, because code cannot verify their words. A key
written from ``real_case key-template`` holds each request's first eight words
(``first_words``) rather than its whole text: those are compared as a prefix
and counted apart from full-text matches.

Files are matched by content: given ``same`` (file id to the id of the first
file with the same bytes), a byte-identical copy is the same paper on both
sides, and copies are counted once. A paper on no set-type list is compared by
its kind code only, and a key with no caption (a matter with no court filing)
matches a reading with none.
"""

from __future__ import annotations

from typing import Any


def _flat(value: Any) -> Any:
    return " ".join(value.split()) if isinstance(value, str) else value


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


# Request-text verdicts are kept apart from everything else: a scan's words cannot be verified by
# code, and a key that holds only a request's first words checks less than one that holds it all.
TEXT_GROUPS = ("scan_text", "prefix", "scan_prefix")


class Verdicts:
    def __init__(self) -> None:
        self.passed: dict[str, list[str]] = {g: [] for g in ("", *TEXT_GROUPS)}
        self.failed: dict[str, list[str]] = {g: [] for g in ("", *TEXT_GROUPS)}

    def check(self, item: str, ok: bool, *, group: str = "") -> None:
        (self.passed if ok else self.failed)[group].append(item)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {"pass": len(self.passed[""]), "fail": len(self.failed[""])}
        for g in TEXT_GROUPS:
            out[f"{g}_pass"], out[f"{g}_fail"] = len(self.passed[g]), len(self.failed[g])
        out["failing"] = [item for g in ("", *TEXT_GROUPS) for item in self.failed[g]]
        return out


def first_words(text: Any, count: int) -> str:
    return " ".join(str(text or "").split()[:count])


def _text(r: dict[str, Any], m: dict[str, Any], item: str, v: Verdicts) -> None:
    """Full text when the key holds it; else the first words a key written from a template holds."""
    scan = bool(r["read_from_scan"])
    if "text" in r:
        v.check(f"{item}:text", _flat(m["text"]) == _flat(r["text"]), group="scan_text" if scan else "")
        return
    wanted = r.get("first_words")
    if wanted is None:
        return  # a form item: its number is the reading; its words come from the public form's table
    ok = first_words(m["text"], len(str(wanted).split())) == _flat(wanted)
    v.check(f"{item}:first_words", ok, group="scan_prefix" if scan else "prefix")


def expected(key: dict[str, Any], variant: int | None) -> tuple[dict[str, Any], list[str]]:
    """The outcome to reach and the owed sets the reading must show, for the case or one variant ask."""
    if variant is None:
        return key["outcome"], [s["file"] for s in key["owed_sets"]]
    v = key["variants"][variant]
    return v["outcome"], list(v["answers"])


def _outcome(key_outcome: dict[str, Any], got: dict[str, Any], v: Verdicts) -> None:
    v.check("outcome", key_outcome["kind"] == got.get("kind") and key_outcome.get("code") == got.get("code"))


def _candidates(key: dict[str, Any], reading: dict[str, Any], v: Verdicts) -> None:
    got = {c["file"]: c for c in reading.get("candidates") or []}
    for c in key["candidates"]:
        mine = got.pop(c["file"], None)
        item = f"candidate:{c['file']}"
        if mine is None:
            v.check(item, False)
            continue
        if c["set_type"] is None:
            v.check(
                f"{item}:kind", mine.get("set_type") is None and mine.get("kind") == c.get("kind", mine.get("kind"))
            )
            continue
        v.check(f"{item}:owed", (mine["owed"], mine["not_owed_because"]) == (c["owed"], c["not_owed_because"]))
        v.check(f"{item}:type", mine["set_type"] == c["set_type"] and mine["set_number"] == c["set_number"])
        v.check(
            f"{item}:parties",
            (_norm(mine["propounded_by"]), _norm(mine["propounded_to"]))
            == (_norm(c["propounded_by"]), _norm(c["propounded_to"])),
        )
    for extra in got:
        v.check(f"candidate:{extra}:not_in_key", False)


def _requests(key_set: dict[str, Any], mine: dict[str, Any], v: Verdicts) -> None:
    got = mine.get("requests") or []
    for i, r in enumerate(key_set["requests"]):
        item = f"{key_set['file']}:req:{r['number']}" + (f":run{r['run']}" if "run" in r else "")
        m = got[i] if i < len(got) else None
        if m is None:
            v.check(item, False)
            continue
        v.check(f"{item}:number", m["number"] == r["number"] and m.get("run", 1) == r.get("run", 1))
        v.check(f"{item}:page", m["page"] == r["page"] and m["read_from_scan"] == r["read_from_scan"])
        _text(r, m, item, v)


def _sets(key: dict[str, Any], want: list[str], reading: dict[str, Any], v: Verdicts) -> None:
    got = {s.get("file"): s for s in reading.get("owed_sets") or []}
    v.check("owed_sets", sorted(got) == sorted(want))
    for key_set in key["owed_sets"]:
        if key_set["file"] not in want:
            continue
        mine = got.get(key_set["file"])
        item = f"set:{key_set['file']}"
        if mine is None:
            v.check(item, False)
            continue
        v.check(f"{item}:type", mine.get("set_type") == key_set["set_type"])
        v.check(f"{item}:number", mine.get("set_number") == key_set["set_number"])
        v.check(f"{item}:request_count", mine.get("request_count") == key_set["request_count"])
        _requests(key_set, mine, v)


def _caption(key: dict[str, Any], reading: dict[str, Any], v: Verdicts) -> None:
    cap, mine = key.get("caption"), reading.get("caption")
    if cap is None:
        v.check("caption", mine is None)
        return
    if not isinstance(mine, dict):
        v.check("caption", False)
        return
    v.check("caption:where", (mine.get("file"), mine.get("page")) == (cap["file"], cap["page"]))
    for field in ("court", "plaintiffs", "defendants"):
        v.check(f"caption:{field}", [_flat(x) for x in mine.get(field) or []] == [_flat(x) for x in cap[field]])
    v.check("caption:case_number", _flat(mine.get("case_number")) == _flat(cap["case_number"]))
    # str(): a difference with no caption name to pair carries None, which does not sort beside text.
    want = sorted((d["role"], str(d["record"]), str(d["court"])) for d in key["caption_differences"])
    got = sorted((d["role"], str(d["record"]), str(d["court"])) for d in reading.get("caption_differences") or [])
    v.check("caption:differences", got == want)


def same_paper(doc: dict[str, Any], same: dict[str, str]) -> dict[str, Any]:
    """A key or a reading with every file id put as its first byte-identical copy, and copies counted once."""

    def canon(fid: Any) -> Any:
        return same.get(fid, fid) if isinstance(fid, str) else fid

    out = dict(doc)
    seen: set[Any] = set()
    out["candidates"] = []
    for c in doc.get("candidates") or []:
        if canon(c["file"]) not in seen:
            seen.add(canon(c["file"]))
            out["candidates"].append({**c, "file": canon(c["file"])})
    sets = {canon(x.get("file")): {**x, "file": canon(x.get("file"))} for x in reversed(doc.get("owed_sets") or [])}
    out["owed_sets"] = list(reversed(sets.values()))
    if isinstance(doc.get("caption"), dict):
        out["caption"] = {**doc["caption"], "file": canon(doc["caption"].get("file"))}
    if "variants" in doc:
        out["variants"] = [
            {**x, "answers": list(dict.fromkeys(canon(a) for a in x["answers"]))} for x in doc["variants"]
        ]
    return out


def compare(
    key: dict[str, Any],
    got_outcome: dict[str, Any],
    reading: Any,
    variant: int | None,
    same: dict[str, str] | None = None,
) -> Verdicts:
    v = Verdicts()
    if same:
        key = same_paper(key, same)
        reading = same_paper(reading, same) if isinstance(reading, dict) else reading
    key_outcome, want = expected(key, variant)
    _outcome(key_outcome, got_outcome, v)
    if not isinstance(reading, dict):
        v.check("reading", False)
        return v
    _candidates(key, reading, v)
    _sets(key, want, reading, v)
    _caption(key, reading, v)
    return v
