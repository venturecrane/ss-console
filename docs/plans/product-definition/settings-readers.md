# One way to read a client's settings

The Captain, 2026-12-27: while we touch code we consolidate and groom the area. The rename in `client-settings.md` showed
about 45 places that parse `customer.yaml` by hand instead of through `seat_config`. They end as one reader per language.
It follows the both-names step as its own changes, so a fault can be told apart. Counted by reading the code, 2026-12-27.

Each reader keeps its own answer on a missing, unreadable, malformed or empty file. The proof is the caller table
(`operator/contracts/seat-config-callers.json`) before and after, over the eight Operators' real files.

| Group | What                                                                                                                                                                                                                                                                                                                                        | Restarts seats |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| 0     | Done (#4935). The caller table sees every reader, the ones inside shell scripts included, and its rows are named by file and function, not by position. Most of its files are on the list that decides whether an image is built, so merging it builds one and restarts the seats                                                           | yes            |
| 1     | Done. The broker: `enrollment_verbs`, `msgraph_reply_files`, `sender_enrollment_cli`, `drafting_intake`; one `operator_library_number` in place of three, and one walk to a skill's settings (`medchron_ledger.skill_settings`) in place of three                                                                                           | yes            |
| 2     | Done. `logic_in_code`: the source's parse call only, then its two generated copies                                                                                                                                                                                                                                                          | yes            |
| 3     | Done. `capabilities`, with the two callers that loaded it as a lone file; `seat_doc` dropped its extra translation                                                                                                                                                                                                                          | yes            |
| 4     | Done, but for the walk over enabled skills (below). Boot and seat checks: `webhook_reconcile`, `ensure-disabled-skills`, `ensure-operator-identity`, the two Microsoft probes, `bootstrap.sh`, `seat-checks.sh`, `selftest.sh`, `entrypoint-marketing.sh`. The other two `ensure-*` read Hermes' own `config.yaml`, not a client's settings | yes            |
| 5     | Skills: `skill_helpers`, `pre_run_gate` and their generated copies; the load block repeated in four `pre_run.py` files moves to `skill_helpers`                                                                                                                                                                                             | no             |
| 6     | Laptop shell: one command on the shared reader for the four provisioning scripts, the smoke test and the two in `bin/`; one home for machine size and "the connector with this backend"                                                                                                                                                     | no             |

Groups 1 to 4 go in one image release, so seats restart once for them. Group 5 follows once that image is live on every running
seat, because a skills release does not check that the image carries the shared reader.

## Stays as it is

- `bootstrap/validate.py`, `scripts/lib/seat-spec-compile.ts`, `scripts/validate-customer-yaml.ts` and
  `scripts/lib/pending-config.ts` need the file as written.
- `bin/lib/evidence.py` and `bin/lib/decommission_archiver.py` show the client's own file, in the client's own words.
- `templates/lane-memory-caps-probe.py` serves older job bundles until none are running.
- `selftest.sh` and the seat check `omitted-skills-absent` walk the enabled skills themselves: on a malformed `personas` they fail, where `capabilities.enabled_skills` skips it, and "cannot tell" would become "no skill enabled".

## Watch

- `logic_in_code` observes on a missing or empty file and enforces on an unreadable or malformed one. Folding those
  together would turn enforcement off without a word.
- `capabilities` answers "nothing" for an empty file; the shell checks read that as "no skill enabled".
- In a skill, a failed import of the shared reader must not read as "the client set nothing".
