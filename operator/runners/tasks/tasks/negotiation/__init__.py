"""The negotiation watch: keep each open matter's Negotiation Details tab current from the offer letters and
emails saved to it, and tell the firm about each new offer.

One scheduled run per weekday slot, read in the firm's workspace and entered here on the seat:

* ``scan``, ``select``, ``look``, ``view``: the offer papers saved to each open matter since the last run (named for
  an offer, or an email that a look the run before said moves money) and the other new emails to look at, with each matter's earlier papers and its tabs as they stand (``plan_by_workspace``, read only);
* the readers (packs/law_ca/negotiation), each working alone, return every matter's finished list of events;
* ``enter_record``, ``votes``, ``quotes``: each entry held to the papers' own words, amounts and dates, and
  counted: an event is agreed when enough readers give it identically (``votes.READERS``, ``votes.VOTES``);
* ``enter_plan``, ``enter_outcomes``, ``enter_apply``: an agreed new event becomes one row and, when it is the
  other side's, one email to the firm (``notice``); anything else is told to a person (``enter_by_workspace``).

Product code: nothing here names a firm, a matter or a client.
"""
