"""The fictional case set is well formed: checks of the DATA only, no pack code (cases/README.md).

case_problems() returns everything wrong with one case folder; every case must
have none, and each falsifier builds a broken case in tmp_path and shows the
checker names it.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

CASES = Path(__file__).resolve().parent / "cases"
SET_TYPES = ("special_interrogatories", "form_interrogatories", "requests_for_production", "requests_for_admission")
OUTCOMES = {
    "read": (None,),
    "question": ("which_set", "served_missing"),
    "help": ("party_unmatched", "set_type_unknown", "numbering_irregular"),
}
NOT_OWED = ("propounded_by_our_client", "already_answered", "is_a_response")
# Markers of real places, vendors, people's identifiers and real forms. Whole word, case kept.
BANNED = re.compile(
    r"\b(Smokeball|Clio|Ashton|Los Angeles|Orange County|San Diego|Riverside|Sacramento|Alameda|Fresno|"
    r"Maricopa|Phoenix|SBN|DISC-0\d+)\b|@|https?://|\u2014|\u2013"
)
MARGIN = re.compile(r"^\s*([1-9]|1[0-9]|2[0-8])(?:\s{2,}(.*))?\s*$")
CHECKED_BOX = re.compile(r"\[X\]\s+(\d+\.\d+)")


# -- the margin rule (README, "Stripping margin tokens") -------------------------------------------


def page_lines(raw: str) -> list[str]:
    """A page's text with the footer and the pleading line numbers removed, one entry per text line."""
    lines = raw.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    out = []
    for line in lines[:-1]:  # the last non-empty line is the footer
        m = MARGIN.match(line)
        text = (m.group(2) or "") if m else line
        if text.strip():
            out.append(text.strip())
    return out


def join(lines: list[str]) -> str:
    """Lines into one run of text; a line ending in letter-hyphen joins the next with no space."""
    text = ""
    for line in lines:
        if len(text) > 1 and text.endswith("-") and text[-2].isalpha():
            text = text[:-1] + line
        else:
            text = f"{text} {line}" if text else line
    return " ".join(text.split())


# -- reading a case folder -------------------------------------------------------------------------


def pages_of(case: Path, fid: str) -> list[tuple[str, str]]:
    """(kind, raw text) for pages 1..N; raises when a page is missing or given twice."""
    folder = case / "files" / fid / "pages"
    numbers = sorted({int(p.name.split(".")[0]) for p in folder.iterdir()})
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"{fid}: pages are not numbered 1..N: {numbers}")
    out = []
    for n in numbers:
        text, scan = folder / f"{n}.txt", folder / f"{n}.scan.txt"
        if text.exists() == scan.exists():
            raise ValueError(f"{fid}: page {n} must be exactly one of {n}.txt and {n}.scan.txt")
        out.append(("scan", scan.read_text()) if scan.exists() else ("text", text.read_text()))
    return out


def norm(name: str) -> str:
    return " ".join(name.casefold().split())


def case_problems(case: Path) -> list[str]:
    try:
        info = json.loads((case / "case.json").read_text())
        key = json.loads((case / "key.json").read_text())
        files = {d.name: pages_of(case, d.name) for d in sorted((case / "files").iterdir())}
        for d in (case / "files").iterdir():
            meta = json.loads((d / "meta.json").read_text())
            if set(meta) != {"name", "folder", "date"} or not re.fullmatch(r"\d{4}-\d\d-\d\d", meta["date"]):
                return [f"meta: {d.name} {meta}"]
    except (OSError, ValueError, KeyError) as exc:
        return [f"shape: {exc}"]
    out = _banned(case)
    out += _case_json(info)
    out += _outcome(key)
    out += _candidates(key, info, files)
    for owed in key["owed_sets"]:
        out += _owed_set(owed, files)
    out += _caption(key, info, files)
    return out


def _banned(case: Path) -> list[str]:
    out = []
    for path in sorted(case.rglob("*")):
        if path.is_file():
            found = BANNED.search(path.read_text())
            if found:
                out.append(f"banned: {path.relative_to(case)} says {found.group(0)!r}")
    return out


def _case_json(info: dict[str, Any]) -> list[str]:
    if set(info) != {"matter", "ask", "our_client", "parties"}:
        return [f"case: keys {sorted(info)}"]
    clients = [p["name"] for p in info["parties"] if p["client"]]
    return [] if clients == [info["our_client"]] else [f"case: our client {info['our_client']} vs {clients}"]


def _outcome(key: dict[str, Any]) -> list[str]:
    kind, code = key["outcome"]["kind"], key["outcome"].get("code")
    if kind not in OUTCOMES or code not in OUTCOMES[kind]:
        return [f"outcome: {kind}/{code}"]
    if code == "numbering_irregular" and not key["outcome"].get("proposed"):
        return ["outcome: numbering_irregular is a proposal and must say so"]
    owed = [c for c in key["candidates"] if c["owed"]]
    expected = {"read": len(owed) >= 1, "which_set": len(owed) >= 2, "served_missing": not owed}
    ok = expected.get(code or kind, True)
    out = [] if ok else [f"outcome: {kind}/{code} with {len(owed)} owed sets"]
    owed_files = {c["file"] for c in owed}
    for v in key.get("variants", []):
        if not set(v["answers"]) <= owed_files or v["outcome"]["kind"] not in OUTCOMES:
            out.append(f"variant: {v}")
    return out


def _owed_by_rule(c: dict[str, Any], client: str) -> bool | None:
    """Code's rule for which sets are owed (plan, step 1b)."""
    if c["set_type"] not in SET_TYPES:
        return None
    ours = norm(c["propounded_by"]) == norm(client)
    return not ours and norm(c["propounded_to"]) == norm(client) and not c["response_on_matter"]


def _candidates(key: dict[str, Any], info: dict[str, Any], files: dict[str, Any]) -> list[str]:
    out = []
    for c in key["candidates"]:
        if c["file"] not in files:
            out.append(f"candidate: {c['file']} is not on the matter")
        if c["set_type"] is not None and c["set_type"] not in SET_TYPES:
            out.append(f"candidate: {c['file']} type {c['set_type']}")
        if c["owed"] != _owed_by_rule(c, info["our_client"]):
            out.append(f"candidate: {c['file']} owed={c['owed']} disagrees with the rule")
        if c["owed"] is False and c["not_owed_because"] not in NOT_OWED:
            out.append(f"candidate: {c['file']} not owed without a reason")
    listed = {o["file"] for o in key["owed_sets"]}
    if not listed <= {c["file"] for c in key["candidates"] if c["owed"]}:
        out.append(f"owed: {sorted(listed)} are not all owed candidates")
    return out


def _owed_set(owed: dict[str, Any], files: dict[str, Any]) -> list[str]:
    pages = files.get(owed["file"])
    if pages is None:
        return [f"owed: {owed['file']} missing"]
    reqs = owed["requests"]
    out = [] if owed["request_count"] == len(reqs) else [f"owed: {owed['file']} count {owed['request_count']}"]
    for r in reqs:
        out += _request(owed, r, pages)
    if owed["set_type"] == "form_interrogatories":
        checked = {m for _, raw in pages for m in CHECKED_BOX.findall(raw)}
        if checked != {r["number"] for r in reqs}:
            out.append(f"form: checked {sorted(checked)} vs key {[r['number'] for r in reqs]}")
    else:
        out += _numbering(owed)
    return out


def _request(owed: dict[str, Any], r: dict[str, Any], pages: list[tuple[str, str]]) -> list[str]:
    where = f"{owed['file']} no. {r['number']}"
    p = r["page"]
    if not 1 <= p <= len(pages):
        return [f"request: {where} page {p} does not exist"]
    if (pages[p - 1][0] == "scan") != r["read_from_scan"]:
        return [f"request: {where} read_from_scan disagrees with page {p}"]
    if r["text"] is None:
        ok = owed["set_type"] == "form_interrogatories" and f"[X] {r['number']}" in pages[p - 1][1]
        return [] if ok else [f"request: {where} has no text and is not a checked form item on page {p}"]
    text = " ".join(r["text"].split())
    here = join([line for _, raw in pages[p - 1 :] for line in page_lines(raw)])
    later = join([line for _, raw in pages[p:] for line in page_lines(raw)])
    if text not in here or (p < len(pages) and text in later):
        return [f"request: {where} does not begin on page {p} once margins are stripped"]
    return []


def _numbering(owed: dict[str, Any]) -> list[str]:
    runs: dict[int, list[int]] = {}
    for r in owed["requests"]:
        runs.setdefault(r.get("run", 1), []).append(r["number"])
    declared = owed.get("runs") or [{"run": 1, "first": 1, "last": len(owed["requests"])}]
    if len(declared) != len(runs):
        return [f"numbering: {owed['file']} has {len(runs)} runs, key declares {len(declared)}"]
    out = []
    for d in declared:
        if runs.get(d["run"]) != list(range(d["first"], d["last"] + 1)):
            out.append(f"numbering: {owed['file']} run {d['run']} is {runs.get(d['run'])}")
    return out


def _caption(key: dict[str, Any], info: dict[str, Any], files: dict[str, Any]) -> list[str]:
    cap = key["caption"]
    if cap is None:
        return [] if key["outcome"]["kind"] != "read" else ["caption: a read names no caption"]
    kind, raw = files[cap["file"]][cap["page"] - 1]
    page = join(page_lines(raw))
    out = [] if kind == "text" else ["caption: taken from a scan"]
    for s in cap["court"] + [cap["case_number"]] + cap["plaintiffs"] + cap["defendants"]:
        if s not in page:
            out.append(f"caption: {s!r} is not on {cap['file']} page {cap['page']}")
    roles = {"plaintiff": cap["plaintiffs"], "defendant": cap["defendants"]}
    unmatched = {
        (p["role"], p["name"])
        for p in info["parties"]
        if p["role"] in roles and norm(p["name"]) not in {norm(n) for n in roles[p["role"]]}
    }
    listed = {(d["role"], d["record"]) for d in key["caption_differences"]}
    if listed != unmatched:
        out.append(f"caption: differences {sorted(listed)} vs unmatched record names {sorted(unmatched)}")
    for d in key["caption_differences"]:
        if d["court"] not in roles.get(d["role"], []):
            out.append(f"caption: difference names {d['court']!r}, not on the caption")
    return out


# -- tests -----------------------------------------------------------------------------------------

ALL_CASES = sorted(p for p in CASES.iterdir() if p.is_dir())


def test_the_set_holds_every_case_the_plan_asks_for() -> None:
    assert [p.name[:2] for p in ALL_CASES] == [f"{n:02d}" for n in range(1, 12)]


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda p: p.name)
def test_case_is_wellformed(case: Path) -> None:
    assert case_problems(case) == []


def test_margin_rule_on_a_made_up_page() -> None:
    raw = " 1  first line of the re-\n 2\n 3  quest text\nFOOTER - 1\n"
    nxt = " 1  rest\nFOOTER - 2\n"
    assert join(page_lines(raw) + page_lines(nxt)) == "first line of the request text rest"


def _copy(tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name
    shutil.copytree(CASES / name, dst)
    return dst


def _break_text_and_scan(case: Path) -> None:
    (case / "files" / "f02" / "pages" / "2.scan.txt").write_text("a careful reader's copy\nFOOTER - 2\n")


def _break_request_page(case: Path) -> None:
    key = json.loads((case / "key.json").read_text())
    key["owed_sets"][0]["requests"][0]["page"] += 1
    (case / "key.json").write_text(json.dumps(key))


def _break_request_text(case: Path) -> None:
    key = json.loads((case / "key.json").read_text())
    key["owed_sets"][0]["requests"][3]["text"] += " and every other thing."
    (case / "key.json").write_text(json.dumps(key))


def _break_banned(case: Path) -> None:
    path = case / "files" / "f02" / "pages" / "3.txt"
    path.write_text(path.read_text().replace("INCIDENT", "INCIDENT, see Smokeball", 1))


def _break_em_dash(case: Path) -> None:
    path = case / "files" / "f02" / "pages" / "3.txt"
    path.write_text(path.read_text().replace("INCIDENT", "INCIDENT \u2014", 1))


def _break_owed_rule(case: Path) -> None:
    key = json.loads((case / "key.json").read_text())
    key["candidates"][1]["owed"] = True
    (case / "key.json").write_text(json.dumps(key))


def _break_checked_items(case: Path) -> None:
    key = json.loads((case / "key.json").read_text())
    key["owed_sets"][0]["requests"].pop()
    key["owed_sets"][0]["request_count"] -= 1
    (case / "key.json").write_text(json.dumps(key))


FALSIFIERS = {
    "a page given as text and as a scan": ("01_special_interrogatories_22", _break_text_and_scan, "shape:"),
    "a request on the wrong page": ("01_special_interrogatories_22", _break_request_page, "request:"),
    "request text not as served": ("01_special_interrogatories_22", _break_request_text, "request:"),
    "a banned marker": ("01_special_interrogatories_22", _break_banned, "banned:"),
    "an em dash": ("01_special_interrogatories_22", _break_em_dash, "banned:"),
    "our own set marked owed": ("02_one_owed_among_three", _break_owed_rule, "candidate:"),
    "a checked form item left out": ("04_form_interrogatories_scan", _break_checked_items, "form:"),
}


@pytest.mark.parametrize("name", sorted(FALSIFIERS))
def test_checker_rejects_a_bad_case(name: str, tmp_path: Path) -> None:
    case_name, breaker, prefix = FALSIFIERS[name]
    case = _copy(tmp_path, case_name)
    assert case_problems(case) == []
    breaker(case)
    found = case_problems(case)
    assert any(p.startswith(prefix) for p in found), (name, found)
