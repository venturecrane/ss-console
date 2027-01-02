"""Moved to ``core.knowledge_base.knowledge_base``. The runner and the workspace ask a seat by this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.knowledge_base", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.knowledge_base")
