import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport, getDefaultEnvironment } from "@modelcontextprotocol/sdk/client/stdio.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { SSEClientTransport } from "@modelcontextprotocol/sdk/client/sse.js";
import { McpError, PromptListChangedNotificationSchema, ResourceListChangedNotificationSchema, ToolListChangedNotificationSchema, } from "@modelcontextprotocol/sdk/types.js";
import { AuthHandler } from "./auth.js";
import { errorResult } from "./provider.js";
import { errorMessage, passesFilter, resolveEnv } from "../util/common.js";
import { logger } from "../logger.js";
const HUB_VERSION = "1.0.0";
const MAX_BACKOFF_MS = 60_000;
/**
 * Connects to an existing MCP server (stdio, Streamable HTTP or SSE) as a client and
 * re-exposes its tools, resources and prompts. Reconnects automatically with backoff.
 */
export class McpUpstreamProvider {
    config;
    hub;
    client;
    tools = [];
    resources = [];
    templates = [];
    prompts = [];
    state = { state: "starting", tools: 0, resources: 0, prompts: 0 };
    auth;
    closed = false;
    reconnectTimer;
    backoffMs = 1_000;
    connecting;
    onChange;
    constructor(config, hub) {
        this.config = config;
        this.hub = hub;
        this.auth = new AuthHandler(config.auth);
    }
    async start() {
        await this.connect();
    }
    /** Re-fetches lists from the upstream server; reconnects if not connected. */
    async refresh() {
        if (!this.client)
            return this.connect();
        await this.loadLists();
    }
    async close() {
        this.closed = true;
        clearTimeout(this.reconnectTimer);
        const c = this.client;
        this.client = undefined;
        await c?.close().catch(() => undefined);
        this.state = { state: "closed", tools: 0, resources: 0, prompts: 0 };
    }
    status() {
        return this.state;
    }
    connect() {
        if (this.connecting)
            return this.connecting;
        this.connecting = this.doConnect().finally(() => (this.connecting = undefined));
        return this.connecting;
    }
    async doConnect() {
        const old = this.client;
        this.client = undefined;
        if (old) {
            old.onclose = undefined;
            await old.close().catch(() => undefined);
        }
        this.state = { ...this.state, state: "starting", error: undefined };
        const client = new Client({ name: `${this.hub.serverName}-proxy`, version: HUB_VERSION }, { capabilities: {} });
        client.setNotificationHandler(ToolListChangedNotificationSchema, async () => {
            await this.loadLists().catch((e) => this.logErr("reload after tools/list_changed", e));
        });
        client.setNotificationHandler(ResourceListChangedNotificationSchema, async () => {
            await this.loadLists().catch((e) => this.logErr("reload after resources/list_changed", e));
        });
        client.setNotificationHandler(PromptListChangedNotificationSchema, async () => {
            await this.loadLists().catch((e) => this.logErr("reload after prompts/list_changed", e));
        });
        try {
            const transport = this.createTransport();
            const timeout = this.config.timeoutMs ?? this.hub.defaultTimeoutMs;
            await client.connect(transport, { timeout });
            client.onclose = () => {
                if (this.client !== client)
                    return;
                this.client = undefined;
                this.state = { ...this.state, state: "error", error: "connection closed" };
                this.onChange?.();
                this.scheduleReconnect();
            };
            this.client = client;
            this.backoffMs = 1_000;
            await this.loadLists();
            const v = client.getServerVersion();
            logger.info({ service: this.config.name, upstream: v?.name, version: v?.version, tools: this.tools.length }, "connected to upstream MCP server");
        }
        catch (err) {
            await client.close().catch(() => undefined);
            this.client = undefined;
            this.tools = [];
            this.resources = [];
            this.templates = [];
            this.prompts = [];
            this.state = { state: "error", error: errorMessage(err), tools: 0, resources: 0, prompts: 0 };
            this.onChange?.();
            this.scheduleReconnect();
            throw err;
        }
    }
    scheduleReconnect() {
        if (this.closed || this.reconnectTimer)
            return;
        const delay = this.backoffMs;
        this.backoffMs = Math.min(this.backoffMs * 2, MAX_BACKOFF_MS);
        logger.warn({ service: this.config.name, inMs: delay }, "scheduling upstream reconnect");
        this.reconnectTimer = setTimeout(() => {
            this.reconnectTimer = undefined;
            if (this.closed)
                return;
            this.connect().catch((e) => this.logErr("reconnect", e));
        }, delay);
        this.reconnectTimer.unref();
    }
    createTransport() {
        const t = this.config.transport;
        if (t.type === "stdio") {
            if (!this.hub.allowStdio) {
                throw new Error("stdio upstream servers are disabled (HUB_ALLOW_STDIO=false)");
            }
            const transport = new StdioClientTransport({
                command: t.command,
                args: resolveEnv(t.args),
                env: { ...getDefaultEnvironment(), ...resolveEnv(t.env) },
                cwd: t.cwd,
                stderr: "pipe",
            });
            transport.stderr?.on("data", (chunk) => {
                for (const line of chunk.toString().split(/\r?\n/).filter(Boolean)) {
                    logger.debug({ service: this.config.name }, `[upstream stderr] ${line}`);
                }
            });
            return transport;
        }
        const staticHeaders = resolveEnv(t.headers);
        // Inject auth on every request so rotating OAuth tokens keep working on long-lived connections.
        const authFetch = async (url, init) => {
            const material = await this.auth.material();
            const headers = new Headers(init?.headers);
            for (const [k, v] of Object.entries({ ...staticHeaders, ...material.headers }))
                headers.set(k, v);
            const u = new URL(url.toString());
            for (const [k, v] of Object.entries(material.query))
                u.searchParams.set(k, v);
            return fetch(u, { ...init, headers });
        };
        const url = new URL(resolveEnv(t.url));
        return t.type === "streamable-http"
            ? new StreamableHTTPClientTransport(url, { fetch: authFetch })
            : new SSEClientTransport(url, { fetch: authFetch });
    }
    async loadLists() {
        const client = this.client;
        if (!client)
            return;
        const caps = client.getServerCapabilities() ?? {};
        const timeout = this.config.timeoutMs ?? this.hub.defaultTimeoutMs;
        const tools = [];
        if (caps.tools) {
            let cursor;
            do {
                const r = await client.listTools({ cursor }, { timeout });
                tools.push(...r.tools);
                cursor = r.nextCursor;
            } while (cursor);
        }
        const resources = [];
        const templates = [];
        if (caps.resources && this.config.exposeResources) {
            let cursor;
            do {
                const r = await client.listResources({ cursor }, { timeout });
                resources.push(...r.resources);
                cursor = r.nextCursor;
            } while (cursor);
            try {
                do {
                    const r = await client.listResourceTemplates({ cursor }, { timeout });
                    templates.push(...r.resourceTemplates);
                    cursor = r.nextCursor;
                } while (cursor);
            }
            catch {
                /* templates are optional */
            }
        }
        const prompts = [];
        if (caps.prompts && this.config.exposePrompts) {
            let cursor;
            do {
                const r = await client.listPrompts({ cursor }, { timeout });
                prompts.push(...r.prompts);
                cursor = r.nextCursor;
            } while (cursor);
        }
        this.tools = tools.filter((t) => passesFilter(this.config.tools, t.name));
        this.resources = resources;
        this.templates = templates;
        this.prompts = prompts;
        this.state = {
            state: "ready",
            tools: this.tools.length,
            resources: resources.length + templates.length,
            prompts: prompts.length,
            lastLoadedAt: new Date().toISOString(),
        };
        this.onChange?.();
    }
    requireClient() {
        if (!this.client) {
            this.connect().catch(() => undefined);
            throw new Error(`upstream MCP server "${this.config.name}" is not connected${this.state.error ? `: ${this.state.error}` : ""}`);
        }
        return this.client;
    }
    requestOptions(ctx) {
        return {
            timeout: this.config.timeoutMs ?? this.hub.defaultTimeoutMs,
            resetTimeoutOnProgress: true,
            signal: ctx.signal,
        };
    }
    listTools() {
        return this.tools;
    }
    async callTool(name, args, ctx) {
        if (!this.tools.some((t) => t.name === name))
            return errorResult(`Unknown tool: ${name}`);
        try {
            const client = this.requireClient();
            const result = await client.callTool({ name, arguments: args }, undefined, this.requestOptions(ctx));
            return result;
        }
        catch (err) {
            if (!(err instanceof McpError))
                this.onTransportError(err);
            return errorResult(`Upstream "${this.config.name}" error: ${errorMessage(err)}`);
        }
    }
    listResources() {
        return this.resources;
    }
    listResourceTemplates() {
        return this.templates;
    }
    async readResource(uri, ctx) {
        return (await this.requireClient().readResource({ uri }, this.requestOptions(ctx)));
    }
    listPrompts() {
        return this.prompts;
    }
    async getPrompt(name, args, ctx) {
        return (await this.requireClient().getPrompt({ name, arguments: args }, this.requestOptions(ctx)));
    }
    /** Non-protocol errors usually mean the connection is broken: reconnect in the background. */
    onTransportError(err) {
        const msg = errorMessage(err);
        if (/timed out|aborted/i.test(msg))
            return;
        logger.warn({ service: this.config.name, err: msg }, "upstream transport error, reconnecting");
        this.connect().catch(() => undefined);
    }
    logErr(what, err) {
        logger.warn({ service: this.config.name, err: errorMessage(err) }, `upstream ${what} failed`);
    }
}
//# sourceMappingURL=mcp-upstream.js.map