# What a type checker reads in place of the pointer beside this file.
from typing import Any

from document_deliverables.seat.wire.broker_client import *

def __getattr__(name: str) -> Any: ...
