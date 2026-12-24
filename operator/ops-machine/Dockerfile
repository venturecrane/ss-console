# smd-ops: SMD's own operations machine (2026-10-16).
#
# WHY. Client operations (seat rebuilds, seat probes, chronology runs, the
# work-health triage agent) ran from the Captain's laptops, which therefore held
# every client seat's production keys and copies of client files. This Machine
# is where that work runs instead: one private Fly Machine, no public services,
# an encrypted volume for the ops user's home, driven by the Captain over Fly's
# private network (fly ssh / Remote Control) under his own Claude login.
#
# Tool versions are pinned to what the laptop ran on the day of the move, so the
# scripts behave the same. Bump them deliberately.
FROM docker.io/library/node:26-bookworm-slim AS node
FROM ghcr.io/astral-sh/uv:0.9.30 AS uv

FROM docker.io/library/debian:13.4

ARG FLYCTL_VERSION=0.5.27
ARG INFISICAL_VERSION=0.43.141
ARG GH_VERSION=2.102.0
ARG CLAUDE_CODE_VERSION=2.1.355

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git tmux jq ripgrep sqlite3 openssh-client less procps \
      python3 python3-venv python3-pip build-essential unzip cron gnupg sudo locales \
      poppler-utils chromium \
      python3-docx \
      libreoffice-writer-nogui fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
 && rm -rf /var/lib/apt/lists/*
# libreoffice-writer-nogui and the fonts (2026-12-16): a lead and its worker look at each document's rendered
# pages (finisher/lead-brief.md, worker-brief.md: soffice to PDF, then pdftoppm and pdfinfo from poppler-utils).
# Only the seat image had LibreOffice (operator/templates/Dockerfile), so every lead hunted for a converter.
# Liberation, Carlito and Caladea are metric-compatible with Times New Roman/Arial, Calibri and Cambria, so the
# page breaks are the ones Word lays out.
RUN command -v soffice >/dev/null || { echo "FATAL: soffice is missing (the leads' rendered pages)"; exit 1; }
# python3-docx: the work runner's walled agent builds and reads Word files with the system python3 as the
# finisher user (bin/workrunner-agent), which sees no venv and has no network to install anything. Its own
# canary, `workrunner-agent --canary`, failed "python-docx importable" on the first image that carried it
# (2026-12-07); the rehearsals had run as the ops user, whose tools venv has the library.

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY --from=uv /uv /uvx /usr/local/bin/

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && curl -fsSL "https://github.com/superfly/flyctl/releases/download/v${FLYCTL_VERSION}/flyctl_${FLYCTL_VERSION}_Linux_x86_64.tar.gz" \
      | tar -xz -C /usr/local/bin flyctl \
 && ln -s flyctl /usr/local/bin/fly \
 && curl -fsSLo /tmp/infisical.deb "https://github.com/Infisical/cli/releases/download/v${INFISICAL_VERSION}/infisical_${INFISICAL_VERSION}_linux_amd64.deb" \
 && curl -fsSLo /tmp/gh.deb "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.deb" \
 && apt-get install -y /tmp/infisical.deb /tmp/gh.deb \
 && rm -f /tmp/*.deb

# The ops user. Its home is the encrypted volume (fly.toml [mounts]); nothing
# client-related is written anywhere else on the Machine.
RUN useradd --uid 1000 --create-home --shell /bin/bash ops
COPY entrypoint.sh /usr/local/bin/ops-entrypoint
RUN chmod 0755 /usr/local/bin/ops-entrypoint
# The ops tooling ships in the image, so every workspace runs the reviewed copy
# (a file in ~/bin still wins, for smd-ops's hand-installed ones).
COPY bin/ /opt/ops/bin/
COPY crontab-workspace /opt/ops/crontab-workspace
# smd-ops's schedule: the entrypoint takes the finisher tick's line from it.
COPY crontab /opt/ops/crontab
# A client workspace's Claude auto-mode rules; the entrypoint fills and installs
# them every boot (bin/ops-workspace-automode).
COPY workspace-automode.json /opt/ops/workspace-automode.json
RUN chmod 0755 /opt/ops/bin/*

# The walled user the work runner's agent runs as (bin/workrunner-agent,
# docs/runbooks/operator/finisher.md; named for the drafting finisher, removed
# 2026-12-12): no way into /home/ops (0700, the entrypoint), no fly or gh (both
# 0750 root:ops below, so ops and root still run them), and no sudo. Its job dir
# is a bind mount of /home/ops/finisher-jobs (the entrypoint), so client text
# stays on the encrypted volume. /var/lib/smd-finisher holds root's record of
# the agent's canary (workrunner-canary.json). The flyctl tarball unpacks owned
# by uid 1001, this user's uid, so the binaries are chowned to root explicitly
# and the build fails if anything else outside its home carries that uid
# (2026-12-01: the self-test caught the user able to run fly).
RUN useradd --uid 1001 --create-home --shell /bin/bash finisher \
 && install -d -o finisher -g finisher -m 0700 /home/finisher/jobs \
 && install -d -o root -g root -m 0755 /var/lib/smd-finisher \
 && chown root:ops /usr/local/bin/flyctl /usr/bin/gh \
 && chmod 0750 /usr/local/bin/flyctl /usr/bin/gh \
 && if find / -xdev -uid 1001 -not -path '/home/finisher*' | grep -q .; then \
      echo 'a file outside /home/finisher is owned by uid 1001 (finisher); a tarball kept its uid' >&2; exit 1; fi
COPY finisher/settings.json finisher/reader-settings.json /opt/ops/finisher/
COPY finisher/sudoers /etc/sudoers.d/smd-finisher
# The work runner's no-network runner (finisher/offline): root-owned and 0755, so the finisher user runs
# it and cannot change it; bin/workrunner-agent allows python3 and four others only through it.
COPY finisher/offline /opt/ops/finisher/offline
RUN chmod 0644 /opt/ops/finisher/settings.json /opt/ops/finisher/reader-settings.json \
 && chown root:root /opt/ops/finisher/offline \
 && chmod 0755 /opt/ops/finisher/offline \
 && chmod 0440 /etc/sudoers.d/smd-finisher \
 && visudo -cf /etc/sudoers.d/smd-finisher

# Root only for the entrypoint itself: it chowns the freshly mounted volume and
# starts cron, which runs the ops user's jobs AS ops. Every interactive session
# and scheduled job runs as ops (fly ssh console -u ops; crontab -u ops).
# nosemgrep: dockerfile.security.missing-user-entrypoint.missing-user-entrypoint
ENTRYPOINT ["/usr/local/bin/ops-entrypoint"]
