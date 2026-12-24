"""The reasoning rows' callables, under the names control/checklist.toml runs them by."""

from __future__ import annotations

from control.items.reasoning_facts import facts as facts
from control.items.reasoning_facts import same_facts as same_facts
from control.items.reasoning_papers import attachment_statements as attachment_statements
from control.items.reasoning_papers import sections as sections
from control.items.reasoning_request import reply_asks_nothing as reply_asks_nothing
from control.items.reasoning_request import reply_states_not_verified as reply_states_not_verified
from control.items.reasoning_request import request_done as request_done
