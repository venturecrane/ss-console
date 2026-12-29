"""A script that sources one file per word of a loop builds the file's name as it runs, so nothing that looks for the
file's name finds it there: a renamed file is missed until an Operator starts, or is provisioned, and stops.

Each such loop is run here by bash itself, with sourcing a file replaced by saying which file it is."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
#: Runs every one-line sourcing loop of script $2 with every kind of work on; a path in the image is said as the file
#: of this tree the Dockerfile copies there.
RUN = r"""
set -euo pipefail
. "$1/templates/_work-kinds.generated.sh"
BIN_DIR="$1/bin"
lane_on() { :; }
say() {
  case "$1" in
    /app/*) awk -v to="$1" -v root="$OPERATOR" '$1 == "COPY" && $3 == to { print root "/../" $2; found = 1 }
              END { if (!found) print to " (no COPY line)" }' "$OPERATOR/templates/Dockerfile" ;;
    *) echo "$1" ;;
  esac
}
OPERATOR="$1"
loops="$(grep -E '^for [A-Za-z_]+ in .*; do .*(\.|source) "[^"]*\$\{[A-Za-z_]+\}[^"]*"; done$' "$2")"
function source { say "$1"; }
function . { say "$1"; }
eval "$loops"
"""


@pytest.mark.parametrize("script", ["templates/entrypoint.sh", "bin/provision-customer.sh"])
def test_every_file_a_loop_sources_is_there(script: str) -> None:
    """MUTATION: rename one file, or one word of the loop, and this fails."""
    said = subprocess.run(  # noqa: S603 - this tree's own loops, their sourcing replaced
        ["/bin/bash", "-c", RUN, "bash", str(OPERATOR), str(OPERATOR / script)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(said) > 3
    assert [f for f in said if not Path(f).is_file()] == []
