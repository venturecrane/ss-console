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
# libreoffice-writer-nogui and the fonts (2026-12-16): the Worker and the Checker look at each document's
# rendered pages (their own instructions: soffice to PDF, then pdftoppm and pdfinfo from poppler-utils).
# Only the seat image had LibreOffice (operator/templates/Dockerfile), so every agent hunted for a converter.
# Liberation, Carlito and Caladea are metric-compatible with Times New Roman/Arial, Calibri and Cambria, so the
# page breaks are the ones Word lays out.
RUN command -v soffice >/dev/null || { echo "FATAL: soffice is missing (the documents' rendered pages)"; exit 1; }
# python3-docx: the work runner's walled agent builds and reads Word files with the system python3 as the
# finisher user (bin/walled-agent), which sees no venv and has no network to install anything. Its own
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
# smd-ops's schedule (bin/ops-schedule installs the one or the other, whole, at every boot).
COPY crontab /opt/ops/crontab
# A client workspace's Claude auto-mode rules; the entrypoint fills and installs
# them every boot (bin/ops-workspace-automode).
COPY workspace-automode.json /opt/ops/workspace-automode.json
# Some scripts have an old name too (old-names: `<old> <new>`, one a line), a link beside them made here: the build
# fails on a name that is taken and on a link that points at nothing.
COPY old-names /opt/ops/old-names
RUN chmod 0755 /opt/ops/bin/* \
 && while read -r old new; do ln -s "$new" "/opt/ops/bin/$old" || exit 1; done < /opt/ops/old-names \
 && if find /opt/ops/bin -xtype l | grep .; then echo 'a link in /opt/ops/bin points at nothing' >&2; exit 1; fi

# The walled user the agent runs as (bin/walled-agent,
# docs/runbooks/operator/finisher.md; named finisher until 2026-12-30, the same
# uid): no way into /home/ops (0700, the entrypoint), no fly or gh (both
# 0750 root:ops below, so ops and root still run them), and no sudo. Its job dir
# is a bind mount of /home/ops/finisher-jobs (the entrypoint), so client text
# stays on the encrypted volume. /var/lib/smd-walled holds root's record of
# the agent's canary (workrunner-canary.json). The flyctl tarball unpacks owned
# by uid 1001, this user's uid, so the binaries are chowned to root explicitly
# and the build fails if anything else outside its home carries that uid
# (2026-12-01: the self-test caught the user able to run fly).
RUN useradd --uid 1001 --create-home --shell /bin/bash walled \
 && install -d -o walled -g walled -m 0700 /home/walled/jobs \
 && install -d -o root -g root -m 0755 /var/lib/smd-walled \
 && chown root:ops /usr/local/bin/flyctl /usr/bin/gh \
 && chmod 0750 /usr/local/bin/flyctl /usr/bin/gh \
 && if find / -xdev -uid 1001 -not -path '/home/walled' -not -path '/home/walled/*' | grep -q .; then \
      echo 'a file outside /home/walled is owned by uid 1001 (walled); a tarball kept its uid' >&2; exit 1; fi
COPY finisher/settings.json /opt/ops/walled/
COPY finisher/sudoers /etc/sudoers.d/smd-walled
# The no-network runner (finisher/offline): root-owned and 0755, so the walled user runs
# it and cannot change it; bin/walled-agent allows python3 and four others only through it.
# /opt/ops/finisher is a link to its folder: the checkout still tells the agent to run it by that path.
COPY finisher/offline /opt/ops/walled/offline
RUN chmod 0644 /opt/ops/walled/settings.json \
 && chown root:root /opt/ops/walled/offline \
 && chmod 0755 /opt/ops/walled/offline \
 && ln -s walled /opt/ops/finisher \
 && chmod 0440 /etc/sudoers.d/smd-walled \
 && visudo -cf /etc/sudoers.d/smd-walled

# Root only for the entrypoint itself: it chowns the freshly mounted volume and
# starts cron, which runs the ops user's jobs AS ops. Every interactive session
# and scheduled job runs as ops (fly ssh console -u ops; crontab -u ops).
# nosemgrep: dockerfile.security.missing-user-entrypoint.missing-user-entrypoint
ENTRYPOINT ["/usr/local/bin/ops-entrypoint"]
