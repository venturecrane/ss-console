"""The runner itself. Imports only the standard library, ``workrunner.ports`` and itself.

Two exceptions, by design, each a composition edge rather than runner logic:
``core/child.py`` is the plug-in side of the step process and imports
``workrunner.api``, the surface a plug-in sees; ``core/cli.py`` is where the
command line wires ports, and in piece 1 the only ports are the stand-ins.
"""
