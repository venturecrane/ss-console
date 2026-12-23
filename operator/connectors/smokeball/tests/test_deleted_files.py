"""A file the firm deleted is never read as one on the matter (ss#2155).

Smokeball's deletion is soft: ``/documents/files`` still lists the row with
``isDeleted: true``. The same row of three is served to every reader of that
listing: one live file, one deleted, and one that does not say.
"""

from __future__ import annotations

from typing import Any

from smokeball_connector import draft_sources, library, matter_files, records_orders
from smokeball_connector import server as srv
from smokeball_connector.listing import live_files

MATTER = "11111111-1111-4111-8111-111111111111"
ROWS = [
    {"id": "live", "name": "Authorization", "fileExtension": ".pdf", "isDeleted": False},
    {"id": "gone", "name": "Authorization old", "fileExtension": ".pdf", "isDeleted": True},
    {"id": "silent", "name": "Letter", "fileExtension": ".pdf"},
]
KEPT = ["live", "silent"]


class Client:
    """Serves ``rows`` a page at a time, as the vendor does."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def get(self, path: str, **params: Any) -> Any:
        if path.endswith("/documents/files"):
            off, limit = params["Offset"], params["Limit"]
            return {"value": [dict(r) for r in self.rows[off : off + limit]]}
        return {"value": []}


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [r["id"] for r in rows]


def test_every_reader_of_the_listing_leaves_the_deleted_file_out(monkeypatch) -> None:
    client = Client(ROWS)
    assert ids(library.list_matter_files(client, MATTER)) == KEPT
    assert ids(matter_files._all_files(client, MATTER)[0]) == KEPT
    assert ids(records_orders._matter_files(client, MATTER)) == KEPT

    read: list[str] = []
    monkeypatch.setattr(
        draft_sources, "_read_one", lambda c, m, entry, name: (read.append(entry["id"]), (draft_sources.SKIP, ""))[1]
    )
    draft_sources.collect(client, MATTER)
    assert read == KEPT


def test_the_tool_counts_what_it_left_out(monkeypatch) -> None:
    monkeypatch.setattr(srv, "_get_client", lambda: Client(ROWS))
    resp = srv.get_files_on_matter(MATTER)
    assert ids(resp["value"]) == KEPT
    assert resp["deletedFilesExcluded"] == 1
    assert resp["listingComplete"] is True


def test_a_full_page_stays_unproven_after_a_deleted_row_is_dropped(monkeypatch) -> None:
    """Three rows at a limit of three may be a cut listing. Dropping one must not
    make it look like a short, complete page."""
    monkeypatch.setattr(srv, "_get_client", lambda: Client(ROWS))
    assert srv.get_files_on_matter(MATTER, limit=3)["listingComplete"] is False


def test_paging_goes_on_past_a_full_page_holding_a_deleted_file() -> None:
    rows = [{"id": f"f{n}", "name": f"f{n}", "isDeleted": n == 7} for n in range(501)]
    got = ids(library.list_matter_files(Client(rows), MATTER))
    assert "f7" not in got and "f500" in got and len(got) == 500


def test_only_an_explicit_true_drops_a_row() -> None:
    odd = [{"id": "a", "isDeleted": None}, {"id": "b", "isDeleted": "true"}, {"id": "c", "isDeleted": True}]
    assert ids(live_files(odd)) == ["a", "b"]


class TasksClient:
    def get(self, path: str, **params: Any) -> Any:
        if path != "/tasks":
            return {}
        return {
            "value": [
                {"id": "live", "subject": "Serve responses", "isDeleted": False},
                {"id": "gone", "subject": "Serve responses", "isDeleted": True},
                {"id": "silent", "subject": "Call the court"},
            ]
        }


def test_a_task_the_firm_deleted_is_not_listed_as_open_work(monkeypatch) -> None:
    """The task is the firm's deadline item, and a deleted one read back as live is a deadline that is not there."""
    monkeypatch.setattr(srv, "_get_client", TasksClient)
    for resp in (srv.list_tasks(), srv.list_tasks(include_probe_artifacts=True)):
        assert ids(resp["value"]) == KEPT
        assert resp["deletedTasksExcluded"] == 1
