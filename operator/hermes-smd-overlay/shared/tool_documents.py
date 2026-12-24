"""Which tools make a whole document, and under which argument: the declaration the document fence reads.

Every tool registered on a seat that takes an argument able to carry free text (``operator_connector_sdk``
``schema_text.free_text_args``: an unbounded string, an array or an object) is declared here either way: the argument
that carries the whole document it makes, or None for a tool that makes none. The test is the declaration, never
an argument's name, so a new tool that carries a document under any name is caught where it is added:

- a connector tool declares in its connector's ``manifest.toml`` ``[connector.tool_documents]``, which the
  connector's conformance suite holds complete against its live schemas, and this map must equal it under the
  runtime names (``tests/test_tool_documents.py``);
- an overlay tool declares here, and the same test fails for any registered overlay tool with a free-text argument
  that is not declared.

A tool no repo surface enumerates (a vendored MCP server, a Hermes built-in) is not declared;
:func:`carries_document` reads it by size instead (:data:`UNDECLARED_LONG_TEXT`).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

#: Connector tools, by runtime name (``mcp_<server>_<tool>``): each connector manifest's ``tool_documents``.
_CONNECTOR: dict[str, str | None] = {
    "mcp_reference_echo": None,
    "mcp_reference_record": None,
    "mcp_reference_surprise": None,
    "mcp_ga4_month_over_month": None,
    "mcp_ga4_run_report": None,
    "mcp_ga4_top_pages": None,
    "mcp_ga4_traffic_sources": None,
    "mcp_msgraph_mail_create_draft": None,
    "mcp_msgraph_mail_list_messages": None,
    "mcp_msgraph_mail_list_staff_messages": None,
    "mcp_msgraph_mail_poll_delta": None,
    "mcp_msgraph_mail_read_message": None,
    "mcp_msgraph_mail_read_staff_message": None,
    "mcp_msgraph_mail_reply_message": None,
    "mcp_msgraph_mail_send_message": None,
    "mcp_smokeball_add_file": "content_text",
    "mcp_smokeball_add_medicals_provider": None,
    "mcp_smokeball_add_medicals_row": None,
    "mcp_smokeball_add_negotiation_rows": None,
    "mcp_smokeball_add_workbook": "sheets",
    "mcp_smokeball_copy_files_to_folder": None,
    "mcp_smokeball_create_event": None,
    "mcp_smokeball_create_event_reminder": None,
    "mcp_smokeball_create_folder": None,
    "mcp_smokeball_create_matter": None,
    "mcp_smokeball_create_memo": None,
    "mcp_smokeball_create_task": None,
    "mcp_smokeball_create_webhook_subscription": None,
    "mcp_smokeball_delete_events": None,
    "mcp_smokeball_delete_file": None,
    "mcp_smokeball_file_attachment_pages_to_matter": None,
    "mcp_smokeball_file_attachment_to_matter": None,
    "mcp_smokeball_find_files_on_matter": None,
    "mcp_smokeball_get_bank_accounts": None,
    "mcp_smokeball_get_contact": None,
    "mcp_smokeball_get_contact_relations": None,
    "mcp_smokeball_get_contacts": None,
    "mcp_smokeball_get_download_url": None,
    "mcp_smokeball_get_expenses": None,
    "mcp_smokeball_get_fees": None,
    "mcp_smokeball_get_file": None,
    "mcp_smokeball_get_files_on_matter": None,
    "mcp_smokeball_get_matter": None,
    "mcp_smokeball_get_matter_balances": None,
    "mcp_smokeball_get_matter_billing_config": None,
    "mcp_smokeball_get_matter_layouts": None,
    "mcp_smokeball_get_memos_on_matter": None,
    "mcp_smokeball_get_post_list": None,
    "mcp_smokeball_get_relationships_on_matter": None,
    "mcp_smokeball_get_roles_on_matter": None,
    "mcp_smokeball_get_staff": None,
    "mcp_smokeball_get_task": None,
    "mcp_smokeball_list_events": None,
    "mcp_smokeball_list_folders": None,
    "mcp_smokeball_list_matters": None,
    "mcp_smokeball_list_tasks": None,
    "mcp_smokeball_move_files_to_folder": None,
    "mcp_smokeball_place_records_order": None,
    "mcp_smokeball_prepare_event_deletion": None,
    "mcp_smokeball_prepare_records_order": None,
    "mcp_smokeball_read_attachment_pages": None,
    "mcp_smokeball_read_attachment_text": None,
    "mcp_smokeball_read_document": None,
    "mcp_smokeball_record_post_batch": None,
    "mcp_smokeball_records_orders_for_matter": None,
    "mcp_smokeball_render_docx_draft": "draft_markdown",
    "mcp_smokeball_render_docx_template": "skeleton_markdown",
    "mcp_smokeball_render_firm_form_letter": None,
    "mcp_smokeball_render_funding_case_eval": None,
    "mcp_smokeball_render_sr1": None,
    "mcp_smokeball_render_sr19": None,
    "mcp_smokeball_resolve_invoice_matter": None,
    "mcp_smokeball_resolve_matter_by_id": None,
    "mcp_smokeball_search_staff": None,
    "mcp_smokeball_stage_vendor_invoice": None,
    "mcp_smokeball_update_event": None,
    "mcp_smokeball_update_memo": None,
    "mcp_smokeball_update_task": None,
    "mcp_wordpress_create_pending_post": "content_html",
    "mcp_wordpress_list_media": None,
    "mcp_wordpress_list_posts": None,
    "mcp_wordpress_list_tags": None,
    "mcp_wordpress_update_pending_post": "content_html",
    "mcp_wordpress_upload_media": None,
    "mcp_youtube_public_get_video": None,
    "mcp_youtube_public_list_channel_videos": None,
}

#: The overlay's own tools.
_OVERLAY: dict[str, str | None] = {
    "calendar_invite_cancel": None,
    "calendar_invite_create": None,
    "calendar_invite_update": None,
    "correction_capture": None,
    "couples_settings_change": None,
    "demand_job_status": None,
    "demand_job_submit": None,
    "drafting_job_add_to_request": None,
    "drafting_job_status": None,
    "drafting_job_submit": None,
    "escalation_append": None,
    "escalation_state": None,
    "establish_pending": None,
    "establish_propose": None,
    "establish_stage_document": None,
    "establish_status": None,
    "establish_submit": None,
    "job_cancel": None,
    "job_record_sideeffect": None,
    "job_status": None,
    "library_setup_submit": None,
    "litigation_job_status": None,
    "litigation_job_submit": None,
    "mail_list_attachments": None,
    "mail_spool_attachment": None,
    "mail_spool_message": None,
    "medchron_job_status": None,
    "medchron_job_submit": None,
    "medchron_update_files": None,
    "negotiation_job_status": None,
    "operations_request": None,
    "record_peer_preference": None,
    "record_store_list": None,
    "record_store_read": None,
    "record_store_write": None,
    "records_job_submit": None,
    "remember": None,
    "reply_bind": None,
    "smd_deliver_draft": "body",
    "smd_send_message": None,
    "start_background_job": None,
    "voice_note_transcribe": None,
    "web_research": None,
    "workspace_calendar_create_draft": None,
    "workspace_calendar_get": None,
    "workspace_calendar_list": None,
    "workspace_calendar_update_draft": None,
    "workspace_docs_append": "text",
    "workspace_docs_create": "content",
    "workspace_docs_get": None,
    "workspace_drive_export": None,
    "workspace_drive_get": None,
    "workspace_drive_list": None,
    "workspace_gmail_archive": None,
    "workspace_gmail_create_draft": None,
    "workspace_gmail_get": None,
    "workspace_gmail_modify": None,
    "workspace_gmail_search": None,
    "workspace_sheets_create": None,
    "workspace_sheets_get_values": None,
    "workspace_sheets_update_values": "values",
}

DOCUMENT_ARG: Mapping[str, str | None] = MappingProxyType({**_CONNECTOR, **_OVERLAY})

#: An undeclared tool carries a whole document when one of its text values, or all of them together, run to this
#: many characters: about a page, longer than any id, subject or short instruction a tool takes, shorter than any
#: document the fence exists for.
UNDECLARED_LONG_TEXT = 2000


def _filled(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, (list, dict)) and bool(value)


def _text_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict):
        return sum(_text_size(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_text_size(v) for v in value)
    return 0


def carries_document(tool_name: str, args: Any) -> bool:
    """Whether this call's arguments carry a whole document the tool makes: the declared argument filled, for a
    declared tool; text of :data:`UNDECLARED_LONG_TEXT` characters or more, for an undeclared one."""
    if not isinstance(args, dict):
        return False
    if tool_name in DOCUMENT_ARG:
        arg = DOCUMENT_ARG[tool_name]
        return arg is not None and _filled(args.get(arg))
    return _text_size(args) >= UNDECLARED_LONG_TEXT


__all__ = ["DOCUMENT_ARG", "UNDECLARED_LONG_TEXT", "carries_document"]
