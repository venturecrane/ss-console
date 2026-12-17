"""Evidence extract, images and index: the model proposes, code caches,
checks page images, and builds the index the drafter sees. The model is
scripted throughout; no test makes a paid call.

Synthetic record only (``evidence_testkit``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from evidence_testkit import CHECKER, ScriptedDoorway

from jobs.drafting.evidence import extract


@pytest.fixture(autouse=True)
def _gate_checker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


def _data(tmp_path: Path, docs: dict[str, str], machine: list[str] | None = None) -> Path:
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    rows = []
    for i, (name, text) in enumerate(docs.items()):
        p = data / "text" / f"d{i}.txt"
        p.write_text(text, encoding="utf-8")
        rows.append({"id": f"d{i}", "name": name, "text_path": str(p)})
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    if machine:
        (data / "transcribed.json").write_text(json.dumps(machine), encoding="utf-8")
    return data


def _pages(n: int) -> str:
    return "".join(
        f"[p.{p}]\nPage {p} of the synthetic chart. The knee was swollen on visit {p}.\n" for p in range(1, n + 1)
    )


def test_the_corpus_loads_page_by_page_with_machine_pages_marked(tmp_path):
    data = _data(
        tmp_path,
        {"a.pdf": "[p.1]\nNative.\n[p.2] (machine transcription)\nRead from the image.\n", "b.txt": "No markers here."},
    )
    c = extract.load_corpus(data)
    assert c["a.pdf"].pages == {1: "Native.", 2: "Read from the image."} and c["a.pdf"].machine == {2}
    assert c["b.txt"].pages == {1: "No markers here."}


def test_windows_are_ten_pages_of_one_document(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(23), "b.pdf": _pages(3)})
    ws = extract.windows(extract.load_corpus(data), "m")
    assert [(w.name, w.pages[0], w.pages[-1]) for w in ws] == [
        ("a.pdf", 1, 10),
        ("a.pdf", 11, 20),
        ("a.pdf", 21, 23),
        ("b.pdf", 1, 3),
    ]


ANSWER = json.dumps(
    [{"page": 2, "kind": "fact", "excerpt": "The knee was swollen on visit 2.", "claim": "Swollen knee"}]
)


def test_each_window_is_read_once_and_a_resume_pays_for_nothing(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(12)})
    door = ScriptedDoorway(ANSWER, "[]")
    got = extract.extract(data, door, "claude-sonnet-5", log=lambda _m: None, workers=1)
    assert len(door.calls) == 2 and {c["stage"] for c in door.calls} == {"evidence_extract"}
    assert got[0].file == "a.pdf" and got[0].claim == "Swollen knee"  # the window's file filled in
    again = ScriptedDoorway()
    assert extract.extract(data, again, "claude-sonnet-5", log=lambda _m: None) == got and again.calls == []


def test_a_changed_page_is_read_again(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(3)})
    extract.extract(data, ScriptedDoorway(ANSWER), "m", log=lambda _m: None)
    (data / "text" / "d0.txt").write_text(_pages(3).replace("visit 3", "visit three"), encoding="utf-8")
    door = ScriptedDoorway(ANSWER)
    extract.extract(data, door, "m", log=lambda _m: None)
    assert len(door.calls) == 1


def test_a_non_json_answer_gets_one_retry_then_fails_and_caches_nothing(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(2)})
    door = ScriptedDoorway("Here are the facts I found.", f"Sure:\n{ANSWER}")
    assert extract.extract(data, door, "m", log=lambda _m: None)[0].claim == "Swollen knee"
    assert door.calls[1]["messages"][-1]["content"].startswith("Your answer was not a JSON array")
    data2 = _data(tmp_path / "x", {"a.pdf": _pages(2)})
    with pytest.raises(extract.ExtractError):
        extract.extract(data2, ScriptedDoorway("no", "still no"), "m", log=lambda _m: None)
    assert (
        not list((data2 / "evidence" / "extract").glob("*.json")) if (data2 / "evidence" / "extract").exists() else True
    )


def test_an_answer_at_the_ceiling_is_read_again_in_halves(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(4)})
    door = ScriptedDoorway(('[{"page": 1', "max_tokens"), ANSWER, "[]")
    got = extract.extract(data, door, "m", log=lambda _m: None, workers=1)
    assert len(door.calls) == 3 and len(got) == 1
    one = _data(tmp_path / "y", {"a.pdf": _pages(1)})
    with pytest.raises(extract.ExtractError):
        extract.extract(one, ScriptedDoorway(("[", "max_tokens")), "m", log=lambda _m: None)


# ---- images ----------------------------------------------------------------------------


# ---- index -----------------------------------------------------------------------------


def test_the_estimate_counts_windows_pages_and_input_before_anything_is_paid(tmp_path):
    data = _data(tmp_path, {"a.pdf": _pages(23), "b.pdf": _pages(3)})
    est = extract.estimate(extract.load_corpus(data), "m")
    assert est["windows"] == 4 and est["pages"] == 26 and est["input_chars"] > 26 * 40
