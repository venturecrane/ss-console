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

## What has been measured

The visit-facts method with its reviser met the bar on the keyed matter delivered 2026-12-07: 0.58% of key facts missing, 0.23% of sentences wrong. The earlier method did not: it left most key facts out, and was removed from the kind on 2026-12-08.
