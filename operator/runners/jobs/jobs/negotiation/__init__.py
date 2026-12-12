"""The negotiation watch: keep each open matter's Negotiation Details tab current
from the offer letters and emails saved to it, and tell the firm about each new
offer.

One scheduled slot per weekday, queued by the broker (``negotiation_job_submit``)
and run by the work runner in the firm's workspace (``workspace_job``):

* ``plan_by_workspace`` names the documents saved to each open matter since the
  lane last looked (``arrivals``, lane ``negotiation``) and what the workspace's
  reads found in them; ``decide`` decides what is entered;
* ``enter_by_workspace`` enters the rows the firm approved through the
  connector's ``add_negotiation_rows`` with its read-back, moves each cursor, and
  turns each new OFFER into one notice: the broker makes it one email to the
  firm's authored scheduled recipient (``negotiation_lane.report``).

The seat runs no negotiation child of its own (removed 2026-12-12).

Product code: nothing here names a firm, a matter or a client.
"""
