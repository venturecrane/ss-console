"""Moved to ``core.knowledge_base.rule_record``. The runbook command says this name, on a seat of any release."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.rule_record", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.rule_record")
