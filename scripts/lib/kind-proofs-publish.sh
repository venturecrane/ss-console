# shellcheck shell=bash
# kind-proofs-publish.sh: the one home of how a seat's authored proofs
# (operator/customers/<slug>/kind-proofs.yaml) reach the vault. Two objects until
# no seat runs a release that reads the older name: vaults/<slug>/kind-proofs.yaml,
# the file as reviewed, and vaults/<slug>/lane-proofs.yaml, the same file with each
# handed request switch under its older key too. Sourced, never run, by:
#   scripts/ci-publish-customer-configs.sh   every merge to main (Deploy)
#   operator/bin/lib/stage-work-kind-proofs-inputs.sh   provisioning
# Needs r2, r2_uri and r2_bucket (scripts/lib/r2-creds.sh) and uv.
#
# The seat adopts the object live: the root config applier's poll loop
# (operator/hermes-smd-overlay/config_applier/work_kind_proofs.py) HEADs it every
# tick and installs a changed copy root-owned 0644 at
# <TASKS_DATA_DIR>/kind-proofs.yaml, where the proof gate reads it on every
# claim. Before 2026-12-09 only the provisioner wrote the object, so a merged
# revocation reached no seat until someone re-ran it (PR #4475).
#
# The validator is the seat's own (python -m tasks.work_kind_proof), from the
# checkout this file is in, and nothing is written to R2 before it passes: a
# typo in a key would otherwise hold a kind of work the author meant to prove.
# bash 3.2 compatible (the publisher runs on a laptop too).

_LANE_PROOFS_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

kind_proofs_key() { printf 'vaults/%s/%s-proofs.yaml' "$1" "${2:-kind}"; }

# The seat adopter's cap (MAX_BYTES in
# operator/hermes-smd-overlay/config_applier/work_kind_proofs.py). A file over it is
# refused here, so the vault never holds bytes every seat would refuse.
KIND_PROOFS_MAX_BYTES=262144

# lane_proofs_validate <file> [copy]: exit 0 when the seat's validator accepts it,
# and then write the older-named copy to <copy>.
lane_proofs_validate() {
  command -v uv >/dev/null 2>&1 || {
    echo "uv not found: cannot run python -m tasks.work_kind_proof" >&2
    return 1
  }
  # What the runner imports from, from its one list.
  local roots
  roots="$(grep -v '^#' "${_LANE_PROOFS_REPO}/operator/runners/tasks/import-roots" | sed "s#^#${_LANE_PROOFS_REPO}/#" | paste -sd: -)"
  PYTHONPATH="${roots}" \
    uv run --quiet --with pyyaml python3 -m tasks.work_kind_proof "$@"
}

# _lane_proofs_put <file> <key> <work>: upload unless R2 already holds these
# bytes, then read back and compare. 1: nothing was written. 2: the upload was
# sent but could not be verified, so the vault may hold the new bytes and the
# seat may adopt them: its state is unknown, never "not published".
_lane_proofs_put() {
  local file="$1" key="$2" work="$3" back
  back="${work}/kind-proofs.readback.$$"
  if r2 s3 cp "$(r2_uri "$key")" "$back" --only-show-errors 2>/dev/null && cmp -s "$file" "$back"; then
    rm -f "$back"
    echo "$(r2_uri "$key") already holds these bytes"
    return 0
  fi
  rm -f "$back"
  r2 s3 cp "$file" "$(r2_uri "$key")" --only-show-errors || {
    echo "R2 upload of ${key} failed" >&2
    return 1
  }
  r2 s3 cp "$(r2_uri "$key")" "$back" --only-show-errors || {
    echo "${key} was uploaded but could not be read back to verify; its upload state is unknown (the seat may adopt it)" >&2
    return 2
  }
  if ! cmp -s "$file" "$back"; then
    rm -f "$back"
    echo "${key} does not match the bytes that were uploaded; its upload state is unknown (the seat may adopt what the vault holds)" >&2
    return 2
  fi
  rm -f "$back"
  echo "published $(r2_uri "$key"); the seat adopts it within a poll interval"
}

# _lane_proofs_remove <key> <work>: no authored file, so no vault object (gone
# means gone). The seat keeps the copy it has (fail-static): a kind is
# un-proven by a revocation, never by deleting the file.
_lane_proofs_remove() {
  local key="$1" err="$2/kind-proofs.head.err"
  if r2 s3api head-object --bucket "$(r2_bucket)" --key "$key" >/dev/null 2>"$err"; then
    r2 s3 rm "$(r2_uri "$key")" --only-show-errors || {
      echo "could not remove ${key}" >&2
      return 1
    }
    echo "no kind-proofs.yaml in git; removed $(r2_uri "$key")"
  elif grep -q '(404)' "$err"; then
    echo "no kind-proofs.yaml in git, and no ${key} in the vault"
  else
    echo "could not read ${key} (not a 404); refusing to guess" >&2
    sed 's/^/    /' "$err" >&2
    return 1
  fi
}

# kind_proofs_publish <slug> <file> <work dir>: validate and publish <file>, or
# remove the vault objects when <file> is absent. 0 on success or no change, 1
# (with the reason on stderr) on a refused file or an R2 fault that wrote
# nothing, 2 when an upload was sent but its state is unknown.
kind_proofs_publish() {
  local slug="$1" file="$2" work="$3" key older
  if [[ ! "$slug" =~ ^[a-z0-9][a-z0-9-]{0,38}[a-z0-9]$ ]]; then
    echo "refusing to publish kind proofs for suspicious slug: ${slug}" >&2
    return 1
  fi
  key="$(kind_proofs_key "$slug")"
  older="$(kind_proofs_key "$slug" lane)"
  if [[ ! -f "$file" ]]; then
    _lane_proofs_remove "$key" "$work" && _lane_proofs_remove "$older" "$work"
    return
  fi
  local size
  size=$(wc -c <"$file" | tr -d ' ')
  if [[ "$size" -gt "$KIND_PROOFS_MAX_BYTES" ]]; then
    echo "${file} is ${size} bytes, over the seat adopter's ${KIND_PROOFS_MAX_BYTES}-byte cap; not publishing it" >&2
    return 1
  fi
  lane_proofs_validate "$file" "${work}/older.${slug}.yaml" || {
    echo "${file} does not validate (see above); not publishing it" >&2
    return 1
  }
  _lane_proofs_put "$file" "$key" "$work" || return
  _lane_proofs_put "${work}/older.${slug}.yaml" "$older" "$work" || {
    echo "${older} was not written after ${key} was: publish again, or a seat on an older release keeps the copy it has" >&2
    return 2
  }
}
