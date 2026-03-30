import json
import os
import sqlite3
import ssl
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from fastapi import HTTPException
from imapclient import IMAPClient

from .storage import decrypt_text, encrypt_text, get_conn, utc_now_iso

GOOGLE_AUTH_BASE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def get_google_oauth_config() -> tuple[str, str, str, str]:
    client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
    frontend_default = os.getenv("GOOGLE_OAUTH_FRONTEND_REDIRECT", "http://localhost:5173").strip()
    if not client_id or not client_secret or not redirect_uri:
        raise HTTPException(
            status_code=500,
            detail="Google OAuth config missing. Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, GOOGLE_OAUTH_REDIRECT_URI",
        )
    return client_id, client_secret, redirect_uri, frontend_default


def exchange_google_code_for_tokens(code: str, redirect_uri: str, client_id: str, client_secret: str) -> dict[str, Any]:
    payload = urllib_parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib_request.Request(
        GOOGLE_TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib_request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=400, detail=f"Google token exchange failed: {raw}") from exc


def refresh_google_access_token(refresh_token: str) -> tuple[str, int | None]:
    client_id, client_secret, _, _ = get_google_oauth_config()
    payload = urllib_parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib_request.Request(
        GOOGLE_TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib_request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=400, detail=f"Google token refresh failed: {raw}") from exc

    access_token = data.get("access_token", "")
    if not access_token:
        raise HTTPException(status_code=400, detail="Google token refresh failed: access_token missing")
    expires_in = data.get("expires_in")
    return access_token, int(expires_in) if isinstance(expires_in, int) else None


def build_google_auth_url(state: str, client_id: str, redirect_uri: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://mail.google.com/",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{GOOGLE_AUTH_BASE_URL}?{urllib_parse.urlencode(params)}"


def upsert_oauth_account(
    provider: str,
    email: str,
    imap_host: str,
    imap_port: int,
    use_ssl: bool,
    access_token: str,
    refresh_token: str | None,
) -> None:
    now = utc_now_iso()
    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT * FROM accounts WHERE email = ? AND imap_host = ?",
            (email, imap_host),
        ).fetchone()
        existing_refresh = decrypt_text(existing["refresh_token_enc"]) if existing and existing["refresh_token_enc"] else None
        final_refresh = refresh_token or existing_refresh
        conn.execute(
            """
            INSERT INTO accounts (
                provider, email, imap_host, imap_port, use_ssl, auth_type,
                credential_enc, refresh_token_enc, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, 'oauth2', ?, ?, ?, ?)
            ON CONFLICT(email, imap_host) DO UPDATE SET
                provider=excluded.provider,
                imap_port=excluded.imap_port,
                use_ssl=excluded.use_ssl,
                auth_type='oauth2',
                credential_enc=excluded.credential_enc,
                refresh_token_enc=excluded.refresh_token_enc,
                updated_at=excluded.updated_at
            """,
            (
                provider,
                email,
                imap_host,
                imap_port,
                1 if use_ssl else 0,
                encrypt_text(access_token),
                encrypt_text(final_refresh) if final_refresh else None,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def mask_account(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "provider": row["provider"],
        "email": row["email"],
        "imap_host": row["imap_host"],
        "imap_port": row["imap_port"],
        "use_ssl": bool(row["use_ssl"]),
        "auth_type": row["auth_type"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_sync_at": row["last_sync_at"],
    }


def connect_imap_from_account(account: sqlite3.Row) -> IMAPClient:
    email = account["email"]
    auth_type = (account["auth_type"] or "password").lower()
    credential = decrypt_text(account["credential_enc"])
    provider = (account["provider"] or "").lower()
    refresh_token = decrypt_text(account["refresh_token_enc"]) if account["refresh_token_enc"] else ""

    try:
        if bool(account["use_ssl"]):
            context = ssl.create_default_context()
            client = IMAPClient(account["imap_host"], port=account["imap_port"], ssl=True, ssl_context=context)
        else:
            client = IMAPClient(account["imap_host"], port=account["imap_port"], ssl=False)

        if auth_type == "oauth2":
            if (provider == "gmail" or "gmail" in account["imap_host"]) and refresh_token:
                try:
                    new_access_token, _ = refresh_google_access_token(refresh_token)
                    credential = new_access_token
                    conn = get_conn()
                    try:
                        conn.execute(
                            "UPDATE accounts SET credential_enc = ?, updated_at = ? WHERE id = ?",
                            (encrypt_text(new_access_token), utc_now_iso(), account["id"]),
                        )
                        conn.commit()
                    finally:
                        conn.close()
                except HTTPException:
                    pass
            client.oauth2_login(email, credential)
        else:
            client.login(email, credential)

        return client
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"IMAP connection/login failed: {exc}") from exc


def connect_imap_from_payload(payload: Any) -> IMAPClient:
    try:
        if payload.use_ssl:
            context = ssl.create_default_context()
            client = IMAPClient(payload.imap_host, port=payload.imap_port, ssl=True, ssl_context=context)
        else:
            client = IMAPClient(payload.imap_host, port=payload.imap_port, ssl=False)

        if payload.auth_type == "oauth2":
            client.oauth2_login(payload.email, payload.credential)
        else:
            client.login(payload.email, payload.credential)
        return client
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"IMAP connection/login failed: {exc}") from exc


def create_or_update_account(payload: Any) -> dict[str, Any]:
    now = utc_now_iso()
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO accounts (
                provider, email, imap_host, imap_port, use_ssl, auth_type,
                credential_enc, refresh_token_enc, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(email, imap_host) DO UPDATE SET
                provider=excluded.provider,
                imap_port=excluded.imap_port,
                use_ssl=excluded.use_ssl,
                auth_type=excluded.auth_type,
                credential_enc=excluded.credential_enc,
                refresh_token_enc=excluded.refresh_token_enc,
                updated_at=excluded.updated_at
            """,
            (
                payload.provider,
                payload.email,
                payload.imap_host,
                payload.imap_port,
                1 if payload.use_ssl else 0,
                payload.auth_type,
                encrypt_text(payload.credential),
                encrypt_text(payload.refresh_token) if payload.refresh_token else None,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM accounts WHERE email = ? AND imap_host = ?",
            (payload.email, payload.imap_host),
        ).fetchone()
        return {"ok": True, "account": mask_account(row)}
    finally:
        conn.close()


def list_accounts() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM accounts ORDER BY id DESC").fetchall()
        return {"count": len(rows), "accounts": [mask_account(row) for row in rows]}
    finally:
        conn.close()


def get_account_or_404(account_id: int) -> sqlite3.Row:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Account not found")
        return row
    finally:
        conn.close()
