"""One Reasoner over the two readers: each ask to its own, each handle back to the reader that gave it."""

from __future__ import annotations

from pathlib import Path

import pytest

from control.ports import Answered, Ask, Limit
from control.reasoners.route import Route


class Reader:
    def __init__(self, name: str) -> None:
        self.name = name
        self.asked: list[str] = []

    def start(self, ask: Ask) -> str:
        self.asked.append(ask.ask_id)
        return f"/{self.name}/a:b/{ask.ask_id}"

    def result(self, handle: str) -> Answered | None:
        assert handle.startswith(f"/{self.name}/a:b/")
        return Answered(handle.rpartition("/")[2], "answered", [{"by": self.name}], 0.0)


def _ask(name: str, material: list | Path) -> Ask:
    return Ask("a step", name, [], material, "a form/1", Limit(1, 1, 1), "first")


def test_each_ask_goes_to_its_own_reader_and_any_process_finds_the_answer(tmp_path: Path) -> None:
    folders, carried = Reader("folders"), Reader("carried")
    route = Route(folders, carried)
    handles = [route.start(_ask("one", tmp_path)), route.start(_ask("two", []))]
    assert (folders.asked, carried.asked) == (["one"], ["two"])
    later = Route(Reader("folders"), Reader("carried"))
    got = [later.result(h) for h in handles]
    assert [(g.ask_id, g.answers[0]["by"]) for g in got if g] == [("one", "folders"), ("two", "carried")]


@pytest.mark.parametrize("handle", ["", "/folders/one", "other:/folders/one"])
def test_a_handle_never_given_is_refused(handle: str) -> None:
    with pytest.raises(ValueError):
        Route(Reader("folders"), Reader("carried")).result(handle)
