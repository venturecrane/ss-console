#!/bin/bash
# Entrypoint for smd-ops and every client ops workspace (ops-<slug>): make the
# volume a usable home for the ops user, start cron, then stay up until the ops
# user asks the Machine to stop. No network service is started: the Machine is
# reached only over Fly's private network (fly ssh console).
set -euo pipefail

HOME_DIR=/home/ops
chown ops:ops "$HOME_DIR"
chmod 0700 "$HOME_DIR"
for d in .ssh .config dev bin logs state inbox locks; do
  install -d -o ops -g ops -m 0700 "$HOME_DIR/$d"
done
# A copy of an image script left in ~/bin shadows the image's (ss-env puts ~/bin
# first): point each one at the image copy (bin/ops-home-bin-sync, 2026-11-09).
/opt/ops/bin/ops-home-bin-sync /opt/ops/bin "$HOME_DIR/bin"
if [ ! -f "$HOME_DIR/.bashrc" ]; then
  cat > "$HOME_DIR/.bashrc" <<'EOF'
export PATH="$HOME/bin:/opt/ops/bin:$HOME/.local/bin:$PATH"
export SS_ENGAGEMENTS_DIR="$HOME/dev/engagements"
export TZ=America/Phoenix
[ -f "$HOME/.ops-env" ] && . "$HOME/.ops-env"
EOF
  chown ops:ops "$HOME_DIR/.bashrc"
fi
grep -q /opt/ops/bin "$HOME_DIR/.bashrc" || echo 'export PATH="$HOME/bin:/opt/ops/bin:$PATH"' >> "$HOME_DIR/.bashrc"
# The claude shim (/opt/ops/bin/claude) must be the `claude` every shell finds.
# Later .bashrc lines prepend ~/.npm-global/bin (ops-crane-install) and the tools
# venv, and Claude's auto-updater installs a copy into ~/.npm-global: on
# 2026-10-19 that copy shadowed the shim and a workspace session ran on the
# client's own Anthropic key. So the LAST line of .bashrc puts the shim first,
# re-asserted every boot.
# Login shells (ops-start ends in `exec bash -l`) read only ~/.bash_profile.
[ -f "$HOME_DIR/.bash_profile" ] || { echo '[ -f "$HOME/.bashrc" ] && . "$HOME/.bashrc"' > "$HOME_DIR/.bash_profile"; chown ops:ops "$HOME_DIR/.bash_profile"; }
sed -i '/# smd: claude shim first/d' "$HOME_DIR/.bashrc"
echo 'export PATH="/opt/ops/bin:$PATH"  # smd: claude shim first' >> "$HOME_DIR/.bashrc"

# A client workspace (OPS_WORKSPACE=<slug>, set by bin/ops-workspace).
#  * /etc/smd-ops-workspace is the marker the laptop tripwire
#    (client-data-guard.mjs) reads to know it is NOT on a laptop.
#  * The workspace's own secrets (Fly secrets, present only in this process's
#    environment) are written to ~/.ops-secrets for the ops user's shells. The
#    client's own Anthropic key in it (from OPS_TOOL_ANTHROPIC_API_KEY) is what
#    makes this Machine a client workspace: the claude shim (/opt/ops/bin/claude)
#    runs everything code starts on that key (the Captain, 2026-12-11: "yes, move
#    the workspace to API billing"), and only a hand-work session ops-start opens
#    on his plan accounts (2026-12-13, ~/.claude-oauth below). It hands this file
#    to Claude's Bash tool (CLAUDE_ENV_FILE), so the tools it runs get the same
#    key and the seat token. The walled agent (bin/workrunner-agent) reads the
#    key from here too, as root.
if [ -n "${OPS_WORKSPACE:-}" ]; then
  printf '%s\n' "$OPS_WORKSPACE" > /etc/smd-ops-workspace
  umask 077
  {
    for v in OPS_WORKSPACE OPS_SEAT_APP OPS_SEAT_TOKEN_EXPIRES FLY_API_TOKEN CRANE_CONTEXT_KEY OPS_HC_URL; do
      [ -n "${!v:-}" ] && printf 'export %s=%q\n' "$v" "${!v}"
    done
    [ -n "${OPS_TOOL_ANTHROPIC_API_KEY:-}" ] && printf 'export ANTHROPIC_API_KEY=%q\n' "$OPS_TOOL_ANTHROPIC_API_KEY"
    printf 'export SMD_MC_DATA=%q SMD_FR_DATA=%q\n' "$HOME_DIR/work/medchron" "$HOME_DIR/work/filereview"
  } > "$HOME_DIR/.ops-secrets"
  umask 022
  chown ops:ops "$HOME_DIR/.ops-secrets"
  grep -q ops-secrets "$HOME_DIR/.bashrc" || echo '[ -f "$HOME/.ops-secrets" ] && . "$HOME/.ops-secrets"' >> "$HOME_DIR/.bashrc"
  install -d -o ops -g ops -m 0700 "$HOME_DIR/work" "$HOME_DIR/work/medchron" "$HOME_DIR/work/filereview" "$HOME_DIR/ledger"
  [ -f "$HOME_DIR/.crontab" ] || install -o ops -g ops -m 0600 /opt/ops/crontab-workspace "$HOME_DIR/.crontab"
  # The walled user the work runner's agent runs as (bin/workrunner-agent; the
  # user is named for the drafting finisher, removed 2026-12-12). Its job dir is
  # a bind mount of a directory on this volume, so the matter text it reads
  # stays on the encrypted volume while that user still cannot enter /home/ops.
  # A failed mount is logged and the self-test fails on it (bin/finisher-walls
  # checks mountpoint); the boot goes on. ~/finisher/claims holds the work
  # runner's claims (bin/ops-finisher-claim).
  if id finisher >/dev/null 2>&1; then
    install -d -o finisher -g finisher -m 0700 "$HOME_DIR/finisher-jobs"
    install -d -o ops -g ops -m 0700 "$HOME_DIR/finisher" "$HOME_DIR/finisher/claims"
    mountpoint -q /home/finisher/jobs || mount --bind "$HOME_DIR/finisher-jobs" /home/finisher/jobs \
      || echo "finisher: bind mount of $HOME_DIR/finisher-jobs failed; the work runner's agent is not on the volume"
  fi
  # Claude's auto-mode rules for this workspace (bin/ops-workspace-automode,
  # 2026-11-24): without them the classifier refused every hand answer on the
  # client's seat. The autoMode key is replaced every boot from the image's
  # template; other settings keys are kept; a malformed settings.json is left
  # alone and logged, and the boot goes on.
  [ -d "$HOME_DIR/.claude" ] || install -d -o ops -g ops -m 0700 "$HOME_DIR/.claude"
  if /opt/ops/bin/ops-workspace-automode /opt/ops/workspace-automode.json "$HOME_DIR/.claude/settings.json"; then
    chown ops:ops "$HOME_DIR/.claude/settings.json"
  else
    echo "ops-workspace-automode did not install the autoMode rules (exit $?); booting on"
  fi
fi

# The Captain's Claude account tokens (CLAUDE_OAUTH_TOKEN_<letter>) go to
# ~/.claude-oauth, which only the claude shim reads. Never into ~/.ops-secrets:
# the tools source that. Absent tokens remove the file, so the shim falls back
# to the stored /login (a client workspace's: to the client's key). smd-ops gets
# them from /ss through crane and ss-env instead. A client workspace gets them as
# Fly secrets (bin/ops-workspace) for its hand-work sessions only (the Captain,
# 2026-12-13); the shim keeps everything else there on the client's key. The file
# is ops's own, 0600, inside a home the walled finisher user cannot enter.
oauth_vars=$(compgen -v CLAUDE_OAUTH_TOKEN_ | grep -E '^CLAUDE_OAUTH_TOKEN_[A-Z]$' || true)
if [ -n "${OPS_WORKSPACE:-}" ] && [ -z "${OPS_TOOL_ANTHROPIC_API_KEY:-}" ]; then
  # A client workspace that has lost its key fails closed for everything but hand work: the shim and the
  # walled agent refuse to start Claude and the selftest fails until OPS_TOOL_ANTHROPIC_API_KEY is set again.
  echo "!!! CLIENT WORKSPACE WITH NO CLIENT KEY: OPS_TOOL_ANTHROPIC_API_KEY is not set; nothing but a hand-work session will start Claude here. Set the Fly secret and restart." >&2
fi
if [ -n "$oauth_vars" ]; then
  umask 077
  {
    for v in $oauth_vars; do
      # an if, not &&: an unset last token must not end the group non-zero under set -e. A token copied out
      # of a terminal can carry the line it wrapped at: whitespace is taken out as it is staged.
      t="${!v:-}"; t="${t//[$'\r\n\t ']/}"
      if [ -n "$t" ]; then printf 'export %s=%q\n' "$v" "$t"; fi
    done
  } > "$HOME_DIR/.claude-oauth"
  umask 022
  chown ops:ops "$HOME_DIR/.claude-oauth"
else
  rm -f "$HOME_DIR/.claude-oauth"
fi

# The ops user's crontab is kept on the volume and re-installed each boot. The
# limit watcher (bin/ops-claude-failover) is added to it here, on every Machine
# (smd-ops and each workspace), so a volume whose crontab predates it gets it.
if [ -f "$HOME_DIR/.crontab" ] || [ -n "${OPS_WORKSPACE:-}" ]; then
  touch "$HOME_DIR/.crontab"; chown ops:ops "$HOME_DIR/.crontab"
  grep -q ops-claude-failover "$HOME_DIR/.crontab" || cat >> "$HOME_DIR/.crontab" <<'EOF'
# Move a Claude session stuck at its account's usage limit to the other account.
* * * * * /opt/ops/bin/ops-claude-failover >> /home/ops/logs/claude-failover.log 2>&1
EOF
  # The stall watch (bin/ops-task-nudge) runs on client workspaces only, and a
  # workspace's crontab is copied from the image on its first boot only, so a
  # volume made before the watch existed gets the line here.
  if [ -n "${OPS_WORKSPACE:-}" ]; then
    grep -q ops-task-nudge "$HOME_DIR/.crontab" || cat >> "$HOME_DIR/.crontab" <<'EOF'
# Tell a handed-off task's session that stopped at its prompt with no outcome to carry on.
*/5 * * * * /opt/ops/bin/ops-task-nudge >> /home/ops/logs/task-nudge.log 2>&1
EOF
    grep -q ops-monitor "$HOME_DIR/.crontab" || cat >> "$HOME_DIR/.crontab" <<'EOF'
# Keep the monitor agent running while a firm job request waits for it.
*/5 * * * * /opt/ops/bin/ops-monitor >> /home/ops/logs/monitor.log 2>&1
EOF
    grep -q ops-library-keeper "$HOME_DIR/.crontab" || cat >> "$HOME_DIR/.crontab" <<'EOF'
# Keep the firm's Document Library stocked with each attorney's own finished papers (off unless switched on).
23 * * * * /opt/ops/bin/ops-library-keeper >> /home/ops/logs/library-keeper.log 2>&1
EOF
    grep -q ops-control "$HOME_DIR/.crontab" || cat >> "$HOME_DIR/.crontab" <<'EOF'
# Work on the requests the firm's Operator offers (nothing where the workspace has no control set up).
* * * * * /opt/ops/bin/ops-control >> /home/ops/logs/control.log 2>&1
EOF
  else
    # smd-ops only: the tick (bin/ops-finisher-tick) wakes client workspaces
    # from here; a client workspace never runs it. Its line is the image's copy
    # of operator/ops-machine/crontab's, the one home of its schedule: a volume
    # crontab with no tick line at all gets it, and one with another live line
    # for it (the every-10-minutes line before 2026-12-15) has that line
    # replaced. A tick line commented out is the emergency stop
    # (docs/runbooks/operator/finisher.md "Stop it"): it counts as present and
    # the file is left as it is, so the stop holds across a reboot.
    tick_line=$(grep -E '^[^#]*ops-finisher-tick' /opt/ops/crontab 2>/dev/null | head -1)
    if [ -n "$tick_line" ] && ! grep -qxF "$tick_line" "$HOME_DIR/.crontab"; then
      if grep -qE '^[^#]*ops-finisher-tick' "$HOME_DIR/.crontab"; then
        awk -v l="$tick_line" '/^[^#]*ops-finisher-tick/ { if (!d) print l; d = 1; next } { print }' \
          "$HOME_DIR/.crontab" > "$HOME_DIR/.crontab.new" && mv -f "$HOME_DIR/.crontab.new" "$HOME_DIR/.crontab"
      elif ! grep -q ops-finisher-tick "$HOME_DIR/.crontab"; then
        printf '%s\n%s\n' "# Start the work runner for a job waiting on a seat (docs/runbooks/operator/finisher.md)." \
          "$tick_line" >> "$HOME_DIR/.crontab"
      fi
      chown ops:ops "$HOME_DIR/.crontab"
    fi
  fi
  crontab -u ops "$HOME_DIR/.crontab"
fi
service cron start >/dev/null

# Stay up until ops-idle-stop (run by the ops user) asks for a stop. Exiting 0
# stops the Machine (restart policy on-failure); `ops <client>` or the daily
# sweep starts it again. The volume, and everything on it, is untouched.
rm -f "$HOME_DIR/state/stop-requested"
while [ ! -f "$HOME_DIR/state/stop-requested" ]; do sleep 20; done
rm -f "$HOME_DIR/state/stop-requested"
echo "stop requested by ops-idle-stop; exiting"
exit 0
