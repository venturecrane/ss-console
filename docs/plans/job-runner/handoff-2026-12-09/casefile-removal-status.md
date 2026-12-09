# Case-file removal (chore/retire-casefile-lane, head a22cb72ff; 58eeff90f is the removal): status

Self-serve seats: no change needed (brokery and captain-mark author no job lane; since ADR 0100 a seat with no lane boots no runner).
Removed: runner package jobs/casefile and casefile_lane.py, broker casefile_* files, overlay casefile tools, skill case-file-manager, entrypoint-casefile.sh, stage-casefile-inputs.sh, work_health_casefile.py, tests, handbook page case-file-manager.md, casefile goldens, the job-lanes and seat-layout entries, audit types, contracts, router class, seat config (ashton-price and ap-staging customer.yaml, lane-proofs, twin.yaml), docs. Generators run (gen-job-lanes, gen-seat-layout, capture-seat-config-callers, sprawl baselines down, overlay fixtures, module-size baseline, library_notice rehash).

NOT READY FOR PR. Do on the new machine:

1. Regenerate wire.json: run the host matrix with JOBS_WRITE_WIRE=1 JOBS_WRITE_HOST_GOLDENS=1, then test_wire_snapshot.py, then bin/goldens/wire-census.py (a partial run may have rewritten host-matrix files).
2. Regenerate in-place golden sets with JOBS_WRITE_KIT_GOLDENS=1 JOBS_WRITE_LANE_GOLDENS=1: lane_endings, paid_calls (incl. model-facts.json and model-facts-disagreements.json), firm_config, filing (cells.json), reader, task_puts; name each difference in that set's allowed-changes (helper cf_allow.py `<base> <family> <why>` was on the old laptop scratchpad; rewrite if needed).
3. Regenerate runners/jobs/tests/goldens/host_matrix_coverage.json (bin/goldens/host-matrix-coverage.py).
4. bin/goldens/golden-integrity.py --base 911ecfd3c and allowed-instrument-changes.json.
5. Full substrate pytest and both runner halves (stopped at 98% / 80% with 3 / 17 failures, likely the goldens).
6. CI vitest (70 local failures were 5 s timeouts under load ~200; 6 real ones fixed).
   Then review, PR, merge, release; close draft PR #3599 (the Captain's go to remove covers it).

Kept, by decision: root CLAUDE.md line 21 still lists the casefile lane (CLAUDE.md edits need the Captain's own instruction to the editing session); decommissioned smd-staging record; applied D1 migrations; boot-harness log fixtures; dated incident notes; casework_ledger item kinds medicals and event (existing rows); Smokeball medicals tools (combined post intake); sprawl snapshot; touch-map replay; immutable CASEFILE_* audit rows.

Runtime purge after release (Gone means gone; record a crane_verify probe per layer):

- Fly volume (ashton-price, ap-staging): rm -rf /opt/data/jobs/casefile /opt/data/jobs/casefile-queue /opt/data/jobs/casefile-jobs /opt/data/jobs/casefile-tick /opt/data/jobs/casefile-child.pid /opt/data/jobs/casefile-heartbeat.json; probe ls -d /opt/data/jobs/casefile*; ls /opt/data/profiles/*/skills/case-file-manager absent.
- /var/lib/smd-config/casefile* and casefile-broker-firm.yaml; probe ls -d.
- /opt/data/audit/audit.db tables casefile_jobs, casefile_lines, casefile_spend: drop with the broker stopped; probe .tables.
- lane-proofs.runtime.json case-file-manager.full/.recheck events: leave as history or revoke.
- R2 vaults/ashton-price/casefile/ and vaults/ap-staging/casefile/: aws s3 rm --recursive; probe aws s3 ls.
- D1 customer_configs re-sync on merge; probe config_json has no case-file-manager; operator_request_cards rows with job_lane='casefile' optional.
- Engagements repo operator/customers/ashton-price/casefile/ and ap-staging equivalent.
  Seat purges need ss-console-92's clearance (no root SSH on a live seat: find the non-root path).
