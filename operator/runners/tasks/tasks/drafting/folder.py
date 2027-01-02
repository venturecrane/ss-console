"""The folder a drafting task's documents are filed in, and each class's title: one home for both.

The drafting kind of work (``run.py``, ``finish.py``) and the workspace's seat driver
(operator/document_deliverables/coordinator/seat_task.py) both name a delivery's folder from
here, so a document filed by either is found where the firm expects it. It
imports nothing, so the seat driver can read it without the rest of the kind of work.
"""

from __future__ import annotations

import time

TITLES = {
    "mediation_brief": "Mediation Brief",
    "discovery_set": "Discovery Set",
    "discovery_response": "Discovery Responses",
    "memo": "Memo",
    "depo_outline": "Deposition Outline",
    "pleadings_chart": "Pleadings Chart",
    "osc_response": "Response to OSC",
}


def date_stamp(t: time.struct_time) -> str:
    """The task's date as its documents and folder carry it: mm-dd-yy."""
    return time.strftime("%m-%d-%y", t)


def folder_name(title: str, stamp: str, task_id: str) -> str:
    """The folder's name: the title, the date stamp, then (Operator <the task id's last six>)."""
    return f"{title} {stamp} (Operator {task_id[-6:]})"
