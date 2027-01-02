"""The boot's name for ``core.caretaker.skills``.

``-m skills_applier`` and ``-m skills_applier.sync`` are what the boot and the supervisor run.
"""

import core.caretaker.skills  # noqa: F401 - the boot imports this name to ask whether the image has it
