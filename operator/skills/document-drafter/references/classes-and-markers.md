# Document classes and markers: document-drafter

Read when the words of an email need mapping to a class. The drafting itself,
and the firm's house style for each class, are never here.

## The seven classes

| Class                | The firm asks for                                                                                           | Never this class                                                                                  |
| -------------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `mediation_brief`    | a mediation brief or mediation statement                                                                    | a demand to a carrier (a demand request); a settlement figure                                     |
| `discovery_set`      | discovery for us to serve: special or form interrogatories, requests for admission, requests for production | our answers to a set served on our client                                                         |
| `discovery_response` | our objections and answers to a set served on our client                                                    | a set we propound                                                                                 |
| `memo`               | a memo, by any name: a paper on the case, its law or the work done on it, filed as a Word document          | a short note of something that happened or a fact given to record ("note that the client called") |
| `depo_outline`       | a deposition outline, questions for a named deponent                                                        | a deposition notice or subpoena                                                                   |
| `pleadings_chart`    | a chart of one matter's pleadings with its parties and their counsel                                        | the firm's litigation status list across its cases                                                |
| `osc_response`       | a response to an Order to Show Cause the court issued on one matter                                         | a motion; a letter to the court                                                                   |

A request whose words fit two classes or none is asked about in one sentence,
and nothing is submitted until the requester answers.

A class not in the seat's `enabled_classes` setting is refused by the broker
with a sentence the skill relays as given ("A memo isn't switched on for your
firm"). The requester check runs first, so a sender who may not ask is never
told which classes are on.

## The markers a draft carries

A draft can leave three kinds of item marked:

- `{{ATTORNEY}}`: a call that is the attorney's. In a mediation brief this
  always includes settlement authority, the target figure and the bracket.
- `{{NOT IN RECORD}}`: a fact the draft needs that the file does not hold.
- `{{CLIENT}}`: a fact only the client knows. In discovery responses the
  verification is also left for the client to sign.

The Operator never fills one.
