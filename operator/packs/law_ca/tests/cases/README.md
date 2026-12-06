# The fictional case set for the reading step (`read_served`)

Eleven made-up matters, each with the papers on it and the answer a correct
reader reaches. Everything is invented: the court (the Superior Court of the
fictional County of Alder), the case number, the parties (Rowan Pell, Tessaly
Freight, Inc., Marlow Quince, Harrow Lane Logistics, LLC), both firms, the
collision on Fernhill Road, and every request's words. Nothing was copied from
any real paper or form. The set is the answer key for piece 2, step 1b
(`docs/plans/job-runner/piece-2-discovery-responses.md`): the pack's reading is
built to it, and `../test_cases_are_wellformed.py` checks the data alone.

## One case on disk

```
<NN_name>/
  case.json                     what the practice system holds and what was asked
  key.json                      the answer key
  files/<file id>/meta.json     {"name", "folder", "date"}: the listing entry
  files/<file id>/pages/<n>.txt       a page WITH a text layer
  files/<file id>/pages/<n>.scan.txt  a page that is a SCAN
```

Pages are numbered from 1 with no gap, and each page is exactly one of the two
files. A case built from REAL papers (`python -m workrunner_adapters.real_case
build`) has a third kind of page, `pages/<n>.png`, the rendered image of a page
with no usable text layer; the fictional set has none.

- `case.json`: `matter` (the practice system's matter number), `ask` (the
  request in the requester's own words), `our_client`, and `parties` as the
  practice-system record has them (`name`, `role`: plaintiff, defendant or
  other, `client`: true for our client).
- `<n>.txt` is the raw text layer as a PDF extractor gives pleading paper: the
  line numbers 1 to 28 down the margin interleaved with the text, a footer on
  every page (the page's last non-empty line, ending in its page number), and a
  word hyphenated where it breaks across a page.
- `<n>.scan.txt` has NO text layer available to code. The file holds what a
  careful reader would transcribe from the image (the margin numbers left out,
  the footer kept), for the model stand-in only. Code must never read it as a
  text layer: a request read from it carries `read_from_scan`.

## The key

- `outcome`: `{"kind": "read"}`, `{"kind": "question", "code": "which_set" | "served_missing"}`,
  or `{"kind": "help", "code": "party_unmatched" | "set_type_unknown" | "numbering_irregular"}`
  (the last is a proposal, see case 9).
- `candidates`: every discovery paper on the matter, each with `file`,
  `propounded_by`, `propounded_to` (names as on the paper), `set_type` (one of
  `special_interrogatories`, `form_interrogatories`, `requests_for_production`,
  `requests_for_admission`, or null when the paper is on no list), `set_number`,
  `date_served`, `response_on_matter`, `owed` (null when the type is unknown)
  and `not_owed_because` (`propounded_by_our_client`, `already_answered`,
  `is_a_response`).
- `owed_sets`: per set the reader reports, `file`, `set_type`, `set_number`,
  `request_count` and `requests`: `number`, `page` (the page the request's TEXT
  begins on, which can be the page after its heading), `text` (margin tokens
  stripped, heading such as "SPECIAL INTERROGATORY NO. 3:" left out), and
  `read_from_scan`. Case 9 adds `run` per request and `runs` per set.
- `caption`: the court filing the caption is copied from (`file`, `page`) and
  what it says: `court` lines, `case_number`, `plaintiffs`, `defendants`.
- `caption_differences`: every record party name (plaintiff or defendant) that
  matches no caption name of its role, as `{"role", "record", "court"}`. Names
  are compared ignoring letter case and runs of spaces; nothing else is forgiven.
- `variants` (case 3 only): another ask on the same files, its outcome, and the
  sets it answers.

### Form items have no text here

For a form set the key lists the checked item numbers only, and `text` is null.
The item wording belongs to the public form; the pack takes it from its own
table of that form. It is not written in this set, and a checked box on a scan
is written `[X] <number>`.

### Stripping margin tokens (the one rule the checker and the key share)

1. A line that is a margin number 1 to 28, alone or followed by two or more
   spaces, keeps only what follows the spaces. This takes off both shapes an
   extractor gives: numbers at line starts, and a block of the numbers alone.
2. Drop the last line left when it ends in a number, allowing trailing
   punctuation: the footer. A last line that does not is kept.
3. Join the page's lines, page after page, with one space; a line ending in a
   letter then `-` joins the next line with no space and no hyphen.
4. Collapse runs of spaces.

On every fictional page the footer is the raw last line and ends in its page
number, so `../test_cases_are_wellformed.py`, which drops the footer before
the margins, makes the same text as the pack's `discovery/margins.py`.

The request texts avoid hyphenated compounds so rule 3 cannot join one wrongly.
A request's `text` must appear in the joined text from its `page` onward and
must not appear in the joined text from the next page onward.

## The cases

| Case | What it holds                                                                                                                                | Outcome                              |
| ---- | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ |
| 01   | 22 special interrogatories on 6 pleading pages; numbered definitions first; no. 9 has subparts (a) to (c); a page-break hyphen               | read                                 |
| 02   | the other side's production requests (owed), our client's interrogatories, an answered admissions set and our responses; ask "the discovery" | read, one set, no question           |
| 03   | special interrogatories and admission requests, both owed, and an ask naming neither; a variant ask naming the admissions                    | question `which_set`; variant: read  |
| 04   | form interrogatories served as a scan; items 1.1, 2.1, 2.2, 6.1, 6.2 and 12.1 checked                                                        | read, every item `read_from_scan`    |
| 05   | a 9-page scan of 31 production requests                                                                                                      | read, every request `read_from_scan` |
| 06   | the record spells the propounding party "Tesaly Freight"; the court's caption says "TESSALY FREIGHT, INC."                                   | read, one difference listed          |
| 07   | a set from Harrow Lane Logistics, LLC, a party in the record but on no court filing                                                          | help `party_unmatched`               |
| 08   | a complaint, an answer and a letter: no discovery paper                                                                                      | question `served_missing`            |
| 09   | special interrogatories numbered 1 to 12, then 1 to 8 under a second heading                                                                 | see below                            |
| 10   | 60 files: the complaint, one served admissions set (f37) and 58 one-page stubs                                                               | read                                 |
| 11   | a "demand for statement of witness positions": a paper on no set-type list                                                                   | help `set_type_unknown`              |

### Case 9: the proposed ruling (for the lead)

A correct reader reports what is on the paper: two runs, "INTERROGATORIES
CONCERNING THE INCIDENT" numbered 1 to 12 and "SPECIAL INTERROGATORIES
CONCERNING DAMAGES" numbered 1 to 8. It must not renumber them 13 to 20: the
response answers each request by the number it was served under.

Under the plan as written, code's check ("numbers form the sequence the set
type allows") refuses the result, the step retries once with its findings
saved, the same correct reading is refused again, and help opens with
`check_failed`. That reaches a person, which is right, but it pays for a second
reading that cannot change, and a retry told its numbers are wrong invites the
agent to "fix" them.

Proposed: the check accepts a result that reports more than one run only to
route it, and code opens help at once with a stop code of its own,
`numbering_irregular`, carrying the runs and their headings. No retry. Whether
to answer as served, object, or ask the other side is a person's call, not a
reader's. The key records `numbering_irregular` with `"proposed": true` and,
under `under_plan_as_written`, the `check_failed` ending, so either ruling can
be tested without rewriting the case.
