# Request planner: design v2 (Fable, 2026-12-09; critique folded in; Captain approved building it)

Goal: one shared step at the front of every job turns an attorney's natural request (several kinds, matters, parties, "each defendant still in the action", one chronology across two matters, several documents) into an explicit work order. A model reads; code admits only what it can confirm; a difference code sees becomes a visible reply line, or one code-worded question once an answer can be read back; firm habits become standing rules; each line runs as an ordinary job; one reply.

## Changes from v1

Each item names the critique fault it closes (F1 to F10).

1. `not_planned` is narrow (F1). It is the ending only when code's own read shows one party and one kind. A request whose scope is many parties, with no admitted party list, is held, not run as today. The drafter's `set_unclear` sentence stays for any job that has no `to_party`.
2. The old party module is ported whole (F2). `resolve`, `named_in`, `near_misses` and the surname-first rule move into the shared library in PR 1, with their tests. v1 ported three patterns only.
3. The defendant block is admitted as a block (F3). The span from "v." or "vs." to the role word, on page 1 as printed, two reads, code-confirmed, then cut into names the old way. The admitted list is cross-checked against the Smokeball matter's party records; a mismatch is a difference code sees.
4. A stated number is checked (F4). "All four" or "both" is compared to the admitted count. The reply always lists each party covered, in code's words.
5. No party-scope question is sent before the answer path is live (F5). Until piece 2b is on the seat, the planner prepares for every admitted defendant and names them in the reply.
6. Code never drops a party on a dismissal read (F6). A dismissal read can only add a reply line, or a question once 2b is live.
7. PR 2 is larger (F7). It carries the drafting driver's move onto Sitting units, file names that carry the party by code, and a revision reader that takes the party from the email. Partial delivery is dropped.
8. The answer key and a similarity measure are named (F8). The key is the hand-finished 12-09 sets. PR 1's rehearsal reports how alike each set type is across defendants; if they are near-identical, lines 2 to n start from line 1's set with the party block bound by code.
9. Every decision v1 left with the model moves to code or to a visible reply line (F9). Section 7 lists each one and where it went.
10. The 7-day could-not and the 3-part question limit stay, with a stated bar (F10): the planner is not finished while they are the common ending.
11. Section 6 is reordered so no question goes to the firm before an answer can be read back.
12. Section 8, the count task, is rewritten: admit-rate measures, independent labels for missed rows, request text read from the granted mailbox when the index has dropped it, a finished-by split, and no capitalised-phrase count.
13. The four open calls have recorded defaults, pending the Captain (section 9).

## 1. Where it runs

In the firm's workspace, as the first runner job of the seat job the workspace has taken (the seat has no worker and no matter laid out). For the first consumer the seat's hand-off is unchanged: one drafting job queued; tick offers it; `seat_job.run_job` takes it. Before the kind runs, the driver submits a `work_order` job under key `<seat job>:order`; each line is `<seat job>:line-<n>` in its own state folder, the Sitting.units mechanism the joint chronology already uses (no parent/child in the frame core). The seat job stays the single ledger row and card; `seat_job.deliver` records every line's files as one delivery with the one bound reply.

Three ways the planner can end before any line runs (F1):

- `not_planned`: only when code's own read of the request shows exactly one party and exactly one kind. The kind then runs as today.
- Held `scope_without_parties`: the request's scope is many parties (an every, defense or only pattern, a stated number above one, or more than one name) and there is no admitted party list. Nothing is drafted on a guess.
- Planned: an order with at least one line.

Cross-lane or cross-matter orders later need a root-only seat verb creating sibling lane rows with an order reference (piece 3's seat half).

## 2. The order, and who decides each field

Order: `{ v, request{ref, text_sha256}, lines[{n, kind, matter, to_party?, sets?, documents?, revise?, combine_group?, starts_from?, evidence}], parties[{id, name_as_printed, short_name, role, source{file_id, sha256, page, quote}, record_match, notes[]}], stated_count?, rules_applied[], differences[{code, line?, party?, fill}], reads{a,b} }`.

`differences` replaces v1's `undecided`. Each entry is a difference code sees. Before 2b is live it becomes a reply line; after, it may become a part of the one question. No party carries a `status` that removes it from the order.

- Matter: code only (`records_contract.matters.named` over subject + new text against open numbers; else the broker-validated matter; a model-typed number never counts).
- Kinds, sets, counts: code only (`propounded.read`, `drafting_ask_words`, records ask patterns). A model may only point at a span that passes `asked.own_words` and the kind's pattern.
- Party scope and which parties the request names: code only, by the whole old module ported into the shared library (F2): `resolve`, `named_in`, `near_misses`, the `_EVERY`, `_DEFENSE`, `_ONLY` and `_BARE_ONLY` patterns, and the surname-first rule ("DOE, JANE" in the caption matches "Jane Doe" in the request). Source: `operator/runners/jobs/jobs/drafting/parties.py` (`resolve` at line 501, `named_in` 242, `near_misses` 269, `_surname_first` 192). The port carries the module's existing tests; behaviour on every existing test input is unchanged.
- Party list (F3): the unit admitted is the defendant block, not single names. Two independent reads each return the span from "v." or "vs." to the role word ("Defendants", "Defendant", "Cross-Defendants") on page 1 as printed. Code admits the block only if: the span is on page 1's text (`doc_pages.file_text`, sha256 pinned), it starts at a "v." or "vs." mark and ends at a role word, page 1 carries caption marks, and both reads return the same span. Code then cuts the block into names the old way (`candidates`, `split`, with "DOES 1-n" dropped by pattern). A model never returns a list of names.
- Cross-check with the firm's own records (F3): the admitted names are compared with the Smokeball matter's party records (`operator/connectors/smokeball/smokeball_connector/parties.py`) using the ported `same` rule. A name in one and not the other is a difference code sees (`party_not_in_records`, `record_party_not_in_caption`). It never removes or adds a party to the order by itself.
- Stated number (F4): when the request states a number of parties ("all four", "both", "the three defendants"), code compares it to the admitted count. A mismatch is a difference (`stated_count_differs`).
- Dismissal (F6): two reads; quote on the cited page with dismissal and "entered" marks, the admitted name in the quote, not limited to a cause of action. A confirmed dismissal read adds a note to that party and a reply line. Code never drops a party on it. Once 2b is live the same read may instead raise a question.
- Documents: `picks.check_items` (own words). Which delivery: `drafting_ask_words.how_named`, plus the party from the email (section 5). Combine or separate: the pack default (a set per party, a chronology per matter) unless a standing rule or the request's own combine words say otherwise; anything else is a difference.
- Completeness guard: code lists candidate files by name pattern (complaint, amendment, cross-complaint, dismissal, answer) and refuses a read that did not open all of them.

What the reply always carries (F4, F9): a list of each party the work covers, in code's words, filled only from admitted names: "This covers: 1. {name}; 2. {name}." Each difference adds one fixed-wording line under it, for example "Your request says four defendants; the complaint's first page names three." or "The court file shows a dismissal entered for {name}; a set is included for them." The attorney sees what was covered without being asked anything.

## 3. Standing rules

Existing store `/var/lib/smd-config/specs/classes/work_product/{wording,layout}.json` via `rule_record_by_smd` / `rule_record_stated` (the Named Administrator's own email verbatim). Add property `order` with closed `plan` values (for example `{habit: combine_matters, kind: medical_chronology, when: same_client}`); recorded only when the sender's own words match that habit's pattern (`rule_reach.set_types` precedent); applied by code when the facts meet it; listed in `rules_applied`. Named Administrator firm-wide; other attorneys only their own requests, recorded by SMD. A one-off answer is not a rule.

## 4. The one question (only once piece 2b is live)

Until 2b is on the seat no question is sent (F5): every difference is a reply line and the planner prepares for every admitted defendant.

With 2b live: frame change `Ask(code, fill)` with declared slots filled only by admitted values or the request's own words. One message per order, at most three numbered parts (more: held `order_too_unclear`). Words: "I need something from you: your request asks for discovery to each defendant still in the action. The complaint names: 1. {name} (page {n}); 2. ... The court file shows a dismissal entered for number {k}. Please reply with the numbers to prepare sets for, or 'all'." The answer is read by pattern only (numbers, "all", an option's printed name), else held `answer_unread`.

Piece 2b, minimum: the broker's add-to-request records the reply's new text as the answer bound to an open asked wait (fixed thank-you); a seat read `answers(job)`; `picked_up` turns it into the runner's answer signal.

The bar (F10): unanswered 7 days ends could-not, and more than three parts is held. Both stay. The planner is not finished while either is the common ending: if the count task or live running shows them as more than an occasional ending, the reads and patterns are what gets fixed, not the limits.

## 5. Fold-ins

- Records' `matters.py` and the own-words split move to the shared library (records' split step goes; the "one matter per email" reply retires once lines are per matter).
- The party module moves whole to the shared library in PR 1 (F2). The drafting job imports it from there; one home, no second copy.
- `discovery_set`: input `to_party` told to the drafter by code. The "more than one party ... set_unclear" sentence in `KIND.needs` stays, and applies to any job that has no `to_party` (F1). A code check confirms the responding-party block carries the admitted name.
- File names carry the party by code (F7): "<set>, Set One, to <party short name>", where the short name is cut by code from the admitted name. No model words in a file name.
- Revisions (F7): the revision reader takes the party from the email with the ported `named_in`, alongside kind and number from `how_named`. A revision that names one party revises that party's set only. A revision that names no party where several sets of that kind were delivered is a difference: before 2b, all sets of that kind are revised and the reply says so; after 2b, a question.
- Starting later lines from the first (F8): when PR 1's rehearsal shows a set type is near-identical across defendants, lines 2 to n start from line 1's finished set, with the party block bound by code (the existing `bind`). The order records it as `starts_from`.
- Partial delivery is dropped (F7). One reply when every line is done.

## 6. Rollout: four PRs

The order is set so that no question goes to the firm before an answer can be read back.

1. **Planner dry.** Shared order library; the party module ported whole with its tests (F2); the defendant-block admit and the Smokeball party cross-check (F3); the stated-number check (F4); law-pack vocabulary; the `work_order` kind; a rehearsal that scores the order against the answer key, which is the hand-finished 12-09 sets (parties by count and name). The rehearsal also reports how alike each set type is across defendants in that key (F8). $0, on the subscription. Nothing on the seat changes.
2. **Live for propounded sets, asking nothing.** The drafting driver moves onto Sitting units; `to_party` reaches the drafter; file names carry the party by code; the revision reader takes the party from the email; lines 2 to n start from line 1 where the PR 1 measure supports it; the reply lists each party covered and each difference as a line (F4, F5, F7, F8). No `Ask` exists in this PR. A request code cannot plan is held (`scope_without_parties`) or runs as today (`not_planned`), never asked about. Per-workspace switch, off by default.
3. **Piece 2b, the answer path, and only then the question.** Broker records the reply as an answer; seat read; runner signal. `Ask(code, fill)` and the question wording ship in this PR, after the answer read is proven at $0 on saved replies. Differences that were reply lines may now be asked, three parts at most.
4. **Next kind by the count** (section 8 decides; likely records, then revisions, then a chronology across matters, then cross-kind orders with the seat verb).

## 7. Endings, risks, and where each model decision went

Endings: settled; with 2b live, asked then answered then settled; unanswered 7 days: could not; `answer_unread` held; reads unusable twice: `work_failed`; `not_planned` (one party and one kind by code's read): kind as today; `scope_without_parties` held; too many lines or parts: held; a line outside switched-on scope: in-scope lines run, the rest recorded as owed, the reply lists what it covers; a line stuck in help: the whole delivery waits, nothing is sent in part (F7), and at the help limit the request ends as the frame's could-not for the whole request; cost and volume limits do not stop it (section 9); pause and stop as the frame does.

Risks: a Doe amended to a true name in an unopened file (the completeness guard); an entity printed with a descriptor; a surname-first caption (the ported rule); a cross-defendant or co-plaintiff inside the block (the role word bounds the span; the Smokeball cross-check shows it); a dismissal of the cross-complaint only; a defendant in default or not appeared (included, section 9); a scanned complaint with no text layer (block not admitted: held); a new dismissal filed during a multi-day wait (re-check cited hashes on resume); a request with the attorney's own sets attached (one kind and one party by code's read, else held); a Smokeball party record that is stale (a reply line, never a dropped party).

Where each model-owned decision in v1 went (F9):

| Decision                                               | v1                                      | v2                                                                                                                               |
| ------------------------------------------------------ | --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Which names are parties                                | model returned names, code checked each | model returns one span; code confirms it and cuts the names                                                                      |
| A party's role                                         | model's role word                       | the role word that ends the admitted span, read by code                                                                          |
| Completeness of the party list                         | open issue, no code proof               | Smokeball party cross-check, stated-number check, and the covered-party list in every reply                                      |
| Whether a party is still in the action                 | model read, undecided on doubt          | never decides the order; a reply line, or a question after 2b                                                                    |
| Which pleadings files to open                          | model proposes                          | code lists by name pattern; a read that skipped one is refused                                                                   |
| Whether a reply is an addition, a new ask or an answer | model                                   | code, in 2b, bound to an open asked wait                                                                                         |
| Seat lane, class and matter                            | model at the seat                       | matter by `matters.named`; lane and class move to code at piece 3; until then the planner's own code read is what the order uses |
| Which delivery a revision means                        | kind and number only                    | kind, number and party, all by code                                                                                              |

## 8. The count task (workspace task text; run before PR 1)

Read-only on the seat as hermes, in the firm's ops workspace. $0: no paid model call (the labels below are read by the workspace session itself, on its subscription), no job started, nothing written outside the task's own scratch folder. The report holds codes and counts only: no request text, no names, no matter numbers, no subjects.

**Rows.** Every request since 2026-11-09, from the request index.

**Text for each row, in this order:** (1) the index row's text; (2) the lane ledger row joined on `request_ref`; (3) the granted staff mailbox, read by the request's message id, when the index has dropped the text (the index nulls text after 7 days and deletes rows after 30). A row whose text is found nowhere is `text_gone`. Report how many rows took each source. For rows older than 30 days, which the index no longer holds, list the mailbox's requests to the Operator's address in the window and join to the lane ledger by message id; report how many were recovered this way.

**Code readers, run over subject + new text:** matters (`records_contract.matters.named` against open numbers), kinds (set, change-ask and records patterns), party scope (`_EVERY`, `_DEFENSE`, `_ONLY`, `_BARE_ONLY`), stated number of parties. There is no capitalised-phrase count: v1's count of capitalised phrases after "to", "on", "upon" is dropped, because it counts things that are not parties and cannot be checked.

**Admit-rate measures.** For each reader, three counts over all rows with text: `admitted` (the reader returned a value code would accept into an order), `refused` (the reader matched and code would not accept the value, by refusal code), `silent` (the reader matched nothing). Then, for rows on drafting matters where the request's scope is many parties: how many have a page-1 caption with a text layer and a "v."/"vs." to role-word span that code can find (`block_findable`), and how many of those have Smokeball party records to cross-check (`records_present`) and agree by count (`records_agree`). This is the planner's expected admit rate before anything is built, and it can come out low.

**Independent labels for missed rows.** Every row where any reader was `silent` or `refused`, plus a fixed sample of 20 rows where every reader admitted (drawn by sorting on the sha256 of `request_ref` and taking the first 20), is labelled by a person-style read done by the workspace task itself, without looking at the readers' output for that row. Labels come from a closed list: `one_kind_one_matter`, `multi_kind`, `multi_matter`, `multi_party_named`, `party_scope_every`, `stated_count`, `multi_document`, `change_in_new_thread`, `not_a_request`, `other`. Report, per reader, the labelled rows it missed (label says present, reader silent) and the rows it wrongly admitted (reader admitted, label says absent). The 20 admitted rows are the check that the readers' own yes can be wrong; if any of the 20 disagree, say how many.

**Shape counts.** Total, `text_gone`, and counts for `one_kind_one_matter`, `multi_kind`, `multi_matter`, `multi_party_named`, `party_scope_every`, `stated_count`, `multi_document`, `change_in_new_thread`, `two_or_more_of_these`, `no_reader_matched`. Each count is given twice: by code readers, and by label where the row was labelled.

**Finished-by split.** Each count above is split three ways by who finished the request, read from the lane ledger and the delivery record: `operator_alone` (delivered by the job with no SMD act on the row), `smd_hand` (delivered, with a hand filing, a workspace hand run or an SMD note on the row), `not_finished` (held, failed, could-not or still open). How the request ended (the ledger's ending code) is reported inside each of the three.

**READ CHECK line.** Rows read, oldest and newest date, rows per text source, rows labelled, and the count of index rows since 2026-11-09 by a second, separate query so the two totals can be compared.

## 9. Open calls: recorded defaults, pending the Captain

These are the defaults the build follows unless the Captain says otherwise.

1. **One cap per request or per defendant.** The cap is recorded per defendant, with the request total recorded too. Nothing stops on a limit, per the Captain's 12-08 standing order for this firm (`operator/customers/ashton-price/customer.yaml:79-84`, `limits.mode: proceed`): every line's row keeps its measurements and the limits it ran under, so what it went past is read and charged.
2. **Four defendants: one draft or four.** Four drafts, unless the similarity PR 1 measures on the 12-09 sets shows they are one document with the party changed, in which case it counts as one.
3. **Does the one reply wait for the slowest part.** Yes. One reply when all sets are done. Each set is filed as it finishes. No partial delivery.
4. **Does "still in the action" include a defendant who has not appeared.** Yes, they are included.

For the Captain (plain summary): four steps. The first proves the planner at no cost against the sets finished by hand on 12-09. The second turns it on for discovery sets and asks the attorney nothing: it prepares a set for every defendant the complaint names and says in its reply who it covered. The third lets the Operator read an attorney's answer, and only then does it ask a question. The fourth takes the next kind of request, chosen by the count.
