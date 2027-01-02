"""The seat's matter record and the firm's privilege wall, read from the firm's workspace for a prepared matter.

One read-only seat op, mixed into RealSeat (seat_calls.py) and asked again on a dropped connection like every
read: ``matter_record`` ``{matter_id}``. It runs as root in the tasks venv on the seat, from the daemon's
environment (``ENV`` in the script: the names the seat's own demand work reads), and answers:

- ``record``: the matter record as every kind reads it (tasks/demand/facts.py ``read``: the matter number, the
  clients' names and email addresses, the insurer, the date of loss, the responsible attorney, defense counsel,
  and the claim number where the record carries one), each field null when the record does not give it;
- ``privilege``: the firm's own authored privilege settings (``demand-firm.yaml`` ``privilege``: its email
  domains and the consumer mailbox domains), or null when they were not read;
- ``privilege_error``: why they were not read: ``missing`` when the seat holds no such file, else the error's name;
  null when they were. SMD is told of either (prepare_matter.py), since every saved email is walled until it is mended.

The prepared matter (prepare_matter.py) walls every saved email with these, by records_contract.wall
``wall_reason``, the demand kind's rule. A seat that cannot answer (an image before this op) walls every saved
email: fail closed. Never a write; nothing of the matter's files is read here.
"""

from __future__ import annotations

from typing import Any

from document_deliverables.seat.calls.seat_errors import SeatUnreachable

#: The op below only reads the seat.
MATTER_RECORD_READS = frozenset({"matter_record"})
#: The record's fields, as facts.read names them (``claim_number`` where the record carries one).
FIELDS = ("matter_number", "client_name", "client_names", "client_emails", "insurer", "date_of_loss",
          "claim_number", "responsible_attorney", "defense_counsel")  # fmt: skip

#: ``privilege_error`` when the seat holds no settings file.
MISSING = "missing"

RECORD_SCRIPT = """
import json, os, sys
from tasks import daemon, demand_work_kind, hand_delivery, hand_notify, seat_config
from tasks.demand import facts, firm as firm_mod
from tasks.seat import open_seat
ENV = (daemon.SOCKET_ENV, seat_config.SLUG_VAR, daemon.RUN_DIR_ENV, demand_work_kind.QUEUE_ENV,
       demand_work_kind.INPUTS_ENV, *hand_notify.ENV_NAMES)
matter_id = sys.argv[1]
fields = sys.argv[2].split(",")
os.environ.update(hand_delivery.daemon_env([n for n in ENV if not os.environ.get(n)]))
got = facts.read(open_seat(seat_config.slug(on_missing="empty")), matter_id)
record = {k: got.get(k) for k in fields}
privilege, privilege_error = None, "missing"
try:
    if (firm_mod.resolve_dir(None) / firm_mod.CONFIG_NAME).is_file():
        firm = firm_mod.load(None)
        privilege = {"firm_domains": list(firm.firm_domains), "consumer_domains": list(firm.consumer_domains)}
        privilege_error = None
except Exception as exc:
    privilege_error = type(exc).__name__
try:
    from smokeball_connector.layout_tools import authored_timezone
    timezone = authored_timezone() or None
except Exception:
    timezone = None
print("@@SEAT@@" + json.dumps({"ok": True, "record": record, "privilege": privilege,
                               "privilege_error": privilege_error, "timezone": timezone,
                               "errors": [str(e) for e in got.get("errors") or []]}))
"""


class MatterRecordOps:
    """The prepared matter's seat read; mixed into RealSeat, which supplies ``_root``, ``_payload`` and ``layout``."""

    layout: dict[str, str]

    def op_matter_record(self, matter_id: str) -> dict[str, Any]:
        argv = [self.layout["TASKS_PYTHON"], "-I", "-c", RECORD_SCRIPT, str(matter_id), ",".join(FIELDS)]
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no matter record from the seat")
        return got


__all__ = ["FIELDS", "MISSING", "MATTER_RECORD_READS", "MatterRecordOps", "RECORD_SCRIPT"]
