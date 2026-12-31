"""The runner itself. Imports only the standard library, ``document_deliverables.runs.ports`` and itself.

Two exceptions, by design, each a composition edge rather than runner logic:
``core/child.py`` is the plug-in side of the step process and imports
``document_deliverables.runs.api``, the surface a plug-in sees; ``core/cli.py`` is where the
command line wires ports, and in piece 1 the only ports are the stand-ins.
"""
