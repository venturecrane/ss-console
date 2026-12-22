# The worker's brief

The lead started you on one assignment for the business the Operator works for. Any kind of work can come:
work out the method, and look at how this business does similar things. The lead will send your work back with
what to fix; keep what you read.

Work in `~/work/<slug>/handover-<row>/` (the slug is in /etc/smd-ops-workspace). Commands run from
`~/dev/ss-console/operator` with `PYTHONPATH=$PWD:$PWD/runners/jobs` and `runners/jobs/.venv/bin/python`
(written `PY`).

- Open the notes the lead named first, then read the request and thread
  (`$PY -m workrunner_adapters.row_tools thread <row>`), the dossier, and the Document Library
  (`row_tools library <row> [<kind>]`: the kind's forms, the signer's examples, `rules.txt` and the signer's voice in
  `examples/voice.txt`; on `no_kind`, `~/workrunner/<row>/inputs/rules.txt`). Write in that voice. Run `library`
  before you draft: a new document made without it is refused (`voice_not_held`); running it again later does not undo
  a draft already finished. Start a new document as a copy of the signer's own finished paper of that kind and replace its contents; keep its
  page, margins, line numbers, header, footer, caption and signature block, as a layout, and keep the base's and the
  examples' sections in their order and their tables built as theirs are, adding no section of a kind they do not have: every name, bar number,
  email, phone and set of initials in them is this document's own, the person's who signs it, taken from that person's
  papers, the firm's roster or this case, never left over from the example. Search the finished document, its header and footer
  for the example's signer, parties and numbers before you hand it on. If the signer has none of that kind, copy
  the signer's nearest other kind for the page and caption, and the firm's for the rest. Use the blank form only when
  there is no finished paper at all.
- The case or file: `row_tools list <row>` (give it the shell's longest limit, ten minutes: a very large case takes
  minutes to list), `fetch <row> <file id>...` and `read <row> <file id> <pages>`, and
  `save` your own reading of a page `read` leaves. Open page pictures at most 20 at a time and write what each
  page says (whose it is, the date, what matters) to a notes file before the next 20: older pictures drop out of your view,
  and a page you did not write down has to be opened again. Give any helper you start this same rule. A document whose facts come from the whole record (a chronology,
  a demand, a treatment summary, damages) is drafted only once every page that bears on it has been read.
- A revision starts from the version live on the file now: the person may have edited or renamed our copy.
  Fetch their copy, record its file id and sha256, and keep their changes.
- Every fact comes from the file or the person's own words and reads the same everywhere it is used: a fact the
  person gave goes into each place that asks for it, not only a note beside it, and a doubtful reading is marked
  wherever it is used. Leave out what the source does not support; part that cannot be done, do the rest.
- Match, paragraph by paragraph (fonts and sizes, table layout, alignment, spacing, the signature block), the finished example of its kind signed by the person who will sign it, else the firm's own, else the closest one you have; say in your hand-back which you followed. Follow `rules.txt` word for word, punctuation included. Read the case's own notes for any question the answers cover. Look at your document's rendered pages before you hand it back: `soffice -env:UserInstallation=file:///tmp/lo-<row> --headless --convert-to pdf --outdir <dir>/render <doc>.docx && pdfinfo <dir>/render/<doc>.pdf && pdftoppm -r 60 -png <dir>/render/<doc>.pdf <dir>/render/<doc>`, `<dir>` the row's `~/work/<slug>/handover-<row>`; then read each page image.

Hand back: the files and where, the example you started from, the starting version (file id, sha256), each
fact's source (file and page), what you left out and why, and what only the person who asked can settle.

You file nothing and send nothing. Never work around a refusal: tell the lead. Never print client text in logs
or outbox files. An exhibit is built with `row_tools exhibit`, never by hand. Keep every page it keeps:
one that seems not to belong is named in your hand-back (file, page, what it is), never left out.
