"""``_gateway_peer.py``, writing down what each turn knows about who sent its email.

One JSON line a turn in ``<home>/turns.jsonl``, read right after the inbound
plugin's own hook: the email its prompt names, the sender the turn is bound to,
and whether it is fenced and tainted. ``late`` in the config puts every turn's
clock hours after its dispatch, as a long queue would.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tests_e2e import _gateway_peer as peer

_plugin = peer._plugin


def _watched(overlay: str, name: str) -> Any:
    module = _plugin(overlay, name)
    if name == "inbound":
        hook = module.on_pre_llm_call

        def watched(**kwargs: Any) -> Any:
            from shared import inbound

            if CFG.get("late"):
                inbound.time = SimpleNamespace(monotonic=lambda: time.monotonic() + 10_000)
            try:
                out = hook(**kwargs)
            finally:
                inbound.time = time
            sid, said = kwargs["session_id"], str(kwargs["user_message"])
            origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid)
            turn = {
                "email": re.findall(r"Please handle (\S+)\.", said)[-1:],
                "sender": origin.sender_address if origin else None,
                "words": origin.reply_text if origin else None,
                "thread": origin.conversation_id if origin else None,
                "tainted": inbound.SESSION_TAINT.is_tainted(sid),
                "fenced": "Please handle " in ((out or {}).get("context") or ""),
            }
            with (Path(CFG["home"]) / "turns.jsonl").open("a") as fh:
                fh.write(json.dumps(turn) + "\n")
            return out

        module.on_pre_llm_call = watched
    return module


if __name__ == "__main__":
    CFG = json.loads(sys.argv[1])
    peer._plugin = _watched
    asyncio.run(peer.serve(CFG))
