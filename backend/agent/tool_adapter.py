from typing import Any
from types import SimpleNamespace

from fastapi import HTTPException

from core import accounts as accounts_core
from core import mail_ops as mail_ops_core


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "list_accounts",
        "description": "List linked mail accounts available to the agent.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_messages",
        "description": "Search or list messages from synced local mail data.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "integer"},
                "group_name": {"type": "string"},
                "q": {"type": "string"},
                "include_deleted": {"type": "boolean"},
                "only_scheduled": {"type": "boolean"},
                "limit": {"type": "integer", "default": 50},
                "offset": {"type": "integer", "default": 0},
            },
        },
    },
    {
        "name": "sync_account",
        "description": "Sync a specific account from IMAP into local storage.",
        "input_schema": {
            "type": "object",
            "required": ["account_id"],
            "properties": {
                "account_id": {"type": "integer"},
                "days": {"type": "integer", "default": 7},
                "limit_per_folder": {"type": "integer", "default": 200},
                "folder": {"type": "string", "default": "INBOX"},
                "all_folders": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "group_summary",
        "description": "Get current message group counts.",
        "input_schema": {
            "type": "object",
            "properties": {"account_id": {"type": "integer"}},
        },
    },
    {
        "name": "rebuild_groups",
        "description": "Reclassify messages and enqueue cleanup candidates.",
        "input_schema": {
            "type": "object",
            "properties": {"account_id": {"type": "integer"}},
        },
    },
    {
        "name": "schedule_cleanup",
        "description": "Schedule cleanup for spam/promotion groups with retention days.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "integer"},
                "retention_days": {"type": "integer", "default": 30},
            },
        },
    },
    {
        "name": "deletion_notifications",
        "description": "List upcoming and due deletion notifications.",
        "input_schema": {
            "type": "object",
            "properties": {
                "days_ahead": {"type": "integer", "default": 3},
                "mark_notified": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "run_cleanup",
        "description": "Preview or execute scheduled cleanup actions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "dry_run": {"type": "boolean", "default": True},
                "limit": {"type": "integer", "default": 200},
            },
        },
    },
    {
        "name": "restore_messages",
        "description": "Restore deleted messages back into the active queue.",
        "input_schema": {
            "type": "object",
            "required": ["message_ids"],
            "properties": {
                "message_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                }
            },
        },
    },
    {
        "name": "bulk_trash",
        "description": "Preview or trash selected messages immediately.",
        "input_schema": {
            "type": "object",
            "required": ["message_ids"],
            "properties": {
                "message_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
                "dry_run": {"type": "boolean", "default": True},
            },
        },
    },
]


def list_tools() -> dict[str, Any]:
    return {"count": len(TOOL_SPECS), "tools": TOOL_SPECS}


def invoke_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}

    if tool_name == "list_accounts":
        return accounts_core.list_accounts()

    if tool_name == "list_messages":
        return mail_ops_core.list_messages(
            account_id=args.get("account_id"),
            group_name=args.get("group_name"),
            q=args.get("q"),
            include_deleted=bool(args.get("include_deleted", False)),
            only_scheduled=bool(args.get("only_scheduled", False)),
            limit=int(args.get("limit", 50)),
            offset=int(args.get("offset", 0)),
        )

    if tool_name == "sync_account":
        account_id = args.get("account_id")
        if account_id is None:
            raise HTTPException(status_code=400, detail="account_id is required")
        account = accounts_core.get_account_or_404(int(account_id))
        req = SimpleNamespace(
            days=int(args.get("days", 7)),
            limit_per_folder=int(args.get("limit_per_folder", 200)),
            folder=str(args.get("folder", "INBOX")),
            all_folders=bool(args.get("all_folders", False)),
        )
        return mail_ops_core.sync_account_messages(account, req)

    if tool_name == "group_summary":
        return mail_ops_core.group_summary(account_id=args.get("account_id"))

    if tool_name == "rebuild_groups":
        return mail_ops_core.rebuild_groups(account_id=args.get("account_id"))

    if tool_name == "schedule_cleanup":
        return mail_ops_core.run_auto_rules(
            account_id=args.get("account_id"),
            retention_days=int(args.get("retention_days", 30)),
        )

    if tool_name == "deletion_notifications":
        return mail_ops_core.deletion_notifications(
            days_ahead=int(args.get("days_ahead", 3)),
            mark_notified=bool(args.get("mark_notified", True)),
        )

    if tool_name == "run_cleanup":
        return mail_ops_core.run_cleanup(
            dry_run=bool(args.get("dry_run", True)),
            limit=int(args.get("limit", 200)),
        )

    if tool_name == "restore_messages":
        message_ids = args.get("message_ids") or []
        return mail_ops_core.restore_messages(message_ids)

    if tool_name == "bulk_trash":
        message_ids = args.get("message_ids") or []
        return mail_ops_core.bulk_trash(message_ids, dry_run=bool(args.get("dry_run", True)))

    raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_name}")
