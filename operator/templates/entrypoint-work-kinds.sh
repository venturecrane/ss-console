#!/usr/bin/env bash
# entrypoint-work-kinds.sh: the job lanes' shared boot work, SOURCED by entrypoint.sh
# (same shell, as root) after the volume sweep and before the per-lane fragments,
# the broker and the jobs daemon launch. It decides which lanes this seat
# runs (ADR 0100) and builds only their tree: the chronology runner's firm config
# and controls, the runner's run dir and bind mount, each authored lane's dirs.
# Exports SMD_AUTHORED_KINDS and kind_on for the entrypoint and the lane files.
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

# The task tables take the names this release's code uses, once, before the
# broker starts (workspace_broker/task_tables.py): a release that renamed them
# is undone by booting the one before it. A failure stops the boot.
setpriv --reuid=workspace-broker --regid=workspace-broker --init-groups --no-new-privs \
  /usr/bin/env -i PATH="/usr/bin:/bin" PYTHONPATH="${SMD_LAYOUT_BROKER_ROOT}" \
  "${SMD_LAYOUT_BROKER_PYTHON}" -m workspace_broker.task_tables "${AUDIT_BIND_DB}" \
  || { log "FATAL: the task tables could not be settled"; exit 1; }

# ADR 0100: what this seat authors decides what boots. A job lane is authored when a
# persona enables its skill (shared/capabilities.py: the one predicate the gateway,
# the self-test and the release controller ask too). A seat that authors no lane
# boots no runner, no lane dirs and no lane fetches: on a 1 GB seat that was 45 MB
# and a minute of fetch retries for work it never does (2026-10-31, captain-mark).
# If the predicate cannot run, every lane boots, as before ADR 0100: a client seat
# must never lose a lane to a broken read.
# A COMMA list, never spaces: it is exported (the runner reads it), so every child
# inherits it, the gateway included, and seat-probe rebuilds the gateway's env by
# word-splitting; a space-separated value broke every probe on smd-staging
# (2026-10-31). tests/operator-entrypoint.test.ts pins the separator.
_ALL_KINDS="medchron,demand,drafting,litigation,negotiation"
if _kinds="$(${SMD_LAYOUT_HERMES_PYTHON} -I -m shared.capabilities work-kinds "${LIVE_CUSTOMER_YAML}")"; then
  SMD_AUTHORED_KINDS="$(printf '%s' "${_kinds}" | paste -sd, -)"
else
  SMD_AUTHORED_KINDS="${_ALL_KINDS}"
  log "WARN: could not read authored lanes; booting every lane (${_ALL_KINDS})"
fi
export SMD_AUTHORED_KINDS
log "authored job lanes: ${SMD_AUTHORED_KINDS:-none}"
kind_on() { case ",${SMD_AUTHORED_KINDS}," in *",$1,"*) return 0 ;; esac; return 1; }
# Every lane's broker env is passed on below whether or not the lane booted; an
# empty queue dir makes its verbs answer fail-closed (medchron_verbs.py build).
SMD_MEDCHRON_QUEUE_DIR="" SMD_DEMAND_QUEUE_DIR="" SMD_DRAFTING_QUEUE_DIR="" SMD_LITIGATION_QUEUE_DIR=""
SMD_LITIGATION_FIRM_CONFIG="" SMD_NEGOTIATION_QUEUE_DIR=""

# ss#2614: the chronology runner's per-firm config rides the same vault prefix.
# Same fail-static shape as customer.yaml above, without the FATAL arm: a seat
# without it boots fine and the runner refuses every job with one loud line.
# Root-owned, group jobs read-only (the driver child reads it; the agent
# uid has no group membership and no need to read the firm's tables).
MEDCHRON_FIRM_CONFIG="${CONFIG_DIR}/medchron-firm.yaml"
# The fetch verdict is recorded like every other lane's inputs (fetched | kept |
# absent | unreachable in /run/smd-kinds/medchron.inputs; entrypoint-fetch-inputs.sh
# defines the recorder and why): a seat that enables the chronology skill with no
# firm config in its vault (a cleanly empty listing) passes the self-test with a
# note, as demand does, while an unreachable vault still fails it (2026-10-31,
# smd-staging halted ring 0 on five chronology input checks).
# shellcheck source=/dev/null
. /app/entrypoint-fetch-inputs.sh
_vault="s3://${R2_BUCKET_CONFIG}/vaults/${CUSTOMER_SLUG}/"
_r2() { AWS_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID:?}" AWS_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY:?}" aws "$@" --endpoint-url "${_seed_endpoint}"; }
# The fetch itself runs at the END of this file, after the jobs bundle is
# mounted: the copy is validated by the runner's own loader before it is used.

# ss#2614: the chronology runner's tree, converged on every boot with explicit
# owners and modes (never mkdir -p defaults; the establish-spool note below
# explains why). queue/ is written by the broker uid (submit) and read by root
# (the daemon); tasks/ is root only; both reach their users through the bind
# mount, exactly like the audit ledger. The Smokeball refresh token becomes
# group-shared (setgid dir, 0660 file) so the tasks uid can mint and rotate
# it alongside the connector; the connector preserves that mode on rotation.
#
# >>> jobs-volume (tests/operator-entrypoint.test.ts runs this block as written)
# The volume tree's NAME (ADR 0103). A tree under any other name it has had is
# RENAMED to this one (same filesystem: one rename, no copy), then bound at the
# run dir. A later boot finds only this name, and the release before this one
# renames it back the same way.
# Never merged: when both names exist and the old one holds anything but
# directories, the lanes do not boot at all (one loud line, and the self-test's
# jobs-volume checks fail; a root hand decides which tree is the seat's). An old
# tree holding directories only is what an older image's boot leaves after a
# rollback (its install -d lines): it is removed with rmdir alone, which cannot
# delete a file, and the boot goes on. Never a symlink under /opt/data, which
# the agent uid owns: it could re-point one at anything. The chown sweep in
# entrypoint.sh runs BEFORE this file and prunes EVERY name, so no tree is
# ever handed to the agent, whichever name it has.
# THE RECORD: the boot that moves the tree writes the regular-file count before
# and after to <tree>/volume-epoch.state (root-owned, on the volume), and seat-checks.sh
# fails the self-test when the two differ. A seat that had no old tree to move
# records outcome=none with the count it booted with.
# SMD_TASKS_VOLUME_ROOT is a test seam only (like entrypoint-bundles.sh's
# SMD_BUNDLE_TARGET_ROOT): empty on a seat.
_SMD_JV="${SMD_TASKS_VOLUME_ROOT:-}"
TASKS_RUN_DIR="${_SMD_JV}${SMD_LAYOUT_TASKS_RUN}"
_jv_refused="" _jv_outcome="" _jv_before="" _jv_after=""
_jv_new="${_SMD_JV}${SMD_LAYOUT_TASKS_DATA}"
_jv_files() { find "$1" -type f 2>/dev/null | wc -l | tr -d ' '; }
_jv_held() { find "$1" ! -type d 2>/dev/null | wc -l | tr -d ' '; }
for _jv_old in "${_SMD_JV}/opt/data/medchron" "${_SMD_JV}/opt/data/jobs"; do
  if [ -n "${_jv_refused}" ]; then break; fi
  # /opt/data is the agent's home and "jobs" a word it may use itself: beside the
  # seat's own tree, that name is an older one of it only with root's move record.
  if [ "${_jv_old##*/}" = jobs ] && [ -O "${_jv_new}/volume-epoch.state" ] && [ ! -O "${_jv_old}/volume-epoch.state" ]; then
    continue
  fi
  # And "tasks" is another such word: a folder of the agent's own at the new name
  # steps aside, whole, for the tree root's record is in.
  if [ "${_jv_old##*/}" = jobs ] && [ -O "${_jv_old}/volume-epoch.state" ] && [ ! -L "${_jv_new}" ] && [ -d "${_jv_new}" ] \
     && [ ! -O "${_jv_new}/volume-epoch.state" ] && [ ! -e "${_jv_new}-of-the-agent" ] && mv "${_jv_new}" "${_jv_new}-of-the-agent"; then
    log "jobs volume: the agent's own folder ${_jv_new} is now ${_jv_new}-of-the-agent"
  fi
  if [ -L "${_jv_old}" ] || [ -L "${_jv_new}" ]; then
    _jv_refused="a symlink stands at ${_jv_old} or ${_jv_new}"
  elif [ -e "${_jv_old}" ] && [ ! -d "${_jv_old}" ]; then
    _jv_refused="${_jv_old} is not a directory"
  elif [ -e "${_jv_new}" ] && [ ! -d "${_jv_new}" ]; then
    _jv_refused="${_jv_new} is not a directory"
  elif [ -d "${_jv_old}" ] && [ -e "${_jv_new}" ]; then
    _jv_n="$(_jv_held "${_jv_old}")"
    if [ "${_jv_n}" != 0 ]; then
      _jv_refused="both ${_jv_old} and ${_jv_new} exist and ${_jv_old} holds ${_jv_n} file(s); the two trees are never merged"
    else
      find "${_jv_old}" -depth -type d -exec rmdir {} \; 2>/dev/null || true
      if [ -e "${_jv_old}" ]; then
        _jv_refused="both ${_jv_old} and ${_jv_new} exist and the empty ${_jv_old} could not be removed"
      else
        _jv_outcome="old-empty-removed"
        log "jobs volume: removed ${_jv_old}, which held directories only and no file; ${_jv_new} is the seat's tree"
      fi
    fi
  elif [ -d "${_jv_old}" ]; then
    _jv_before="$(_jv_files "${_jv_old}")"
    if mv "${_jv_old}" "${_jv_new}"; then
      _jv_after="$(_jv_files "${_jv_new}")"
      _jv_outcome="moved"
      log "jobs volume: moved ${_jv_old} to ${_jv_new} (${_jv_before} files before, ${_jv_after} after)"
      if [ "${_jv_before}" != "${_jv_after}" ]; then
        log "JOBS VOLUME COUNT MISMATCH: ${_jv_before} files before the move, ${_jv_after} after; the self-test fails on it"
      fi
    else
      _jv_refused="mv ${_jv_old} ${_jv_new} failed"
    fi
  fi
done
export TASKS_DATA_DIR="${_jv_new}"
# The folders and the files inside the tree take the names this release reads: one
# rename each, whole, and again on a later boot when one was cut off. An empty
# folder under either name gives way; when both hold something no lane boots, as
# above. A task's saved files name its own folder in full, so the old name stays as
# a link to the new one. The release before this one renames them back the same way
# and leaves its link under the new name: that link is no folder and is taken away.
# Only where a lane is authored: elsewhere these are words the agent may use itself.
# The hand-over switch in the authored file must read the same under its new name as
# under the old one: if not, the file keeps its old name and no lane boots.
_jv_switch() { ${SMD_LAYOUT_HERMES_PYTHON} -I -m shared.work_kind_proofs "$1" 2>/dev/null || echo unread; }
for _jv_old in "${_jv_new}"/{jobs,demand-jobs,drafting-jobs,litigation-jobs,negotiation-jobs,lane-proofs,lane-holds,lane-proofs.yaml,lane-proofs.runtime.json}; do
  if [ -z "${SMD_AUTHORED_KINDS//,/}" ] || [ -n "${_jv_refused}" ]; then break; fi
  _jv_n="${_jv_old##*/}"
  _jv_n="${_jv_n/%jobs/tasks}"
  _jv_n="${_jv_new}/${_jv_n/#lane-/kind-}"
  for _jv_said in "${_jv_n}" "${_jv_n}.link"; do if [ -L "${_jv_said}" ]; then rm -f "${_jv_said}"; fi; done
  if [ -L "${_jv_old}" ] || [ ! -e "${_jv_old}" ]; then
    :
  elif [ "${_jv_old##*/}" = lane-proofs.yaml ]; then
    _jv_said="$(_jv_switch "${_jv_old}")"
    if [ ! -e "${_jv_n}" ]; then cp -p "${_jv_old}" "${_jv_n}.tmp" && mv "${_jv_n}.tmp" "${_jv_n}"; fi
    if [ "$(_jv_switch "${_jv_n}")" = "${_jv_said}" ]; then
      rm -f "${_jv_old}"
      log "jobs volume: ${_jv_old##*/} is ${_jv_n##*/} now; the hand-over switch reads the same (${_jv_said})"
    else
      _jv_refused="the hand-over switch reads one way in ${_jv_old} (${_jv_said}) and another in ${_jv_n}"
    fi
  elif [ -e "${_jv_n}" ] && ! rmdir "${_jv_n}" 2>/dev/null; then
    rmdir "${_jv_old}" 2>/dev/null || _jv_refused="both ${_jv_old} and ${_jv_n} hold something"
  elif mv "${_jv_old}" "${_jv_n}"; then
    log "jobs volume: ${_jv_old##*/} is ${_jv_n##*/} now"
  else
    _jv_refused="mv ${_jv_old} ${_jv_n} failed"
  fi
  if [ "${_jv_old%jobs}" != "${_jv_old}" ] && [ -d "${_jv_n}" ] && [ ! -e "${_jv_old}" ]; then ln -s "${_jv_n##*/}" "${_jv_old}"; fi
done
if [ -n "${_jv_refused}" ]; then
  log "JOBS VOLUME REFUSED: ${_jv_refused}. NO job lane boots on this seat (authored: ${SMD_AUTHORED_KINDS:-none}); a root hand must leave exactly one of the two trees"
  SMD_AUTHORED_KINDS=""
  export SMD_AUTHORED_KINDS
fi
# ADR 0100: the lane tree exists only on a seat that authors a lane.
if [ -n "${SMD_AUTHORED_KINDS//,/}" ]; then
install -d -o root -g root -m 0755 "${TASKS_DATA_DIR}"
mkdir -p "${TASKS_RUN_DIR}"
mountpoint -q "${TASKS_RUN_DIR}" \
  || mount --bind "${TASKS_DATA_DIR}" "${TASKS_RUN_DIR}" \
  || { log "FATAL: could not bind-mount ${TASKS_DATA_DIR} -> ${TASKS_RUN_DIR}"; exit 1; }
# The run dir's name before this release: paths the seat saved under it, and the
# firm's workspace and our tools, which are released on their own. /opt/jobs is
# its twin in the image.
ln -sfn "${TASKS_RUN_DIR##*/}" "${TASKS_RUN_DIR%/*}/smd-jobs"
fi
# The move's record: written by the boot that moved the tree (again, if a
# rollback put it back and a later boot moved it once more), or once on a seat
# that had nothing to move. Every other boot finds it and leaves it alone.
_jv_state="${TASKS_DATA_DIR}/volume-epoch.state"
# A record that outlived a second move would vouch for a move it never saw.
if [ "${_jv_outcome}" = moved ]; then rm -f "${_jv_state}"; fi
if [ -z "${_jv_refused}" ] && [ -d "${TASKS_DATA_DIR}" ] && [ ! -e "${_jv_state}" ]; then
  if [ -z "${_jv_before}" ]; then
    _jv_before="$(_jv_files "${TASKS_DATA_DIR}")"
    _jv_after="${_jv_before}"
  fi
  if printf 'epoch=2\noutcome=%s\nfiles_before=%s\nfiles_after=%s\nrecorded_at=%s\n' \
       "${_jv_outcome:-none}" "${_jv_before}" "${_jv_after}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${_jv_state}.tmp" \
     && mv "${_jv_state}.tmp" "${_jv_state}"; then
    log "jobs volume: recorded ${_jv_state} (outcome ${_jv_outcome:-none}, ${_jv_before} files before, ${_jv_after} after)"
  else
    log "WARN: could not write ${_jv_state}; the self-test's tasks-volume-move-counts-equal check fails on a seat that authors a lane"
  fi
fi
unset -f _jv_files _jv_held _jv_switch
unset _rd _smd_tasks_run_dirs _SMD_JV _jv_old _jv_new _jv_refused _jv_outcome _jv_before _jv_after _jv_n _jv_said _jv_state
# <<< jobs-volume
# The store of paid page text (wave 5, tasks/textcache.py and tasks/matter/store.py):
# every page a lane paid a model to read, kept by file sha, page and method so no
# lane pays for it again. On EVERY lane seat, not only a litigation one: the
# chronology, demand, drafting and negotiation lanes read pages too, and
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
# tasks/: root-owned, group jobs EXECUTE-ONLY (0710) — the driver child
# must traverse it to reach its own job dir (live-caught 2026-08-31: 0700
# gave the child PermissionError on its job.yaml) but must not be able to
# list or open sibling jobs; each job dir is 0700 jobs.
install -d -o root -g tasks -m 0710 "${TASKS_DATA_DIR}/tasks"
export SMD_MEDCHRON_QUEUE_DIR="${TASKS_RUN_DIR}/queue"
fi
# The chronology runner's INSTALL-level artifacts — the scanned-page
# classifier's authored control pages (`controls.json` + the PDFs it names) and
# the vendored ICD tables (`icd/`) — ride the same vault prefix as the firm
# config, under medchron-controls/. Every job gets a fresh data_root under
# tasks/<id>/, so no job can carry them; the runner resolves them against this
# tree (Job.install_root, which the daemon points at the run dir). Seeded from
# the vault on EVERY boot, so a volume recreate converges on the authored set
# instead of refusing every job until someone copies files in by hand. Same
# fail-static shape as medchron-firm.yaml, no FATAL arm: a seat with nothing in
# its vault boots fine and the runner refuses the classify stage of each job
# with one loud line. Root-owned, group jobs read-only: the child reads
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
  log "No medchron-controls/ in the vault for ${CUSTOMER_SLUG}; the chronology runner will refuse the classify stage of every job"
fi
rm -rf "${MEDCHRON_CONTROLS_DIR}.r2.tmp"
if [ -d "${MEDCHRON_CONTROLS_DIR}" ]; then
  chown -R root:tasks "${MEDCHRON_CONTROLS_DIR}"
  find "${MEDCHRON_CONTROLS_DIR}" -type d -exec chmod 0750 {} +
  find "${MEDCHRON_CONTROLS_DIR}" -type f -exec chmod 0640 {} +
fi

# ADR 0100 W3: the jobs bundle, installed and bind-mounted over /opt/tasks and
# /opt/connectors/smokeball on a seat that authors a lane. Last in this file so it
# runs before the lane fragments, the jobs daemon and the gateway use either.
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
  log "medchron lane not authored; medchron-firm.yaml not fetched"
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
  log "No medchron-firm.yaml in the vault for ${CUSTOMER_SLUG}; the chronology runner will refuse jobs"
else
  _record_kind_inputs_state medchron unreachable || true
  log "WARN: medchron-firm.yaml could not be fetched and the vault could not be read cleanly; the chronology runner will refuse jobs"
fi
rm -f "${MEDCHRON_FIRM_CONFIG}.r2.tmp" 2>/dev/null || true
if [ -f "${MEDCHRON_FIRM_CONFIG}" ]; then
  chown root:tasks "${MEDCHRON_FIRM_CONFIG}"
  chmod 0640 "${MEDCHRON_FIRM_CONFIG}"
fi
