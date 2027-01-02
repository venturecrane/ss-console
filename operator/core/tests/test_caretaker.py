"""The Caretaker's one fetch, its one check, its loop, and its two acts.

What each installer does with a fault is held case by case in the overlay's
``test_caretaker_fetch_matrix.py``. Here is the piece they all stand on.
"""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Any

import pytest
from core.caretaker import caretaker, disk, fetch, loop


class NoSuchKey(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}


class Vault:
    def __init__(self, body: Any = None, error: Exception | None = None, pages: list[Any] | None = None) -> None:
        self.body, self.error, self.pages = body, error, pages or []
        self.tokens: list[str | None] = []

    def get_object(self, Bucket: str, Key: str) -> dict:
        if self.error:
            raise self.error
        return {"Body": self.body}

    head_object = get_object

    def list_objects_v2(self, Bucket: str, Prefix: str, ContinuationToken: str | None = None) -> dict:
        self.tokens.append(ContinuationToken)
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


class Counting(io.BytesIO):
    asked = 0

    def read(self, size: int | None = -1) -> bytes:
        self.asked = size or 0
        return super().read(size)


class Dropping(io.BytesIO):
    def read(self, size: int | None = -1) -> bytes:
        got = super().read(4)
        if not got:
            raise RuntimeError("connection dropped")
        return got


def test_missing_and_unreachable_are_told_apart() -> None:
    for call in (fetch.head_etag, lambda *a: fetch.get(*a, cap=9)):
        with pytest.raises(fetch.Missing):
            call(Vault(error=NoSuchKey()), "b", "k")
        with pytest.raises(fetch.Fault) as caught:
            call(Vault(error=ConnectionError("down")), "b", "k")
        assert not isinstance(caught.value, fetch.Missing)


def test_a_caller_gets_its_own_error_classes() -> None:
    with pytest.raises(LookupError):
        fetch.get(Vault(error=NoSuchKey()), "b", "k", cap=None, fault=OSError, missing=LookupError)
    with pytest.raises(OSError):
        fetch.get(Vault(error=ValueError()), "b", "k", cap=None, fault=OSError, missing=LookupError)


def test_the_cap_refuses_and_never_reads_past_it() -> None:
    body = Counting(b"x" * 100)
    with pytest.raises(fetch.Refused):
        fetch.get(Vault(body), "b", "k", cap=10)
    assert body.asked == 11
    assert fetch.get(Vault(io.BytesIO(b"x" * 10)), "b", "k", cap=10) == b"x" * 10
    assert fetch.get(Vault(io.BytesIO(b"x" * 100)), "b", "k", cap=None) == b"x" * 100


def test_half_a_list_is_a_fault_and_every_page_is_read() -> None:
    first = {"Contents": [{"Key": "a", "ETag": "1"}], "IsTruncated": True, "NextContinuationToken": "t"}
    with pytest.raises(fetch.Fault):
        fetch.listing(Vault(pages=[first, ConnectionError()]), "b", "p")
    vault = Vault(pages=[first, {"Contents": [{"Key": "z", "ETag": "2"}]}])
    assert [x.key for x in fetch.listing(vault, "b", "p")] == ["a", "z"]
    assert vault.tokens == [None, "t"]


def test_the_check_names_the_first_thing_wrong_in_its_order() -> None:
    ed25519 = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    key = ed25519.Ed25519PrivateKey.generate()
    data, sha = b"bytes", fetch.sha256(b"bytes")
    good = (key.public_key(), base64.b64encode(key.sign(data)).decode())
    bad = (key.public_key(), base64.b64encode(key.sign(b"other")).decode())
    assert fetch.problem(data, sha256_hex=sha, size=5, signature=good) is None
    assert fetch.problem(data, sha256_hex="0" * 64, size=4, signature=bad) == "size"
    assert fetch.problem(data, sha256_hex="0" * 64, size=5, signature=bad) == "digest"
    assert fetch.problem(data, sha256_hex=sha, size=5, signature=bad) == "signature"
    assert fetch.problem(data, sha256_hex=sha, signature=(key.public_key(), "not base64")) == "signature"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", "../up"),
        ("version", ""),
        ("manifest_key", "elsewhere/v1.json"),
        ("manifest_key", "fleet/x/../y.json"),
        ("manifest_key", "fleet/x/objects/v1.json"),
        ("manifest_sha256", "A" * 64),
        ("manifest_sha256", None),
    ],
)
def test_a_pointer_names_only_a_manifest_under_its_own_prefix(field: str, value: Any) -> None:
    import json

    doc: dict[str, Any] = {"version": "v1", "manifest_key": "fleet/x/v1.json", "manifest_sha256": "a" * 64}

    def parse(d: dict[str, Any]) -> fetch.Pointer:
        return fetch.parse_pointer(json.dumps(d).encode(), under="fleet/x/", not_under="fleet/x/objects/", what="p")

    assert parse(doc) == ("v1", "fleet/x/v1.json", "a" * 64)
    with pytest.raises(fetch.Refused):
        parse({**doc, field: value})


def test_a_streamed_file_is_proven_to_the_last_byte(tmp_path: Path) -> None:
    data = b"0123456789"
    sha = fetch.sha256(data)

    def pull(name: str, body: Any, **over: Any) -> None:
        fetch.stream(Vault(body), "b", "k", tmp_path / name, **{"sha256_hex": sha, "size": 10, **over})

    pull("good", io.BytesIO(data))
    assert (tmp_path / "good").read_bytes() == data
    with pytest.raises(fetch.Fault):
        pull("dropped", Dropping(data))
    for name, body, over in (
        ("short", data[:9], {}),
        ("long", data + b"!", {}),
        ("changed", b"0123456780", {}),
        ("promised less", data, {"size": 9}),
    ):
        with pytest.raises(fetch.Refused):
            pull(name, io.BytesIO(body), **over)
    with pytest.raises(OSError):
        pull("good", io.BytesIO(data))  # never written over


def test_only_a_whole_version_becomes_current_and_current_is_never_pruned(tmp_path: Path) -> None:
    for version in ("v1", "v2", "v3"):
        (tmp_path / version).mkdir()
    (tmp_path / ".staging-x").mkdir()
    for version in ("v1", "v3"):
        (tmp_path / version / disk.VERSION_FILE).write_text(version + "\n")
    disk.commit(tmp_path, "v1")
    with pytest.raises(fetch.Fault):
        disk.commit(tmp_path, "v2")
    assert disk.current_version(tmp_path) == "v1"
    assert sorted(disk.prune(tmp_path, {"v3"})) == [".staging-x", "v2"]
    assert disk.current_version(tmp_path) == "v1"


def test_a_failed_write_leaves_the_file_that_was_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"old")

    def full(*_a: Any, **_k: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", full)
    with pytest.raises(OSError):
        disk.replace_file(target, b"new", mode=0o644, own=lambda _p: None)
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["f"]


def test_one_bad_pass_never_ends_the_loop() -> None:
    passes: list[int] = []

    def tick() -> None:
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError("bad pass")

    loop.run_forever(tick, seconds=0, stop=lambda: len(passes) >= 3, log=logging.getLogger("t"), who="t")
    assert len(passes) == 3


def test_apply_makes_one_pass_of_the_kind_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    class One:
        def run_once(self) -> str:
            return "applied"

    monkeypatch.setitem(caretaker.KINDS, "skills", One)
    assert caretaker.apply("skills") == "applied"
    with pytest.raises(KeyError):
        caretaker.apply("no such kind")


def test_the_tasks_bundle_is_never_looked_for_on_a_timer() -> None:
    assert set(caretaker.KINDS) - set(caretaker.POLLED) == {"tasks_bundle"}


def test_report_starts_the_beat(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.caretaker import heartbeat

    started: list[Any] = []

    class Beat:
        def __init__(self, path: Any) -> None:
            self.path = path

        def start(self) -> None:
            started.append(self.path)

    monkeypatch.setattr(heartbeat, "emitter_from_env", Beat)
    where = lambda: Path("record.db")  # noqa: E731 - identity is what is checked
    assert isinstance(caretaker.report(where), Beat)
    assert started == [where]
