"""The visit-first fact list: each visit's pages read as rows, the rows merged, the entry written from them and
checked by code. Ported from the old route (``runners/tasks/tasks/medchron/visits/`` and
``stages/compose_facts.py``), which scored 1 key fact missing of 816 and 3 wrong of 778 sentences on two keyed
matters (2026-12-05). The plan: ``docs/plans/document-deliverables/chronology-facts.md``.

Pure functions a kind's steps call between its runs; nothing here runs an agent, reads a run's files or files
anything. In order:

* ``packet.Packet.chunks()`` (the old reader: ``reading.chunks``): a visit's packet as page groups of at most 12 pages; each is one facts run
  (``briefs.facts``), with its pages as ``inputs/pages.txt``.
* ``visit.again(reply, chunk)``: the facts run is run once more (``visit.AGAIN_NOTE``) when every row it
  returned was dropped. ``reading.valid(data)`` reads a reply's shape.
* ``visit.gap_input(chunk, reply, k)``: the gap run's ``inputs/pages.txt`` (``briefs.gap``).
* ``visit.packet_rows(packet, chunks, label)``: one packet's rows from its chunks' replies, each kept on a page
  its chunk shows.
* ``visit.visit_rows(packets)``: the visit's rows, each fact once (``rows.merge``), numbered R1, R2, ...;
  ``visit.no_row`` says what a visit with none comes to.
* ``finish.write_request`` / ``finish.review`` / ``finish.repair_request`` / ``finish.endings`` /
  ``finish.needs_shorten`` / ``finish.shorten_request`` / ``finish.kept_short`` / ``finish.named``: the write
  runs (``briefs.write_visit``) and the code checks and endings between them, in the order ``finish`` names;
  ``write.paragraphs(data, rows, headings)`` reads a write run's reply. ``finish.write_rows`` runs that order
  with an ``ask`` standing for the runs.
* ``write.entry(date, facility, paragraphs, rows_by_id)``: the entry in the house form, every citation
  written by code from the pages of the rows a paragraph names.
"""
