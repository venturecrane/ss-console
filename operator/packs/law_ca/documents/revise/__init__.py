"""A revision of a delivered document, made by code in the firm's own file.

The agent never writes a Word file on a revision: it returns changes, and code puts each into the delivered
``.docx``. ``units`` reads the file as addressable units (caption fields, numbered items with their
objections and answers, headed sections, plain paragraphs, the signature block, the exhibit index);
``apply`` writes new text into the same paragraphs, keeping their formatting; ``prove`` refuses any result
in which something other than the admitted changes moved.
"""
