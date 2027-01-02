#!/usr/bin/env bash
# entrypoint-work-kind-proofs.sh: the kind-proof gate's boot-time files, SOURCED by
# entrypoint.sh after the kind entrypoints (same shell, as root, before the
# broker and the tasks daemon launch). It reads TASKS_DATA_DIR,
# CUSTOMER_SLUG, the R2_* env and SMD_LAYOUT_HERMES_PYTHON from the
# entrypoint; the adopter reads the R2 env the way the root config applier does
# (core.caretaker.settings_loop), so the boot fetch and the live poll use one client.
# shellcheck shell=bash
# shellcheck disable=SC2154 # CUSTOMER_SLUG and TASKS_DATA_DIR are set by entrypoint.sh, which sources this file
# The seat's folder layout (operator/templates/_seat-layout.generated.sh, COPY'd
# beside this file): SMD_LAYOUT_HERMES_PYTHON below. Sourced here as well as by
# entrypoint.sh, so this file reads it on every path that reaches it.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/_seat-layout.generated.sh"

# The kinds of task proven on this seat (runners/tasks/tasks/work_kind_proof.py):
# the AUTHORED seed from vaults/<slug>/kind-proofs.yaml, which the merge-time
# publisher (scripts/ci-publish-customer-configs.sh) and the provisioner write
# from operator/customers/<slug>/kind-proofs.yaml through one helper
# (scripts/lib/kind-proofs-publish.sh), each after `python -m tasks.work_kind_proof`.
# This boot fetch and the root config applier's live poll are ONE adopter,
# config_applier.work_kind_proofs: root-owned 0644 by an atomic rename, the existing
# copy kept on a missing object, an R2 fault or bytes the gate could not read
# (fail-static). A seat with no seed proves nothing, so its tasks wait and SMD
# is paged. Beside it the RUNTIME events (kind-proofs.runtime.json), written
# only by `tasks lane-proof` as root and never touched by the adopter: they
# survive a reprovision on the volume by design. Root-owned 0644 in the root
# 0755 tree: the daemon and the gate read them, and no other uid can write them
# (an agent that could would prove its own kinds of work).
KIND_PROOFS="${TASKS_DATA_DIR}/kind-proofs.yaml"
if ${SMD_LAYOUT_HERMES_PYTHON} -m config_applier.work_kind_proofs --once; then
  log "kind-proofs.yaml boot fetch done (config_applier.work_kind_proofs)"
fi
[ -f "${KIND_PROOFS}" ] || log "No kind-proofs.yaml for ${CUSTOMER_SLUG}: every task waits for a proof run"
for _f in "${KIND_PROOFS}" "${TASKS_DATA_DIR}/kind-proofs.runtime.json"; do
  if [ -f "${_f}" ]; then chown root:root "${_f}"; chmod 0644 "${_f}"; fi
done
# The holds the daemon notes (root only) and the proof runs' twins: root,
# group tasks execute-only, like tasks/ (the child traverses to its own dir).
install -d -o root -g root -m 0700 "${TASKS_DATA_DIR}/kind-holds"
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/kind-proofs"
