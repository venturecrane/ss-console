# Litigation status list on the rebuilt runner: revised design (after critique; every point adopted)

A lane sitting, copying the negotiation shape: agents only name; the seat's code decides and writes the workbook, per-case copy and print-out. Only `litigation-status` moves; deadlines, reassign and discovery12 stay on the old route; an envelope with `report` set is never offered and kind_of refuses it.

Schedule: the routine is the cron row (off for ashton-price, the firm's enable act); each run is one job. For a scheduled trigger every ending other than delivered or continue ends the seat row failed, including a wait on SMD. Before a scheduled submit queues a job, an older scheduled take of the same scope is ended failed `superseded`, inside the broker's submit (litigation_ledger.submit refuses a new job while one of the same scope is queued or running, :392-401; ending a take is root's).

Kind litigation_status: plan (code: the seat's plan kept as inputs), read (agent, paid: for each matter two independent runs, each naming every dated event with file, page and quoted words, including vacated and continued hearings; a third run only where they differ), stage (code: one effect stage_record with namings and the sha256 of each file each read was given).

Admission rule, three outcomes per event (jobs/litigation/decide.py, pure):

- Agreed: both reads name the same event and date, and code finds the quoted words on the cited page containing that date; the same event and date in two different files counts. Prints the value.
- Named by neither: absent. For a full read, absence stands only when code proves both reads were given every file on the matter (inventory against the sha256 list each read was handed). Prior value carried; with none, "Not in file".
- Named by either, not admitted: status_unclear (defstatus.py:276), prints "Unclear", never carried.
  Scan, per page: a page with no text layer; a value read from one is admitted on two reads' agreement alone and carries "(read from scan)" in the cell. Code picks the next court date from named events. Parity: "two reads disagreed" counts as explained (parity.py). The rule_settlement hold stays (gates.py:330-337).
  First-run rule: no case is re-read because the rule changed; stored values stand until a case is read; only a full read meets the stricter rule whole; the rehearsal reports how many of ~230 cases would print Unclear on a first full run.
  A case not re-read this run (read failed twice): prints the date of its last good read, is not re-derived against today, is counted in the reply sentence, pages SMD each time, prints "not read" when never read.

PR 1 (this build): the reading and its practice run, no seat change, nothing switchable:

- packs/law_ca/kinds/litigation_status/* (copy the shape of negotiation_offers and the records kind matter_documents).
- packs/law_ca/litigation/{job.py, reads.py, briefs/read_v1.txt}.
- runners/jobs/jobs/litigation/decide.py: the three outcomes, the page check, scan marks, the court-date choice, the every-file proof. Pure.
- rehearse_job.py: --kind litigation_status on the default subscription worker.
- Unit tests: each outcome; the same event across two files; a quote not on its page; a scan mark reaching the cell; a vacated hearing; absence without the every-file proof; a disagreement passing parity; a stale case's printed date; planted wrong dates and planted off-page quotes refused.

Later: PR 2 seat (ledger release edge and supersede in submit; three verbs rows; reply_text sends in code; delivered_wording sentence for the count not re-read; parity explained code; jobs/litigation/{workspace_job, plan_by_workspace, enter_by_workspace}.py; the Captain's call: one fixed sentence to the firm when no case fits the scope or a name cannot be matched, never recorded as a delivered list). PR 3 workspace (seat_litigation, litigation_sitting, sitting_lanes row, per-trigger stop policy, candidates LITIGATION, lane_python, dry_sitting --litigation). PR 4 switch (revoke litigation-status only).
