import path from "node:path";

export type ToolExposureMode = "direct" | "discovery" | "both";

export interface HubConfig {
  /** HTTP port for the hub (MCP endpoint + admin API + admin UI). */
  port: number;
  host: string;
  /** Public name announced to MCP clients during initialize. */
  serverName: string;
  /** Path of the JSON registry file (services + consumers). */
  registryFile: string;
  /** Append-only audit log (JSON lines). Empty string disables file output. */
  auditFile: string;
  /** Include tool-call arguments in the audit log (may contain PII). */
  auditIncludeArgs: boolean;
  /** Token protecting /admin endpoints. Required in HTTP mode. */
  adminToken: string | undefined;
  /**
   * When true, the /mcp endpoint accepts requests without a consumer API key and
   * grants full access. Only for local development.
   */
  allowAnonymous: boolean;
  /** Allow registering upstream MCP servers that run as local processes (stdio). */
  allowStdio: boolean;
  /** Default way tools are exposed to consumers (can be overridden per consumer). */
  toolMode: ToolExposureMode;
  /** Separator between namespace and tool name, e.g. hr__get_employee. */
  separator: string;
  /** Default timeout for REST/MCP upstream calls. */
  defaultTimeoutMs: number;
  /** Max size of a REST response returned to the model. */
  maxResponseBytes: number;
  /** Allowed Host headers for DNS-rebinding protection (comma separated). Empty = disabled. */
  allowedHosts: string[];
  /** Allowed CORS origins for /mcp and /admin (comma separated). Empty = no CORS headers. */
  corsOrigins: string[];
  logLevel: string;
}

function bool(v: string | undefined, def: boolean): boolean {
  if (v === undefined || v === "") return def;
  return ["1", "true", "yes", "on"].includes(v.toLowerCase());
}

function list(v: string | undefined): string[] {
  return (v ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export function loadConfig(env: NodeJS.ProcessEnv = process.env): HubConfig {
  const dataDir = env.HUB_DATA_DIR ?? path.resolve(process.cwd(), "data");
  const toolMode = (env.HUB_TOOL_MODE ?? "direct") as ToolExposureMode;
  if (!["direct", "discovery", "both"].includes(toolMode)) {
    throw new Error(`HUB_TOOL_MODE must be direct|discovery|both, got "${toolMode}"`);
  }
  return {
    port: Number(env.HUB_PORT ?? env.PORT ?? 3000),
    host: env.HUB_HOST ?? "0.0.0.0",
    serverName: env.HUB_SERVER_NAME ?? "org-mcp-hub",
    registryFile: env.HUB_REGISTRY_FILE ?? path.join(dataDir, "registry.json"),
    auditFile: env.HUB_AUDIT_FILE ?? path.join(dataDir, "audit.log"),
    auditIncludeArgs: bool(env.HUB_AUDIT_INCLUDE_ARGS, false),
    adminToken: env.HUB_ADMIN_TOKEN || undefined,
    allowAnonymous: bool(env.HUB_ALLOW_ANONYMOUS, false),
    allowStdio: bool(env.HUB_ALLOW_STDIO, true),
    toolMode,
    separator: env.HUB_TOOL_SEPARATOR ?? "__",
    defaultTimeoutMs: Number(env.HUB_DEFAULT_TIMEOUT_MS ?? 30_000),
    maxResponseBytes: Number(env.HUB_MAX_RESPONSE_BYTES ?? 200_000),
    allowedHosts: list(env.HUB_ALLOWED_HOSTS),
    corsOrigins: list(env.HUB_CORS_ORIGINS),
    logLevel: env.HUB_LOG_LEVEL ?? "info",
  };
}
