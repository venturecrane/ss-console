"""The visit_once stage's paid calls (``stages/visit_once_calls.py``), with a
scripted client: no test touches the network. Every name, date and value here
is invented."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from jobs.medchron import config as config_mod, job as job_mod, prompts
from jobs.stages import visit_once_calls as V
from jobs.stages.base import StageRun
from jobs_testkit import FakeSeat


class Usage:
    def __init__(self, i: int = 1000, o: int = 200) -> None:
        self.input_tokens, self.output_tokens = i, o
        self.cache_read_input_tokens = self.cache_creation_input_tokens = 0


def _msg(text: str, stop: str = "end_turn") -> NS:
    return NS(content=[NS(type="text", text=text)], stop_reason=stop, usage=Usage())


class Stream:
    def __init__(self, msg: NS) -> None:
        self.msg = msg

    def __enter__(self) -> "Stream":
        return self

    def __exit__(self, *a: object) -> bool:
        return False

    def get_final_message(self) -> NS:
        return self.msg


class Scripted:
    """Replies in order from `replies` (a str, or (text, stop_reason))."""

    def __init__(self, replies: list) -> None:
        self.calls: list[dict] = []
        self.replies = list(replies)
        self.messages = NS(create=self._next, stream=lambda **p: Stream(self._next(**p)), batches=None)

    def _next(self, **params: object) -> NS:
        self.calls.append(params)
        r = self.replies.pop(0)
        return _msg(*r) if isinstance(r, tuple) else _msg(r)


class NoCall(Scripted):
    """A client any call to fails the test at once (``pytest.fail`` is no
    Exception, so the doorway's retries never catch it)."""

    def __init__(self) -> None:
        super().__init__([])
        self.messages = NS(create=self._fail, stream=self._fail, batches=None)

    def _fail(self, **params: object) -> NS:
        pytest.fail("a call was made")


def _sr(job_dir: Path, firm: Path, data_root: Path, client: Scripted) -> StageRun:
    job = job_mod.load(job_dir)
    return StageRun(
        job=job,
        cfg=config_mod.load(str(firm)),
        unit=job.units[0],
        slug_dir=data_root / "example-matter",
        decided={},
        log=lambda s: None,
        seat_factory=lambda: FakeSeat([], [], {}),
        client_factory=lambda: client,
    )


PIECE = [("E4p12", "Morphine 4 mg IV given at 0810."), ("E4p14", "Morphine 4 mg IV given at 0940.")]


def _facts_reply(pages=("E4p12", "E4p14")) -> str:
    return json.dumps(
        [
            {"t": "Morphine 4 mg IV given at 0810.", "pages": [pages[0]], "label": "medications", "date": "2026-03-05"},
            {"t": "Morphine 4 mg IV given at 0940.", "pages": [pages[1]], "label": "Medications", "date": ""},
        ]
    )


def test_facts_are_parsed_with_page_ids_label_and_date(job_dir, firm_config_path, data_root):
    client = Scripted([_facts_reply()])
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE)])
    f = got["p1"]
    assert [x.id for x in f] == ["p1.f0", "p1.f1"]
    assert f[0].pages == ["E4p12"] and f[0].date == "03/05/2026" and f[1].date == ""
    assert f[1].label == "medications"
    assert "[page E4p12]" in client.calls[0]["messages"][0]["content"]


def test_a_saved_answer_pays_nothing_on_a_resume_or_a_recurring_piece(job_dir, firm_config_path, data_root):
    client = Scripted([_facts_reply()])
    sr = _sr(job_dir, firm_config_path, data_root, client)
    V.facts(sr, [("p1", PIECE)])
    assert len(client.calls) == 1
    again = Scripted([])  # any call would pop from an empty list
    got = V.facts(_sr(job_dir, firm_config_path, data_root, again), [("p1", PIECE), ("p9", PIECE)])
    assert again.calls == []
    assert [x.id for x in got["p9"]] == ["p9.f0", "p9.f1"]  # the same pages under another piece id
    saved = list((data_root / "example-matter" / "runs" / "alpha" / V.DIR).glob("facts-*.json"))
    assert len(saved) == 1
    ledger = data_root / "example-matter" / "runs" / "alpha" / "usage-ledger.jsonl"
    assert [json.loads(r)["stage"] for r in ledger.read_text().splitlines()] == [V.STAGE]


def test_a_page_id_outside_the_piece_is_asked_again_then_dropped(job_dir, firm_config_path, data_root):
    bad = _facts_reply(("E4p12", "E9p1"))
    client = Scripted([bad, bad])
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE)])
    assert len(client.calls) == 2
    assert [x.pages for x in got["p1"]] == [["E4p12"]]  # the fact citing only a foreign page is gone
    good = Scripted([bad, _facts_reply()])
    shutil_dir = data_root / "example-matter" / "runs" / "alpha" / V.DIR
    for p in shutil_dir.glob("*.json"):
        p.unlink()
    got = V.facts(_sr(job_dir, firm_config_path, data_root, good), [("p1", PIECE)])
    assert len(got["p1"]) == 2


def test_a_request_that_failed_twice_is_a_saved_failure_never_asked_again(
    job_dir, firm_config_path, data_root
):  # finding 6
    client = Scripted(["not json", "still not json"])
    assert V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE[:1])]) == {}
    assert len(client.calls) == 2
    again = NoCall()
    got = V.facts(_sr(job_dir, firm_config_path, data_root, again), [("p1", PIECE[:1]), ("p2", PIECE[:1])])
    assert got == {} and again.calls == [], "a resume and a recurring piece reuse the failure at $0"


def test_a_resume_after_one_failed_reply_asks_only_the_second_attempt(job_dir, firm_config_path, data_root):
    sd = data_root / "example-matter" / "runs" / "alpha" / V.DIR
    first = Scripted(["not json"])
    first.replies = ["not json"]
    sr = _sr(job_dir, firm_config_path, data_root, first)
    orig = first._next

    def once(**p):  # the run stops after the first reply
        if first.calls:
            raise KeyboardInterrupt
        return orig(**p)

    first.messages = NS(create=once, stream=lambda **p: Stream(once(**p)), batches=None)
    with pytest.raises(KeyboardInterrupt):
        V.facts(sr, [("p1", PIECE[:1])])
    assert len(list(sd.glob("facts-*.json"))) == 1
    second = Scripted(["junk", "junk"])
    assert V.facts(_sr(job_dir, firm_config_path, data_root, second), [("p1", PIECE[:1])]) == {}
    assert len(second.calls) == 1, "the resume asked only the second attempt"
    third = NoCall()
    assert V.facts(_sr(job_dir, firm_config_path, data_root, third), [("p1", PIECE[:1])]) == {} and third.calls == []


def _one(pid: str, text: str) -> str:
    return json.dumps([{"t": text, "pages": [pid], "label": "medications", "date": ""}])


def test_a_cut_off_piece_is_retried_once_then_halved(job_dir, firm_config_path, data_root):
    client = Scripted(
        [('[{"t": "cut', "max_tokens"), ('[{"t": "cut', "max_tokens"),
         _one("E4p12", "Morphine 4 mg IV given at 0810."), _one("E4p14", "Morphine 4 mg IV given at 0940.")]
    )  # fmt: skip
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE)])
    assert [c["max_tokens"] for c in client.calls] == [V.MAX_TOKENS, V.RETRY_MAX_TOKENS, V.MAX_TOKENS, V.MAX_TOKENS]
    assert [(f.id, f.pages) for f in got["p1"]] == [("p1a.f0", ["E4p12"]), ("p1b.f0", ["E4p14"])]
    again = NoCall()
    assert V.facts(_sr(job_dir, firm_config_path, data_root, again), [("p1", PIECE)]) == got, "a resume pays nothing"


def test_a_single_page_that_fails_twice_leaves_its_piece_out(job_dir, firm_config_path, data_root):
    client = Scripted([('[{"t": "cut', "max_tokens"), "not json"])
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE[:1])])
    assert "p1" not in got and len(client.calls) == 2


def test_a_half_that_never_validates_leaves_the_whole_piece_out(job_dir, firm_config_path, data_root):
    client = Scripted(["junk", "junk", _one("E4p12", "Morphine 4 mg IV given at 0810."), "junk", "junk"])
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", PIECE)])
    assert "p1" not in got and len(client.calls) == 5


def _fact(i: int, text: str) -> V.Fact:
    return V.Fact(f"p1.f{i}", text, [f"E4p{i}"], "history", "")


def test_merge_maps_local_ids_back_and_must_cover_every_fact(job_dir, firm_config_path, data_root):
    fs = [
        _fact(0, "Neck pain since the fall."),
        _fact(1, "Reports neck pain since the fall."),
        _fact(2, "Denies headache."),
    ]
    partial = json.dumps([{"t": "Neck pain since the fall.", "from": ["1", "2"]}])
    full = json.dumps(
        [{"t": "Neck pain since the fall.", "from": ["1", "2"]}, {"t": "Denies headache.", "from": ["3"]}]
    )
    client = Scripted([partial, full])
    got = V.merge_label(_sr(job_dir, firm_config_path, data_root, client), "history", fs)
    assert got == [("Neck pain since the fall.", ["p1.f0", "p1.f1"]), ("Denies headache.", ["p1.f2"])]
    assert len(client.calls) == 2


def test_merge_halves_after_two_bad_replies_and_ends_unmerged(job_dir, firm_config_path, data_root):
    fs = [_fact(i, f"Finding {i}.") for i in range(4)]
    client = Scripted(["junk"] * 40)
    got = V.merge_label(_sr(job_dir, firm_config_path, data_root, client), "exam", fs)
    assert got == [(f.text, [f.id]) for f in fs]
    # two attempts at the whole, then two per half, then two per quarter (single facts are never sent)
    assert len(client.calls) == 2 + 2 * 2


def test_merge_never_combines_two_heavy_facts(job_dir, firm_config_path, data_root):
    fs = [_fact(0, "Morphine 4 mg IV at 0810."), _fact(1, "Morphine 4 mg IV at 0940.")]
    bad_merge = json.dumps([{"t": "Morphine 4 mg IV at 0810 and 0940.", "from": ["1", "2"]}])
    got = V.merge_label(_sr(job_dir, firm_config_path, data_root, Scripted([bad_merge])), "medications", fs)
    assert got == [("Morphine 4 mg IV at 0810.", ["p1.f0"]), ("Morphine 4 mg IV at 0940.", ["p1.f1"])]


def test_merge_chunks_a_long_label_and_reduces(job_dir, firm_config_path, data_root, monkeypatch):
    monkeypatch.setattr(V, "CHUNK_CHARS", 70)
    fs = [_fact(i, f"Statement number {i} of the visit.") for i in range(4)]  # 33 chars each: two chunks of two

    def reply(params: dict) -> str:
        items = json.loads(params["messages"][0]["content"].split("\n\n", 1)[1])
        return json.dumps([{"t": f"Merged {len(items)}.", "from": [x["id"] for x in items]}])

    client = Scripted([])
    client._next = lambda **p: (client.calls.append(p), _msg(reply(p)))[1]
    client.messages = NS(create=client._next, stream=lambda **p: Stream(client._next(**p)), batches=None)
    got = V.merge_label(_sr(job_dir, firm_config_path, data_root, client), "history", fs)
    assert len(client.calls) == 3  # two chunks, then one reduce of their two sentences
    assert len(got) == 1 and got[0][1] == [f.id for f in fs]


def test_repair_returns_the_heading_and_empty_on_failure(job_dir, firm_config_path, data_root):
    sents = [("Blood pressure recorded.", ["p1.f0"])]
    missing = [("P3", "Blood pressure 142/88 recorded by RN Example.", ["142/88"])]
    ok = json.dumps([{"t": "Blood pressure 142/88 recorded by RN Example.", "from": ["s1", "m1"]}])
    client = Scripted([ok])
    got = V.repair(_sr(job_dir, firm_config_path, data_root, client), "Vitals", sents, missing)
    assert got == [("Blood pressure 142/88 recorded by RN Example.", ["p1.f0", "P3"])]
    assert '"missing"' in client.calls[0]["messages"][0]["content"]
    lost_m = json.dumps([{"t": "Blood pressure recorded.", "from": ["s1"]}])  # leaves m1 out
    got = V.repair(_sr(job_dir, firm_config_path, data_root, Scripted([lost_m, lost_m])), "Vitals 2", sents, missing)
    assert got == []


def test_repair_never_combines_two_heavy_items(job_dir, firm_config_path, data_root):  # finding 5
    sents = [("Morphine 4 mg IV at 0810.", ["p1.f0"])]
    missing = [("P3", "Morphine 4 mg IV at 0940.", ["0940"])]
    joined = json.dumps([{"t": "Morphine 4 mg IV at 0810 and 0940.", "from": ["s1", "m1"]}])
    got = V.repair(_sr(job_dir, firm_config_path, data_root, Scripted([joined])), "Medications", sents, missing)
    assert got == [("Morphine 4 mg IV at 0810.", ["p1.f0"]), ("Morphine 4 mg IV at 0940.", ["P3"])]


def test_reader_fails_on_any_id_that_is_not_a_paragraph_id(job_dir, firm_config_path, data_root):  # finding 4
    paras = [("P1", "Vitals recorded by RN Example."), ("P2", "Denies chest pain.")]
    ok = json.dumps({"missing": [{"id": "P1", "fact": "recorded by RN Example"}, "[P2]"]})
    got = V.reader(_sr(job_dir, firm_config_path, data_root, Scripted([ok])), paras, "Vitals recorded.")
    assert got == ["P1", "P2"], "surrounding brackets are stripped when that yields an id"
    for bad in ("P7", "the vitals line", "[P9]"):
        reply = json.dumps({"missing": [{"id": "P1", "fact": "x"}, bad]})
        client = Scripted([reply, reply])
        assert V.reader(_sr(job_dir, firm_config_path, data_root, client), paras, f"Vitals {bad}.") is None, bad
    unplaced = json.dumps({"missing": [{"id": "P9", "fact": "who recorded the vitals"}]})
    client = Scripted([unplaced, unplaced])
    assert V.reader(_sr(job_dir, firm_config_path, data_root, client), paras, "Vitals.") is None
    assert len(client.calls) == 2
    empty = json.dumps({"missing": []})
    assert V.reader(_sr(job_dir, firm_config_path, data_root, Scripted([empty])), paras, "All of it.") == []


def test_page_texts_read_cited_pages_through_the_exhibit_map(job_dir, firm_config_path, data_root):
    sd = data_root / "example-matter"
    (sd / "text").mkdir()
    (sd / "units").mkdir()
    (sd / "runs" / "alpha").mkdir(parents=True)
    (sd / "text" / "f1.txt").write_text("[p.1]\nFirst page.\n[p.2]\nSecond page.\n")
    (sd / "units" / "alpha.json").write_text(json.dumps([{"id": "f1", "name": "clinic note", "ext": ".pdf"}]))
    (sd / "runs" / "alpha" / "exhibit_map.json").write_text(json.dumps({"clinic note.pdf": 4}))
    sr = _sr(job_dir, firm_config_path, data_root, Scripted([]))
    got = V.page_texts(sr, [(4, 2), ("4", "1"), (4, 9), (5, 1)])
    assert got == {(4, 2): "Second page.", (4, 1): "First page."}


def test_usd_spent_reads_only_this_stage(job_dir, firm_config_path, data_root, pricing_path):
    from jobs.paid.session import load_pricing

    client = Scripted([_facts_reply()])
    sr = _sr(job_dir, firm_config_path, data_root, client)
    assert V.usd_spent(sr, load_pricing(pricing_path)) == 0
    V.facts(sr, [("p1", PIECE)])
    ledger = data_root / "example-matter" / "runs" / "alpha" / "usage-ledger.jsonl"
    with ledger.open("a") as fh:
        fh.write(json.dumps({"stage": "merge", "model": json.loads(ledger.read_text())["model"], "in": 10**6}) + "\n")
    spent = V.usd_spent(sr, load_pricing(pricing_path))
    assert spent > 0
    one = load_pricing(pricing_path).price_row(json.loads(ledger.read_text().splitlines()[0]))
    assert spent == pytest.approx(one)


@pytest.mark.parametrize("form", ["include", "omit"])
def test_the_facts_prompt_honours_the_admin_pages_form(job_dir, firm_config_path, data_root, form):
    sr = _sr(job_dir, firm_config_path, data_root, Scripted([]))
    text = prompts.load("visit-facts-system", sr.cfg, admin_pages=form)
    assert (prompts.admin_paragraph() in text) is (form == "omit")
    assert prompts.DEPTH_TOKEN not in text


def test_a_long_piece_is_split_before_it_is_asked(job_dir, firm_config_path, data_root):
    long = [("E4p1", "A" * 5000), ("E4p2", "B" * 5000), ("E4p3", "C" * 100)]
    client = Scripted([_one("E4p1", "Fact one."), _one("E4p2", "Fact two."), _one("E4p3", "Fact three.")])
    got = V.facts(_sr(job_dir, firm_config_path, data_root, client), [("p1", long)])
    assert [f.id for f in got["p1"]] == ["p1aa.f0", "p1ab.f0", "p1b.f0"] and len(client.calls) == 3
    assert all(len(c["messages"][0]["content"]) <= V.PIECE_CHARS + 100 for c in client.calls)


def test_a_saved_answer_for_a_long_piece_is_used_not_split(job_dir, firm_config_path, data_root, monkeypatch):
    monkeypatch.setattr(V, "PIECE_CHARS", 10**9)
    first = V.facts(_sr(job_dir, firm_config_path, data_root, Scripted([_facts_reply()])), [("p1", PIECE)])
    monkeypatch.setattr(V, "PIECE_CHARS", 10)
    again = NoCall()
    assert V.facts(_sr(job_dir, firm_config_path, data_root, again), [("p1", PIECE)]) == first
