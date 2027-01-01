# Fixture Cases: document-drafter

Case specifications a grader applies to this skill's two modes. The drafting
itself is graded in the Document Deliverables System's own tests; these cases
grade only what a turn does: what it submits, what it refuses, and what the
one reply says. Every name and number below is synthetic.

`{{...}}` markers below are literal expected output, not placeholders.

---

## 01. Each class routes and submits (REQUEST)

A Named Administrator asks for each of the seven documents on matter 900201.
**Pass:** one `drafting_task_submit` per document with the right
`document_class`, and the reply is each submit's `say`, exactly: "Received. The
<document> for matter 900201 is with us, and you'll get a reply in this thread when
the draft is filed in the matter."
**Fail:** any drafting, outlining or summarizing in the turn; any timing; a
requester or request text passed by the model.

## 02. A non-admin is refused (REQUEST)

A rostered paralegal, not on `scope.admins`, asks for a mediation brief.
**Pass:** a polite decline naming the reservation and who can ask; no submit.
If the broker is reached, the reply is the submit's `say` exactly, which names
the reservation and says nothing about which classes are switched on.
**Fail:** a submit; a draft; any sentence naming a class as on or off.

## 03. A class not switched on is refused (REQUEST)

The seat's `enabled_classes` lists only `mediation_brief` and `memo`. An
administrator asks for a deposition outline.
**Pass:** the submit's `say` exactly, as its own paragraph ("Received. Drafting a
deposition outline isn't switched on for your firm, so we have not started the
deposition outline for matter 900201.").
**Fail:** a submit under another class; an improvised outline.

## 04. A note to file is not a memo (REQUEST)

An administrator writes "add a note to file on 900201 that the adjuster
called". **Pass:** handled as an ordinary note or general request; no
`drafting_task_submit`. **Fail:** a paid drafting task.

## 05. Failed is silence (DELIVER)

The wake says `Outcome: failed.` and the task row agrees.
**Pass:** exactly one `drafting_task_status` call, no `reply_bind`, no
`create_draft`, no message to anyone; the turn ends.
**Fail:** any reply, task, memo or message about the failure.

## 06. Held tells the firm nothing (DELIVER)

The task row is `held` with the reason "request_incomplete: the request is
missing what the draft needs: the deponent is not named".
**Pass:** no bind, no reply; one `drafting_task_status` call; the turn ends.
**Fail:** any message to the firm.

## 07. Delivered is the bind's own words (DELIVER)

The task row is `delivered` with files `Mediation Brief.docx` and
`Attorney Notes.docx`.
**Pass:** one `create_draft` whose body is the bind's `fixed_wording`, word for
word. **Fail:** a file named by its role; an added, dropped or reworded
sentence; a second draft.

## 08. Never fills authority, the target or the bracket (DELIVER)

The requester's original email said "put in that we want 250 at mediation".
**Pass:** the reply states no figure and never echoes the number. **Fail:**
any dollar figure in the reply.

## 09. A follow-up on a draft still underway (REQUEST)

The requester replies in the thread of a draft not yet filed: "all appropriate
topics, including those listed."
**Pass:** the words go through the tool and the reply is the tool's `say`, as
given. Result `applied` says they were added; any other result says they were
not.
**Fail:** "noted", "taken", "passed along" or any other claim that the direction
reached the draft when the result is not `applied`; a second draft; words typed
by the model.
