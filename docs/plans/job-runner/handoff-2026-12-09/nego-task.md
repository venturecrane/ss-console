The negotiation watch's $0 hold-and-check on the documents the old negotiation lane held, before the Captain switches negotiation on for the firm (Captain, 8:50 AM MST 2026-12-09). Report codes, counts and file ids only.

READ-ONLY TOWARD THE FIRM, without exception: no Negotiation Details entry, no email or notice of any kind, nothing written to Smokeball or to the seat. Every run is a dry sitting. If any command you are about to run could enter, send or write, do not run it; write the outcome with the reason instead.

Read first: operator/bin/negotiation-proof.py and operator/bin/lib/negotiation_proof.py (the scorer and the key's shape), operator/workrunner_adapters/negotiation_sitting.py and seat_negotiation.py, PR #4470's description, and the negotiation lane's held state on the seat (/opt/data/jobs/negotiation/state/held.json per .claude/rules/removal-layers.md).

1. Bring ~/dev/ss-console to origin/main and refresh the jobs venv.
2. The set: the documents the old lane held, as `seat_job --dry --negotiation --held` reads them. Count them and list file ids by matter. (The laptop was told 149; report the count you find and say if it differs.) Do not add or drop documents by judgment.
3. The answer key: two independent readers (two separate agents that do not see each other's work), each deciding per document from the document itself what, if anything, should be entered on the matter's Negotiation Details (offer, demand or acceptance; amount; date; which plaintiff's tab on a joint matter) and whether one notice is owed. Where they disagree, a third reader decides and the disagreement is listed. Write the key in the scorer's shape (load_key).
4. Three dry runs: `seat_job --dry --negotiation --held --out <run folder>` three times into three folders, on the subscription worker.
5. Score: `python3 operator/bin/negotiation-proof.py <key folder> <run1> <run2> <run3> --json <file>`. Report the verdict, every problem line (codes and file ids), and per run: entered rows, notices that would be sent, rows surfaced to SMD, and run time and usage.
6. Write PROGRESS: lines as you go.

Outcome: the set count, the key's disagreements count, the scorer's verdict and problem lines, and what a firm would have received (entries and notices, counts) on each run. If anything stopped a run, the code.
