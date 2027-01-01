#!/usr/bin/env bash
# entrypoint-negotiation.sh: the negotiation watch kind's boot-time tree, SOURCED
# by entrypoint.sh right after entrypoint-drafting.sh (same shell, as root,
# before the broker and the tasks daemon launch). The drafting kind's
# queue and task dirs plus a state dir, without firm inputs: the watch's settings (the
# recipient, the runaway guards) are authored on the skill in customer.yaml and
# the broker reads them there. It reads TASKS_DATA_DIR and TASKS_RUN_DIR
# from the entrypoint and exports SMD_NEGOTIATION_QUEUE_DIR (the broker's env -i
# line passes it on) and TASKS_NEGOTIATION_STATE_DIR (the daemon inherits it
# and hands it to each negotiation child).
# shellcheck shell=bash

# negotiation-queue/ is written by the broker (negotiation_task_submit,
# negotiation_task_resume) and read by the root daemon; negotiation-tasks/ is
# root, group tasks execute-only (the drafting kind's modes, same reasons).
install -d -o root -g workspace-broker -m 0770 "${TASKS_DATA_DIR}/negotiation-queue"
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/negotiation-tasks"
export SMD_NEGOTIATION_QUEUE_DIR="${TASKS_RUN_DIR}/negotiation-queue"

# The watch's state on the volume: each open matter's file cursor and the
# per-document read attempts, and the offers a retried document already had
# entered or announced. The child (uid tasks) owns and writes it; it names file
# ids, matter ids and offer amounts, so it is 0700 and never leaves the volume
# (purge one matter: python -m tasks.negotiation.state purge --matter <id>).
install -d -o root -g tasks -m 0750 "${TASKS_DATA_DIR}/negotiation"
install -d -o tasks -g tasks -m 0700 "${TASKS_DATA_DIR}/negotiation/state"
export TASKS_NEGOTIATION_STATE_DIR="${TASKS_RUN_DIR}/negotiation/state"
