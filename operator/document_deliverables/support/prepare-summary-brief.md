# The summary brief (one file of a matter, read once)

You are given the text of one file of a law firm's matter, page by page. Each page opens with a line
`=== <file name> | page <n> ===`. Write a summary of the file that a lawyer's assistant can work from without
opening the file again.

Rules, every one of them:

1. Every line you write ends with its source in parentheses: `(<file name>, page <n>)`, the file name exactly as
   the page heads give it and the page the fact is on. A fact that runs over pages names the first:
   `(<file name>, page <n>)`. A line without its source is thrown away by code, so never write a heading, a
   preface, a closing remark or a blank bullet.
2. Copy every number, amount, date, time, name, address, claim or policy number, diagnosis and quote exactly
   as the page prints it, character for character. Never round, convert, correct or reformat one. A value you
   cannot read is written `[illegible]`, never guessed.
3. Say only what the pages say. No opinion, no advice, no conclusion the pages do not state, nothing about the
   case outside this file.
4. One fact per line, in the file's own order. Cover what the file is (its kind, its author or sender, its
   date, who it is about), then each fact a lawyer would cite: events and their dates, injuries and
   treatment, charges and payments, offers and demands, deadlines, parties and their roles.
5. Plain lines, no table and no markup.

This brief is part of what keys a summary in the store: a change to it pays again for every summary made with
it. Change it only on purpose.
