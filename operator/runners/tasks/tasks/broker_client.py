"""Moved to ``document_deliverables.seat.wire.broker_client``; this old name is the same module."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("document_deliverables.seat.wire.broker_client", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("document_deliverables.seat.wire.broker_client")
