"""Which rollout is a seat's latest: the real SQL, run against the real table.

2026-12-10: ap-staging finished a deploy of a release (done, self-test 100/100)
while a second run of the same release found the seat leased by that deploy,
recorded waiting_idle and ended at once. The second row STARTED later, so the
start-ordered read called the twin "not done" and ashton-price was refused twice
(ADR 0107's twin gate). The latest rollout is the one that ENDED last.
FALSIFIER: order by started_at alone and the first test fails.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from bin.lib.fleet.d1 import FleetStore

RELEASE = "img-202601010000-0a1b2c3d"


class SqliteD1:
    def __init__(self) -> None:
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        # The columns of migration 0129's fleet_rollouts that the reads touch.
        self.con.execute(
            "CREATE TABLE fleet_rollouts (rollout_id TEXT PRIMARY KEY, release_id TEXT NOT NULL, "
            "customer_slug TEXT NOT NULL, ring INTEGER, state TEXT, detail TEXT, started_at TEXT, finished_at TEXT)"
        )

    def query(self, sql: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.con.execute(sql).fetchall()]

    def add(self, rid: str, seat: str, state: str, started: str, finished: str | None, release: str = RELEASE) -> None:
        self.con.execute(
            "INSERT INTO fleet_rollouts (rollout_id, release_id, customer_slug, ring, state, started_at, finished_at) "
            "VALUES (?, ?, ?, 0, ?, ?, ?)",
            (rid, release, seat, state, started, finished),
        )


def _store(rows: list[tuple[str, str, str, str, str | None]]) -> FleetStore:
    d1 = SqliteD1()
    for row in rows:
        d1.add(*row)
    return FleetStore(d1)  # type: ignore[arg-type]


def test_a_lease_wait_recorded_during_a_deploy_does_not_hide_its_done() -> None:
    store = _store([
        ("ro-1", "twin", "done", "2026-01-01T10:01:31Z", "2026-01-01T10:06:00Z"),
        ("ro-2", "twin", "waiting_idle", "2026-01-01T10:02:46Z", "2026-01-01T10:02:47Z"),
        ("ro-3", "twin", "done", "2026-01-01T10:11:41Z", "2026-01-01T10:19:07Z"),
        ("ro-4", "twin", "waiting_idle", "2026-01-01T10:17:51Z", "2026-01-01T10:17:52Z"),
    ])  # fmt: skip
    assert store.release_done_seats(RELEASE) == {"twin"}
    assert store.release_latest(RELEASE)["twin"]["state"] == "done"
    assert store.last_rollouts()["twin"]["state"] == "done"


def test_a_redeploy_still_running_after_a_done_is_not_done() -> None:
    store = _store([
        ("ro-1", "twin", "done", "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z"),
        ("ro-2", "twin", "deploying", "2026-01-01T10:20:00Z", None),
    ])  # fmt: skip
    assert store.release_done_seats(RELEASE) == set()
    assert store.release_latest(RELEASE)["twin"]["state"] == "deploying"


def test_a_crashed_run_that_never_ended_does_not_hide_a_later_done() -> None:
    store = _store([
        ("ro-1", "twin", "pending", "2026-01-01T09:00:00Z", None),
        ("ro-2", "twin", "done", "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z"),
    ])  # fmt: skip
    assert store.release_done_seats(RELEASE) == {"twin"}


def test_a_failure_that_ended_after_a_done_is_the_seats_state() -> None:
    store = _store([
        ("ro-1", "seat-a", "done", "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z"),
        ("ro-2", "seat-a", "rolled_back", "2026-01-01T11:00:00Z", "2026-01-01T11:09:00Z"),
        ("ro-3", "seat-b", "done", "2026-01-01T10:00:00Z", "2026-01-01T10:04:00Z"),
    ])  # fmt: skip
    assert store.release_done_seats(RELEASE) == {"seat-b"}
    assert store.release_latest(RELEASE)["seat-a"]["state"] == "rolled_back"


def test_another_releases_rows_never_count() -> None:
    d1 = SqliteD1()
    d1.add("ro-1", "twin", "done", "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z")
    d1.add(
        "ro-2", "twin", "failed", "2026-01-01T12:00:00Z", "2026-01-01T12:01:00Z", release="img-202601010100-9f8e7d6c"
    )
    store = FleetStore(d1)  # type: ignore[arg-type]
    assert store.release_done_seats(RELEASE) == {"twin"}
    assert store.last_rollouts()["twin"]["state"] == "failed"


def test_the_images_a_seat_was_on_are_all_of_them_with_when_each_was_first_seen() -> None:
    """A rollout that ended before its deploy put nothing on the seat, another seat's says nothing of this one, and
    the image a rollout found there counts too: a provision may have put it on. MUTATION: any LIMIT fails it."""
    d1 = SqliteD1()
    d1.con.execute("ALTER TABLE fleet_rollouts ADD COLUMN from_image TEXT")
    d1.con.execute("ALTER TABLE fleet_rollouts ADD COLUMN to_image TEXT")
    rows: list[tuple[str, str, str, str | None, str | None]] = [
        ("ro-1", "mine", "2026-01-01", "a", "b"),
        ("ro-2", "mine", "2026-01-02", "b", "c"),
        ("ro-3", "mine", "2026-01-03", None, "never"),
        ("ro-4", "other", "2026-01-04", "a", "theirs"),
        ("ro-5", "mine", "2026-01-05", "c", None),
        *((f"ro-x{n}", "mine", f"2026-02-{n:02}", "c", f"x{n}") for n in range(1, 26)),
    ]
    for rid, seat, at, was, put in rows:
        d1.add(rid, seat, "done", at, None)
        d1.con.execute("UPDATE fleet_rollouts SET from_image = ?, to_image = ? WHERE rollout_id = ?", (was, put, rid))
    assert FleetStore(d1).images_put_on("mine") == {  # type: ignore[arg-type]
        "a": "2026-01-01",
        "b": "2026-01-01",
        "c": "2026-01-02",
        **{f"x{n}": f"2026-02-{n:02}" for n in range(1, 26)},
    }
