import { Type } from "@sinclair/typebox";

type PluginApi = {
  config: {
    get<T = unknown>(key: string): T | undefined;
  };
  registerTool: (tool: {
    name: string;
    description: string;
    parameters: unknown;
    execute: (_id: string, params: Record<string, unknown>) => Promise<unknown>;
  }) => void;
};

async function callMailCleaner(baseUrl: string, toolName: string, params: Record<string, unknown>) {
  const response = await fetch(`${baseUrl}/agent/tools/${toolName}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ arguments: params }),
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(`MailCleaner tool call failed: ${response.status} ${text}`);
  }

  const result = await response.json();
  return {
    content: [
      {
        type: "text",
        text: JSON.stringify(result, null, 2),
      },
    ],
  };
}

export default function register(api: PluginApi) {
  const baseUrl = api.config.get<string>("baseUrl") || "http://127.0.0.1:8000";

  api.registerTool({
    name: "mailcleaner_list_accounts",
    description: "List mail accounts available in MailCleaner.",
    parameters: Type.Object({}),
    async execute(_id, params) {
      return callMailCleaner(baseUrl, "list_accounts", params);
    },
  });

  api.registerTool({
    name: "mailcleaner_list_messages",
    description: "List or search MailCleaner messages from local synced storage.",
    parameters: Type.Object({
      account_id: Type.Optional(Type.Number()),
      group_name: Type.Optional(Type.String()),
      q: Type.Optional(Type.String()),
      include_deleted: Type.Optional(Type.Boolean()),
      only_scheduled: Type.Optional(Type.Boolean()),
      limit: Type.Optional(Type.Number()),
      offset: Type.Optional(Type.Number()),
    }),
    async execute(_id, params) {
      return callMailCleaner(baseUrl, "list_messages", params);
    },
  });

  api.registerTool({
    name: "mailcleaner_sync_account",
    description: "Sync one linked account from IMAP into MailCleaner local storage.",
    parameters: Type.Object({
      account_id: Type.Number(),
      days: Type.Optional(Type.Number()),
      limit_per_folder: Type.Optional(Type.Number()),
      folder: Type.Optional(Type.String()),
      all_folders: Type.Optional(Type.Boolean()),
    }),
    async execute(_id, params) {
      return callMailCleaner(baseUrl, "sync_account", params);
    },
  });

  api.registerTool({
    name: "mailcleaner_schedule_cleanup",
    description: "Schedule cleanup for spam and promotion messages.",
    parameters: Type.Object({
      account_id: Type.Optional(Type.Number()),
      retention_days: Type.Optional(Type.Number()),
    }),
    async execute(_id, params) {
      return callMailCleaner(baseUrl, "schedule_cleanup", params);
    },
  });

  api.registerTool({
    name: "mailcleaner_run_cleanup",
    description: "Preview or execute scheduled deletions in MailCleaner.",
    parameters: Type.Object({
      dry_run: Type.Optional(Type.Boolean()),
      limit: Type.Optional(Type.Number()),
    }),
    async execute(_id, params) {
      return callMailCleaner(baseUrl, "run_cleanup", params);
    },
  });
}
