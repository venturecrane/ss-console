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
removed; a page with no text layer is marked, and page_image then shows that page as an image.
search finds words in the pages that have a text layer.

Find every discovery paper on the matter: special interrogatories, form interrogatories, requests
for production, requests for admission, any other demand served in discovery, and any response to
one. For each, report what the paper itself says. Do not decide whether our client owes a
response; report the facts and code decides.

Then read the requests of every paper served on our client by another party that is not itself a
response and has no response on the matter yet. Read them exactly as served:
- On a page with text, give for each request its number, the page its text begins on, and two
  anchors: "start", the first words of the request text (after its heading such as
  "SPECIAL INTERROGATORY NO. 3:"), and "end", its last words, each copied exactly as open_pages
  shows them, long enough to occur once on that page and once before the next request. Do not
  copy the whole request: code copies it between your anchors.
- On a page with no text layer, give "text": the request's words as you read them from the image,
  without its heading.
- For form interrogatories, give only the numbers of the checked items, such as "2.1", and the
  page each is on.
- Never renumber. If the numbering restarts under a new heading, report each run with its heading.
- If the paper states how many requests it holds, give that count.

Finally, name one court filing (a complaint, an answer or an order, not a discovery paper) and the
page with its caption, and copy from that page exactly: the court lines, the case number, and each
plaintiff's and each defendant's name as the caption gives it.

Finish with one JSON value of this shape:
{shape}
{earlier}"""

FINISH_SHAPE = {
    "ask_names": ["the file ids of the papers the request (or the firm's answer) names, or []"],
    "candidates": [
        {
            "file": "file id",
            "title": "the paper's title as printed",
            "propounded_by": "the propounding party as named on the paper",
            "propounded_to": "the responding party as named on the paper",
            "set_type": "special_interrogatories | form_interrogatories | requests_for_production | "
            "requests_for_admission | other",
            "set_number": 1,
            "date_served": "YYYY-MM-DD",
            "is_response": False,
            "response_on_matter": False,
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

ANSWER = "The firm answered which set to answer: {answer}"
EARLIER = """
An earlier reading of this matter failed these checks. Read those places again with care:
{failures}"""


def read_served(*, our_client: str, ask: str, which_set_answer: str | None, failures: list[str]) -> str:
    return READ_SERVED.format(
        our_client=our_client,
        ask=ask,
        answer=ANSWER.format(answer=which_set_answer) if which_set_answer else "",
        shape=json.dumps(FINISH_SHAPE, indent=1),
        earlier=EARLIER.format(failures="\n".join(f"- {f}" for f in failures)) if failures else "",
    )
