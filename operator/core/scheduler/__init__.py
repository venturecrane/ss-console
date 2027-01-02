"""The Scheduler: starts the routines on time.

Hermes' own cron is the clock: at the hour a routine names, it opens the turn. What is here decides what that clock
holds (``start``, from the client's settings, at every boot), which routine a turn belongs to (``running``), where its
answer goes (``delivery``), and whether the clock is working (``health``).

Nothing here asks about a pause. A paused Operator keeps its routines; one that comes due may open a turn, and the
check before every act refuses whatever that turn tries (``core.enforcer``). ``off_switch`` is the other thing: SMD
taking every routine off the clock in an incident, until SMD puts them back.
"""
