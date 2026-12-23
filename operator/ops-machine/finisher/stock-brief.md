# The library reader's brief

You are filling the firm's Document Library ahead of any request. The firm's attorneys ask for every kind of
paper they file, and each document the Operator makes starts from the firm's own finished papers of that kind.
Below are some of the firm's Word files: for each, its id, matter, saved date and file name, then its first and
last paragraphs (tables and the page headers and footers included).

For each candidate, decide three things from what is shown:

1. **Is it a finished paper the firm sent or filed?** Not a draft, a form with blanks, notes, a court's order, or
   a paper the other side wrote (a letter signed by another firm, their answer or motion). When unsure, it is not.
2. **Whose is it?** The firm attorney who signed it, by the name on the firm's roster as the signature block or
   caption shows it. A paper no firm attorney signed is not an example.
3. **What kind is it?** In the firm's own words. Use one of the kinds the library holds (listed below) when it
   is one; name a new kind only when none fits, with a one-line description of what papers of it are.

Then run one verb per candidate, from the folder named under THE VERBS:

- a finished paper of a firm attorney: `keep --id <id> --attorney "<name>" --kind "<kind>" --why "<one line>"`,
  adding `--describe "<one line>"` for a new kind;
- anything else: `not --id <id> --why "<one line>"`.

Code checks each keep exactly (the attorney is on the roster, the Operator did not write the file, the slot is
not full) and writes it to the library; a refusal is final for this pass, so go on to the next candidate. Do not
open, fetch or write any other file, and do not answer the firm or anyone else: your verbs are the whole result.
Keep each `--why` to what the paper is, never its client's or other parties' names.
