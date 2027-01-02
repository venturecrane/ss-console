"""Moved to ``document_deliverables.matter_file.papers.store``; this old name is the same module."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("document_deliverables.matter_file.papers.store", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("document_deliverables.matter_file.papers.store")
