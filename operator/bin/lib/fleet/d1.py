"""D1 over wrangler: the fleet tables (migration 0129) and fleet_status.

Same access path provision-customer.sh step 6d uses: ``npx wrangler d1 execute
ss-console-db --remote --json --command <sql>``, run from the repo root (the
binding lives in wrangler.toml). There are no bound parameters on this path, so
every statement is built from values that passed an ``ids`` validator or went
through ``ids.sql_str``. A wrangler failure is a :class:`ToolingError`, never an
empty result: "could not look" must not read as "nothing there".
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Iterable

from . import ids, signals
from .runner import Result, Runner, ToolingError, require_ok

DB = "ss-console-db"
LEASE_NAME = "rollout"
# What wrangler prints when its request never got an answer: nothing is known about the statement, so one
# that ends the same however often it runs is asked again after each of these waits (seconds).
NO_ANSWER = "fetch failed"
ASK_AGAIN_AFTER = (3.0, 10.0, 30.0)
LEASE_TTL = "+2 hours"
NOW_SQL = "strftime('%Y-%m-%dT%H:%M:%SZ','now')"

ROLLOUT_STATES = frozenset(
    {
        "pending",
        "waiting_idle",
        "deploying",
        "smoking",
        "done",
        "rolled_back",
        "failed",
        "halted",
        "skipped_held",
        "tooling_error",
    }
)

# A seat's latest rollout is the one that ENDED last, or one still running that
# started after every other ended. Ordering by start alone let a run that found
# the seat leased by another deploy of the same release (it records waiting_idle
# and ends at once) mask that deploy's later "done": 2026-12-10, ap-staging was
# on the release with a 100/100 self-test and ashton-price was refused twice
# because its twin read "not done". A row that never ended (a crashed run) ranks
# by its start, so it cannot hide every later rollout.
LATEST_ORDER = "COALESCE(finished_at, started_at) DESC, started_at DESC, rollout_id DESC"


def latest_rollouts_sql(select: str, where: str) -> str:
    """``select`` over each seat's latest rollout among the rows ``where`` keeps."""
    return (
        f"{select} FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_slug "  # noqa: S608 - callers pass constants and ids.sql_str literals
        f"ORDER BY {LATEST_ORDER}) AS latest_rank FROM fleet_rollouts {where}) WHERE latest_rank = 1"
    )


def repeatable(sql: str) -> bool:
    """Whether running ``sql`` twice leaves what running it once does: every statement here but a plain insert."""
    return not sql.lstrip().upper().startswith("INSERT") or "ON CONFLICT" in sql.upper()


class D1:
    """Run SQL against the console database and return result rows."""

    def __init__(self, runner: Runner, repo_root: str, sleep: Callable[[float], None] = time.sleep) -> None:
        self.runner = runner
        self.repo_root = repo_root
        self.sleep = sleep

    def _ask(self, sql: str) -> Result:
        return self.runner.run(
            ["npx", "--quiet", "wrangler", "d1", "execute", DB, "--remote", "--json", "--command", sql],
            timeout=120,
            cwd=self.repo_root,
        )

    def query(self, sql: str) -> list[dict[str, Any]]:
        # Bookkeeping, never cancellable: a cancelled worker must still delete or
        # shorten its lease row (signals.unwinding), and no D1 call changes a seat.
        with signals.unwinding():
            res = self._ask(sql)
            for wait in ASK_AGAIN_AFTER if repeatable(sql) else ():
                if res.ok or NO_ANSWER not in res.stdout + res.stderr:
                    break
                self.sleep(wait)
                res = self._ask(sql)
        require_ok(res, "wrangler d1 execute")
        try:
            payload = json.loads(res.stdout)
        except json.JSONDecodeError as exc:
            raise ToolingError(f"wrangler returned non-JSON output: {res.stdout[:200]!r}") from exc
        rows: list[dict[str, Any]] = []
        for block in payload if isinstance(payload, list) else [payload]:
            if isinstance(block, dict) and block.get("success") is False:
                raise ToolingError(f"D1 statement failed: {block.get('error') or block}")
            rows.extend(r for r in (block.get("results") or []) if isinstance(r, dict))
        return rows


def first_seen(rows: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Each image these rollouts (oldest first) name, with the start of the first that names it."""
    seen: dict[str, str] = {}
    for row in rows:
        for image in (row.get("from_image"), row.get("to_image")):
            if image:
                seen.setdefault(str(image), str(row.get("started_at") or ""))
    return seen


class FleetStore:
    """The fleet's records. One method per question the CLI asks."""

    def __init__(self, d1: D1) -> None:
        self.d1 = d1

    # -- releases ---------------------------------------------------------
    def insert_release(self, rec: dict[str, Any]) -> None:
        cols = (
            "release_id", "kind", "image_ref", "image_digest", "skills_version", "ss_console_sha",
            "overlay_ref", "volume_forward_compatible", "declared_secrets", "notes",
            "artifact_name", "artifact_version", "merged_at", "volume_epoch",
        )  # fmt: skip
        ints = {"volume_forward_compatible": 1, "volume_epoch": None}
        ids.release_id(rec["release_id"])
        values = [ids.sql_int(rec.get(c, ints[c])) if c in ints else ids.sql_str(rec.get(c)) for c in cols]
        self.d1.query(
            f"INSERT INTO fleet_releases ({', '.join(cols)}, created_at) VALUES ({', '.join(values)}, {NOW_SQL})"  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        )

    def release(self, release_id: str) -> dict[str, Any] | None:
        rows = self.d1.query(
            f"SELECT * FROM fleet_releases WHERE release_id = {ids.sql_str(ids.release_id(release_id))}"  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        )
        return rows[0] if rows else None

    def skills_release(self, version: str) -> dict[str, Any] | None:
        rows = self.d1.query(
            "SELECT * FROM fleet_releases WHERE kind = 'skills' AND skills_version = "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"{ids.sql_str(ids.skills_version(version))} ORDER BY created_at DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def bundle_release(self, name: str, version: str) -> dict[str, Any] | None:
        rows = self.d1.query(
            "SELECT * FROM fleet_releases WHERE kind = 'bundle' AND artifact_name = "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"{ids.sql_str(ids.bundle_name(name))} AND artifact_version = {ids.sql_str(ids.bundle_version(version))} "
            "ORDER BY created_at DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def release_for_sha(self, kind: str, sha: str) -> dict[str, Any] | None:
        """The newest release of ``kind`` built from commit ``sha``."""
        if kind not in ("image", "skills", "bundle"):
            raise ValueError(kind)
        if not ids.SHA_RE.match(sha):
            raise ValueError(f"not a commit sha: {sha!r}")
        rows = self.d1.query(
            f"SELECT * FROM fleet_releases WHERE kind = '{kind}' AND ss_console_sha = {ids.sql_str(sha)} "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            "ORDER BY created_at DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def release_for_image(self, image_ref: str) -> dict[str, Any] | None:
        """The image release a seat's reported FLY_IMAGE_REF names (by digest or by ref)."""
        digest = ids.digest_in_ref(image_ref)
        if digest:
            where = f"image_digest = {ids.sql_str(digest)}"
        else:
            where = f"image_ref = {ids.sql_str(image_ref.split('@', 1)[0])}"
        rows = self.d1.query(
            f"SELECT * FROM fleet_releases WHERE kind = 'image' AND {where} ORDER BY created_at DESC LIMIT 1"  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        )
        return rows[0] if rows else None

    def latest_completed(self, kind: str) -> dict[str, Any] | None:
        if kind not in ("image", "skills", "bundle"):
            raise ValueError(kind)
        rows = self.d1.query(
            f"SELECT * FROM fleet_releases WHERE kind = '{kind}' AND completed_last_ring_at IS NOT NULL "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            "ORDER BY completed_last_ring_at DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def recent_releases(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.d1.query(f"SELECT * FROM fleet_releases ORDER BY created_at DESC LIMIT {ids.sql_int(limit)}")  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants

    def mark_completed(self, release_id: str) -> None:
        self.d1.query(
            f"UPDATE fleet_releases SET completed_last_ring_at = {NOW_SQL} WHERE release_id = {ids.sql_str(ids.release_id(release_id))}"  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        )

    # -- holds --------------------------------------------------------------
    def holds(self) -> dict[str, dict[str, Any]]:
        return {r["customer_slug"]: r for r in self.d1.query("SELECT * FROM fleet_holds")}

    def hold(self, seat: str, reason: str, held_by: str) -> None:
        self.d1.query(
            "INSERT INTO fleet_holds (customer_slug, reason, held_by, held_at) VALUES "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"({ids.sql_str(ids.slug(seat))}, {ids.sql_str(reason)}, {ids.sql_str(held_by)}, {NOW_SQL}) "
            "ON CONFLICT(customer_slug) DO UPDATE SET reason = excluded.reason, held_by = excluded.held_by, held_at = excluded.held_at"
        )

    def unhold(self, seat: str) -> None:
        self.d1.query(f"DELETE FROM fleet_holds WHERE customer_slug = {ids.sql_str(ids.slug(seat))}")  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants

    # -- status ---------------------------------------------------------------
    def fleet_status(self) -> dict[str, dict[str, Any]]:
        return {r["customer_slug"]: r for r in self.d1.query("SELECT * FROM fleet_status")}

    def seat_status(self, seat: str) -> dict[str, Any] | None:
        rows = self.d1.query(f"SELECT * FROM fleet_status WHERE customer_slug = {ids.sql_str(ids.slug(seat))}")  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        return rows[0] if rows else None

    def last_rollouts(self) -> dict[str, dict[str, Any]]:
        rows = self.d1.query(latest_rollouts_sql("SELECT *", ""))
        return {r["customer_slug"]: r for r in rows}

    # -- rollouts -------------------------------------------------------------
    def images_put_on(self, seat: str) -> dict[str, str]:
        """Every image a rollout found on the seat or put on it, whether or not it stayed, with when it first did. A
        rollout that names no from-image ended before its deploy."""
        rows = self.d1.query(
            "SELECT from_image, to_image, started_at FROM fleet_rollouts "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"WHERE from_image IS NOT NULL AND customer_slug = {ids.sql_str(ids.slug(seat))} ORDER BY started_at"
        )
        return first_seen(rows)

    def start_rollout(self, rec: dict[str, Any]) -> None:
        self.d1.query(
            "INSERT INTO fleet_rollouts (rollout_id, release_id, customer_slug, ring, state, to_image, "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            "from_skills_version, to_skills_version, started_at) VALUES ("
            f"{ids.sql_str(rec['rollout_id'])}, {ids.sql_str(ids.release_id(rec['release_id']))}, "
            f"{ids.sql_str(ids.slug(rec['customer_slug']))}, {ids.sql_int(rec['ring'])}, 'pending', "
            f"{ids.sql_str(rec.get('to_image'))}, {ids.sql_str(rec.get('from_skills_version'))}, "
            f"{ids.sql_str(rec.get('to_skills_version'))}, {NOW_SQL})"
        )

    def update_rollout(self, rollout_id: str, state: str, **fields: Any) -> None:
        if state not in ROLLOUT_STATES:
            raise ValueError(f"unknown rollout state {state!r}")
        allowed = {"from_image", "from_toml", "snapshot_id", "smoke_class", "detail", "from_skills_version"}
        sets = [f"state = {ids.sql_str(state)}"]
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(f"not a rollout column: {key}")
            sets.append(f"{key} = {ids.sql_str(value)}")
        if state in ("done", "rolled_back", "failed", "halted", "skipped_held", "tooling_error", "waiting_idle"):
            sets.append(f"finished_at = {NOW_SQL}")
        self.d1.query(f"UPDATE fleet_rollouts SET {', '.join(sets)} WHERE rollout_id = {ids.sql_str(rollout_id)}")  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants

    def release_done_seats(self, release_id: str) -> set[str]:
        """Seats whose latest rollout OF THIS RELEASE ended done.

        Completion is read from these records, not from one run's outcome: a
        release fixed seat by seat (``--only``) completes the moment its last
        seat is done, and a seat left waiting_idle or held keeps it incomplete.
        """
        rid = ids.sql_str(ids.release_id(release_id))
        rows = self.d1.query(latest_rollouts_sql("SELECT customer_slug, state", f"WHERE release_id = {rid}"))
        return {r["customer_slug"] for r in rows if r.get("state") == "done"}

    def release_latest(self, release_id: str) -> dict[str, dict[str, Any]]:
        """Each seat's latest rollout OF THIS RELEASE: {slug: {state, finished_at, detail}}.

        What a tick resumes from: a seat whose latest is ``done`` is not touched
        again, a halting state stops the release until a human acts, and the
        newest ``finished_at`` of a ring's done seats starts its bake.
        """
        rid = ids.sql_str(ids.release_id(release_id))
        rows = self.d1.query(
            latest_rollouts_sql("SELECT customer_slug, state, finished_at, detail", f"WHERE release_id = {rid}")
        )
        return {
            r["customer_slug"]: {
                "state": r.get("state"),
                "finished_at": r.get("finished_at"),
                "detail": r.get("detail"),
            }
            for r in rows
        }

    def open_alerts(self, seats: list[str], conditions: tuple[str, ...]) -> list[dict[str, Any]]:
        """Open fleet_alert_state rows for ``conditions`` on ``seats`` (the bake's second half)."""
        if not seats:
            return []
        who = ", ".join(ids.sql_str(ids.slug(s)) for s in seats)
        what = ", ".join(ids.sql_str(c) for c in conditions)
        return self.d1.query(
            "SELECT customer_slug, condition, opened_at FROM fleet_alert_state WHERE status = 'open' "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"AND customer_slug IN ({who}) AND condition IN ({what})"
        )

    # -- lease ------------------------------------------------------------------
    # One table, two scopes. LEASE_NAME is the fleet lease a full rollout holds
    # while it walks the rings; seat_lease_name(slug) is held for the length of
    # one seat's deploy (a rollout's, or a reprovision's). Same conditional
    # insert, same TTL and takeover of an expired holder.
    def acquire_lease(self, holder: str, release_id: str, name: str = LEASE_NAME) -> dict[str, Any] | None:
        """Take a lease if free or expired. Returns the current row (ours or theirs)."""
        self.d1.query(
            "INSERT INTO fleet_lease (lease_name, holder, release_id, acquired_at, expires_at) VALUES "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"({ids.sql_str(name)}, {ids.sql_str(holder)}, {ids.sql_str(release_id)}, {NOW_SQL}, "
            f"strftime('%Y-%m-%dT%H:%M:%SZ','now','{LEASE_TTL}')) "
            "ON CONFLICT(lease_name) DO UPDATE SET holder = excluded.holder, release_id = excluded.release_id, "
            "acquired_at = excluded.acquired_at, expires_at = excluded.expires_at "
            f"WHERE fleet_lease.expires_at < {NOW_SQL} OR fleet_lease.holder = excluded.holder"
        )
        return self.lease(name)

    def lease(self, name: str = LEASE_NAME) -> dict[str, Any] | None:
        rows = self.d1.query(f"SELECT * FROM fleet_lease WHERE lease_name = {ids.sql_str(name)}")  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        return rows[0] if rows else None

    def renew_lease(self, holder: str, name: str = LEASE_NAME) -> bool:
        self.d1.query(
            f"UPDATE fleet_lease SET expires_at = strftime('%Y-%m-%dT%H:%M:%SZ','now','{LEASE_TTL}') "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"WHERE lease_name = {ids.sql_str(name)} AND holder = {ids.sql_str(holder)}"
        )
        row = self.lease(name)
        return bool(row and row.get("holder") == holder)

    def shorten_lease(self, holder: str, name: str, seconds: float, release_id: str) -> None:
        """Keep our row, expiring within ``seconds``, its release_id saying why (a cancel mid-step).

        Never lengthens it, and never touches a row another holder has.
        """
        until = f"strftime('%Y-%m-%dT%H:%M:%SZ','now','+{int(seconds)} seconds')"
        self.d1.query(
            f"UPDATE fleet_lease SET release_id = {ids.sql_str(release_id)}, expires_at = MIN(expires_at, {until}) "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"WHERE lease_name = {ids.sql_str(name)} AND holder = {ids.sql_str(holder)}"
        )

    def release_lease(self, holder: str, name: str = LEASE_NAME) -> None:
        self.d1.query(
            f"DELETE FROM fleet_lease WHERE lease_name = {ids.sql_str(name)} AND holder = {ids.sql_str(holder)}"  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
        )


def seat_lease_name(seat: str) -> str:
    """The lease one seat's deploy holds (a rollout's or a reprovision's)."""
    return f"seat:{ids.slug(seat)}"


def renew_seat_lease(store: Any, holder: str | None, seat: str, log: Any) -> None:
    """Renew one seat's lease (LEASE_TTL) for a step that can run past it.

    Best effort, as the status rows are: a lost or unrenewable lease is
    logged, and the step finishes what it began on the seat. None: nothing
    to renew (a test, or a dry run).
    """
    if holder is None:
        return
    try:
        kept = store.renew_lease(holder, seat_lease_name(seat))
    except ToolingError as exc:
        log(f"{seat}: could not renew the seat lease ({exc}); carrying on")
        return
    if not kept:
        log(f"{seat}: the seat lease is no longer ours; finishing what this step began on the seat")


def decode_json_list(text: str | None) -> list[str]:
    if not text:
        return []
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [str(v) for v in value] if isinstance(value, list) else []
