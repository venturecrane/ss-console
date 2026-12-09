The $0 practice run of the records kind (`matter_documents`, PR #4489) on the firm's real records requests, before any seat code is built. Captain's go 2026-12-09. Report codes, counts and file ids only, never document words.

READ-ONLY TOWARD THE FIRM: nothing sent, filed or written to the seat or Smokeball. The kind's only effect is a staged record written to a file in this workspace.

Read first: docs/plans/job-runner/map.md; operator/connectors/_contract/records_contract/{picks,pages,matters,replies}.py; operator/packs/law_ca/matter_documents/job.py; operator/workrunner_adapters/rehearse_job.py and records_rehearsal.py.

1. Bring ~/dev/ss-console to origin/main (it must contain #4489), refresh the jobs venv, and reinstall the contract package from the checkout (`pip install --no-deps --force-reinstall <checkout>/operator/connectors/_contract`); test_matter_documents.py's fixture tells you if it is stale.
2. The four real records requests since 2026-11-09 (the seat's request index / records ledger; job dirs are wiped at 72 hours). For each: the request's words and subject, its matter, and what SMD actually sent if anything (close rows, Sent Items).
3. ANSWER KEYS FIRST, before any run: for each request, one reader that never sees any run writes from the matter's file listing which file (and pages, only if the request states them) each item should get, or which could-not line. For the one delivered request, compare with what was sent and note differences.
4. Made-up asks: about thirty, written by a second reader from real listings in the words a paralegal would use (not file-name words), each with its key written before any run. Cover: loose names, two similar files, plurals, stated page lists, a page phrase that cannot be read, an internal paper named and not named, a document not in the file, a request naming two matters.
5. Run `python -m workrunner_adapters.rehearse_job --kind matter_documents ...` for every case on the subscription worker.
6. Score against the keys. BAR: all four real requests fully delivered (every item attached as keyed or answered with the keyed line); zero wrong documents; zero wrong pages; zero internal papers attached unnamed; zero items silently dropped; and on the made-up set at least 85% fully delivered. Also run the matter-number reader (records_contract.matters.named) on all four real emails and report what it returns against the true matter (this confirms the firm's number format).
7. Report per case: outcome per item, files picked by id, agreement, MET/NOT MET; totals; run time and cost per case from the runner's meter. For every miss: the case, the item number and the failure class, no words.
8. Write PROGRESS: lines as you go.
