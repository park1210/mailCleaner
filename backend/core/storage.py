from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3

from cryptography.fernet import Fernet


def resolve_data_dir() -> Path:
    custom = os.getenv("MAILCLEANER_DATA_DIR", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()

    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "MailCleaner"
    return Path.home() / ".local" / "share" / "mailcleaner"


DATA_DIR = resolve_data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "mailcleaner.db"
KEY_PATH = DATA_DIR / ".mailcleaner.key"
DEFAULT_RETENTION_DAYS = 30


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().replace(microsecond=0).isoformat()


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def get_cipher() -> Fernet:
    env_key = os.getenv("MAILCLEANER_CRED_KEY")
    if env_key:
        return Fernet(env_key.encode("utf-8"))

    if KEY_PATH.exists():
        key = KEY_PATH.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        KEY_PATH.write_bytes(key)
    return Fernet(key)


def encrypt_text(raw: str) -> str:
    if not raw:
        return ""
    token = get_cipher().encrypt(raw.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_text(enc: str | None) -> str:
    if not enc:
        return ""
    return get_cipher().decrypt(enc.encode("utf-8")).decode("utf-8")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def migrate_schema(conn: sqlite3.Connection) -> None:
    account_cols = table_columns(conn, "accounts")
    if "auth_type" not in account_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN auth_type TEXT DEFAULT 'password'")
    if "credential_enc" not in account_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN credential_enc TEXT")
    if "refresh_token_enc" not in account_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN refresh_token_enc TEXT")

    message_cols = table_columns(conn, "messages")
    if "delete_scheduled_at" not in message_cols:
        conn.execute("ALTER TABLE messages ADD COLUMN delete_scheduled_at TEXT")


def backfill_legacy_password(conn: sqlite3.Connection) -> None:
    cols = table_columns(conn, "accounts")
    if "password" not in cols or "credential_enc" not in cols:
        return

    legacy_rows = conn.execute(
        "SELECT id, password FROM accounts WHERE (credential_enc IS NULL OR credential_enc = '') AND password IS NOT NULL"
    ).fetchall()
    for row in legacy_rows:
        conn.execute(
            "UPDATE accounts SET auth_type = 'password', credential_enc = ?, updated_at = ? WHERE id = ?",
            (encrypt_text(row["password"]), utc_now_iso(), row["id"]),
        )


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                email TEXT NOT NULL,
                password TEXT,
                imap_host TEXT NOT NULL,
                imap_port INTEGER NOT NULL,
                use_ssl INTEGER NOT NULL DEFAULT 1,
                auth_type TEXT NOT NULL DEFAULT 'password',
                credential_enc TEXT,
                refresh_token_enc TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_sync_at TEXT
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_email_host
            ON accounts(email, imap_host);

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                folder TEXT NOT NULL,
                uid INTEGER NOT NULL,
                from_addr TEXT,
                subject TEXT,
                date_header TEXT,
                internaldate TEXT,
                size INTEGER,
                flags TEXT,
                group_name TEXT,
                deleted INTEGER NOT NULL DEFAULT 0,
                delete_scheduled_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(account_id, folder, uid),
                FOREIGN KEY(account_id) REFERENCES accounts(id)
            );

            CREATE INDEX IF NOT EXISTS idx_messages_account ON messages(account_id);
            CREATE INDEX IF NOT EXISTS idx_messages_group ON messages(group_name);
            CREATE INDEX IF NOT EXISTS idx_messages_deleted ON messages(deleted);

            CREATE TABLE IF NOT EXISTS cleanup_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL UNIQUE,
                rule_name TEXT NOT NULL,
                scheduled_delete_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                notified_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(message_id) REFERENCES messages(id)
            );

            CREATE INDEX IF NOT EXISTS idx_cleanup_status_scheduled
            ON cleanup_queue(status, scheduled_delete_at);

            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                email TEXT NOT NULL,
                imap_host TEXT NOT NULL,
                imap_port INTEGER NOT NULL,
                use_ssl INTEGER NOT NULL DEFAULT 1,
                frontend_redirect TEXT,
                created_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        migrate_schema(conn)
        backfill_legacy_password(conn)
        conn.commit()
    finally:
        conn.close()

