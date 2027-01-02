"""Moved to ``core.knowledge_base.spec_manifest``. The initiation plugin and the decisions answer key say this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.spec_manifest", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.spec_manifest")
