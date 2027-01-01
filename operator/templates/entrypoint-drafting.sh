#!/usr/bin/env bash
# entrypoint-drafting.sh: the drafting kind's boot-time tree, SOURCED by
# entrypoint.sh right after entrypoint-demand.sh (same shell, as root, before
# the broker and the tasks daemon launch). The demand kind's file, its swaps
# made: it reads TASKS_DATA_DIR, TASKS_RUN_DIR, CONFIG_DIR, CUSTOMER_SLUG,
# the R2_* env and _seed_endpoint from the entrypoint, and exports
# SMD_DRAFTING_QUEUE_DIR (the broker's env -i line passes it on; the daemon
# inherits it) and TASKS_DRAFTING_INPUTS (the daemon inherits it and hands it
# to each drafting child).
# shellcheck shell=bash
# shellcheck disable=SC2154 # _seed_endpoint, CUSTOMER_SLUG and the R2_* names are set by entrypoint.sh, which sources this file

# The drafting kind of work (2026-10-07): its own queue and task dirs beside the demand
# kind's, same owners and modes for the same reasons. drafting-queue/ is
# written by the broker (drafting_task_submit, drafting_task_resume) and read by
# the root daemon; drafting-jobs/ is root, group tasks execute-only.
install -d -o root -g workspace-broker -m 0770 "${TASKS_DATA_DIR}/drafting-queue"
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/drafting-tasks"
# A firm's "more space" rule resolved once, kept across tasks and boots so it does
# not grow (tasks/drafting/firm_rules.py). Rule ids, keys and numbers, no text.
install -d -o tasks -g tasks -m 0700 "${TASKS_DATA_DIR}/drafting-rule-pins"
export TASKS_DRAFTING_RULE_PINS="${TASKS_RUN_DIR}/drafting-rule-pins"
export SMD_DRAFTING_QUEUE_DIR="${TASKS_RUN_DIR}/drafting-queue"
# The drafting firm inputs (house style, per-class skeletons, prompts and
# exemplars, the served attachments, drafting-firm.yaml pinning each by
# sha256), staged by provision-customer.sh Step 2e. Fail-static like the demand
# inputs: refreshed from the vault every boot, the existing copy kept on a
# failed fetch, deferred drafting tasks when there is none. Root-owned, group
# tasks read-only.
export TASKS_DRAFTING_INPUTS="${CONFIG_DIR}/drafting"
# Versioned and validated before the swap (entrypoint-fetch-inputs.sh says how).
_kind_inputs_begin drafting "${TASKS_DRAFTING_INPUTS}"
if _fetch_kind_inputs drafting "${TASKS_DRAFTING_INPUTS}" drafting-firm.yaml; then
  _adopt_kind_inputs drafting "${TASKS_DRAFTING_INPUTS}" "${TASKS_DRAFTING_INPUTS}.r2.tmp" || true
elif [ -f "${TASKS_DRAFTING_INPUTS}/drafting-firm.yaml" ]; then
  log "WARN: R2 fetch of the drafting firm inputs failed (${_FETCH_INPUTS_STATE}); keeping the existing root-owned copy"
elif [ "${_FETCH_INPUTS_STATE}" = absent ]; then
  log "No drafting firm inputs in the vault for ${CUSTOMER_SLUG}; the drafting kind will defer drafting tasks"
else
  log "ERROR: the drafting firm inputs could not be fetched from the vault for ${CUSTOMER_SLUG} and this seat has no copy; the drafting kind will defer drafting tasks until a restart fetches them"
fi
if [ -d "${TASKS_DRAFTING_INPUTS}" ]; then
  _own_kind_inputs "${TASKS_DRAFTING_INPUTS}/"
fi
