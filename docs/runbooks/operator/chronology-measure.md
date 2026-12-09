# A chronology held by its own check

A medical chronology made on the work runner measures itself against the bar before it files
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

| Stop                  | Means                                                                                                                                                  | What you do                                                                                                                                                                                                                                                                                                                         |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `bar_not_met`         | The readers confirmed misses or unsupported sentences past the rule after the one repair. The reason names them (visit, file, page).                   | Check each named item against its page. If the entries are right, or once you have corrected the chronology, **clear the help request**. A clearance means "checked by SMD": the job files the chronology as the hold left it. It reads nothing again. The notes add "A person at SMD checked this chronology before it was filed." |
| `measure_void`        | The check could not count: a reader missed the planted control, or the control's visit left no usable answer.                                          | Check the chronology by hand, then clear. It files with the notes saying the check could not be completed and a person at SMD checked it.                                                                                                                                                                                           |
| `base_not_short_form` | The firm's chronology base in its Document Library is not in the short form (`short_form.py`). The reason names what the base lacks. Nothing was read. | Restock the library with a short-form base (`docs/runbooks/operator/chronology-short-form.md`), then clear. The library step reads the base again.                                                                                                                                                                                  |

A clearance never re-rolls the check. A hold's counts are what the notes report.

## The short form, composed and checked

After the check, one agent run writes the whole chronology in the firm's short form from its Document
Library (`operator/packs/law_ca/chronology/compose.py`): title, Records Reviewed and Limitations, Treatment
Timeline, Past Treatment History, Diagnostic Highlights, the two-column Medical Summary, and Exhibit List.
Code checks it before anything is filed (`compose_check.py`):

- every section is present, in order, as the form requires;
- the timeline is exactly code's rows. On an update, every row the delivered chronology had stays unchanged and
  in order, with the new rows placed by date;
- the exhibit list is exactly the exhibits code cut;
- every date and number in the other sections is one the job's own records, entries or client state;
- no placeholder text is left.

A refused document gets one repair run, which is told what was refused. A second refusal holds
`layout_refused`, and the reason names what was refused. Correct the chronology by hand from the
job's results, or fix the cause, then re-run the job. Code cannot vouch for a sentence that states
no date or number (for example "no prior neck complaints"): check those by reading.

## A job that was running when the check was released

The kind's version 3 adds the `measure` step after `check`. A job already past `check` when the release
lands opens help as `kind_version_incompatible` at its next claim. It never files unmeasured. Clearing that
help request alone brings the job back to the same help. The recovery is a **re-run** of the job: a re-run
walks the steps again, takes every settled step's saved result without paying for it again, and runs
`measure` before `cite`.
