#!/usr/bin/env bash
# The workspace's proof inside the seat's own image, as the tasks uid.
#
# Starts one task whose step runs for a while, kills the container with SIGKILL
# while that step is under way, starts the same container again, and checks
# the task then ended finished with each response and its one outside act
# happening once. Then runs the whole scenario table, with every row's kill
# matrix, in the same container. Prints the image's Python and SQLite.
#
# The runner's source is mounted read-only from this checkout; nothing is
# built and nothing is pushed. The state lives in a named volume that is
# removed at the end, pass or fail.
#
# Usage: operator/document_deliverables/runs/reference/in_image.sh --image <fleet image ref>

set -euo pipefail

PYTHON=/opt/python3.14/bin/python3.14
JOBS_UID=10002
MARKER_WAIT_S=60
END_WAIT_S=120

usage() {
  echo "usage: $0 --image <image ref>" >&2
  exit 2
}

image=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)
      [[ $# -ge 2 ]] || usage
      image="$2"
      shift 2
      ;;
    *) usage ;;
  esac
done
[[ -n "$image" ]] || usage

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
workrunner="$(cd "$here/.." && pwd)"
tag="workrunner-selfcheck-$$-$(date +%s)"
container="$tag"
volume="$tag"

cleanup() {
  docker rm -f "$container" >/dev/null 2>&1 || true
  docker volume rm -f "$volume" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {
  echo "FAIL $*" >&2
  echo "--- container log ---" >&2
  docker logs "$container" >&2 2>&1 || true
  exit 1
}

# Wait until the container's log holds at least $2 lines matching $1, or $3 seconds pass.
wait_for_log() {
  local pattern="$1" count="$2" seconds="$3" i
  for ((i = 0; i < seconds * 10; i++)); do
    if [[ "$(docker logs "$container" 2>&1 | grep -c -- "$pattern" || true)" -ge "$count" ]]; then
      return 0
    fi
    sleep 0.1
  done
  return 1
}

in_container() {
  docker exec "$container" "$PYTHON" -m document_deliverables.runs.reference.selfcheck "$@"
}

docker volume create "$volume" >/dev/null
# A new named volume belongs to root; the tasks uid must own its state directory.
docker run --rm --platform linux/amd64 --user 0 -v "$volume:/state" --entrypoint "$PYTHON" "$image" \
  -c "import os; os.chown('/state', $JOBS_UID, -1); os.chmod('/state', 0o700)"

docker run -d --name "$container" --platform linux/amd64 --user "$JOBS_UID" \
  -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$workrunner:/src/workrunner:ro" -v "$volume:/state" \
  --entrypoint "$PYTHON" "$image" -m document_deliverables.runs.reference.selfcheck serve --state /state >/dev/null

wait_for_log "^mid-step$" 1 "$MARKER_WAIT_S" || fail "the long step never started"
docker kill -s KILL "$container" >/dev/null
echo "killed mid-step"

docker start "$container" >/dev/null
wait_for_log "^ended " 1 "$END_WAIT_S" || fail "the task did not end after the restart"
in_container verify --state /state || fail "verify after the restart"

docker exec "$container" "$PYTHON" -c \
  "import os, sys, sqlite3; print('python', sys.version.split()[0], 'sqlite', sqlite3.sqlite_version, 'uid', os.getuid())"

in_container matrix --state /state/matrix || fail "the scenario table in the image"
echo "PASS in image $image"
