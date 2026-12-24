#!/usr/bin/env bash
# entrypoint-lane-proofs.sh: the lane-proof gate's boot-time files, SOURCED by
# entrypoint.sh after the lane entrypoints (same shell, as root, before the
# broker and the jobs daemon launch). It reads JOBS_DATA_DIR,
# CUSTOMER_SLUG, the R2_* env and SMD_LAYOUT_HERMES_PYTHON from the
# entrypoint; the adopter reads the R2 env the way the root config applier does
# (config_applier.__main__), so the boot fetch and the live poll use one client.
# shellcheck shell=bash
# shellcheck disable=SC2154 # CUSTOMER_SLUG and JOBS_DATA_DIR are set by entrypoint.sh, which sources this file
# The seat's folder layout (operator/templates/_seat-layout.generated.sh, COPY'd
# beside this file): SMD_LAYOUT_HERMES_PYTHON below. Sourced here as well as by
# entrypoint.sh, so this file reads it on every path that reaches it.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/_seat-layout.generated.sh"

# The kinds of job proven on this seat (runners/jobs/jobs/lane_proof.py):
# the AUTHORED seed from vaults/<slug>/lane-proofs.yaml, which the merge-time
# publisher (scripts/ci-publish-customer-configs.sh) and the provisioner write
# from operator/customers/<slug>/lane-proofs.yaml through one helper
# (scripts/lib/lane-proofs-publish.sh), each after `python -m jobs.lane_proof`.
# This boot fetch and the root config applier's live poll are ONE adopter,
# config_applier.lane_proofs: root-owned 0644 by an atomic rename, the existing
# copy kept on a missing object, an R2 fault or bytes the gate could not read
# (fail-static). A seat with no seed proves nothing, so its jobs wait and SMD
# is paged. Beside it the RUNTIME events (lane-proofs.runtime.json), written
# only by `jobs lane-proof` as root and never touched by the adopter: they
# survive a reprovision on the volume by design. Root-owned 0644 in the root
# 0755 tree: the daemon and the gate read them, and no other uid can write them
# (an agent that could would prove its own lanes).
LANE_PROOFS="${JOBS_DATA_DIR}/lane-proofs.yaml"
if ${SMD_LAYOUT_HERMES_PYTHON} -m config_applier.lane_proofs --once; then
  log "lane-proofs.yaml boot fetch done (config_applier.lane_proofs)"
fi
[ -f "${LANE_PROOFS}" ] || log "No lane-proofs.yaml for ${CUSTOMER_SLUG}: every job waits for a proof run"
for _f in "${LANE_PROOFS}" "${JOBS_DATA_DIR}/lane-proofs.runtime.json"; do
  if [ -f "${_f}" ]; then chown root:root "${_f}"; chmod 0644 "${_f}"; fi
done
# The holds the daemon notes (root only) and the proof runs' twins: root,
# group jobs execute-only, like jobs/ (the child traverses to its own dir).
install -d -o root -g root -m 0700 "${JOBS_DATA_DIR}/lane-holds"
install -d -o root -g jobs -m 0710 "${JOBS_DATA_DIR}/lane-proofs"
# The request control's record of the firm's emails (operator/control/live, switched by request_control in the file
# above): client words, root's alone, and outside entrypoint.sh's ownership sweep. Empty until the switch is not off.
install -d -o root -g root -m 0700 /opt/data/control
