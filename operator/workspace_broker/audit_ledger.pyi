# What a type checker reads in place of the pointer beside this file.
from typing import Any

from core.recorder.ledger import *

def __getattr__(name: str) -> Any: ...
