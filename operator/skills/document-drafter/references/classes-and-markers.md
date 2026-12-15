# Document classes and markers: document-drafter

The reference both modes read when the words of an email or a job report need
mapping. The drafting itself, and the firm's house style for each class, live
in the drafting job's own inputs on the Machine, never here.

## The seven classes

| Class                | The firm asks for                                                                                           | Never this class                                                        |
| -------------------- | ----------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `mediation_brief`    | a mediation brief or mediation statement                                                                    | a demand to a carrier (the demand lane); a settlement figure            |
| `discovery_set`      | discovery for us to serve: special or form interrogatories, requests for admission, requests for production | our answers to a set served on our client                               |
| `discovery_response` | our objections and answers to a set served on our client                                                    | a set we propound                                                       |
| `memo`               | a drafted memo DOCUMENT: a case or legal memo to the file or to the attorney, filed as a Word document      | a note or memo entry in the practice-management record ("note to file") |
| `depo_outline`       | a deposition outline, questions for a named deponent                                                        | a deposition notice or subpoena                                         |
| `pleadings_chart`    | a chart of one matter's pleadings with its parties and their counsel                                        | the firm's litigation status list across its cases                      |
| `osc_response`       | a response to an Order to Show Cause the court issued on one matter                                         | a motion; a letter to the court                                         |

A request whose words fit two classes or none is asked about in one sentence,
and nothing is submitted until the requester answers.

A class not in the seat's `enabled_classes` setting is refused by the broker
with a sentence the skill relays as given ("A memo isn't switched on for your
firm"). The requester check runs first, so a sender who may not ask is never
told which classes are on.

## The markers the job reports

The job leaves three kinds of item in the draft and lists each in its report
(`markers` on the job record, each `{kind, text}`):

- `{{ATTORNEY}}`: a call that is the attorney's. In a mediation brief this
  always includes settlement authority, the target figure and the bracket.
- `{{NOT IN RECORD}}`: a fact the draft needs that the file does not hold.
- `{{CLIENT}}`: a fact only the client knows. In discovery responses the
  verification is also left for the client to sign.

The DELIVER reply groups them by kind and quotes each `text` as reported.
It never fills one, and never adds an item the report does not carry.

## Caption discrepancies

The job reads the caption off page 1 of the latest complaint (else an answer,
else a court notice), compares it with the practice-management record and
reports only fields it can quote (case number, court, county, party names,
attorney email): `{field, document_value, record_value, why, source, quote}`.
The reply lists the field, what the court paper says and what the record says.

## Caption corrections

Where the court's own paper settles a field beyond doubt (a party name the
record misspells, a case number the record lacks or prints with zeros dropped,
and the value checked against the page's own text), the JOB corrects the
record, proves nothing else moved, and reports `{field, from, to,
source_document}`. The reply lists each one as reported. The turn itself never
corrects the record; anything else stays a discrepancy for a person to decide.
