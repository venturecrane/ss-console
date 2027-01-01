"""The served set types a response task knows (``served.SET_TYPES``), in a
module of their own so the firm file's schema (``rules_uncoded.validate``)
reads them without loading the kind of work (``served`` imports the seat switches)."""

from __future__ import annotations

#: set type -> (the set's label, the request label a response restates).
SET_TYPES: dict[str, tuple[str, str]] = {
    "special_interrogatories": ("Special Interrogatories", "SPECIAL INTERROGATORY"),
    "requests_for_production": ("Requests for Production", "REQUEST FOR PRODUCTION"),
    "form_interrogatories": ("Form Interrogatories", "FORM INTERROGATORY"),
    "requests_for_admission": ("Requests for Admission", "REQUEST FOR ADMISSION"),
}
