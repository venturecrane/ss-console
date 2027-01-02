"""Moved to ``core.knowledge_base.preference_purge``. ``verbs.py`` and the runbook command say this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.preference_purge", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.preference_purge")
