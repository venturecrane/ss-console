#!/usr/bin/env bash
# build-epoch-guard.sh: refuse a `provision-customer.sh --build` of a checkout
# whose volume epoch is lower than the image the seat runs now (2026-12-10), or
# whose image no longer moves the older stored names the seat still holds.
#
# Sourced. Defines assert_build_epoch_not_lower <bin-dir> <slug>, which returns
# 0 when the build may go ahead and non-zero having said why on stderr.
#
# `--build` deploys this checkout straight onto the seat, outside `fleet release`
# and its epoch rule (lib/fleet/rollout.py `_epoch_refusal`). Hermes v1.0
# migrates each seat's state.db one way (operator/fleet/volume-epoch 3), so a
# checkout made before that bump, built onto a seat already on an epoch-3 image,
# would boot a v0.22.5 gateway on a migrated store. The decision is `fleet
# build-epoch` (lib/fleet/cli.py cmd_build_epoch):
#
#   exit 0  the checkout may be built onto the seat, or it has no Machine yet
#   exit 4  the checkout's epoch is LOWER, or the seat must take an image in
#           between first (lib/fleet/stored_names.py): refused, no override
#   exit 3  the seat's epoch could not be read: refused (fail closed), unless
#           SS_ALLOW_UNREAD_BUILD_EPOCH=1 says the person running it has checked
#   other   refused
#
# Tests: operator/bin/tests/test_provision_build_epoch.py.
# shellcheck shell=bash

assert_build_epoch_not_lower() {
  local bin="$1" slug="$2" rc=0
  "${bin}/fleet" build-epoch "${slug}" >&2 || rc=$?
  case "${rc}" in
    0) return 0 ;;
    4)
      echo "build-epoch-guard: refusing --build onto hermes-${slug}: this checkout's volume epoch is lower than the image the seat runs, or the seat must take another image first (reason above)" >&2
      return 1
      ;;
    3)
      if [ "${SS_ALLOW_UNREAD_BUILD_EPOCH:-}" = 1 ]; then
        echo "build-epoch-guard: WARN: the volume epoch hermes-${slug} runs could not be read; SS_ALLOW_UNREAD_BUILD_EPOCH=1 set, building anyway" >&2
        return 0
      fi
      echo "build-epoch-guard: could not read the volume epoch hermes-${slug} runs (fleet build-epoch exit 3); refusing to guess. Set SS_ALLOW_UNREAD_BUILD_EPOCH=1 only after confirming the seat's image is not of a newer volume epoch than this checkout" >&2
      return 1
      ;;
    *)
      echo "build-epoch-guard: fleet build-epoch exit ${rc}; refusing --build onto hermes-${slug}" >&2
      return 1
      ;;
  esac
}
