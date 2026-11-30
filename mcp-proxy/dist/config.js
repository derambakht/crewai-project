import path from "node:path";
function bool(v, def) {
    if (v === undefined || v === "")
        return def;
    return ["1", "true", "yes", "on"].includes(v.toLowerCase());
}
function list(v) {
    return (v ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
}
export function loadConfig(env = process.env) {
    const dataDir = env.HUB_DATA_DIR ?? path.resolve(process.cwd(), "data");
    const toolMode = (env.HUB_TOOL_MODE ?? "direct");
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
//# sourceMappingURL=config.js.map