# shellcheck shell=bash
# ops-checkout-lib.sh (sourced, not run): bring an ss-console checkout to origin's main, the one safe way.
# Two scripts run code from a checkout and must run main's newest: bin/ops-workrunner-run (the workspace's
# checkout, before a job) and bin/ops-finisher-tick (smd-ops's checkout, before it reads which kinds each
# workspace takes and lists the jobs). Both source this file, so they move a checkout the same way.
#
# The caller sets, before calling checkout_to_main:
#   CHECKOUT_REPO     the checkout
#   CHECKOUT_FETCH_S  the bound on the whole fetch, in seconds (a stalled transfer stops after a minute)
#   CHECKOUT_LOG      the file this file's one note goes to ("fetch failed, running on <commit>")
#   CHECKOUT_ERR      the file git's own messages go to (the tick, whose log is ids and codes only, sends
#                     them to /dev/null; the runner keeps them in its run's log)
#   CHECKOUT_DETACHED_OK=1  (optional) a detached HEAD on main's history is moved too (below)
#
# checkout_to_main moves the checkout only when it runs on a commit main had: on main (any other branch is
# left alone, even one whose own pull would land), with no tracked file changed (untracked files do not
# count), and no commit of its own (its HEAD an ancestor of origin/main). Then it fetches origin's main,
# bounded, and fast-forwards to it. With CHECKOUT_DETACHED_OK=1 a detached HEAD passes the same checks and
# is moved with `checkout --detach origin/main`: smd-ops's checkout is kept detached at origin/main by
# bin/ops-triage, so a detached HEAD on main's history there is triage's, with nothing of its own to lose.
# The runner does not set it: a workspace's checkout runs a job only from main. When the fetch fails (the network, GitHub) it answers 0 on the commit the
# checkout has, noting "fetch failed, running on <commit>", but only while the last fetch that worked is
# under a day old. It records that itself (smd-workrunner-fetched in the git directory, touched
# when a good fetch has left the checkout at main, so not while it is held for a running request; the name is kept from when only the runner had it): git rewrites FETCH_HEAD on a fetch that
# fails too, so its age says nothing about the last one that worked.
# Anything else answers 1 with CHECKOUT_WHY saying which check stopped it, and the checkout is not touched.
# While a firm request runs from the checkout (requests_running), it is not moved either: the agents of that
# request read their pages and code from it until they end, so a request that starts beside another runs on
# the commit both can use (noted in CHECKOUT_LOG), answer 0, and the next move comes when none runs. Looked at
# after the fetch, which can take minutes, right before the move. Never for more than a day: a run that holds its
# lock that long is hung, and the checkout moves, so a hung run cannot keep a workspace on old code.
# What a caller does then is its own: the runner makes the job wait for SMD, the tick runs on it as it is.

checkout_stamp() { date -u +%FT%TZ; }
# shellcheck disable=SC2034 # read by the caller that sourced this file
checkout_stuck() { CHECKOUT_WHY="$1"; return 1; }
checkout_head() { git -C "$CHECKOUT_REPO" rev-parse --short HEAD 2>/dev/null || echo unknown; }

# A firm request, or a ready-made run of one (it goes on by itself), is running from this workspace's checkout:
# its lock is held (operator/eight/record.py, eight/plumbing/ready_made.py), which an agent holds on after its
# Coordinator died. On smd-ops, where no request runs, there is no lock and this answers 1.
requests_running() {
  local l
  for l in "$HOME"/state/monitor/eight/*/lock "$HOME"/workrunner/*/ready/lock; do
    [ ! -e "$l" ] || (flock -n 8) 8< "$l" || return 0
  done
  return 1
}

fetch_origin() { # 0 when origin's main was fetched inside the bound
  python3 -c '
import os, signal, subprocess, sys
argv = ["git", "-C", sys.argv[1], "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60",
        "fetch", "-q", "origin", "main"]
run = subprocess.Popen(argv, start_new_session=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
try:
    sys.exit(run.wait(timeout=int(sys.argv[2])))
except subprocess.TimeoutExpired:
    os.killpg(run.pid, signal.SIGKILL)
    run.wait()
    print(f"fetch stopped after {sys.argv[2]}s", file=sys.stderr)
    sys.exit(124)
' "$CHECKOUT_REPO" "$CHECKOUT_FETCH_S" 2>>"$CHECKOUT_ERR"
}
# The mark sits in the checkout's git directory. `rev-parse --git-dir` (every git) and not
# `--path-format=absolute` (git 2.31+): an older git echoes an option it does not know and exits 0, so the
# newer form would name no file there and the mark would never be made.
fetched_mark() {
  local dir
  dir=$(git -C "$CHECKOUT_REPO" rev-parse --git-dir 2>/dev/null) || return 1
  case "$dir" in /*) ;; *) dir="$CHECKOUT_REPO/$dir" ;; esac
  echo "$dir/smd-workrunner-fetched"
}
fetched_within_a_day() {
  local mark
  mark=$(fetched_mark) || return 1
  python3 -c 'import os, sys, time; sys.exit(0 if time.time() - os.path.getmtime(sys.argv[1]) < 86400 else 1)' \
    "$mark" 2>/dev/null
}
on_mains_history() { git -C "$CHECKOUT_REPO" merge-base --is-ancestor HEAD origin/main 2>>"$CHECKOUT_ERR"; }
checkout_to_main() {
  local branch detached="" what=main
  branch=$(git -C "$CHECKOUT_REPO" symbolic-ref -q --short HEAD 2>/dev/null)
  [ -z "$branch" ] && [ "${CHECKOUT_DETACHED_OK:-}" = 1 ] && git -C "$CHECKOUT_REPO" rev-parse -q --verify HEAD >/dev/null 2>&1 \
    && detached=1 what="detached HEAD"
  [ "$branch" = main ] || [ -n "$detached" ] \
    || { checkout_stuck "checkout is on ${branch:-a detached HEAD}, not main"; return 1; }
  git -C "$CHECKOUT_REPO" diff --quiet HEAD 2>>"$CHECKOUT_ERR" \
    || { checkout_stuck "checkout has changes to tracked files"; return 1; }
  if fetch_origin; then
    on_mains_history || { checkout_stuck "${what} has commits origin/main does not"; return 1; }
    if requests_running && fetched_within_a_day; then
      echo "$(checkout_stamp) not moved: a request runs from this checkout, running on $(checkout_head)" >> "$CHECKOUT_LOG"
      return 0
    elif [ -n "$detached" ]; then
      git -C "$CHECKOUT_REPO" checkout -q --detach origin/main >>"$CHECKOUT_ERR" 2>&1 \
        || { checkout_stuck "detached HEAD could not be moved to origin/main"; return 1; }
    else
      git -C "$CHECKOUT_REPO" merge --ff-only -q origin/main >>"$CHECKOUT_ERR" 2>&1 \
        || { checkout_stuck "main could not be fast-forwarded to origin/main"; return 1; }
    fi
    touch "$(fetched_mark)"
  else
    fetched_within_a_day || { checkout_stuck "fetch failed, and no fetch has worked for a day"; return 1; }
    on_mains_history || { checkout_stuck "fetch failed, and ${what} has commits origin/main does not"; return 1; }
    echo "$(checkout_stamp) fetch failed, running on $(checkout_head)" >> "$CHECKOUT_LOG"
  fi
}
