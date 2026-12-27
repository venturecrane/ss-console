# A chronology held by its own check

A medical chronology made on the Document Deliverables System measures itself against the bar before it files
(`operator/packs/law_ca/chronology/measure.py`). Two separate readers read a sample of its visits against
their pages. Code counts the facts the entries miss and the sentences no page supports, and runs one repair
round through the reviser. The firm's review notes carry every count as found. Nothing is cited, cut, filed
or replied until the chronology meets the bar, or a person at SMD has checked it.

## The rule

- **A chronology of 400 fact rows or more** (the method's own rows): reading 1 draws visits to at least 400
  rows. Under 1% of rows missing and under 1% of sentences unsupported is MET. Otherwise the confirmed misses
  are repaired, reading 2 draws a separate sample of the same rows, and the two are judged together, reading 1
  counted as it was found before the repair.
- **A smaller chronology** is read whole, and no rate decides it. Every confirmed miss is repaired and those
  visits are read again: MET when nothing is left.
- A miss counts only when both readers find it on the same page. A sentence counts as unsupported only when
  neither reader finds a page that supports it.
- In every reading, one sentence is planted as a control: it is left out of the entry the readers see, and
  both must find it missing. If either does not, the reading does not count.

## The three holds and what a person does

| Stop                  | Means                                                                                                                                                  | What you do                                                                                                                                                                                                                                                                                                                          |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `bar_not_met`         | The readers confirmed misses or unsupported sentences past the rule after the one repair. The reason names them (visit, file, page).                   | Check each named item against its page. If the entries are right, or once you have corrected the chronology, **clear the help request**. A clearance means "checked by SMD": the task files the chronology as the hold left it. It reads nothing again. The notes add "A person at SMD checked this chronology before it was filed." |
| `measure_void`        | The check could not count: a reader missed the planted control, or the control's visit left no usable answer.                                          | Check the chronology by hand, then clear. It files with the notes saying the check could not be completed and a person at SMD checked it.                                                                                                                                                                                            |
| `base_not_short_form` | The firm's chronology base in its Document Library is not in the short form (`short_form.py`). The reason names what the base lacks. Nothing was read. | Restock the library with a short-form base (`docs/runbooks/operator/chronology-short-form.md`), then clear. The library step reads the base again.                                                                                                                                                                                   |

A clearance never re-rolls the check. A hold's counts are what the notes report.

## The short form, composed and checked

After the check, one agent run lays out the whole chronology in the firm's short form from its Document
Library (`operator/packs/law_ca/chronology/compose.py`): the title, Records Reviewed and Limitations, 1.
Treatment Timeline (gap lines only), 2. Past Treatment History, 3. Diagnostic Highlights, 4. Medical Summary
(two columns, no header row, one row per visit) and 5. Exhibit List. Code computes what each section states
(`compose_content.py`); the agent writes only the prose around it. Code checks the result before anything is
filed (`compose_check.py`):

- every section is present, in order (a numbered heading reads as its name);
- the Medical Summary holds one row per visit, in code's order. The left cell is code's date and provider. The
  right cell is the visit's entry word for word, with code's marks last, and every paragraph cites exhibit pages
  code cut for that visit, as "(Exhibit N - p. M)". M is the page's place in its exhibit. On an update, every
  visit the delivered chronology had stays unchanged and in order, and the new ones are placed by date;
- the Treatment Timeline is exactly code's gap lines. A gap is two consecutive dated visits more than the
  seat's `chronology.treatment_gap_days` apart (customer.yaml medchron settings), the later one after the
  incident date. With no value set, or no incident date, no gap line is stated. Each line is set as the base
  sets its own gap line, or else centered, bold 9 pt, with space and a thin rule above and below;
- Past Treatment History (one row per provider: first to last date, visits, exhibits) and the Exhibit List (one
  row per exhibit, its title after the number) are exactly code's rows. There is one exhibit per provider, its
  whole records in date order, numbered by the provider's first date and titled `Exhibit N - <Provider> -
MM-DD-YYYY - MM-DD-YYYY (<Record Type>)` (one date for a provider seen on one day), as the old route made
  them (`records_contract/exhibits.py`, one copy for both). Which provider each file is, is decided in the
  `group` step (`packs/law_ca/chronology/provider_groups.py`): code's first pass (the old route's naming,
  `records_contract/providers.py`, and the merges `provider_merge.py` can check from the pages), then one
  agent run that proposes the groups at the level the firm's own exhibit lists use, giving for each file the
  page and the exact string printed there. Code checks every string on its page, refuses a join on a phone
  printed on another provider's pages (a system line), splits a refused group back, and holds the task
  (`provider_name_unsafe`) when a provider name holds the client's name or is a form's title. No alias list
  is kept by hand. Each group and verdict is on the task's file result. A file no visit names goes by its own name, and an exhibit with no dated row is dated
  from its pages, else its provider's visits. A file named like an exhibit, and its folder, is never read as a
  record on any run. Before filing, code holds the chronology
  (`exhibits_missing`) when no exhibit was made, a title does not carry its date span that way, a citation is not written `(Exhibit N - p. X)` or names a page no filed exhibit holds, or the
  Exhibit List differs from the filed titles or lists an exhibit never cited;
- Diagnostic Highlights states only ICD codes and dates the task's rows state. With no ICD code in the records,
  the table is left as the base has it, with a note;
- Records Reviewed states only code's counts, and no placeholder text is left.

A refused document gets one repair run, which is told what was refused. A second refusal holds
`layout_refused`, and the reason names what was refused. Correct the chronology by hand from the
task's results, or fix the cause, then re-run the task. Code cannot vouch for a sentence that states
no date or number (for example "no prior neck complaints"): check those by reading.

## A task that was running when the check was released

The kind's version 3 adds the `measure` step after `check`. A task already past `check` when the release
lands opens help as `kind_version_incompatible` at its next claim. It never files unmeasured. Clearing that
help request alone brings the task back to the same help. The recovery is a **re-run** of the task: a re-run
walks the steps again, takes every settled step's saved result without paying for it again, and runs
`measure` before `cite`.
