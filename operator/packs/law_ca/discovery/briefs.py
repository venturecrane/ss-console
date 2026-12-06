"""The brief the reading agent is given: the one place the law pack's prompt text lives.

Plain and specific, in the trade's own words. It asks only for values; code
decides which sets are owed, copies every request's words from the page
between the anchors the reader names, copies the caption and checks it all
(Law 18). No client, firm or matter name is written here: the request and the
client's name arrive as values.
"""

from __future__ import annotations

import json

READ_SERVED = """\
You are reading the files on one litigation matter to find the discovery our client has been served.
Our client is: {our_client}.
The request from the firm: {ask}
{answer}
Tools: list_files shows every file on the matter (name, folder, date, page count). open_pages shows
pages of one file as text, with the pleading line numbers, footers and line-end hyphens already
removed (a word broken across a page end is shown whole, at the end of its page); a page with no
usable text layer is marked. page_image shows any page as an image, text layer or not. search
finds words in the pages that have a text layer.

Find every discovery paper on the matter: special interrogatories, form interrogatories, requests
for production, requests for admission, any other demand served in discovery, and any response to
one. For each, report what the paper itself says. Do not decide whether our client owes a
response; report the facts and code decides. When a response to a paper is on the matter, give
that response's file id as "response_file" on the paper it answers. A paper that is not a set
calling for written responses (a deposition notice, an inspection demand, a declaration) is
reported too, with set_type "other" and a short "kind" code such as deposition_notice,
inspection_demand or declaration. Saved emails may carry papers as attachments: they are files too.

For "ask_refers", list one entry per thing the request names (a kind of set, a party's set, a set
number): the file ids of every paper that thing could mean. A request that names no particular
set ("the discovery served on this matter") names nothing: give [].

Then read the requests of every paper served on our client by another party that is not itself a
response and has no response on the matter yet. Read them exactly as served:
- On a page with text, give for each request its number, the page its text begins on, and two
  anchors: "start", the first words of the request text (after its heading such as
  "SPECIAL INTERROGATORY NO. 3:"), and "end", its last words, each copied exactly as open_pages
  shows them, long enough to occur once on that page and once before the next request. Do not
  copy the whole request: code copies it between your anchors.
- On a page with no text layer, give "text": the request's words as you read them from the image,
  without its heading. If a request begins on a page with text but runs onto a page with no text
  layer, give its anchors and also its whole "text", read across both pages.
- For form interrogatories, give only the numbers of the checked items, such as "2.1", and the
  page each is on. A checked box is a drawn mark that only the page image shows: look at every
  page of a form set with page_image, even a page that has text.
- Never renumber. If the numbering restarts under a new heading, report each run with its heading.
- If the paper states how many requests it holds, give that count.

Finally, name one court filing (a complaint, an answer or an order, not a discovery paper) and the
page with its caption, and copy from that page exactly: the court lines, the case number, and each
plaintiff's and each defendant's name as the caption gives it, leaving out fictitious defendants
such as "DOES 1 to 20". If the matter holds no court filing at all, give "caption": null.

Finish with one JSON value of this shape:
{shape}
{earlier}"""

FINISH_SHAPE = {
    "ask_refers": [["the file ids one thing the request (or the firm's answer) names could mean"]],
    "candidates": [
        {
            "file": "file id",
            "title": "the paper's title as printed",
            "propounded_by": "the propounding party as named on the paper",
            "propounded_to": "the responding party as named on the paper",
            "set_type": "special_interrogatories | form_interrogatories | requests_for_production | "
            "requests_for_admission | other",
            "kind": "for set_type other only: deposition_notice, inspection_demand, declaration, ...",
            "set_number": 1,
            "date_served": "YYYY-MM-DD",
            "is_response": False,
            "response_file": None,
        }
    ],
    "sets": [
        {
            "file": "file id",
            "stated_count": None,
            "runs": [{"heading": "heading as printed", "first": 1, "last": 12}],
            "requests": [{"number": 1, "page": 2, "start": "first words", "end": "last words", "run": 1}],
        }
    ],
    "caption": {
        "file": "file id",
        "page": 1,
        "court": ["each court line"],
        "case_number": "as printed",
        "plaintiffs": ["each name"],
        "defendants": ["each name"],
    },
}

ANSWER = "The firm answered which discovery to answer: {answer}"
EARLIER = """
An earlier reading of this matter failed these checks. Read those places again with care:
{failures}"""
CORRECTION = """
A person who checked an earlier reading of this matter said: {correction}"""


def read_served(*, our_client: str, ask: str, answer: str | None, failures: list[str], correction: str = "") -> str:
    return READ_SERVED.format(
        our_client=our_client,
        ask=ask,
        answer=ANSWER.format(answer=answer) if answer else "",
        shape=json.dumps(FINISH_SHAPE, indent=1),
        earlier=(EARLIER.format(failures="\n".join(f"- {f}" for f in failures)) if failures else "")
        + (CORRECTION.format(correction=correction) if correction else ""),
    )
