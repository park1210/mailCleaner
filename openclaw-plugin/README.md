# OpenClaw MailCleaner Plugin Skeleton

This is a starter plugin that forwards OpenClaw tool calls to a running local MailCleaner backend.

## Expected local backend

The plugin assumes MailCleaner is running at:

```text
http://127.0.0.1:8000
```

You can change that with plugin config.

## Files

- `openclaw.plugin.json`: native OpenClaw plugin manifest
- `index.ts`: runtime tool registration example
- `package.json`: local dependency metadata

## Next step

Install dependencies in this folder, then point OpenClaw at this plugin root and enable the plugin.

