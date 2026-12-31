#!/usr/bin/env bash
# work-kind-proof.sh: SMD's hands on a seat's kind-proof gate, from a laptop.
#
# WHY (2026-10-13). A task of a kind not proven on a seat waits, and SMD is
# paged (a lane_unproven request card) the minute it is asked for. This is the
# path from that page to a released task within hours: run the held task's
# pipeline as a PROOF RUN on its own matter (nothing written to the firm,
# nothing emailed, no ledger row moved), read what it produced, accept it.
# Runbook: docs/runbooks/operator/work-kind-proof.md.
#
# Usage:
#   operator/bin/work-kind-proof.sh <slug> status
#   operator/bin/work-kind-proof.sh <slug> dry-run <task_id> [--wait SECONDS]
#   operator/bin/work-kind-proof.sh <slug> keep <task_id>
#   operator/bin/work-kind-proof.sh <slug> pull <task_id> [DEST]
#   operator/bin/work-kind-proof.sh <slug> accept <task_id> --evidence vfy_... --by <name>
#   operator/bin/work-kind-proof.sh <slug> revoke <kind-key> --why "..." --by <name> [--taken-by workrunner]
#   operator/bin/work-kind-proof.sh <slug> withdraw <kind> <task_id> --by <name> --why "..."
#
# Runs as ROOT on the seat, on purpose and unlike seat-probe.sh: the proof
# record lives in the root-owned medchron tree so that no other uid (the
# agent's above all) can prove a kind of work. The command is the runner's own
# `tasks lane-proof`, which writes only that record and the proof-run
# marker; it starts from `env -i`, so no secret in the ssh session's
# environment reaches it or its argv.
#
# `pull` copies a proof run's twin (the rendered documents, the reports) to
# DEST, default ${TMPDIR}/lane-proof/<slug>/<task_id>. It is client material:
# DEST is refused inside any git checkout, so it can never be committed here.
#
# `withdraw` ends a held (or any) task for good with the runner's `tasks.stop`
# (2026-11-19): a task whose request was answered by hand must never run when
# its kind of work is accepted. <kind> is the queue (drafting, demand, ...), not the
# kind key. Exit 0 stopped, 1 refused, 3 written but not yet recorded.
set -euo pipefail

SLUG="${1:-}"
ACTION="${2:-}"
[ -n "${SLUG}" ] && [ -n "${ACTION}" ] || {
  echo "usage: $0 <slug> status | dry-run <task> [--wait S] | keep <task> | pull <task> [DEST] | accept <task> --evidence vfy_... --by NAME | revoke <key> --why ... --by NAME [--taken-by workrunner] | withdraw <lane> <task> --by NAME --why ..." >&2
  exit 2
}
shift 2
if [[ ! "${SLUG}" =~ ^[a-z0-9][a-z0-9-]{0,31}$ ]]; then
  echo "invalid slug '${SLUG}'" >&2
  exit 2
fi
APP="hermes-${SLUG}"
# The seat's folder layout, from this checkout (operator/contracts/seat-layout.yaml,
# generated): the runner and run dir the commands below name on the seat.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/../templates/_seat-layout.generated.sh"
TASKS="${SMD_LAYOUT_TASKS_BIN}"
RUN_DIR="${SMD_LAYOUT_TASKS_RUN}"

on_seat() {
  local quoted=""
  for arg in "$@"; do quoted+=" $(printf '%q' "${arg}")"; done
  fly ssh console -a "${APP}" --pty=false -C "env -i PATH=/usr/bin:/bin ${quoted}"
}

case "${ACTION}" in
  status | dry-run | keep | accept | revoke)
    on_seat "${TASKS}" lane-proof "${ACTION}" "$@"
    ;;
  withdraw)
    # The old name: an Operator on an earlier release has no other, and every later one answers it.
    on_seat "${SMD_LAYOUT_TASKS_PYTHON}" -m jobs.stop "$@"
    ;;
  pull)
    TASK="${1:-}"
    [[ "${TASK}" =~ ^[0-9A-HJKMNP-TV-Z]{26}$ ]] || { echo "pull needs a task id" >&2; exit 2; }
    DEST="${2:-${TMPDIR:-/tmp}/lane-proof/${SLUG}/${TASK}}"
    mkdir -p "${DEST}"
    if git -C "${DEST}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
      echo "refused: ${DEST} is inside a git checkout; proof artifacts are client material" >&2
      exit 2
    fi
    # The newest twin of that task, whichever kind ran it, in the first of the folder's names the seat has it under.
    FOLDERS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && python3 -c 'from bin.lib.seat_names import folder_names; print(*folder_names("lane-proofs"))')"
    TWIN="$(on_seat sh -c "for f in ${FOLDERS}; do ls -1d ${RUN_DIR}/\$f/*/*/${TASK} 2>/dev/null | sort | tail -1; done | head -1")"
    [ -n "${TWIN}" ] || { echo "no proof run of ${TASK} on ${SLUG}" >&2; exit 1; }
    on_seat tar -C "$(dirname "${TWIN}")" -czf - --exclude "${TASK}/data/raw" --exclude "${TASK}/data/*/raw" \
      "${TASK}" proof.json 2>/dev/null >"${DEST}/twin.tgz" || true
    tar -C "${DEST}" -xzf "${DEST}/twin.tgz" && rm -f "${DEST}/twin.tgz"
    echo "pulled ${TASK}'s proof run to ${DEST}"
    find "${DEST}" -type f \( -name '*.docx' -o -name '*.xlsx' -o -name 'proof.json' -o -name 'dry-run-report.txt' \) | sort
    ;;
  *)
    echo "unknown action '${ACTION}' (status, dry-run, keep, pull, accept, revoke, withdraw)" >&2
    exit 2
    ;;
esac
