#!/usr/bin/env bash
# Regenerate the pinned, hash-locked requirement files the seat image installs
# from (operator/templates/Dockerfile). One file per venv that is built from
# third-party packages:
#
#   broker.txt                  the workspace broker venv (broker.in is the input)
#   connector-<name>.txt        one per author-built connector under connectors/
#   jobs.txt                    the jobs runner venv
#   hermes-overlay.txt          the overlay's deps Hermes does not install (below)
#   hermes-security.txt         security overrides for the Hermes venv (below)
#
# The connector and runner files are compiled FROM THEIR pyproject.toml, so the
# declared ranges stay the single source of truth and this file is their
# resolution on a given day. Our own local packages (operator-connector-sdk,
# smokeball-connector) are resolved from the tree for the compile and OMITTED
# from the output: the image installs them afterwards with `--no-deps`, because
# a local path cannot carry a hash and hash-checking mode refuses a mixed file.
#
# Resolution targets the seat image's interpreters and platform, never the
# workstation's, so a wheel that exists only for macOS never ends up pinned:
# PY (Debian 13's python3, 3.13) for the broker, connector and runner venvs, and
# HERMES_PY (the /opt/python3.14 interpreter the Dockerfile copies in) for the
# two files installed into the Hermes venv. Hermes v0.22 supports only Python
# 3.14 (its uv.lock's supported-markers are python_full_version >= '3.14'), so a
# Hermes-venv file resolved at 3.13 would describe a venv the image never builds.
#
# Run it whenever a pyproject under operator/ changes its dependencies, or to
# take a routine currency bump; commit the result. bin/tests/test_requirements_pins.py
# fails when a declared dependency has no pin here.
#
# Arguments are passed to every `uv pip compile`, so an advisory fix can move
# one package and nothing else:
#
#   operator/requirements/compile.sh --upgrade-package opentelemetry-api
#
# That is the shape a security fix wants: the whole-tree bump Dependabot groups
# can fail on any of twenty packages and leave the advisory unfixed meanwhile.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPERATOR="$(cd "${HERE}/.." && pwd)"
PY=3.13
HERMES_PY=3.14
PLATFORM=linux
# Compile from the repo root with repo-relative inputs, so the "# via" annotations
# uv writes name the same path whoever runs this and from wherever: uv relativises
# them to the invoking cwd, and the committed files used to carry one
# workstation's absolute worktree path.
ROOT="$(cd "${OPERATOR}/.." && pwd)"
cd "${ROOT}"
EXTRA=("$@")

overrides="$(mktemp)"
trap 'rm -f "${overrides}"' EXIT
{
  echo "operator-connector-sdk @ file://${OPERATOR}/connectors/_sdk"
  echo "smokeball-connector @ file://${OPERATOR}/connectors/smokeball"
  echo "operator-records-contract @ file://${OPERATOR}/connectors/_contract"
} > "${overrides}"

compile() {
  local out="$1"; shift
  uv pip compile "$@" \
    --override "${overrides}" \
    --no-emit-package operator-connector-sdk \
    --no-emit-package smokeball-connector \
    --no-emit-package operator-records-contract \
    --generate-hashes \
    --python-version "${PY}" \
    --python-platform "${PLATFORM}" \
    --no-header \
    --quiet \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -o "${HERE}/${out}"
  echo "wrote requirements/${out} ($(grep -cE '^[a-z0-9]' "${HERE}/${out}") pins)"
}

compile broker.txt operator/requirements/broker.in
for cdir in operator/connectors/*/; do
  name="$(basename "${cdir}")"
  case "${name}" in _sdk|_contract) continue ;; esac  # libraries the venvs install, not connectors
  [ -f "${cdir}pyproject.toml" ] || continue
  compile "connector-${name}.txt" "${cdir}pyproject.toml"
done
compile jobs.txt operator/runners/tasks/pyproject.toml

# hermes-overlay.txt: the overlay's third-party dependencies that the Hermes
# venv does not already carry (2026-09-25 code review, Dependencies 3). The
# image installs the overlay into /opt/hermes/.venv with `--no-deps`, so
# before that line these pins go in with `--require-hashes`, and `uv pip check`
# then proves the overlay's declared requirements are all satisfied. Without
# this file the overlay line resolved boto3 and sentry-sdk from PyPI on every
# build, outside any lock and outside pip_audit_gate.py.
#
# Inputs are the two pins the Dockerfile ships, read from it so they cannot
# disagree: the overlay's pyproject at OVERLAY_REF (its declared ranges), and
# Hermes' uv.lock at HERMES_UPSTREAM_SHA exported with the same extras the
# image's `uv sync` installs. That export is the constraint set, so a
# dependency both sides need resolves to the version Hermes already locked,
# and every package Hermes installs is omitted from the output: its version
# belongs to Hermes' lock, and pinning it here would let this file move a
# Hermes package the Hermes lock did not choose.
#
# When to re-run: operator/hermes-smd-overlay/pyproject.toml gains or changes a
# dependency, or HERMES_UPSTREAM_SHA moves. The `overlay` job in
# .github/workflows/operator-substrate.yml runs this and fails on a diff, so a
# dependency change cannot merge without its pins (the image's `uv pip check`
# is the backstop behind that).
DOCKERFILE="operator/templates/Dockerfile"
OVERLAY_PYPROJECT="operator/hermes-smd-overlay/pyproject.toml"
hermes_sha="$(sed -n 's/^ARG HERMES_UPSTREAM_SHA=\([0-9a-f]\{40\}\)$/\1/p' "${DOCKERFILE}")"
[ -n "${hermes_sha}" ] || { echo "compile.sh: no HERMES_UPSTREAM_SHA in ${DOCKERFILE}" >&2; exit 1; }
[ -f "${OVERLAY_PYPROJECT}" ] || { echo "compile.sh: no ${OVERLAY_PYPROJECT}" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -f "${overrides}"; rm -rf "${work}"' EXIT
mkdir -p "${work}/hermes" "${work}/overlay"
# A Hermes checkout already at the pinned sha (HERMES_AGENT_SRC, which the
# `overlay` CI job sets) is read in place: raw.githubusercontent.com answers
# CI's shared runners with 429s, and those two fetches were this step's only
# flake (runs 40355964831, 40568088391, 40594953055). The checkout is used only
# when its HEAD IS the pin, so a stale or moved checkout cannot stand in for it;
# anything else falls back to the fetch.
src_sha=""
if [ -n "${HERMES_AGENT_SRC:-}" ] && [ -d "${HERMES_AGENT_SRC}/.git" ]; then
  src_sha="$(git -C "${HERMES_AGENT_SRC}" rev-parse HEAD 2>/dev/null || true)"
fi
if [ "${src_sha}" = "${hermes_sha}" ] && [ -f "${HERMES_AGENT_SRC}/pyproject.toml" ] && [ -f "${HERMES_AGENT_SRC}/uv.lock" ]; then
  echo "compile.sh: Hermes pyproject.toml and uv.lock from ${HERMES_AGENT_SRC} (HEAD ${hermes_sha})"
  git -C "${HERMES_AGENT_SRC}" show "${hermes_sha}:pyproject.toml" > "${work}/hermes/pyproject.toml"
  git -C "${HERMES_AGENT_SRC}" show "${hermes_sha}:uv.lock" > "${work}/hermes/uv.lock"
else
  curl -fsSL --retry 5 --retry-delay 10 -o "${work}/hermes/pyproject.toml" \
    "https://raw.githubusercontent.com/NousResearch/hermes-agent/${hermes_sha}/pyproject.toml"
  curl -fsSL --retry 5 --retry-delay 10 -o "${work}/hermes/uv.lock" \
    "https://raw.githubusercontent.com/NousResearch/hermes-agent/${hermes_sha}/uv.lock"
fi
# The overlay's pyproject from this tree (ADR 0095), copied so the "# via"
# annotation keeps reading overlay/pyproject.toml whoever runs this.
cp "${OVERLAY_PYPROJECT}" "${work}/overlay/pyproject.toml"

# The extras here are the Dockerfile's `uv sync --frozen --no-install-project`
# extras; tests/operator-dockerfile.test.ts holds the two lists equal.
(cd "${work}/hermes" && uv export --frozen --no-hashes --no-emit-project \
  --no-header --no-annotate --extra all --extra messaging --extra anthropic) \
  > "${work}/hermes-installed.txt"

# Hermes' own [tool.uv] override-dependencies, as uv.lock's [manifest] records
# them. Since v0.22 its lock overrides exact pins Hermes' dependencies declare
# (browser-harness pins pillow==12.3.0; the lock holds Pillow 13.0.0), so its
# locked set, read back as plain requirements, conflicts with itself unless the
# same overrides are applied. Both compiles below resolve against that set, so
# both take them. A source override (URL, path, git) has no requirement-line
# form and fails here, as it does in Hermes' own pm/pip_check.py.
python3 -I "${HERE}/hermes_pip_check.py" --lock-overrides "${work}/hermes/uv.lock" > "${work}/hermes-lock-overrides.txt"

no_emit=()
while IFS= read -r name; do
  no_emit+=(--no-emit-package "${name}")
done < <(sed -n 's/^\([A-Za-z0-9][A-Za-z0-9._-]*\)==.*/\1/p' "${work}/hermes-installed.txt")
[ "${#no_emit[@]}" -gt 0 ] || { echo "compile.sh: the Hermes export named no packages" >&2; exit 1; }

# hermes-security.txt: the security overrides hermes-security.in names, each
# moving one Hermes-locked package to the release that fixes an advisory (the
# file's header carries the admission rule). It is resolved TOGETHER with the
# rest of Hermes' locked set as exact requirements, so a version some other
# Hermes package refuses fails here rather than at `uv pip check` in the build,
# and only the overridden packages are emitted. hermes-agent itself is not in
# the export (--no-emit-project); its own pins are what hermes_pip_check.py
# judges in the image.
over_names=()
while IFS= read -r name; do
  over_names+=("$(printf '%s' "${name}" | tr 'A-Z_.' 'a-z--')")
done < <(sed -n 's/^\([A-Za-z0-9][A-Za-z0-9._-]*\)[<>=~!].*/\1/p' "${HERE}/hermes-security.in")
# An empty hermes-security.in is the normal state once Hermes' own lock carries
# every fix (v1.0.1, 2026-12-10): hermes-security.txt is then the header alone,
# and the image's install of it installs nothing.
cp "${HERE}/hermes-security.in" "${work}/hermes-security.in"
grep -vE '^\s*(#|$)' "${work}/hermes-installed.txt" > "${work}/hermes-rest.txt"
rest_no_emit=()
for name in ${over_names[@]+"${over_names[@]}"}; do
  grep -viE "^${name}==" "${work}/hermes-rest.txt" > "${work}/hermes-rest.tmp" || true
  mv "${work}/hermes-rest.tmp" "${work}/hermes-rest.txt"
done
while IFS= read -r name; do
  rest_no_emit+=(--no-emit-package "${name}")
done < <(sed -n 's/^\([A-Za-z0-9][A-Za-z0-9._-]*\)==.*/\1/p' "${work}/hermes-rest.txt")
if [ "${#over_names[@]}" -gt 0 ]; then
(cd "${work}" && uv pip compile hermes-security.in hermes-rest.txt \
  "${rest_no_emit[@]}" \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  --override hermes-lock-overrides.txt \
  --generate-hashes \
  --python-version "${HERMES_PY}" \
  --python-platform "${PLATFORM}" \
  --no-header \
  --no-annotate \
  --quiet \
  -o "${HERE}/hermes-security.txt")
else
  : > "${HERE}/hermes-security.txt"
fi
{
  echo "# Generated by operator/requirements/compile.sh from hermes-security.in. Do not edit."
  echo "# Each pin OVERRIDES the version Hermes' uv.lock at HERMES_UPSTREAM_SHA installs into"
  echo "# /opt/hermes/.venv, for the advisory hermes-security.in names beside it."
  cat "${HERE}/hermes-security.txt"
} > "${work}/hermes-security.out"
mv "${work}/hermes-security.out" "${HERE}/hermes-security.txt"
echo "wrote requirements/hermes-security.txt ($(grep -cE '^[a-z0-9]' "${HERE}/hermes-security.txt") pins)"

# The overlay resolves against what the venv will actually hold: Hermes' set
# with the security overrides applied.
cp "${work}/hermes-rest.txt" "${work}/hermes-effective.txt"
sed -n 's/^\([a-z0-9][a-z0-9._-]*==[^ ]*\).*/\1/p' "${HERE}/hermes-security.txt" >> "${work}/hermes-effective.txt"

# Compiled from inside the work dir so the "# via" annotation reads the stable
# relative path overlay/pyproject.toml, not this machine's temp directory.
(cd "${work}" && uv pip compile overlay/pyproject.toml \
  -c hermes-effective.txt \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  --override hermes-lock-overrides.txt \
  "${no_emit[@]}" \
  --generate-hashes \
  --python-version "${HERMES_PY}" \
  --python-platform "${PLATFORM}" \
  --no-header \
  --quiet \
  -o "${HERE}/hermes-overlay.txt")
echo "wrote requirements/hermes-overlay.txt ($(grep -cE '^[a-z0-9]' "${HERE}/hermes-overlay.txt") pins)"
