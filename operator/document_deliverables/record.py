"""The old name of ``coordinator/record.py``, which the hourly check on SMD's own machine runs
(bin/work-health.py), from a tree that may be older or newer than this one."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("document_deliverables.coordinator.record", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("document_deliverables.coordinator.record")
