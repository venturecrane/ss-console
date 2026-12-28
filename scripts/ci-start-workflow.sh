#!/usr/bin/env bash
# Start a workflow on main, unless a run of it is already waiting to begin and
# so will cover this change:
#
#   bash scripts/ci-start-workflow.sh release-tick.yml
#
# The one home of that rule for deploy.yml and release-tick.yml
# (tests/ci-start-workflow.test.ts fails if a workflow writes its own). A run
# waiting on a concurrency lane reports `pending`, one no runner has picked up
# reports `queued`. Either covers this change only while it can still begin:
# GitHub left run 47899505645 `queued` on 2026-12-07 for good, and until
# 2026-12-27 every start was skipped for it.
#
# When GitHub's answer cannot be read, the run is started. An extra one is
# harmless: the release-tick lane never cancels a running tick, it only replaces
# the pending one, and a dispatched Deploy republishes what is already current.
#
# Needs GH_TOKEN (actions: write) and GITHUB_REPOSITORY.
set -euo pipefail

# Three hours: a tick waits at most for the one ahead of it, whose job is stopped at 150 minutes (the longest wait from 2026-11-04 to 2026-12-27 was 67).
MAX_WAIT_S=10800

workflow="${1:?usage: ci-start-workflow.sh <workflow file>}"

for status in queued pending; do
  # "<run id> <seconds since it was created>" of the newest run in this state, or "none".
  if ! newest=$(
    gh run list --repo "$GITHUB_REPOSITORY" --workflow "$workflow" --status "$status" --json databaseId,createdAt \
      | jq -er 'if length == 0 then "none" else max_by(.createdAt) | "\(.databaseId) \(now - (.createdAt | fromdateiso8601) | floor)" end'
  ); then
    echo "::warning::could not read the $status runs of $workflow; starting one"
    break
  fi
  [ "$newest" != "none" ] || continue
  run="${newest% *}"
  age="${newest#* }"
  if [ "$age" -lt "$MAX_WAIT_S" ]; then
    echo "$workflow run $run is already waiting ($status for $((age / 60)) min); it covers this change"
    exit 0
  fi
  echo "$workflow run $run has been $status for $((age / 60)) min and will not begin; it covers nothing"
done

gh workflow run "$workflow" --repo "$GITHUB_REPOSITORY" --ref main
echo "started $workflow"
