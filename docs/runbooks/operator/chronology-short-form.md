# The short-form chronology and its acceptance bar

The Captain settled both on 2026-12-08. Until then neither was written anywhere a session or the code could read.

## What "short form" is

The firm's standard for every medical chronology: the format of the chronologies delivered in early December 2026. It is not a method. The method (visit-facts: code cuts the records into visits, each visit's facts are listed, then written and checked) decides how the records are read. The format comes only from the firm's Document Library, document kind `medical_chronology`: the base made from a delivered chronology, and the finished examples. So the Document Deliverables System produces the short form exactly when the library's base and examples are a delivered short-form chronology. Check the library before claiming it does.

## The bar every chronology meets

Both must hold, per matter:

| Measure                            | Bar                             |
| ---------------------------------- | ------------------------------- |
| Key facts missing from the entries | under 1% of the key facts       |
| Wrong sentences in the entries     | under 1% of the entry sentences |

Code also requires, on every run: every entry cites a file and page that exist in the records, and a date or figure not found on its cited page is marked in the document as not confirmed.

## How it is scored

Against an answer key, never by impression.

1. The key lists the facts of a set of keyed visits, taken from the records by hand.
2. The key's own scorer decides, fact by fact, stated or missing, from the chronology's entries for those visits. A run that numbers its visits differently is matched by page set (`operator/document_deliverables/support/chron_keymatch.py`).
3. Two independent readers confirm every fact scored missing, and reread each entry for wrong sentences.
4. Planted-error controls run with it: a scoring that does not catch them does not count.

The result is reported as counts per visit and per matter, with MET or NOT MET. A matter with no key is compared entry by entry with a chronology already delivered at the bar.

The keys and scorers are client material and live only in the client's ops workspace, never in this repo.

## What has been measured

The visit-facts method with its reviser met the bar on the keyed matter delivered 2026-12-07: 0.58% of key facts missing, 0.23% of sentences wrong. The earlier method did not: it left most key facts out, and was removed from the kind on 2026-12-08.

## Where the workspace's chronology stands, as of 2026-12-09

1. The short-form chronologies the firm received in early December were made by hand in the firm's ops workspace, by workspace agents following the visit-facts method. The 0.58% and 0.23% figures above were measured on that hand-made work.
2. Since #4474 the runner's chronology kind composes the short form from the library's base, and code computes and checks every section (records reviewed, the treatment timeline and its gaps, past treatment history, the two-column medical summary, the exhibit list). Since #4473 it measures itself against the bar before it files, and only on a short-form base. Since 2026-12-11 code also writes those sections into the base itself; the one writing run is asked only for the title, the Records Reviewed and Limitations lines and the Diagnostic Highlights, and on an update only for what the new records change (every delivered row and line it is not asked about stays as delivered).
3. It has not yet produced a chronology on real records, and it has not been scored against a key. Two things stand before that: the library's `medical_chronology` base and examples must be the delivered short form, with the older long-form examples retired; and one $0 practice run in the firm's workspace must meet the bar.
4. Until both hold, the seat keeps chronology requests off the workspace (`CLOSED_BEFORE_CLAIMED` in `operator/ops-machine/tests/test_workrunner_kinds_built.py`), and a chronology request is finished by hand.
5. Since 2026-12-21 a chronology made on the workspace is the recipe's measured output or nothing. The Operator's own chronology (`row_tools recipe <row> chronology`) holds itself to the bar in its `measure` step, and is then corrected against the sources; the check refuses any chronology that is not a finished run whose record shows the bar met with no "checked by SMD" (`chronology_not_measured`), or whose new paragraphs (added, or little like the one they replaced; an entry corrected in place is not new) come to more than a tenth of it, or that keeps none of the run's own timeline entries beside new ones (`chronology_not_the_measured`), one run per client's file (`operator/document_deliverables/support/result_bar.py`). A file that is only part of a run, not in the short form and with no Treatment Timeline heading (an extract, a letter that quotes entries) is held to this only when no other file on the request passed; beside one that did, the Checker judges it. Entries left out are not refused: code lists them and the Checker judges whether the request asked for it (`operator/document_deliverables/checker/changes.py`). A recipe that fails is run again; one that still cannot finish ends with nothing saved and SMD paged once. A small correction of a chronology already delivered is not held to a run. Before this, a failed recipe sent the agent back to writing one "as before", and on 2026-12-21 one was filed with 41% of sampled key facts missing.
6. Since 2026-12-24 every request runs on the Document Deliverables System (`operator/document_deliverables/README.md`), and the same bar holds there (the measured run's `accept` in `operator/ops-machine/workspaces.json` runs `result_bar.py` before anything is saved). The Lead's plan names the recipe and the Worker starts from it. A chronology the bar refuses goes back to the Worker once; refused again, or with no run left that could be measured, nothing is saved or sent and SMD is told. It has not yet run on a real request there.

## What "live" and "ready" mean for a chronology

The kind has produced the short form, on real records, at the bar. A status about chronologies states the format and the bar, never only that the method is on the seat.
