# Chronology written visit first: map

**Closed 2026-12-21: superseded by docs/plans/document-deliverables/map.md.**

Goal (Captain's go, 12-03 5:00 PM MST): a firm's chronology states each visit
once, from every print of it in the records, with nothing lost; every visit is
kept, the accident's treatment first and earlier or unrelated history after; it
is more accurate than the vendor's. First use: the A&P redo of job 01M8TBR8.

Why this replaces the per-window writer: the records print one encounter in up
to five files, read differently, so copies are not found page by page; one page
can carry several visits (therapy notes reprint earlier sessions). Writing each
visit once from all its sections, by hand on six A&P visits, cut 83% of the
words with every vendor fact kept (CHRON-VISITFIRST-1203-RESULT, workspace).
The earlier path (`visit_once`, composing after the windows wrote) stays for
nothing: it is replaced, not kept beside.

## Pieces, in order

1. **Each visit written once.** A chronology job cuts every visit out of the
   pages by its own date line, gathers every print of it, and writes the visit
   once from all its sections; code checks every number and every negation in
   the entry against the sections it cites. A replay of a saved job produces
   the whole chronology this way. State: built (cutting, packets, page
   labels, checks); cutting proven at $0 on the A&P job (12-04: 5 of 6 hand
   visits whole, every vendor date in its visit, projected 61k words against
   the vendor's 21.6k and today's 293k). Left: the checks' false-hold run, the
   whole-job replay, merge and release.
   Each visit written from a fact list (12-05): built; scored on two matters,
   it met the accuracy bar on both (1 key fact missing of 816, 3 wrong of 778
   sentences); entries ran over hand length, cut since by stating a fact once,
   one page reference a paragraph and lists written as lists.
   Running on the A&P seat since 12-05 (fact-list writer, redo from kept
   files, no-fact visits left out). Later stages (page checks, final review,
   resume without re-buying) fixed and walked at $0 on the paused redo's copy.
2. **Accident treatment first.** The chronology puts the visits for the
   accident in the request first and the earlier or unrelated history in its
   own section after, nothing dropped. Visits outside the accident treatment
   are short entries (date, place, main finding, page); undated non-clinical
   pages are one line each with their page. State: designing.
3. **The A&P redo.** Job 01M8TBR8's chronology is redone with pieces 1 and 2,
   proven at $0 in the workspace against the vendor key (every vendor fact
   present, no visit repeated, every number and negation traced to its page),
   then run once and filed with one message to the attorney.
   State: running (12-05): every visit written and saved; paused before the
   page checks; resumes once the later-stage fixes are on the seat, holds
   before filing for the sample check, then files.

## Contract for piece 1 (/wired, 12-03)

Sentence: when a firm asks for a chronology (or the Operator redoes one), the
document filed in the matter states each visit once, written from every print
of it in the records, and every number and negation in an entry is found on a
page that entry cites.

Terminal seam: the chronology file the job files into the matter's folder.

Client's ask: the attorney asked for the duplicates to be taken out and said
the detail is fine (A&P correspondence of 12-02, engagements repo; register
row for the A&P chronology redo). No client text here.

| #   | Gate                                                                                                                                       | Layer            | Owner                                  | Closable now?                                                                                                                                                                    |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------ | ---------------- | -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | The job cuts visits out of the pages and writes each once                                                                                  | repo             | agent                                  | yes                                                                                                                                                                              |
| 2   | Code checks numbers and negations per entry; a miss holds the job                                                                          | repo             | agent                                  | yes                                                                                                                                                                              |
| 3   | Every ending decided: delivered, held (which check, what the firm is told: nothing, the watch session answers), failed, stopped by the cap | repo             | agent                                  | yes                                                                                                                                                                              |
| 4   | Rehearsed at $0 on job 01M8TBR8's saved pages against the vendor key                                                                       | workspace        | agent                                  | yes (pages saved in the workspace copy; model calls are not $0, so the rehearsal runs the cutting and checks in code and the writing on saved answers or by a scripted stand-in) |
| 5   | Seat reports the release that contains it                                                                                                  | runtime          | agent, via the A&P coordinator session | yes                                                                                                                                                                              |
| 6   | The firm's chronology settings select the new writer on the seat                                                                           | runtime (config) | agent                                  | yes                                                                                                                                                                              |
| 7   | The hourly triage reads the job's ending                                                                                                   | runtime          | agent                                  | yes (existing triage reads every medchron job)                                                                                                                                   |

Unclosable now: none.
