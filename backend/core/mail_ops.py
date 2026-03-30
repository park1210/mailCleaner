from datetime import datetime, timedelta
from email.parser import BytesParser
from email.policy import default
import sqlite3
from typing import Any

from fastapi import HTTPException
from imapclient import IMAPClient

from .accounts import connect_imap_from_account, get_account_or_404
from .storage import DEFAULT_RETENTION_DAYS, get_conn, to_iso, utc_now, utc_now_iso


def classify_message(from_addr: str, subject: str, flags: str) -> str:
    text = f"{from_addr} {subject}".lower()
    flags_text = (flags or "").lower()

    promo_words = ["sale", "event", "coupon", "promotion", "deal", "newsletter", "unsubscribe", "advert"]
    spam_words = ["casino", "loan", "bitcoin", "adult", "free money", "winner"]
    finance_words = ["receipt", "invoice", "payment", "billing"]
    social_words = ["github", "linkedin", "facebook", "instagram", "slack", "discord", "notion"]

    if "\\junk" in flags_text or "\\spam" in flags_text:
        return "spam"
    if any(word in text for word in spam_words):
        return "spam"
    if any(word in text for word in promo_words):
        return "promotion"
    if any(word in text for word in finance_words):
        return "finance"
    if any(word in text for word in social_words):
        return "social"
    if any(token in text for token in ["noreply", "no-reply", "do-not-reply"]):
        return "notification"
    return "personal_or_work"


def fetch_folder_messages(client: IMAPClient, folder: str, days: int, limit: int) -> list[dict[str, Any]]:
    client.select_folder(folder, readonly=True)
    since_date = (utc_now() - timedelta(days=days)).date()
    uids = client.search(["SINCE", since_date.strftime("%d-%b-%Y")])
    uids = sorted(uids, reverse=True)[:limit]
    if not uids:
        return []

    fetch_data = client.fetch(uids, ["BODY.PEEK[HEADER]", "FLAGS", "INTERNALDATE", "RFC822.SIZE"])
    messages: list[dict[str, Any]] = []
    for uid in uids:
        item = fetch_data.get(uid, {})
        raw_header = item.get(b"BODY[HEADER]") or item.get(b"BODY.PEEK[HEADER]") or b""
        parsed = BytesParser(policy=default).parsebytes(raw_header)

        from_addr = parsed.get("From", "")
        subject = parsed.get("Subject", "")
        date_header = parsed.get("Date", "")
        internaldate = item.get(b"INTERNALDATE")
        size = item.get(b"RFC822.SIZE")
        flags = [f.decode() if isinstance(f, (bytes, bytearray)) else str(f) for f in item.get(b"FLAGS", [])]

        messages.append(
            {
                "uid": uid,
                "folder": folder,
                "from_addr": from_addr,
                "subject": subject,
                "date_header": date_header,
                "internaldate": internaldate.isoformat() if internaldate else None,
                "size": int(size) if isinstance(size, int) else None,
                "flags": ",".join(flags),
            }
        )
    return messages


def schedule_cleanup_for_candidates(
    conn: sqlite3.Connection,
    account_id: int | None = None,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> int:
    sql = """
        SELECT id, group_name
        FROM messages
        WHERE deleted = 0 AND group_name IN ('spam', 'promotion')
          AND id NOT IN (SELECT message_id FROM cleanup_queue WHERE status IN ('pending', 'notified'))
    """
    params: list[Any] = []
    if account_id is not None:
        sql += " AND account_id = ?"
        params.append(account_id)

    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return 0

    now = utc_now_iso()
    scheduled = to_iso(utc_now() + timedelta(days=retention_days))
    conn.executemany(
        """
        INSERT INTO cleanup_queue (message_id, rule_name, scheduled_delete_at, status, created_at, updated_at)
        VALUES (?, ?, ?, 'pending', ?, ?)
        ON CONFLICT(message_id) DO NOTHING
        """,
        [(row["id"], f"auto_{row['group_name']}_cleanup", scheduled, now, now) for row in rows],
    )
    conn.execute(
        "UPDATE messages SET delete_scheduled_at = ?, updated_at = ? WHERE id IN (%s)"
        % ",".join(["?"] * len(rows)),
        [scheduled, now, *[row["id"] for row in rows]],
    )
    return len(rows)


def save_messages(account_id: int, messages: list[dict[str, Any]]) -> int:
    if not messages:
        return 0

    now = utc_now_iso()
    conn = get_conn()
    try:
        conn.executemany(
            """
            INSERT INTO messages (
                account_id, folder, uid, from_addr, subject, date_header, internaldate,
                size, flags, group_name, deleted, delete_scheduled_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)
            ON CONFLICT(account_id, folder, uid) DO UPDATE SET
                from_addr=excluded.from_addr,
                subject=excluded.subject,
                date_header=excluded.date_header,
                internaldate=excluded.internaldate,
                size=excluded.size,
                flags=excluded.flags,
                group_name=excluded.group_name,
                deleted=0,
                updated_at=excluded.updated_at
            """,
            [
                (
                    account_id,
                    m["folder"],
                    m["uid"],
                    m["from_addr"],
                    m["subject"],
                    m["date_header"],
                    m["internaldate"],
                    m["size"],
                    m["flags"],
                    classify_message(m["from_addr"], m["subject"], m["flags"]),
                    now,
                    now,
                )
                for m in messages
            ],
        )

        schedule_cleanup_for_candidates(conn, account_id=account_id, retention_days=DEFAULT_RETENTION_DAYS)
        conn.commit()
        return len(messages)
    finally:
        conn.close()


def sync_account_messages(account: sqlite3.Row, req: Any) -> dict[str, Any]:
    client = connect_imap_from_account(account)
    try:
        folders = [req.folder]
        if req.all_folders:
            listed = client.list_folders()
            folders = [entry[2] for entry in listed if isinstance(entry[2], str)]

        per_folder: list[dict[str, Any]] = []
        total_saved = 0
        errors: list[str] = []
        for folder in folders:
            try:
                messages = fetch_folder_messages(client, folder, req.days, req.limit_per_folder)
                saved = save_messages(account["id"], messages)
                total_saved += saved
                per_folder.append({"folder": folder, "saved": saved})
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{folder}: {exc}")

        conn = get_conn()
        try:
            now = utc_now_iso()
            conn.execute(
                "UPDATE accounts SET last_sync_at = ?, updated_at = ? WHERE id = ?",
                (now, now, account["id"]),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "account_id": account["id"],
            "email": account["email"],
            "folders": per_folder,
            "saved_total": total_saved,
            "errors": errors,
        }
    finally:
        try:
            client.logout()
        except Exception:
            pass


def detect_trash_folder(client: IMAPClient) -> str | None:
    candidates = []
    for _, _, folder_name in client.list_folders():
        name = folder_name.lower()
        candidates.append(folder_name)
        if any(token in name for token in ["trash", "bin", "deleted", "휴지통"]):
            return folder_name
    return candidates[0] if candidates else None


def list_messages(
    account_id: int | None = None,
    group_name: str | None = None,
    q: str | None = None,
    include_deleted: bool = False,
    only_scheduled: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    sql = """
        SELECT
            m.*,
            a.email AS account_email,
            a.provider,
            cq.status AS cleanup_status,
            cq.scheduled_delete_at
        FROM messages m
        JOIN accounts a ON a.id = m.account_id
        LEFT JOIN cleanup_queue cq ON cq.message_id = m.id AND cq.status IN ('pending', 'notified')
        WHERE 1 = 1
    """
    params: list[Any] = []

    if not include_deleted:
        sql += " AND m.deleted = 0"
    if only_scheduled:
        sql += " AND cq.id IS NOT NULL"
    if account_id is not None:
        sql += " AND m.account_id = ?"
        params.append(account_id)
    if group_name:
        sql += " AND m.group_name = ?"
        params.append(group_name)
    if q:
        sql += " AND (m.subject LIKE ? OR m.from_addr LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like])

    sql += " ORDER BY COALESCE(m.internaldate, m.date_header) DESC, m.id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    conn = get_conn()
    try:
        rows = conn.execute(sql, params).fetchall()
        return {"count": len(rows), "messages": [dict(row) for row in rows]}
    finally:
        conn.close()


def group_summary(account_id: int | None = None) -> dict[str, Any]:
    sql = """
        SELECT group_name, COUNT(*) AS count
        FROM messages
        WHERE deleted = 0
    """
    params: list[Any] = []
    if account_id is not None:
        sql += " AND account_id = ?"
        params.append(account_id)
    sql += " GROUP BY group_name ORDER BY count DESC"

    conn = get_conn()
    try:
        rows = conn.execute(sql, params).fetchall()
        return {"groups": [dict(row) for row in rows]}
    finally:
        conn.close()


def rebuild_groups(account_id: int | None = None, retention_days: int = DEFAULT_RETENTION_DAYS) -> dict[str, Any]:
    conn = get_conn()
    try:
        if account_id is None:
            rows = conn.execute("SELECT id, from_addr, subject, flags FROM messages WHERE deleted = 0").fetchall()
        else:
            rows = conn.execute(
                "SELECT id, from_addr, subject, flags FROM messages WHERE account_id = ? AND deleted = 0",
                (account_id,),
            ).fetchall()

        now = utc_now_iso()
        updated = 0
        for row in rows:
            group = classify_message(row["from_addr"] or "", row["subject"] or "", row["flags"] or "")
            conn.execute(
                "UPDATE messages SET group_name = ?, updated_at = ? WHERE id = ?",
                (group, now, row["id"]),
            )
            updated += 1

        queued = schedule_cleanup_for_candidates(conn, account_id=account_id, retention_days=retention_days)
        conn.commit()
        return {"ok": True, "updated": updated, "queued": queued}
    finally:
        conn.close()


def run_auto_rules(account_id: int | None = None, retention_days: int = DEFAULT_RETENTION_DAYS) -> dict[str, Any]:
    conn = get_conn()
    try:
        queued = schedule_cleanup_for_candidates(conn, account_id=account_id, retention_days=retention_days)
        conn.commit()
        return {
            "ok": True,
            "rule": "auto_spam_promotion_cleanup",
            "retention_days": retention_days,
            "queued": queued,
        }
    finally:
        conn.close()


def deletion_notifications(days_ahead: int = 3, mark_notified: bool = True) -> dict[str, Any]:
    now = utc_now()
    threshold = now + timedelta(days=days_ahead)
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT
                cq.id AS queue_id,
                cq.message_id,
                cq.rule_name,
                cq.status,
                cq.scheduled_delete_at,
                cq.notified_at,
                m.subject,
                m.from_addr,
                a.email AS account_email
            FROM cleanup_queue cq
            JOIN messages m ON m.id = cq.message_id
            JOIN accounts a ON a.id = m.account_id
            WHERE cq.status IN ('pending', 'notified')
              AND m.deleted = 0
              AND datetime(cq.scheduled_delete_at) <= datetime(?)
            ORDER BY datetime(cq.scheduled_delete_at) ASC
            """,
            (to_iso(threshold),),
        ).fetchall()

        if mark_notified and rows:
            ids = [row["queue_id"] for row in rows if row["notified_at"] is None]
            if ids:
                now_iso = utc_now_iso()
                conn.execute(
                    "UPDATE cleanup_queue SET status = 'notified', notified_at = ?, updated_at = ? WHERE id IN (%s)"
                    % ",".join(["?"] * len(ids)),
                    [now_iso, now_iso, *ids],
                )
        conn.commit()

        due_now = [dict(row) for row in rows if datetime.fromisoformat(row["scheduled_delete_at"]) <= now]
        upcoming = [dict(row) for row in rows if datetime.fromisoformat(row["scheduled_delete_at"]) > now]
        return {
            "count": len(rows),
            "due_now_count": len(due_now),
            "upcoming_count": len(upcoming),
            "items": [dict(row) for row in rows],
        }
    finally:
        conn.close()


def list_cleanup_queue(status: str = "pending", limit: int = 200) -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT
                cq.id AS queue_id,
                cq.status,
                cq.scheduled_delete_at,
                cq.rule_name,
                m.id AS message_id,
                m.subject,
                m.from_addr,
                m.group_name,
                a.email AS account_email
            FROM cleanup_queue cq
            JOIN messages m ON m.id = cq.message_id
            JOIN accounts a ON a.id = m.account_id
            WHERE cq.status = ?
            ORDER BY datetime(cq.scheduled_delete_at) ASC
            LIMIT ?
            """,
            (status, limit),
        ).fetchall()
        return {"count": len(rows), "items": [dict(row) for row in rows]}
    finally:
        conn.close()


def run_cleanup(dry_run: bool = True, limit: int = 200) -> dict[str, Any]:
    conn = get_conn()
    try:
        due_rows = conn.execute(
            """
            SELECT
                cq.id AS queue_id,
                cq.message_id,
                m.id,
                m.account_id,
                m.folder,
                m.uid,
                m.subject,
                a.email,
                a.imap_host,
                a.imap_port,
                a.use_ssl,
                a.auth_type,
                a.credential_enc
            FROM cleanup_queue cq
            JOIN messages m ON m.id = cq.message_id
            JOIN accounts a ON a.id = m.account_id
            WHERE cq.status IN ('pending', 'notified')
              AND m.deleted = 0
              AND datetime(cq.scheduled_delete_at) <= datetime(?)
            ORDER BY datetime(cq.scheduled_delete_at) ASC
            LIMIT ?
            """,
            (utc_now_iso(), limit),
        ).fetchall()
    finally:
        conn.close()

    if dry_run:
        return {"ok": True, "dry_run": True, "count": len(due_rows), "items": [dict(row) for row in due_rows]}

    by_account: dict[int, list[sqlite3.Row]] = {}
    for row in due_rows:
        by_account.setdefault(row["account_id"], []).append(row)

    deleted_msg_ids: list[int] = []
    done_queue_ids: list[int] = []
    errors: list[str] = []

    for account_rows in by_account.values():
        first = account_rows[0]
        try:
            account = get_account_or_404(first["account_id"])
            client = connect_imap_from_account(account)
        except HTTPException as exc:
            errors.append(f"{first['email']}: login failed ({exc.detail})")
            continue

        try:
            trash_folder = detect_trash_folder(client)
            folder_map: dict[str, list[tuple[int, int]]] = {}
            for row in account_rows:
                folder_map.setdefault(row["folder"], []).append((row["uid"], row["message_id"]))

            for folder, items in folder_map.items():
                try:
                    client.select_folder(folder, readonly=False)
                    uids = [uid for uid, _ in items]
                    if trash_folder and trash_folder != folder:
                        client.copy(uids, trash_folder)
                    client.add_flags(uids, [b"\\Deleted"], silent=True)
                    client.expunge()
                    for _, message_id in items:
                        deleted_msg_ids.append(message_id)
                    for row in account_rows:
                        if row["folder"] == folder:
                            done_queue_ids.append(row["queue_id"])
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{first['email']}::{folder}: {exc}")
        finally:
            try:
                client.logout()
            except Exception:
                pass

    conn = get_conn()
    try:
        now = utc_now_iso()
        if deleted_msg_ids:
            conn.execute(
                "UPDATE messages SET deleted = 1, updated_at = ? WHERE id IN (%s)"
                % ",".join(["?"] * len(deleted_msg_ids)),
                [now, *deleted_msg_ids],
            )
        if done_queue_ids:
            conn.execute(
                "UPDATE cleanup_queue SET status = 'done', updated_at = ? WHERE id IN (%s)"
                % ",".join(["?"] * len(done_queue_ids)),
                [now, *done_queue_ids],
            )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "dry_run": False,
        "due_count": len(due_rows),
        "deleted_count": len(deleted_msg_ids),
        "errors": errors,
    }


def restore_messages(message_ids: list[int]) -> dict[str, Any]:
    if not message_ids:
        raise HTTPException(status_code=400, detail="message_ids is empty")

    placeholders = ",".join(["?"] * len(message_ids))
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT id FROM messages WHERE id IN ({placeholders}) AND deleted = 1",
            message_ids,
        ).fetchall()
        restored_ids = [int(row["id"]) for row in rows]
        if not restored_ids:
            return {"ok": True, "restored_count": 0}

        now = utc_now_iso()
        ph2 = ",".join(["?"] * len(restored_ids))
        conn.execute(
            f"""
            UPDATE messages
            SET deleted = 0, delete_scheduled_at = NULL, updated_at = ?
            WHERE id IN ({ph2})
            """,
            [now, *restored_ids],
        )
        conn.execute(
            f"""
            UPDATE cleanup_queue
            SET status = 'pending', updated_at = ?, notified_at = NULL
            WHERE message_id IN ({ph2}) AND status = 'done'
            """,
            [now, *restored_ids],
        )
        conn.commit()
        return {"ok": True, "restored_count": len(restored_ids)}
    finally:
        conn.close()


def bulk_trash(message_ids: list[int], dry_run: bool = True) -> dict[str, Any]:
    if not message_ids:
        raise HTTPException(status_code=400, detail="message_ids is empty")

    placeholders = ",".join(["?"] * len(message_ids))
    conn = get_conn()
    try:
        rows = conn.execute(
            f"""
            SELECT
                m.id,
                m.account_id,
                m.folder,
                m.uid,
                m.subject,
                a.email,
                a.imap_host,
                a.imap_port,
                a.use_ssl,
                a.auth_type,
                a.credential_enc
            FROM messages m
            JOIN accounts a ON a.id = m.account_id
            WHERE m.id IN ({placeholders}) AND m.deleted = 0
            """,
            message_ids,
        ).fetchall()
    finally:
        conn.close()

    if dry_run:
        return {"ok": True, "dry_run": True, "count": len(rows), "messages": [dict(row) for row in rows]}

    by_account: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        by_account.setdefault(row["account_id"], []).append(row)

    moved_ids: list[int] = []
    errors: list[str] = []

    for account_rows in by_account.values():
        first = account_rows[0]
        try:
            account = get_account_or_404(first["account_id"])
            client = connect_imap_from_account(account)
        except HTTPException as exc:
            errors.append(f"{first['email']}: {exc.detail}")
            continue

        try:
            trash_folder = detect_trash_folder(client)
            folder_map: dict[str, list[tuple[int, int]]] = {}
            for row in account_rows:
                folder_map.setdefault(row["folder"], []).append((row["uid"], row["id"]))

            for folder, pairs in folder_map.items():
                uids = [uid for uid, _ in pairs]
                try:
                    client.select_folder(folder, readonly=False)
                    if trash_folder and trash_folder != folder:
                        client.copy(uids, trash_folder)
                    client.add_flags(uids, [b"\\Deleted"], silent=True)
                    client.expunge()
                    moved_ids.extend([msg_id for _, msg_id in pairs])
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{first['email']}::{folder}: {exc}")
        finally:
            try:
                client.logout()
            except Exception:
                pass

    if moved_ids:
        conn = get_conn()
        try:
            now = utc_now_iso()
            conn.execute(
                f"UPDATE messages SET deleted = 1, updated_at = ? WHERE id IN ({','.join(['?'] * len(moved_ids))})",
                [now, *moved_ids],
            )
            conn.execute(
                f"UPDATE cleanup_queue SET status = 'done', updated_at = ? WHERE message_id IN ({','.join(['?'] * len(moved_ids))})",
                [now, *moved_ids],
            )
            conn.commit()
        finally:
            conn.close()

    return {"ok": True, "dry_run": False, "deleted_count": len(moved_ids), "errors": errors}
