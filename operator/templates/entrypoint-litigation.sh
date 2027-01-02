#!/usr/bin/env bash
# entrypoint-litigation.sh: the litigation status kind's boot-time tree, SOURCED
# by entrypoint.sh right after entrypoint-drafting.sh (same shell, as root,
# before the broker and the tasks daemon launch). The drafting kind's file,
# its swaps made, plus two things that kind of work does not have: a persistent STATE
# dir (the last list's per-matter results and file manifests, so a run re-reads
# only the files that changed) and a broker-readable copy of the firm config
# (the broker enforces the monthly budget at submit and resolves attorney
# names, and its uid cannot open the root:tasks inputs). It reads
# TASKS_DATA_DIR, TASKS_RUN_DIR, CONFIG_DIR, CUSTOMER_SLUG, the R2_* env
# and _seed_endpoint from the entrypoint, and exports SMD_LITIGATION_QUEUE_DIR
# and SMD_LITIGATION_FIRM_CONFIG (the broker's env -i line passes both on),
# TASKS_LITIGATION_INPUTS and TASKS_LITIGATION_STATE_DIR (the daemon
# inherits them and hands them to each litigation child).
# shellcheck shell=bash
# shellcheck disable=SC2154 # _seed_endpoint, CUSTOMER_SLUG and the R2_* names are set by entrypoint.sh, which sources this file

# The queue and task dirs, same owners and modes as the drafting kind's, for the
# same reasons: litigation-queue/ is written by the broker
# (litigation_task_submit, litigation_task_resume) and read by the root daemon;
# litigation-jobs/ is root, group tasks execute-only.
install -d -o root -g workspace-broker -m 0770 "${TASKS_DATA_DIR}/litigation-queue"
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/litigation-tasks"
export SMD_LITIGATION_QUEUE_DIR="${TASKS_RUN_DIR}/litigation-queue"

# The state the task carries between runs, on the volume. The child (uid
# tasks) owns and writes it; nothing else needs it. It holds client facts
# (each matter's last results), so it is 0700 and never leaves the volume.
install -d -o root -g tasks -m 0750 "${TASKS_DATA_DIR}/litigation"
install -d -o tasks -g tasks -m 0700 "${TASKS_DATA_DIR}/litigation/state"
export TASKS_LITIGATION_STATE_DIR="${TASKS_RUN_DIR}/litigation/state"

# The text cache (2026-10-24, document_deliverables/matter_file/papers/textcache.py since wave 5): every page the
# kind of work paid to read, kept so a later list does not buy it again. Transcribed
# matter text, so child-only 0700 like the state; the parent above is
# root:tasks 0750, so the child could not make it itself (its writes would
# stop on the first one). entrypoint-work-kinds.sh makes the same dir on every kind of work
# seat and exports the page store's env var; these lines stay so this fragment holds
# on its own. Survives reprovision by design; a matter leaves it with
# `python -m tasks.textcache purge --matter <id>`.
install -d -o tasks -g tasks -m 0700 "${TASKS_DATA_DIR}/litigation/textcache"

# The firm inputs: litigation-firm.yaml, staged by provision-customer.sh through
# lib/stage-litigation-inputs.sh, and the seed baseline/, which is in the vault
# alone (put there by hand, never from git). Fail-static
# like the drafting inputs: refreshed from the vault every boot, the existing
# copy kept on a failed fetch, deferred litigation tasks when there is none.
export TASKS_LITIGATION_INPUTS="${CONFIG_DIR}/litigation"
# Versioned and validated before the swap (entrypoint-fetch-inputs.sh says how).
_kind_inputs_begin litigation "${TASKS_LITIGATION_INPUTS}"
if _fetch_kind_inputs litigation "${TASKS_LITIGATION_INPUTS}" litigation-firm.yaml; then
  _adopt_kind_inputs litigation "${TASKS_LITIGATION_INPUTS}" "${TASKS_LITIGATION_INPUTS}.r2.tmp" || true
elif [ -f "${TASKS_LITIGATION_INPUTS}/litigation-firm.yaml" ]; then
  log "WARN: R2 fetch of the litigation firm inputs failed (${_FETCH_INPUTS_STATE}); keeping the existing root-owned copy"
elif [ "${_FETCH_INPUTS_STATE}" = absent ]; then
  log "No litigation firm inputs in the vault for ${CUSTOMER_SLUG}; the litigation kind will defer litigation tasks"
else
  log "ERROR: the litigation firm inputs could not be fetched from the vault for ${CUSTOMER_SLUG} and this seat has no copy; the litigation kind will defer litigation tasks until a restart fetches them"
fi
if [ -d "${TASKS_LITIGATION_INPUTS}" ]; then
  _own_kind_inputs "${TASKS_LITIGATION_INPUTS}/"
fi

# The broker's copy of the firm config: the same bytes, group workspace-broker,
# read-only. Absent inputs remove it, so a broker never meters against a budget
# the runner no longer has (the submit then refuses: no budget authored).
export SMD_LITIGATION_FIRM_CONFIG="${CONFIG_DIR}/litigation-broker-firm.yaml"
if [ -f "${TASKS_LITIGATION_INPUTS}/litigation-firm.yaml" ]; then
  install -o root -g workspace-broker -m 0640 \
    "${TASKS_LITIGATION_INPUTS}/litigation-firm.yaml" "${SMD_LITIGATION_FIRM_CONFIG}"
else
  rm -f "${SMD_LITIGATION_FIRM_CONFIG}"
fi

# The seed baseline (the hand run's results in the state format), copied into
# the state dir ONCE: only when the vault staged one and the state holds no
# baseline yet. Never over the runner's own state, which is newer by definition.
_lit_seed="${TASKS_LITIGATION_INPUTS}/baseline"
_lit_state="${TASKS_DATA_DIR}/litigation/state"
if [ -f "${_lit_seed}/baseline.json" ] && [ ! -e "${_lit_state}/baseline.json" ]; then
  cp -R "${_lit_seed}/." "${_lit_state}/"
  chown -R tasks:tasks "${_lit_state}"
  find "${_lit_state}" -type d -exec chmod 0700 {} +
  find "${_lit_state}" -type f -exec chmod 0600 {} +
  log "litigation state seeded from the staged baseline"
fi
unset _lit_seed _lit_state
