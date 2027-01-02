#!/usr/bin/env bash
# entrypoint-work-kinds.sh: the kinds' shared boot work, SOURCED by entrypoint.sh
# (same shell, as root) after the volume sweep and before the per-kind fragments,
# the broker and the tasks daemon launch. It decides which kinds of work this seat
# runs (ADR 0100) and builds only their tree: the chronology runner's firm config
# and controls, the runner's run dir and bind mount, each authored kind's dirs.
# Exports SMD_AUTHORED_KINDS and kind_on for the entrypoint and the kind files.
# Reads AUDIT_BIND_DB, CONFIG_DIR, LIVE_CUSTOMER_YAML, TASKS_DATA_DIR, CUSTOMER_SLUG,
# R2_* and _seed_endpoint from the entrypoint.
# shellcheck shell=bash
# shellcheck disable=SC2154 # _seed_endpoint, CUSTOMER_SLUG and the R2_* names are set by entrypoint.sh, which sources this file
# shellcheck disable=SC2034 # the SMD_*_QUEUE_DIR / *_FIRM_CONFIG names are read by entrypoint.sh's broker launch
# The seat's folder layout (operator/contracts/seat-layout.yaml, generated beside
# this file): the SMD_LAYOUT_* paths below. Sourced here as well as by
# entrypoint.sh, so this file reads it on every path that reaches it.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/_seat-layout.generated.sh"

# ADR 0100: what this seat authors decides what boots. A kind of work is authored when a
# persona enables its skill (shared/capabilities.py: the one predicate the gateway,
# the self-test and the release controller ask too). A seat that authors no kind of work
# boots no runner, no kind dirs and no kind of work fetches: on a 1 GB seat that was 45 MB
# and a minute of fetch retries for work it never does (2026-10-31, captain-mark).
# If the predicate cannot run, every kind of work boots, as before ADR 0100: a client seat
# must never lose a kind of work to a broken read.
# A COMMA list, never spaces: it is exported (the runner reads it), so every child
# inherits it, the gateway included, and seat-probe rebuilds the gateway's env by
# word-splitting; a space-separated value broke every probe on smd-staging
# (2026-10-31). tests/operator-entrypoint.test.ts pins the separator.
_ALL_KINDS="medchron,demand,drafting,litigation,negotiation"
if _kinds="$(${SMD_LAYOUT_HERMES_PYTHON} -I -m shared.capabilities work-kinds "${LIVE_CUSTOMER_YAML}")"; then
  SMD_AUTHORED_KINDS="$(printf '%s' "${_kinds}" | paste -sd, -)"
else
  SMD_AUTHORED_KINDS="${_ALL_KINDS}"
  log "WARN: could not read authored lanes; booting every kind of work (${_ALL_KINDS})"
fi
export SMD_AUTHORED_KINDS
log "authored kinds of work: ${SMD_AUTHORED_KINDS:-none}"
kind_on() { case ",${SMD_AUTHORED_KINDS}," in *",$1,"*) return 0 ;; esac; return 1; }
# Every kind's broker env is passed on below whether or not the kind of work booted; an
# empty queue dir makes its verbs answer fail-closed (medchron_verbs.py build).
SMD_MEDCHRON_QUEUE_DIR="" SMD_DEMAND_QUEUE_DIR="" SMD_DRAFTING_QUEUE_DIR="" SMD_LITIGATION_QUEUE_DIR=""
SMD_LITIGATION_FIRM_CONFIG="" SMD_NEGOTIATION_QUEUE_DIR=""

# ss#2614: the chronology runner's per-firm config rides the same vault prefix.
# Same fail-static shape as customer.yaml above, without the FATAL arm: a seat
# without it boots fine and the runner refuses every task with one loud line.
# Root-owned, group tasks read-only (the driver child reads it; the agent
# uid has no group membership and no need to read the firm's tables).
MEDCHRON_FIRM_CONFIG="${CONFIG_DIR}/medchron-firm.yaml"
# The fetch verdict is recorded like every other kind's inputs (fetched | kept |
# absent | unreachable in /run/smd-kinds/medchron.inputs; entrypoint-fetch-inputs.sh
# defines how it is recorded and why): a seat that enables the chronology skill with no
# firm config in its vault (a cleanly empty listing) passes the self-test with a
# note, as demand does, while an unreachable vault still fails it (2026-10-31,
# smd-staging halted ring 0 on five chronology input checks).
# shellcheck source=/dev/null
. /app/entrypoint-fetch-inputs.sh
_vault="s3://${R2_BUCKET_CONFIG}/vaults/${CUSTOMER_SLUG}/"
_r2() { AWS_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID:?}" AWS_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY:?}" aws "$@" --endpoint-url "${_seed_endpoint}"; }
# The fetch itself runs at the END of this file, after the tasks bundle is
# mounted: the copy is validated by the runner's own loader before it is used.

# ss#2614: the chronology runner's tree, converged on every boot with explicit
# owners and modes (never mkdir -p defaults; the establish-spool note below
# explains why). queue/ is written by the broker uid (submit) and read by root
# (the daemon); tasks/ is root only; both reach their users through the bind
# mount, exactly like the audit ledger. The Smokeball refresh token becomes
# group-shared (setgid dir, 0660 file) so the tasks uid can mint and rotate
# it alongside the connector; the connector preserves that mode on rotation.
#
# >>> tasks-volume (tests/operator-entrypoint.test.ts runs this block as written)
# The volume tree (ADR 0103), bound at the run dir. It is never a symlink: the agent
# uid owns /opt/data and could point one at anything. The chown sweep in entrypoint.sh
# runs BEFORE this file and prunes the tree, so it is never handed to the agent.
# This image moves nothing from an older name: a seat still on one takes the release
# that does first, and the release tool refuses to skip it (bin/lib/fleet/stored_names.py).
# THE RECORD: <tree>/volume-epoch.state, root-owned, on the volume, written by the boot
# that makes the tree. An image put back over this one knows root's tree by it.
# SMD_TASKS_VOLUME_ROOT is a test seam only (like entrypoint-bundles.sh's
# SMD_BUNDLE_TARGET_ROOT): empty on a seat.
TASKS_RUN_DIR="${SMD_TASKS_VOLUME_ROOT:-}${SMD_LAYOUT_TASKS_RUN}"
export TASKS_DATA_DIR="${SMD_TASKS_VOLUME_ROOT:-}${SMD_LAYOUT_TASKS_DATA}"
if [ -L "${TASKS_DATA_DIR}" ] || { [ -e "${TASKS_DATA_DIR}" ] && [ ! -d "${TASKS_DATA_DIR}" ]; }; then
  log "TASKS VOLUME REFUSED: ${TASKS_DATA_DIR} is not a directory. NO kind of work boots on this seat (authored: ${SMD_AUTHORED_KINDS:-none}); a root hand must put the seat's tree back there"
  SMD_AUTHORED_KINDS=""
  export SMD_AUTHORED_KINDS
fi
# ADR 0100: the tree exists only on a seat that authors a kind of work.
if [ -n "${SMD_AUTHORED_KINDS//,/}" ]; then
install -d -o root -g root -m 0755 "${TASKS_DATA_DIR}"
mkdir -p "${TASKS_RUN_DIR}"
mountpoint -q "${TASKS_RUN_DIR}" \
  || mount --bind "${TASKS_DATA_DIR}" "${TASKS_RUN_DIR}" \
  || { log "FATAL: could not bind-mount ${TASKS_DATA_DIR} -> ${TASKS_RUN_DIR}"; exit 1; }
# The run dir's name until 2026-12-30. A finished task's saved files name their own
# folder in full under it and are never rewritten; the links to the folders' own older
# names inside the tree are on the volume already.
ln -sfn "${TASKS_RUN_DIR##*/}" "${TASKS_RUN_DIR%/*}/smd-jobs"
_tv_state="${TASKS_DATA_DIR}/volume-epoch.state"
if [ ! -e "${_tv_state}" ]; then
  _tv_files="$( { find "${TASKS_DATA_DIR}" -type f 2>/dev/null || true; } | wc -l | tr -d ' ')"
  if printf 'epoch=2\noutcome=none\nfiles_before=%s\nfiles_after=%s\nrecorded_at=%s\n' \
       "${_tv_files}" "${_tv_files}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${_tv_state}.tmp" \
     && mv "${_tv_state}.tmp" "${_tv_state}"; then
    log "tasks volume: recorded ${_tv_state} (${_tv_files} files)"
  else
    log "WARN: could not write ${_tv_state}; an image put back over this one would not know the tree as root's"
  fi
fi
unset _tv_state _tv_files
fi
# <<< tasks-volume
# The store of paid page text (wave 5, document_deliverables/matter_file/papers/textcache.py and document_deliverables/matter_file/papers/store.py):
# every page a kind of work paid a model to read, kept by file sha, page and method so no
# kind of work pays for it again. On EVERY task seat, not only a litigation one: the
# chronology, demand, drafting and negotiation kinds of work read pages too, and
# TASKS_TEXTCACHE_DIR is what switches the page store on (the daemon passes it to
# each child, CHILD_ENV_PASS). Same dir as the litigation text cache, so one
# purge covers both: transcribed matter text, child-only 0700, its parent
# root:tasks 0750 so the child could not make it itself. Survives reprovision by
# design; a matter leaves it with `python -m tasks.textcache purge --matter <id>`.
if [ -n "${SMD_AUTHORED_KINDS//,/}" ]; then
  install -d -o root -g tasks -m 0750 "${TASKS_DATA_DIR}/litigation"
  install -d -o tasks -g tasks -m 0700 "${TASKS_DATA_DIR}/litigation/textcache"
  export TASKS_TEXTCACHE_DIR="${TASKS_RUN_DIR}/litigation/textcache"
fi
if kind_on medchron; then
install -d -o root -g workspace-broker -m 0770 "${TASKS_DATA_DIR}/queue"
# tasks/: root-owned, group tasks EXECUTE-ONLY (0710) — the driver child
# must traverse it to reach its own task dir (live-caught 2026-08-31: 0700
# gave the child PermissionError on its job.yaml) but must not be able to
# list or open sibling tasks; each task dir is 0700 tasks.
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/tasks"
export SMD_MEDCHRON_QUEUE_DIR="${TASKS_RUN_DIR}/queue"
fi
# The chronology runner's INSTALL-level artifacts — the scanned-page
# classifier's authored control pages (`controls.json` + the PDFs it names) and
# the vendored ICD tables (`icd/`) — ride the same vault prefix as the firm
# config, under medchron-controls/. Every task gets a fresh data_root under
# tasks/<id>/, so no task can carry them; the runner resolves them against this
# tree (Job.install_root, which the daemon points at the run dir). Seeded from
# the vault on EVERY boot, so a volume recreate converges on the authored set
# instead of refusing every task until someone copies files in by hand. Same
# fail-static shape as medchron-firm.yaml, no FATAL arm: a seat with nothing in
# its vault boots fine and the runner refuses the classify stage of each task
# with one loud line. Root-owned, group tasks read-only: the child reads
# its falsifier and can never rewrite it (a classifier that can edit its own
# controls measures nothing).
MEDCHRON_CONTROLS_DIR="${TASKS_DATA_DIR}/controls"
rm -rf "${MEDCHRON_CONTROLS_DIR}.r2.tmp"
if ! kind_on medchron; then
  :
elif AWS_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID:?}" \
     AWS_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY:?}" \
       aws s3 cp \
         --endpoint-url "${_seed_endpoint}" \
         --only-show-errors \
         --recursive \
         "s3://${R2_BUCKET_CONFIG}/vaults/${CUSTOMER_SLUG}/medchron-controls/" \
         "${MEDCHRON_CONTROLS_DIR}.r2.tmp/" 2>/dev/null \
   && [ -f "${MEDCHRON_CONTROLS_DIR}.r2.tmp/controls.json" ]; then
  rm -rf "${MEDCHRON_CONTROLS_DIR}"
  mv "${MEDCHRON_CONTROLS_DIR}.r2.tmp" "${MEDCHRON_CONTROLS_DIR}"
  log "medchron controls refreshed from R2 into ${MEDCHRON_CONTROLS_DIR}"
elif [ -f "${MEDCHRON_CONTROLS_DIR}/controls.json" ]; then
  log "WARN: R2 fetch of medchron-controls/ failed; keeping the existing root-owned copy"
else
  log "No medchron-controls/ in the vault for ${CUSTOMER_SLUG}; the chronology runner will refuse the classify stage of every task"
fi
rm -rf "${MEDCHRON_CONTROLS_DIR}.r2.tmp"
if [ -d "${MEDCHRON_CONTROLS_DIR}" ]; then
  chown -R root:tasks "${MEDCHRON_CONTROLS_DIR}"
  find "${MEDCHRON_CONTROLS_DIR}" -type d -exec chmod 0750 {} +
  find "${MEDCHRON_CONTROLS_DIR}" -type f -exec chmod 0640 {} +
fi

# ADR 0100 W3: the tasks bundle, installed and bind-mounted over /opt/tasks and
# /opt/connectors/smokeball on a seat that authors a kind of work. Last in this file so it
# runs before the kind fragments, the tasks daemon and the gateway use either.
# shellcheck source=/dev/null
. /app/entrypoint-bundles.sh

# The chronology's firm config (declared above), fetched here so the bundle's
# validator judges it before the swap. Every name it uses is defined above.
rm -f "${SMD_KIND_INPUTS_STATE_DIR:-/run/smd-kinds}/medchron.inputs"
if kind_on medchron; then
  _kind_inputs_legacy "${MEDCHRON_FIRM_CONFIG}" || log "WARN: could not convert ${MEDCHRON_FIRM_CONFIG} to a versioned copy"
  _kind_inputs_label "vaults/${CUSTOMER_SLUG}/medchron-firm.yaml"
fi
if ! kind_on medchron; then
  log "medchron kind not authored; medchron-firm.yaml not fetched"
elif _r2 s3 cp --only-show-errors "${_vault}medchron-firm.yaml" "${MEDCHRON_FIRM_CONFIG}.r2.tmp" 2>/dev/null; then
  # Versioned (medchron-firm.v<etag8>.yaml) and validated by tasks.medchron.config
  # before the symlink swap; a refused copy keeps the live one and says so.
  _record_kind_inputs_state medchron fetched || true
  _adopt_kind_inputs medchron "${MEDCHRON_FIRM_CONFIG}" "${MEDCHRON_FIRM_CONFIG}.r2.tmp" || true
elif [ -f "${MEDCHRON_FIRM_CONFIG}" ]; then
  _record_kind_inputs_state medchron kept || true
  log "WARN: R2 fetch of medchron-firm.yaml failed; keeping the existing root-owned copy"
elif ! _r2 s3 ls "${_vault}medchron-firm.yaml" >/dev/null 2>&1 && _r2 s3 ls "${_vault}" >/dev/null 2>&1; then
  _record_kind_inputs_state medchron absent || true
  log "No medchron-firm.yaml in the vault for ${CUSTOMER_SLUG}; the chronology runner will refuse tasks"
else
  _record_kind_inputs_state medchron unreachable || true
  log "WARN: medchron-firm.yaml could not be fetched and the vault could not be read cleanly; the chronology runner will refuse tasks"
fi
rm -f "${MEDCHRON_FIRM_CONFIG}.r2.tmp" 2>/dev/null || true
if [ -f "${MEDCHRON_FIRM_CONFIG}" ]; then
  chown root:tasks "${MEDCHRON_FIRM_CONFIG}"
  chmod 0640 "${MEDCHRON_FIRM_CONFIG}"
fi
