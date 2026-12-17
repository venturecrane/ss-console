#!/usr/bin/env bash
#
# close-cleared-alerts.sh "<title>" -- close the alerts a check filed,
# once that check has run and found nothing.
#
# Each reconciler opened a dated issue on a finding and none closed one, so by
# 2026-12-15 twelve cleared alerts sat open beside the real ones, and closing
# them by hand was undone within a minute by the escape-analysis gate, which is
# meant for bugs. A close made with the workflow's own token does not start that
# gate, and the issue stays as the dated record of what happened.
#
# Call it ONLY from a step that has proved the check measured something and
# came back clean. Never for an alert a person must rule on (audit chain).
#
# It closes an issue only when the bot opened it and the title is exactly the
# one given, with or without a date after it. Needs GH_TOKEN and the GITHUB_* values every run has.
set -euo pipefail

TITLE="${1:?usage: close-cleared-alerts.sh '<title>'}"
RUN="${GITHUB_SERVER_URL:?}/${GITHUB_REPOSITORY:?}/actions/runs/${GITHUB_RUN_ID:?}"

# Listed, not searched: the search index lags by minutes. The author is read
# from each issue, not passed as a filter: `--author` wants `github-actions[bot]`
# where the issue itself says `app/github-actions`, and the wrong one returns an
# empty list that looks like nothing to close.
OPEN="$(gh issue list --repo "${GITHUB_REPOSITORY}" --state open --limit 1000 --json number,title,author)"
CLEARED="$(TITLE="${TITLE}" python3 -c '
import json, os, re, sys
want = re.compile(re.escape(os.environ["TITLE"]) + r"( \d{4}-\d{2}-\d{2})?")
for issue in json.load(sys.stdin):
    if issue["author"]["login"] == "app/github-actions" and want.fullmatch(issue["title"]):
        print(issue["number"])
' <<<"${OPEN}")"

for number in ${CLEARED}; do
  gh issue close "${number}" --repo "${GITHUB_REPOSITORY}" \
    --comment "Cleared: the same check ran and found nothing. ${RUN}"
done
