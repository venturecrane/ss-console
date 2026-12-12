#!/usr/bin/env bash
# entrypoint-negotiation.sh: the negotiation watch lane's boot-time tree, SOURCED
# by entrypoint.sh right after entrypoint-drafting.sh (same shell, as root,
# before the broker and the jobs daemon launch). The drafting lane's
# queue and job dirs plus a state dir, without firm inputs: the watch's settings (the
# recipient, the runaway guards) are authored on the skill in customer.yaml and
# the broker reads them there. It reads JOBS_DATA_DIR and JOBS_RUN_DIR
# from the entrypoint and exports SMD_NEGOTIATION_QUEUE_DIR (the broker's env -i
# line passes it on) and JOBS_NEGOTIATION_STATE_DIR (the daemon inherits it; the
# workspace's root calls on the seat read and write the watch's state there).
# shellcheck shell=bash

# negotiation-queue/ is written by the broker (negotiation_job_submit,
# negotiation_job_resume) and read by the root daemon; negotiation-jobs/ is
# root, group jobs execute-only (the drafting lane's modes, same reasons).
install -d -o root -g workspace-broker -m 0770 "${JOBS_DATA_DIR}/negotiation-queue"
install -d -o root -g jobs -m 0710 "${JOBS_DATA_DIR}/negotiation-jobs"
export SMD_NEGOTIATION_QUEUE_DIR="${JOBS_RUN_DIR}/negotiation-queue"

# The watch's state on the volume: each open matter's file cursor and the
# per-document read attempts, and the offers a retried document already had
# entered or announced. uid jobs owns it; it names file
# ids, matter ids and offer amounts, so it is 0700 and never leaves the volume
# (purge one matter: python -m jobs.negotiation.state purge --matter <id>).
install -d -o root -g jobs -m 0750 "${JOBS_DATA_DIR}/negotiation"
install -d -o jobs -g jobs -m 0700 "${JOBS_DATA_DIR}/negotiation/state"
export JOBS_NEGOTIATION_STATE_DIR="${JOBS_RUN_DIR}/negotiation/state"
