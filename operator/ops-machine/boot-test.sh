#!/bin/bash
# boot-test.sh <image>: boot a built image the way Fly does (its own entrypoint, a volume at /home/ops) and read
# back what a request needs: the schedule, the walled user and its walls, and the two sudo grants by both names.
# Run by .github/workflows/ops-image.yml. No secret and no network service is needed.
set -euo pipefail
image="$1"
fails=0
check() { if "${@:2}" >/tmp/boot-test.out 2>&1; then echo "PASS $1"; else echo "FAIL $1"; sed 's/^/    /' /tmp/boot-test.out; fails=$((fails + 1)); fi; }
boot() { # <name> <volume> [docker args]
  docker run -d --privileged --name "$1" -v "$2:/home/ops" "${@:3}" "$image" >/dev/null
  for _ in $(seq 30); do docker exec "$1" pgrep -x cron >/dev/null 2>&1 && return 0; sleep 1; done
  echo "FAIL $1 did not finish its boot"; docker logs "$1"; exit 1
}
as_ops() { docker exec -u ops -e HOME=/home/ops "$@"; }
cleanup() { docker rm -f ws1 ws2 smd >/dev/null 2>&1 || true; docker volume rm boot-ws boot-smd >/dev/null 2>&1 || true; }
trap cleanup EXIT

# A workspace volume as one looks today: the schedule kept on it, one line pointed by hand at the checkout, one stopped.
docker volume create boot-ws >/dev/null
docker run --rm --entrypoint bash -v boot-ws:/home/ops "$image" -c '
  sed -e "s#^23 \* \* \* \* /opt/ops/bin/ops-library-keeper#23 * * * * /bin/bash /home/ops/dev/ss-console/operator/ops-machine/bin/ops-library-keeper#" \
      -e "s#^\*/5 \* \* \* \* /opt/ops/bin/ops-task-nudge#\# &#" /opt/ops/crontab-workspace > /home/ops/.crontab
  install -d -o 1001 -g 1001 -m 0700 /home/ops/finisher-jobs && chown 1000:1000 /home/ops/.crontab'

workspace() {
  check "$1: the schedule is this image's" as_ops "$1" bash -c '[ -n "$(crontab -l)" ] && s=$(/opt/ops/bin/ops-schedule list) && [ -n "$s" ] && ! grep "^NOT INSTALLED" <<<"$s"'
  check "$1: the supervisor's line is on" as_ops "$1" bash -c 'crontab -l | grep -E "^[^#]*/opt/ops/bin/ops-supervisor "'
  check "$1: no line runs the checkout's copy" as_ops "$1" bash -c '! crontab -l | grep -E "^[^#].*dev/ss-console"'
  check "$1: the line a person stopped stays stopped" as_ops "$1" bash -c '! crontab -l | grep -E "^[^#]*ops-task-nudge" && /opt/ops/bin/ops-schedule list | grep -E "^off.*ops-task-nudge"'
  check "$1: every wall holds" as_ops "$1" sudo -n -u walled /opt/ops/bin/walls
  check "$1: the walled agent answers sudo by its name" as_ops "$1" bash -c '{ sudo -n /opt/ops/bin/walled-agent --accounts || true; } 2>&1 | grep "^CLIENT_KEY"'
  check "$1: and by its old name" as_ops "$1" bash -c '{ sudo -n /opt/ops/bin/workrunner-agent --accounts || true; } 2>&1 | grep "^CLIENT_KEY"'
  check "$1: the wall check runs by its old name" as_ops "$1" sudo -n -u walled /opt/ops/bin/finisher-walls
  for p in walled finisher; do check "$1: the no-network python has python-docx, by /opt/ops/$p" docker exec -u walled -e HOME=/home/walled "$1" "/opt/ops/$p/offline" python3 -c 'import docx'; done
  check "$1: ops has no other sudo" as_ops "$1" bash -c '! sudo -n /bin/true'
  check "$1: every old name still leads to its script" as_ops "$1" bash -c 'n=0; while read -r old new; do [ "$(readlink /opt/ops/bin/$old)" = "$new" ] && [ -x "/opt/ops/bin/$old" ] || { echo "$old"; exit 1; }; n=$((n + 1)); done < <(grep -vE "^(#|$)" /opt/ops/old-names); [ "$n" -ge 1 ]'
}
# The key is a made-up word: without one a workspace refuses the agent, and nothing here calls a model.
boot ws1 boot-ws -e OPS_WORKSPACE=boot-test -e OPS_TOOL_ANTHROPIC_API_KEY=not-a-key
workspace ws1
docker rm -f ws1 >/dev/null
boot ws2 boot-ws -e OPS_WORKSPACE=boot-test -e OPS_TOOL_ANTHROPIC_API_KEY=not-a-key
workspace ws2

docker volume create boot-smd >/dev/null
boot smd boot-smd
check "smd: the schedule is this image's" as_ops smd bash -c '[ -n "$(crontab -l)" ] && s=$(/opt/ops/bin/ops-schedule list) && [ -n "$s" ] && ! grep "^NOT INSTALLED" <<<"$s"'
check "smd: the pickup's line is on" as_ops smd bash -c 'crontab -l | grep -E "^[^#]*/opt/ops/bin/ops-coordinator-tick"'
check "smd: no workspace line" as_ops smd bash -c '! crontab -l | grep -E "^[^#]*ops-supervisor"'

[ "$fails" -eq 0 ] || { echo "$fails failed"; exit 1; }
