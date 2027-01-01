#!/usr/bin/env bash
# settings-names-guard.sh: never start a seat on software that cannot read its
# customer.yaml (operator/contracts/client-settings-names.yaml).
#
# Sourced by provision-customer.sh, where every provision meets, and by
# pause-customer.sh --resume. Defines assert_settings_names_read <bin-dir>
# <slug> [--build | --published], which returns 0 when the seat may go ahead and
# non-zero having said why on stderr. --build: the provision builds this
# checkout. --published: judge the file the seat's next boot fetches or, when it
# cannot be reached, this checkout's, saying so. The decision is `fleet settings-names` (lib/fleet/settings_names.py):
#
#   exit 0  the file is in the old words, or the seat's image and tasks bundle
#           both declare that they read the new ones
#   exit 4  one of them does not: the old customer.yaml must go back first
#   exit 3  it could not be read: refused, never assumed
#
# Tests: operator/bin/tests/test_fleet_settings_names.py.
# shellcheck shell=bash

# shellcheck source=../../../scripts/lib/r2-creds.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../../scripts/lib/r2-creds.sh"

assert_settings_names_read() {
  local bin="$1" slug="$2" rc=0 under=()
  shift 2
  # A resume is run from a plain shell: read R2 under Infisical when its
  # credentials are not already here (a provision always holds them).
  # Infisical out of reach: asked without it, and the published file is then unreadable.
  if r2_first_unset_cred >/dev/null; then
    under=(infisical run --env=prod --path=/ss --silent --)
    "${under[@]}" true >&2 </dev/null || under=()
  fi
  # </dev/null: a provision's stdin holds the answers to its secret prompts.
  ${under[@]+"${under[@]}"} "${bin}/fleet" settings-names "${slug}" "$@" >&2 </dev/null || rc=$?
  [ "${rc}" = 0 ] && return 0
  echo "settings-names-guard: hermes-${slug} cannot be shown to read its customer.yaml (fleet settings-names exit ${rc}; reason above)" >&2
  return 1
}
