#!/usr/bin/env bash
# stage-work-kind-proofs-inputs.sh: the kind-proof gate's authored seed, sourced by
# provision-customer.sh in the same shell right after the litigation block (it
# reads SLUG, REPO_ROOT, the R2_* operator env, and calls die / log from
# there). Its own file for the reason the others are: the provisioner sits at
# its shell size ratchet, and its stage loop names this file.
# shellcheck shell=bash

# ---------- Step 2g: the kinds of task proven on this seat (2026-10-13) ----------
# operator/customers/<slug>/kind-proofs.yaml in THIS repo (kind keys, dates and
# evidence ids only; reviewed in a PR like any config) is validated against
# this checkout's runner (python -m tasks.work_kind_proof) and copied to
# the vault (kind-proofs.yaml, and lane-proofs.yaml until
# no seat reads that name) by scripts/lib/kind-proofs-publish.sh, the
# same helper every merge to main runs (scripts/ci-publish-customer-configs.sh).
# A merged change therefore reaches a running seat without this script: the
# seat's root config applier adopts the object live (config_applier.work_kind_proofs,
# also the boot fetch). Provisioning stages it here because a new seat's first
# boot reads it before any merge has published it. No file: the vault copy is
# REMOVED (gone means gone); a seat keeps the copy it last adopted
# (fail-static), so a kind of work is un-proven by a revocation, never by deleting
# this file.
# shellcheck source=../../../scripts/lib/kind-proofs-publish.sh
source "${REPO_ROOT}/scripts/lib/kind-proofs-publish.sh"
_LP_WORK="$(mktemp -d)"
if kind_proofs_publish "${SLUG}" "${REPO_ROOT}/operator/customers/${SLUG}/kind-proofs.yaml" "${_LP_WORK}"; then
  rm -rf "${_LP_WORK}"
  log "kind-proofs.yaml staged for ${SLUG}"
else
  rm -rf "${_LP_WORK}"
  die "kind-proofs.yaml for ${SLUG} was not staged (see the line above)"
fi
