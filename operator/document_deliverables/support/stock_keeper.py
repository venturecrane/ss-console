"""Kept: SMD's hourly check, on a machine of its own, asks each workspace for it by this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("document_deliverables.library.keeper.stock_keeper", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("document_deliverables.library.keeper.stock_keeper")
