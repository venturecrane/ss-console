"""Moved to ``core.knowledge_base.rule_said``. The Document Deliverables System's Broker code says this name."""

if __name__ == "__main__":
    import runpy

    runpy.run_module("core.knowledge_base.rule_said", run_name="__main__")
else:
    import importlib
    import sys

    sys.modules[__name__] = importlib.import_module("core.knowledge_base.rule_said")
