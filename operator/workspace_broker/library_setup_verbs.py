"""Moved to ``core.knowledge_base.library_setup_verbs``. ``verbs.py`` says this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.library_setup_verbs", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.library_setup_verbs")
