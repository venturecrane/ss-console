"""Judicial Council form interrogatories, as data and code.

The official form (DISC-001, Form Interrogatories, General) is a public court
form. Its text, its lettered subparts and the position of every checkbox are
read by code from the Judicial Council's own PDF by the build tool
``tools/forms/build_catalog.py`` (outside the package: neither the tool nor
the PDF ships to a seat) and committed as data (``disc001-rev-2024-01-01.json``),
never typed from memory. The modules here are pure code around that data:

* ``catalog``: the official text per interrogatory number, the definitions
  and the instructions to the answering party;
* ``checked``: a checked list ("2.1-2.13, 6.1-6.7") parsed against the form;
* ``checkbox``: reading the checked boxes off rendered page images, in code
  (``document_deliverables/matter_file/papers/pdf.py`` opens and renders the pages);
* ``render_body``: the firm's own sentences and labels for a fixed answer;
* ``checks``: the restated requests of a finished body held to the form's text.

And the propounding side (2026-12-13), form interrogatories the Operator sends
out on the firm's own copy of the form, all code:

* ``blank_layout`` / ``firm_blank``: a firm copy's blank and layout, derived
  at run time from its stocked served copy (filled or empty), never committed;
* ``revision_map``: which Rev. 2008 boxes are the same printed question now;
* ``stocked``: the firm's stocked sets, read through their own layouts;
* ``pattern``: the boxes, by the majority of the firm's own sets over a floor;
* ``caption``: the caption, the attorney block from the attorney's own copy;
* ``set_count``: the set number, counted from the matter's own files;
* ``propound``: one filled, gated PDF per order line, or a named hold.

Nothing here names a firm, a client or a matter, and nothing here calls a
model.
"""
