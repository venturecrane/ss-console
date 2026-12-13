"""The drafting reply's fixed sentences (``delivered_matter.SENTENCES["drafting"]``), kept apart so that
module stays under the module-size ceiling. Words only: ``delivered_matter`` fills them.
"""

from __future__ import annotations

from .delivered_wording import OUTSIDE

DRAFTING: dict[str, str] = {
    "addition_not_covered": (
        "What you wrote later in this thread is not in this document, because the drafting had started when it "
        'reached us: "{words}" Reply here if you want it added, and we will make the change to the filed document.'
    ),
    "addition_not_covered_held": (
        "What you wrote later in this thread is not covered here, because the drafting had started when it "
        'reached us: "{words}"'
    ),
    "lead_client": (
        "The document for matter {number} is filed in the client matter, in the firm's house style and ready "
        "for attorney review: {drafts}."
    ),
    "lead_library": (
        "The document for matter {number} is filed in the firm's library matter, not the client matter, in the "
        "firm's house style and ready for attorney review: {drafts}."
    ),
    "lead_client_bare": (
        "The document for matter {number} is filed in the client matter, in the firm's house style and ready "
        "for attorney review."
    ),
    "lead_library_bare": (
        "The document for matter {number} is filed in the firm's library matter, not the client matter, in the "
        "firm's house style and ready for attorney review."
    ),
    # More than one drafted file (a discovery set's responses): the same sentences in the plural.
    "lead_client_many": (
        "The documents for matter {number} are filed in the client matter, in the firm's house style and ready "
        "for attorney review: {drafts}."
    ),
    "lead_library_many": (
        "The documents for matter {number} are filed in the firm's library matter, not the client matter, in "
        "the firm's house style and ready for attorney review: {drafts}."
    ),
    # The court's form interrogatories code filled on the firm's own served copy (role "form", 2026-12-13): a
    # court form, never "in the firm's house style". Beside Word sets, or the whole delivery.
    "forms": "The form interrogatories are filed beside it, on the firm's own copy of the court's form: {forms}.",
    "forms_many": (
        "The form interrogatories are filed beside them, on the firm's own copy of the court's form: {forms}."
    ),
    "lead_client_forms": (
        "The form interrogatories for matter {number} are filed in the client matter, on the firm's own copy "
        "of the court's form and ready for attorney review: {forms}."
    ),
    "lead_library_forms": (
        "The form interrogatories for matter {number} are filed in the firm's library matter, not the client "
        "matter, on the firm's own copy of the court's form and ready for attorney review: {forms}."
    ),
    "notes": "The attorney notes are filed beside it as {notes}.",
    "notes_many": "The attorney notes are filed beside them as {notes}.",
    "attorney": "For the attorney, marked in the draft: {items}.",
    "not_in_record": "Not in the file, marked in the draft: {items}.",
    "client": "Only the client knows, marked in the draft: {items}.",
    "verification": "The verification is left for the client to sign.",
    "served_lead": "The responses to each set of discovery served on this matter:",
    "served_filed": '{set}: filed as "{document}".',
    "served_ours": "{set}: being prepared by us.",
    # A held paper that may not be a set served on our client: named with
    # the runner's reason (served_holds.REVIEW), and no promise to draft.
    "served_review": "We are reviewing {paper} before any response: {reason}",
    # The runner's served.prior_line (endings.FIRM_MESSAGES "prior_draft_routed"), word for word.
    "served_prior": (
        '{set}, "{document}": a draft of these responses is already on the matter, so no new one was made; '
        "changes sent in reply to this email are made to that draft."
    ),
    "discrepancies": "Where the court paper and the practice-management record differ:",
    "discrepancy": '{field}: the court paper says "{document}"; the practice-management record says "{record}".',
    "corrections": "Record fields corrected from the court's own paper:",
    "correction": '{field}: the record read "{before}" and now reads "{after}", corrected from "{source}".',
    "held_lead": "The document for matter {number} is not drafted yet.",
    "held_needs": "The request is missing what the draft needs: {needs}.",
    "held_no_requests": "The attached documents carry no discovery requests to place in the caption.",
    "held_no_documents": "The matter file has no readable documents to draft from.",
    "held_record": "The matter record could not be read in full.",
    "held_wall": (
        "Some documents in the file are held back from drafting by the privilege wall and reached the draft; "
        "the attorney should check them before this is drafted again."
    ),
    "held_ours": "Nothing is needed from you.",
    "revise_lead": (
        "The document for matter {number} and its attorney notes are filed as new versions of the same files in "
        "the same folder, each named exactly as filed: {files}."
    ),
    "revise_lead_bare": (
        "The document for matter {number} and its attorney notes are filed as new versions of the same files in "
        "the same folder, each named exactly as filed."
    ),
    "revise_doc_lead": (
        "The document for matter {number} is filed as new versions of the same files in the same folder, "
        "each named exactly as filed: {files}."
    ),
    "revise_doc_lead_bare": (
        "The document for matter {number} is filed as new versions of the same files in the same folder, "
        "each named exactly as filed."
    ),
    "revise_history": "The earlier versions stay in each file's version history.",
    "revise_notes": "The attorney notes list each change asked for, whether it was made, and why any was not.",
    "revise_unchanged": (
        "No new version of the document for matter {number} was filed, because nothing in the brief would "
        "change: {why}."
    ),
    "revise_held": "The changes to the document for matter {number} are not all made yet.",
    # A propounded revision (revise/propounded_run.py): one line per filed set, written by the runner.
    "revise_sets_lead": (
        "These sets for matter {number} were changed and filed as new versions of the same files in the same "
        "folder, each named exactly as filed, the earlier versions kept in each file's version history:"
    ),
    "revise_sets_left": "Left as filed:",
    "revise_sets_notes": "The attorney notes are filed as a new version too: {files}.",
    "revise_sets_unchanged": (
        "No new version of the sets for matter {number} was filed, because no filed set would change: {why}."
    ),
    "revise_sets_held": "The changes to the sets for matter {number} are not all made yet.",
    "outside": OUTSIDE,
}
