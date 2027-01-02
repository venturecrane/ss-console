# What a type checker reads in place of the pointer beside this file.
from typing import Any

from document_deliverables.seat.wire.seat import *

def __getattr__(name: str) -> Any: ...
