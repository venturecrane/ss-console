"""Moved to ``core.gatekeeper.sender_enrollment``; this old name is the same module."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.gatekeeper.sender_enrollment", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.gatekeeper.sender_enrollment")
