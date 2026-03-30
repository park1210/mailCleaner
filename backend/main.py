from datetime import datetime, timedelta
import os
import secrets
from urllib import parse as urllib_parse
from typing import Any

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, model_validator

from agent import tool_adapter
from core import accounts as accounts_core
from core import mail_ops as mail_ops_core
from core import storage as storage_core

app = FastAPI(title="MailCleaner API")

default_origins = "http://localhost:5173,http://127.0.0.1:5173,null"
allow_origins_env = os.getenv("MAILCLEANER_ALLOW_ORIGINS", default_origins).strip()
allow_origins = [origin.strip() for origin in allow_origins_env.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_RETENTION_DAYS = storage_core.DEFAULT_RETENTION_DAYS


class AccountCreate(BaseModel):
    provider: str = Field(default="custom", examples=["gmail", "naver", "hanmail", "custom"])
    email: str = Field(..., examples=["example@gmail.com"])
    imap_host: str = Field(..., examples=["imap.gmail.com", "imap.naver.com", "imap.daum.net"])
    imap_port: int = Field(default=993, ge=1)
    use_ssl: bool = True
    auth_type: str = Field(default="password", examples=["password", "oauth2"])
    credential: str = Field(..., examples=["app-password-or-access-token"])
    refresh_token: str | None = Field(default=None)

    @model_validator(mode="after")
    def validate_auth(self) -> "AccountCreate":
        auth = self.auth_type.lower().strip()
        if auth not in {"password", "oauth2"}:
            raise ValueError("auth_type must be 'password' or 'oauth2'")
        if not self.credential.strip():
            raise ValueError("credential is required")
        self.auth_type = auth
        return self


class SyncRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=3650)
    limit_per_folder: int = Field(default=200, ge=1, le=5000)
    folder: str = Field(default="INBOX")
    all_folders: bool = False


class SyncAllRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=3650)
    limit_per_folder: int = Field(default=200, ge=1, le=5000)
    all_folders: bool = False


class GroupRebuildRequest(BaseModel):
    account_id: int | None = None


class BulkTrashRequest(BaseModel):
    message_ids: list[int]
    dry_run: bool = True


class RestoreMessagesRequest(BaseModel):
    message_ids: list[int]


class CleanupRunRequest(BaseModel):
    dry_run: bool = True
    limit: int = Field(default=200, ge=1, le=2000)


class RuleRunRequest(BaseModel):
    account_id: int | None = None
    retention_days: int = Field(default=DEFAULT_RETENTION_DAYS, ge=1, le=365)


class GoogleOAuthStartRequest(BaseModel):
    email: str = Field(..., examples=["example@gmail.com"])
    provider: str = Field(default="gmail")
    imap_host: str = Field(default="imap.gmail.com")
    imap_port: int = Field(default=993, ge=1)
    use_ssl: bool = True
    frontend_redirect: str | None = None


class AgentToolInvokeRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


@app.on_event("startup")
def on_startup() -> None:
    storage_core.init_db()


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/agent/tools")
def list_agent_tools() -> dict[str, Any]:
    return tool_adapter.list_tools()


@app.post("/agent/tools/{tool_name}")
def invoke_agent_tool(tool_name: str, req: AgentToolInvokeRequest) -> dict[str, Any]:
    return tool_adapter.invoke_tool(tool_name, req.arguments)


@app.post("/oauth/google/start")
def start_google_oauth(req: GoogleOAuthStartRequest) -> dict[str, Any]:
    client_id, _, redirect_uri, frontend_default = accounts_core.get_google_oauth_config()
    state = secrets.token_urlsafe(32)
    frontend_redirect = (req.frontend_redirect or frontend_default).strip()
    conn = storage_core.get_conn()
    try:
        conn.execute(
            """
            INSERT INTO oauth_states (
                state, provider, email, imap_host, imap_port, use_ssl, frontend_redirect, created_at, used
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                state,
                req.provider,
                req.email,
                req.imap_host,
                req.imap_port,
                1 if req.use_ssl else 0,
                frontend_redirect,
                storage_core.utc_now_iso(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "auth_url": accounts_core.build_google_auth_url(state, client_id, redirect_uri),
        "state": state,
    }


@app.get("/oauth/google/callback")
def google_oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None) -> RedirectResponse:
    client_id, client_secret, redirect_uri, frontend_default = accounts_core.get_google_oauth_config()

    def redirect_with(status: str, message: str, email: str = "") -> RedirectResponse:
        params = {"oauth": status, "message": message}
        if email:
            params["email"] = email
        url = f"{frontend_default}?{urllib_parse.urlencode(params)}"
        return RedirectResponse(url=url, status_code=302)

    if error:
        return redirect_with("error", f"oauth_error:{error}")
    if not code or not state:
        return redirect_with("error", "missing_code_or_state")

    conn = storage_core.get_conn()
    try:
        row = conn.execute("SELECT * FROM oauth_states WHERE state = ?", (state,)).fetchone()
        if not row or int(row["used"]) == 1:
            return redirect_with("error", "invalid_or_used_state")

        created_at = datetime.fromisoformat(row["created_at"])
        if created_at < (storage_core.utc_now() - timedelta(minutes=15)):
            return redirect_with("error", "state_expired")

        tokens = accounts_core.exchange_google_code_for_tokens(code, redirect_uri, client_id, client_secret)
        access_token = tokens.get("access_token", "")
        refresh_token = tokens.get("refresh_token")
        if not access_token:
            return redirect_with("error", "missing_access_token")

        accounts_core.upsert_oauth_account(
            provider=row["provider"],
            email=row["email"],
            imap_host=row["imap_host"],
            imap_port=row["imap_port"],
            use_ssl=bool(row["use_ssl"]),
            access_token=access_token,
            refresh_token=refresh_token,
        )

        conn.execute("UPDATE oauth_states SET used = 1 WHERE state = ?", (state,))
        conn.commit()
        target = (row["frontend_redirect"] or frontend_default).strip()
        url = f"{target}?{urllib_parse.urlencode({'oauth': 'success', 'email': row['email']})}"
        return RedirectResponse(url=url, status_code=302)
    finally:
        conn.close()


@app.post("/accounts/test")
def test_account(payload: AccountCreate) -> dict[str, Any]:
    client = accounts_core.connect_imap_from_payload(payload)
    try:
        caps = sorted([str(c) for c in client.capabilities()])[:20]
        return {"ok": True, "capabilities_sample": caps}
    finally:
        try:
            client.logout()
        except Exception:
            pass


@app.post("/accounts")
def create_account(payload: AccountCreate) -> dict[str, Any]:
    return accounts_core.create_or_update_account(payload)


@app.get("/accounts")
def list_accounts() -> dict[str, Any]:
    return accounts_core.list_accounts()


@app.post("/accounts/{account_id}/sync")
def sync_account(account_id: int, req: SyncRequest) -> dict[str, Any]:
    account = accounts_core.get_account_or_404(account_id)
    return mail_ops_core.sync_account_messages(account, req)


@app.post("/sync/all")
def sync_all_accounts(req: SyncAllRequest) -> dict[str, Any]:
    conn = storage_core.get_conn()
    try:
        rows = conn.execute("SELECT * FROM accounts ORDER BY id").fetchall()
    finally:
        conn.close()

    results = []
    total_saved = 0
    for account in rows:
        result = mail_ops_core.sync_account_messages(
            account,
            SyncRequest(
                days=req.days,
                limit_per_folder=req.limit_per_folder,
                folder="INBOX",
                all_folders=req.all_folders,
            ),
        )
        total_saved += result["saved_total"]
        results.append(result)

    return {"accounts": results, "saved_total": total_saved, "account_count": len(results)}


@app.get("/messages")
def list_messages(
    account_id: int | None = None,
    group_name: str | None = None,
    q: str | None = None,
    include_deleted: bool = False,
    only_scheduled: bool = False,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return mail_ops_core.list_messages(
        account_id=account_id,
        group_name=group_name,
        q=q,
        include_deleted=include_deleted,
        only_scheduled=only_scheduled,
        limit=limit,
        offset=offset,
    )


@app.get("/groups")
def group_summary(account_id: int | None = None) -> dict[str, Any]:
    return mail_ops_core.group_summary(account_id=account_id)


@app.post("/groups/rebuild")
def rebuild_groups(req: GroupRebuildRequest) -> dict[str, Any]:
    return mail_ops_core.rebuild_groups(account_id=req.account_id)


@app.post("/rules/run")
def run_auto_rules(req: RuleRunRequest) -> dict[str, Any]:
    return mail_ops_core.run_auto_rules(account_id=req.account_id, retention_days=req.retention_days)


@app.get("/notifications/deletion")
def deletion_notifications(
    days_ahead: int = Query(default=3, ge=0, le=30),
    mark_notified: bool = True,
) -> dict[str, Any]:
    return mail_ops_core.deletion_notifications(days_ahead=days_ahead, mark_notified=mark_notified)


@app.get("/cleanup/queue")
def list_cleanup_queue(status: str = "pending", limit: int = Query(default=200, ge=1, le=1000)) -> dict[str, Any]:
    return mail_ops_core.list_cleanup_queue(status=status, limit=limit)


@app.post("/cleanup/run")
def run_cleanup(req: CleanupRunRequest) -> dict[str, Any]:
    return mail_ops_core.run_cleanup(dry_run=req.dry_run, limit=req.limit)


@app.post("/messages/restore")
def restore_messages(req: RestoreMessagesRequest) -> dict[str, Any]:
    return mail_ops_core.restore_messages(req.message_ids)


@app.post("/messages/bulk-trash")
def bulk_trash(req: BulkTrashRequest) -> dict[str, Any]:
    return mail_ops_core.bulk_trash(req.message_ids, dry_run=req.dry_run)
