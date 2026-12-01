"""The finisher: a drafting agent's proposed edits to a filed document, applied
and proven by code, or refused.

The model proposes VALUES (edit rows: where, the exact words now, the words
wanted, and the source of any new fact); code decides (Doctrine Law 18). Code
refuses a row whose words are not in the document exactly once inside the
place it names, applies the rest in the filed Word file's own runs, proves with
``firmbase.xmlproof`` that nothing but those runs' text changed, and refuses any
date, figure, name or quotation the new words bring in that is not in a quote
the row cites, word for word in the named source file.

Modules: ``edits`` (the row contract and where each row lands), ``accept``
(the gate, and the base-version helpers), ``replay`` (the $0 check against a
hand revision, with seeded wrong rows).
"""
