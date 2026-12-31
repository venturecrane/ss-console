# Each visit stated once, composed from its pages (medchron `visit_once` stage)

**Closed 2026-12-21: superseded by docs/plans/document-deliverables/map.md.**

Status: approved by the Captain in words 2026-12-02 (the four-step plan: build the fix into the chronology job, redo the A&P chronology under a $120 hard cap, every later chronology right first time). Supersedes PR #4323 (code-only collapse, 3%).

## Why

A window is at most 12 pages of one file (`medchron/windows.py:45`) and writes its own write-up of a visit; `assemble` groups write-ups by date + 28 chars of provider (`stages/assemble.py:216-219`); `merge` drops only exact same-citation text (`stages/merge.py:135-149`). A visit spanning many pages and sources is written ~10 times: the delivered A&P chronology is 262k words, ~50% restated within entries. Editing finished prose failed three ways (code collapse 3%, whole-entry rewrite 7-10%, fact split 0%). Composing each visit once from its cited pages worked on the three worst visits, measured in the A&P workspace 2026-12-02:

| words   | delivered | composed + net | vendor |
| ------- | --------- | -------------- | ------ |
| visit A | 7,304     | 4,786          | 1,312  |
| visit B | 21,873    | 11,205         | 1,778  |
| visit C | 5,847     | 2,195          | 626    |

Code check against delivered: 0 lost numbers, 0 lost negation/hedge/side, 0 uncited pages. Reader after net still listed 17/17/0 missing facts (mostly who-recorded-it); whole-entry repair was rejected on visit B. Cost $18.33 for 278 page-citations incl. reader and vendor calls, about $0.066 per page cited.

## Design

**Placement.** New paid stage `visit_once` (composition tier, full lane only) between `merge` and `group`. `merge` unchanged except it also writes `merged_union.md` (same bytes as `merged.md`): the baseline. `visit_once` reads `merged_union.md`, `clusters.md`, `exhibit_map.json`, saved page text; rewrites `merged.md` via temp + rename; same entry count and order. Dag: `merge.invalidates=("visit_once",)`; `group` and `filter` require `visit_once`; `dag_update` reuses merge with `invalidates=()`.

**Form per job.** `form.json` gains `visits: once | each_writeup`, decided at first start: recorded value kept; a redo is `once`; a unit whose `group` is done (resumed across release) is `each_writeup` and the stage is a no-op; else firm setting `chronology.visits`, default `each_writeup`. With `each_writeup` the stage copies union to merged.md and exits 0 at $0.

**Eligible visit (code).** Cluster has >= 2 fragments; date line unlabelled (billing-date / year-not-stated never touched); union entry >= 400 words; every cited page has saved page text. Others pass through byte-identical, never a failure.

**Order and budget (code, before any call).** Eligible visits ordered by `words*(fragments-1)/fragments / (pages_cited*rate)`. Rate $0.066/page cited, re-priced after each visit at max(0.066, actual). Redo reserve = prior job ledger spend on every stage after merge, 100%. Compose budget = cap - spent - reserve; a visit starts only if its price fits; the rest are `not_selected`. `projection.stage_usd` row. `--dry-run` prints eligible, selected, not_selected (+words), page-citations, distinct pages, projected compose, reserve, total vs cap.

**Do-not-start (redo, $0).** prior applied edits (`entry_read.json`) / projected sentences (delivered outside selected + 0.6 x inside) > 8% (`entry_read.py:57` tripwire) -> refuse before spending.

**Per selected visit.**

1. Pages = every (exhibit, page) the union entry cites, ranges expanded; text from per-file text at page marks via `exhibit_map.json` (port `page_texts` from #4323 `stages/merge.py:336`). Pieces cut once per run: per file, pages cited by any selected visit, page order, 12 per piece. Answers saved under hash(prompt, model, page texts) so a recurring page set is paid once and a resume pays nothing twice.
2. Call A per piece -> JSON `[{t, pages:[ids], label, date}]`, label in history|exam|results|medications|procedures|assessment|plan|other. Model never writes citations. A fact is used for a visit only if one of its pages is cited by that visit and date is empty or equals the visit date.
3. Merge per label -> `[{t, from:[fact ids]}]`; citations = union of from-facts' pages. Label > 24,000 chars chunked, <= 2 reduce rounds. Bad reply: retry once, halve to depth 3, then facts unmerged. Rule 5: a merged sentence may cover at most one fact carrying >= 2 numbers or both left and right; otherwise those facts emit verbatim.
4. Invented test (model sentences only): every normalised number must appear in the text of a page it cites, else drop and count. Delivered paragraphs are never tested.
5. Compose (code): label -> firm heading by a fixed table in firm config (from `format.subsections`); canonical heading order; sentences in page order; consecutive sentences with equal citation sets form one paragraph; adjacent citations of one exhibit joined `(Exhibit 4 - p. 3, 15, 27)`; date line and provider name byte-equal to the union entry.
6. Code check vs union entry: every number/time/date (normalised, `values.fact_numbers` from #4323 plus dates and thousands separators), every negation/hedge/side token, every cited page.
7. Repair per heading with missing items, one round, same `{t, from}` shape.
8. Net (code): each delivered PARAGRAPH still carrying a missing item is put back whole with its citation under its own heading at its page-order position, deduplicated.
9. Reader, <= 2 rounds: delivered paragraphs numbered by code; reader returns ids of paragraphs holding any fact missing from the final, attribution included; code puts them back as in 8. Invalid id / unparsable after one retry -> visit keeps union entry.
10. Accept only if code check zero, last reader round empty, words did not grow, net+reader paragraphs <= 40% of final words. Else union entry, `fell_back` with reason.
11. Cross-heading repeats counted (equal numbers, word overlap >= 0.8), left in.

**First-three stop.** After the first three visits (largest repeaters), stop and hold, spending nothing more, if any fell back or words after/before > 0.70 (measured 0.52). Re-run cumulatively every 10th visit.

**Stage falsifier before exit 0.** entries out == clusters in; every cited (exhibit, page), bare exhibit and unresolved file citation of the union text present in output; date lines and provider names unchanged. A failing visit restored to union, `fell_back`.

**Record.** `runs/<unit>/visit_once.json`, counts only: eligible, selected, composed, fell_back by reason, not_selected (+words), ineligible, words before/after, net paragraphs, reader paragraphs, invented dropped, cross-heading repeats, dollars.

**Redo (#4315).** Render holds a redo when: no record; fell_back > 0; measured pages after > 0.85 x before. not_selected does not hold; its count rides the delivered row. Filter reuse keyed by cluster (date + provider key) + model + prompt hash + injuries. `merged_union.md`, `visit_once.json`, answer cache never seeded.

**Unchanged downstream.** coverage/exhibits read citation unions (falsifier keeps them); strip/remap read joined citations (`strip.py:198-210`, `exhibits.py:165-185`); condense only shortens (`condense.py:67-78`); entry read shows whole entry (`entry_read.py:245-262`); updates do not get the stage.

## Named risks (tests, invented values)

1. Page holds end of 12/30 note and start of 12/31: the 12/31 fact carries its date, not used for 12/30.
2. "Morphine 4 mg IV at 0810" (p.12) and "at 0940" (p.14): two numbers each, never merged.
3. Model writes "2:30 PM" for "1430": normalised equal; a number on no cited page drops the sentence and the delivered paragraph returns.
4. Largest visit: repair per heading; net+reader > 40% -> union entry, redo holds.
5. Budget runs out at visit 141 of 180: 39 not_selected, counted.
6. Prior 900 applied edits / 9,000 projected sentences: redo does not start.
7. A visit citing a file with no page text: ineligible, as written, no hold.
8. Billing-date entry: exactly as merged.
9. Job paused after group across the release: old form.
10. Reader flags "Vitals recorded by RN Alvarez": that paragraph returns.
11. A form with visits=each_writeup: merged.md byte-equal to merged_union.md, $0.

## Bill

PR 1: stage, prompts, form/config keys, projection, dag, goldens (this branch). PR 2: #4315 rebased (render gate on counts, dry-run, cluster-keyed filter reuse, seed lists). One jobs-runner release; default setting unchanged so no other job changes. Redo: hard cap $120 total, enforced in code.

## Premises

| Premise                                                                              | Evidence                                                               |
| ------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| One write-up per window of <= 12 pages of one file                                   | `medchron/windows.py:45`                                               |
| Visits group by date + 28 chars of provider                                          | `stages/assemble.py:46-48, 216-219`                                    |
| Merge drops only exact or same-citation text                                         | `stages/merge.py:135-149`; `merge_falsify.py:181-200`                  |
| Downstream reads only entries.md + merged.md                                         | `stages/scope.py:267-275`; `stages/exhibits.py:327-331`                |
| Per-file page text reachable before exhibits                                         | #4323 `stages/merge.py:336-368`                                        |
| Joined citations remapped and stripped                                               | `stages/exhibits.py:165-185`; `stages/strip.py:198-210`                |
| Tripwire 8% of sentences                                                             | `medchron/update/entry_read.py:57`                                     |
| A new stage runs in resumed jobs                                                     | `medchron/driver.py:365-373`                                           |
| Method works: 34-62% shorter, 0 code-check losses on three visits, $0.066/page cited | A&P workspace outbox CHRON-ONCE3-1202-RESULT, CHRON-ONCE3B-1202-RESULT |
