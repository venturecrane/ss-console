"""Root firm-inputs applier: a firm's kind configuration adopted live from R2.

WHAT IT IS FOR. Each kind of work reads its firm's configuration (the demand,
drafting and litigation inputs, and the chronology kind's
``medchron-firm.yaml``) from ``/var/lib/smd-config``. Before this applier the
only way a published change reached a seat was a boot (the entrypoint
fragments fetch once), so every correction to a firm's kind configuration cost
a restart or a reprovision. This loop polls the vault and adopts a published
change on a running seat within a poll interval, validated before it is used.

THE SHAPE (shared with the boot fragments in operator/templates). Each kind's
live path is a SYMLINK to a versioned copy named for the first 8 hex of its
marker object's ETag: ``/var/lib/smd-config/litigation -> litigation.v1a2b3c4d/`` and
``/var/lib/smd-config/medchron-firm.yaml -> medchron-firm.v1a2b3c4d.yaml``. A
change is staged whole into a new version, validated by the runner's own
validator from the tasks bundle venv (``python -m tasks.<kind>.firm <dir>``,
``tasks.medchron.config.load`` for the chronology), owned root:tasks 0750/0640,
its broker copy refreshed, and only then committed by an atomic rename of the
symlink. A runner task resolves the symlink once (``os.path.realpath`` in the
kind's ``resolve_dir``), so a task already running keeps the version it started
on; the newest three versions are kept on disk.

WHAT IT NEVER DOES.

* It never swaps in a copy the validator refused. A refused version is removed,
  the live symlink stays where it was, the kind's verdict reads ``rejected``
  in ``/run/smd-firm-inputs/state.json`` (world-readable: the hermes-run
  heartbeat ships it) with the validator's first line root-only beside it in
  ``<kind>.rejected``, and that ETag is not retried until the vault's ETag
  changes again.
* It never touches a kind of work this seat does not author. The authored set is the
  boot's ``SMD_AUTHORED_KINDS`` (entrypoint-work-kinds.sh). A kind of work newly authored in
  customer.yaml still needs a boot, which builds the kind's dirs and threads.
* It never removes a kind's inputs because the vault no longer holds them; a
  removal reaches the seat at its next boot.
"""
