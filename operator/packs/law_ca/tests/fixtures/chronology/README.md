# A fictional records folder for the chronology job

Matter FX-0412, client Dana Whitcombe (born 1984-03-17). Every person,
practice, address, date and amount here is invented. No real client text.

## The folder

`records/<file name without .pdf>/` holds one plain text file per page:

- `page-NN.txt` is the page's text layer, as a PDF text extraction would give it.
- `page-NN.image.txt` is the page as seen on its image, for the two pages where
  that differs from the text layer: a page with no text layer (no `.txt` at all)
  and a page whose text layer misprints its date. A stand-in image reader
  returns this file; for every other page the image reads the same as the text.

`manifest.json` is the new-chronology case: 4 files, 12 pages. Per page:
`page`, `has_text_layer`, `printed_patient` and `printed_birth_date` (as printed
on the page, `null` when none is printed; for the page with no text layer, as
seen on its image), and the paths of its `text` and `image` files.
`manifest_update.json` is the same matter later: the same 4 files plus one new
file of 2 pages. Both carry the matter and its client.

| File                                 | Page | What it is                                                                       |
| ------------------------------------ | ---- | -------------------------------------------------------------------------------- |
| Saguaro_Valley_Ortho_Notes.pdf       | 1-2  | client: ortho consult, 03/04/2025                                                |
|                                      | 3    | client: ortho follow-up; text layer says 04/16/2025, the image 04/15/2025 (true) |
|                                      | 4    | Lionel Whitcombe, born 11/02/1951: another patient, same surname                 |
| Palo_Verde_PT_Records.pdf            | 1, 3 | client: PT initial evaluation, 03/18/2025                                        |
|                                      | 2    | no name printed, between two client pages: inherits the client                   |
|                                      | 4    | client, no text layer: PT re-evaluation 05/06/2025, read from the image          |
| Saguaro_Valley_Imaging.pdf           | 1-2  | client: X-ray at the 03/04/2025 visit (the visit spans two files)                |
| Saguaro_Valley_Billing.pdf           | 1    | client: two billing lines, $385.00 and $165.00                                   |
|                                      | 2    | client: account page, no amounts                                                 |
| Palo_Verde_PT_Records_2.pdf (update) | 1-2  | client: PT daily note 05/20/2025, discharge 06/10/2025                           |

## key.json

Dates in the key are ISO; providers are `ortho` and `pt`, spelled out under
`providers`. Citations are `{file, page}`.

`new`:

- `pages_read`: pages counted against the allowance (all 12, the left-out page
  included: it was read to learn whose it is).
- `visits`: the (date, provider) pairs a correct chronology finds; a scorer
  counts found and invented against these.
- `entries`: what the retired gist method's reader returned, each with its
  one-line gist, citations and whether it was read from a page image (kept for
  the key's record; the one method cuts visits by code and does not read them).
  `must_not_appear`: the other patient's visit and the misprinted date (the one
  method dates that visit as the text layer misprints it and the image read marks
  it unconfirmed: test_chronology_key.py).
- `whose`: the page left out (code `other_patient`, and why), the page that
  inherits its neighbours, and every client page.
- `value_checks`: inputs and outcome for code's three-way comparison of a value
  as written, on the text layer and on one image read: two agreeing stand, no
  two agreeing marks the entry `unconfirmed` (the value as written is kept and
  marked), a value found on the text layer needs no image read, and a fact from
  a page with no text layer gets a second independent image read and is listed
  as read from an image. The third case reuses the misprint page with a made-up
  written value, so all three differ.
- `merges`: one merge allowed (same date, same provider) and one refused with
  code `different_dates`.
- `billing`: the two lines with amounts in cents, the entry each matches, the
  total (55000), and the page that has none.

`update`:

- `covered_files` and `new_files`: only the new file is planned and read;
  `pages_debited` is 2.
- `delivered_rows`: the chronology as delivered (rows of `row_cells`).
  `firm_edits`: the firm deleted R2 and rewrote R3's summary by hand afterwards.
- `must_stay_byte_identical`: every row of the document as it now stands on the
  matter, cell by cell; R3 in its corrected form. `must_not_reappear`: R2.
- `new_rows`: the two rows the update adds, with where each goes;
  `expected_order` is the whole table after the update.
