"""Moved to ``core.gatekeeper.gate_trigger_throttle``; this old name is the same module."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.gatekeeper.gate_trigger_throttle", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.gatekeeper.gate_trigger_throttle")
