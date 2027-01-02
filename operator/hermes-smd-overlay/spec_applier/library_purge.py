"""Moved to ``core.caretaker.firm_library_purge``; this old name is the same module."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.caretaker.firm_library_purge", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.caretaker.firm_library_purge")
