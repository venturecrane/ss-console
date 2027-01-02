"""The store of paid page text in SMD's work digest.

Every kind of work reads a firm's pages through one store (wave 5,
``document_deliverables/matter_file/papers/store.py``): a page a model already read the same
way is served from it instead of paid for again. A store that is off, or one
that does not serve what it holds, looks exactly like a store working on new
files, and the cost shows up only as a bill. So each task that read a page
reports ``page_store`` on its final audit row
(``workspace_broker/page_store_meta.py``: ``{store, hits, misses, repeats}``,
counts only), and this module turns those rows into two digest lines per kind of work:

* ``page_store_off``: the kind's newest such task ran with the store OFF (the
  seat's page-store env var did not reach the child), so every page is paid
  for again.
* ``page_store_cold``: a task among the kind's last ``page_store_cold_tasks``
  (work-health.yaml, 3) that read pages paid again for a page the store
  already held read the same way (``repeats``: its page file was there and was
  not served, so a miss the store could have served). Hits alone prove nothing: most pages a kind reads are new
  (the litigation kind of work serves a repeat file whole before any page is asked
  for, the chronology seeds an update from the delivered task first), so a
  run of tasks with no hit is a healthy seat, and only a repeat miss is not.

Pure: rows, the contract and a clock in, items out.
"""

from __future__ import annotations

from datetime import datetime

from bin.lib.work_health import Config, Item, hhmm, item, meta, stamped, task_entry

ENDED = ("DELIVERED", "HELD", "FAILED")


def _runs(rows: list[dict]) -> dict[str, list[tuple[datetime, str, dict]]]:
    """{lane: [(when, task id, page_store)]}, oldest first, one per task (its last row)."""
    by_task: dict[tuple[str, str], tuple[datetime, str, dict]] = {}
    for ts, row in stamped(rows):
        entry = task_entry(row)
        if entry is None or entry[1] not in ENDED:
            continue
        md = meta(row)
        store, task_id = md.get("page_store"), md.get("task_id")
        if not isinstance(store, dict) or store.get("store") not in ("on", "off") or not isinstance(task_id, str):
            continue
        by_task[(entry[0], task_id)] = (ts, task_id, store)
    out: dict[str, list[tuple[datetime, str, dict]]] = {}
    for (work_kind, _task), run in sorted(by_task.items(), key=lambda kv: kv[1][0]):
        out.setdefault(work_kind, []).append(run)
    return out


def _count(store: dict, key: str) -> int:
    v = store.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def page_store_items(seat: str, rows: list[dict], cfg: Config, now: datetime) -> list[Item]:
    out: list[Item] = []
    for work_kind, runs in _runs(rows).items():
        label = cfg.work_kinds[work_kind].label if work_kind in cfg.work_kinds else work_kind
        ts, task_id, store = runs[-1]
        if store["store"] == "off":
            out.append(
                item(
                    seat,
                    "page_store_off",
                    f"{work_kind}:{task_id}:page_store_off",
                    ts,
                    f"The {label} task that ended {hhmm(ts)} read pages with the page store off, so every page "
                    "it read was paid for again.",
                    "Check that the seat's boot exported the page store's dir (seat-layout tasks_textcache) and that the kind's child got it "
                    "(seat-checks <kind>-page-store-dir-child-only; python -m tasks.textcache stats on the seat).",
                )
            )
            continue
        read = [r for r in runs if _count(r[2], "misses") or _count(r[2], "hits")]
        window = read[-cfg.page_store_cold_tasks :] if cfg.page_store_cold_tasks > 0 else []
        cold = [r for r in window if _count(r[2], "repeats")]
        if cold:
            ts, task_id, store = cold[-1]
            out.append(
                item(
                    seat,
                    "page_store_cold",
                    f"{work_kind}:{task_id}:page_store_cold",
                    ts,
                    f"The {label} task that ended {hhmm(ts)} paid again for {_count(store, 'repeats')} page(s) "
                    "the page store already held, read the same way.",
                    "Run python -m tasks.textcache stats on the seat: a repeat miss means a stored page was not "
                    "served (a page refused or unreadable in the store, or its writes went quiet).",
                )
            )
    return out


__all__ = ["page_store_items"]
