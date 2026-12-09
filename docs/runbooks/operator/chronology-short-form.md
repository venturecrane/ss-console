# The short-form chronology and its acceptance bar

The Captain settled both on 2026-12-08. Until then neither was written anywhere a session or the code could read.

## What "short form" is

The firm's standard for every medical chronology: the format of the chronologies delivered in early December 2026. It is not a method. The method (visit-facts: code cuts the records into visits, each visit's facts are listed, then written and checked) decides how the records are read. The format comes only from the firm's Document Library, document kind `medical_chronology`: the base made from a delivered chronology, and the finished examples. So the work runner produces the short form exactly when the library's base and examples are a delivered short-form chronology. Check the library before claiming it does.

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
2. The key's own scorer decides, fact by fact, stated or missing, from the chronology's entries for those visits. A run that numbers its visits differently is matched by page set (`operator/workrunner_adapters/chron_keymatch.py`).
3. Two independent readers confirm every fact scored missing, and reread each entry for wrong sentences.
4. Planted-error controls run with it: a scoring that does not catch them does not count.

The result is reported as counts per visit and per matter, with MET or NOT MET. A matter with no key is compared entry by entry with a chronology already delivered at the bar.

The keys and scorers are client material and live only in the client's ops workspace, never in this repo.

## The straight story, as of 2026-12-08

Written because a status said "chronologies are live on the new runner" when the runner could not make the short form.

1. The short-form chronologies the firm has received were made by hand in the firm's ops workspace, by workspace agents following the visit-facts method. The runner made none of them.
2. The 0.58% missing and 0.23% wrong figures were measured on that hand-made work. The runner's chronology kind has never been scored against a key.
3. The runner's chronology kind uses the visit-facts method to read the records, but it lays out one table of visits. It has no code for the short form's other sections (records reviewed and limitations, past treatment history, diagnostic highlights, the two-column medical summary, the exhibit list). It was switched on for the firm's workspace on 2026-12-08 on the strength of the method alone; no chronology request ran on it.
4. Until the short-form layout is built, a chronology request is finished by hand.

## What "live" and "ready" mean for a chronology

The kind has produced the short form, on real records, at the bar. A status about chronologies states the format and the bar, never only that the method is on the seat.
