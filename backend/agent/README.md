# MailCleaner Agent Tools

MailCleaner now exposes a local agent-facing tool surface on top of the shared backend core.

## Available endpoints

- `GET /agent/tools`
- `POST /agent/tools/{tool_name}`

## Quick test

Run the backend locally:

```powershell
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

List tools:

```powershell
curl http://localhost:8000/agent/tools
```

Invoke a tool:

```powershell
curl -X POST http://localhost:8000/agent/tools/list_messages `
  -H "Content-Type: application/json" `
  -d "{\"arguments\":{\"limit\":10}}"
```

Sync one account:

```powershell
curl -X POST http://localhost:8000/agent/tools/sync_account `
  -H "Content-Type: application/json" `
  -d "{\"arguments\":{\"account_id\":1,\"days\":7,\"limit_per_folder\":100}}"
```

Schedule cleanup:

```powershell
curl -X POST http://localhost:8000/agent/tools/schedule_cleanup `
  -H "Content-Type: application/json" `
  -d "{\"arguments\":{\"account_id\":1,\"retention_days\":30}}"
```

Preview cleanup:

```powershell
curl -X POST http://localhost:8000/agent/tools/run_cleanup `
  -H "Content-Type: application/json" `
  -d "{\"arguments\":{\"dry_run\":true,\"limit\":20}}"
```

## Current tools

- `list_accounts`
- `list_messages`
- `sync_account`
- `group_summary`
- `rebuild_groups`
- `schedule_cleanup`
- `deletion_notifications`
- `run_cleanup`
- `restore_messages`
- `bulk_trash`

## Notes

- These tools operate against local MailCleaner state.
- The backend remains the source of truth; the agent adapter only forwards calls into the shared core.
- This makes it straightforward to attach OpenClaw, MCP, or a custom local agent runtime later.

