"""SMD Operator: control-plane Python helpers.

What runs inside a customer's seat is the overlay
(``operator/hermes-smd-overlay/``). This package is what SMD's own tools and
the safety invariants use outside it:

* ``audit_log.py``: the audit_log writer decommission (``bin/lib/decommission.py``)
  and the evidence packet write their rows through, and the quiet-wake writer a
  routine's ``pre_run.py`` uses.
* ``evidence/``: the evidence-packet generator (``bin/lib/evidence.py``).
* ``cost_telemetry/anthropic_pricing.json``: the price list the task runner
  prices each run from.
* ``seat_config.py``: the one customer.yaml reader, the source every process's
  copy is stamped from. ``work_kinds.py``: the generated names of the kinds of work.

Nothing is exported from the package itself: import the module you need.
"""

__version__ = "0.1.0"
