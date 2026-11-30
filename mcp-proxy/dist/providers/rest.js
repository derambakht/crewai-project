import { AuthHandler } from "./auth.js";
import { buildInputSchema, loadSpec, operationsFromSpec } from "./openapi.js";
import { errorResult } from "./provider.js";
import { errorMessage, passesFilter, resolveEnv, truncate } from "../util/common.js";
import { logger } from "../logger.js";
const RETRY_MIN_MS = 2_000;
const RETRY_MAX_MS = 5 * 60_000;
/** Exposes a REST API (OpenAPI-described and/or manually declared operations) as MCP tools. */
export class RestProvider {
    config;
    hub;
    ops = new Map();
    state = { state: "starting", tools: 0, resources: 0, prompts: 0 };
    auth;
    closed = false;
    retryTimer;
    retryMs = RETRY_MIN_MS;
    onChange;
    constructor(config, hub) {
        this.config = config;
        this.hub = hub;
        this.auth = new AuthHandler(config.auth);
    }
    async start() {
        await this.refresh();
    }
    async refresh() {
        try {
            const defs = [];
            if (this.config.openapi) {
                const headers = this.config.openapi.useAuthForSpec ? (await this.auth.material()).headers : {};
                const spec = await loadSpec({ url: this.config.openapi.url && resolveEnv(this.config.openapi.url), spec: this.config.openapi.spec }, headers);
                defs.push(...operationsFromSpec(spec, this.config.openapi.includeTags));
            }
            // manual operations override generated ones with the same name
            for (const op of this.config.operations) {
                const i = defs.findIndex((d) => d.name === op.name);
                if (i >= 0)
                    defs[i] = op;
                else
                    defs.push(op);
            }
            const next = new Map();
            for (const op of defs) {
                if (!passesFilter(this.config.tools, op.name))
                    continue;
                const { schema, argMap } = buildInputSchema(op);
                const readOnly = op.readOnly ?? (op.method === "GET" || op.method === "HEAD");
                next.set(op.name, {
                    op,
                    argMap,
                    tool: {
                        name: op.name,
                        title: op.title,
                        description: op.description ?? `${op.method} ${op.path}`,
                        inputSchema: schema,
                        annotations: {
                            title: op.title,
                            readOnlyHint: readOnly,
                            destructiveHint: op.destructive ?? op.method === "DELETE",
                            idempotentHint: ["GET", "HEAD", "PUT", "DELETE"].includes(op.method),
                            openWorldHint: false,
                        },
                    },
                });
            }
            this.ops = next;
            this.state = {
                state: "ready",
                tools: next.size,
                resources: 0,
                prompts: 0,
                lastLoadedAt: new Date().toISOString(),
            };
            this.retryMs = RETRY_MIN_MS;
        }
        catch (err) {
            if (this.ops.size > 0) {
                // keep serving the last good tool set
                this.state = { ...this.state, state: "ready", error: `last refresh failed: ${errorMessage(err)}` };
            }
            else {
                this.state = { ...this.state, state: "error", error: errorMessage(err) };
                this.scheduleRetry();
            }
            throw err;
        }
        finally {
            this.onChange?.();
        }
    }
    /** Retries loading the spec with exponential backoff (e.g. API not reachable at boot). */
    scheduleRetry() {
        if (this.closed || this.retryTimer)
            return;
        const delay = this.retryMs;
        this.retryMs = Math.min(this.retryMs * 2, RETRY_MAX_MS);
        logger.warn({ service: this.config.name, inMs: delay }, "scheduling REST spec reload");
        this.retryTimer = setTimeout(() => {
            this.retryTimer = undefined;
            if (!this.closed)
                this.refresh().catch(() => undefined);
        }, delay);
        this.retryTimer.unref();
    }
    async close() {
        this.closed = true;
        clearTimeout(this.retryTimer);
        this.ops.clear();
        this.state = { state: "closed", tools: 0, resources: 0, prompts: 0 };
    }
    status() {
        return this.state;
    }
    listTools() {
        return [...this.ops.values()].map((o) => o.tool);
    }
    async callTool(name, args, ctx) {
        const compiled = this.ops.get(name);
        if (!compiled)
            return errorResult(`Unknown tool: ${name}`);
        try {
            let res = await this.execute(compiled, args, ctx);
            if (res.status === 401 && this.config.auth.type === "oauth2_client_credentials") {
                this.auth.invalidate();
                res = await this.execute(compiled, args, ctx);
            }
            return await this.toResult(res);
        }
        catch (err) {
            logger.warn({ service: this.config.name, tool: name, err: errorMessage(err) }, "REST call failed");
            return errorResult(`Request to ${this.config.name} failed: ${errorMessage(err)}`);
        }
    }
    async execute({ op, argMap }, args, ctx) {
        const auth = await this.auth.material();
        let path = op.path;
        const query = new URLSearchParams(auth.query);
        const headers = {
            Accept: "application/json, text/plain;q=0.9, */*;q=0.8",
            ...resolveEnv(this.config.headers),
            ...auth.headers,
        };
        if (this.config.forwardConsumer)
            headers["X-MCP-Hub-Consumer"] = ctx.consumerId;
        for (const [argName, p] of argMap) {
            const v = args[argName];
            if (v === undefined || v === null) {
                if (p.required)
                    throw new Error(`missing required parameter "${argName}"`);
                continue;
            }
            if (p.in === "path") {
                path = path.split(`{${p.name}}`).join(encodeURIComponent(scalar(v)));
            }
            else if (p.in === "query") {
                if (Array.isArray(v))
                    v.forEach((x) => query.append(p.name, scalar(x)));
                else
                    query.append(p.name, scalar(v));
            }
            else {
                headers[p.name] = scalar(v);
            }
        }
        let body;
        if (op.body && args.body !== undefined) {
            const ct = op.body.contentType;
            headers["Content-Type"] = ct;
            if (ct === "application/x-www-form-urlencoded" && args.body && typeof args.body === "object") {
                body = new URLSearchParams(Object.entries(args.body).map(([k, v]) => [k, scalar(v)])).toString();
            }
            else if (typeof args.body === "string" && !/json/i.test(ct)) {
                body = args.body;
            }
            else {
                body = JSON.stringify(args.body);
            }
        }
        else if (op.body?.required) {
            throw new Error(`missing required parameter "body"`);
        }
        const base = resolveEnv(this.config.baseUrl).replace(/\/+$/, "");
        const qs = query.toString();
        const url = `${base}${path}${qs ? `?${qs}` : ""}`;
        const timeout = AbortSignal.timeout(this.config.timeoutMs ?? this.hub.defaultTimeoutMs);
        const signal = ctx.signal ? AbortSignal.any([ctx.signal, timeout]) : timeout;
        logger.debug({ service: this.config.name, method: op.method, url }, "REST call");
        return fetch(url, { method: op.method, headers, body, signal });
    }
    async toResult(res) {
        const ct = res.headers.get("content-type") ?? "";
        const isError = !res.ok;
        const prefix = isError ? `HTTP ${res.status} ${res.statusText}\n` : "";
        if (ct.startsWith("image/")) {
            const buf = Buffer.from(await res.arrayBuffer());
            return { isError, content: [{ type: "image", data: buf.toString("base64"), mimeType: ct.split(";")[0] }] };
        }
        let text = await res.text();
        if (/json/i.test(ct) && text) {
            try {
                text = JSON.stringify(JSON.parse(text), null, 2);
            }
            catch {
                /* keep raw */
            }
        }
        else if (!text && res.ok) {
            text = `HTTP ${res.status} ${res.statusText} (empty body)`;
        }
        return {
            isError,
            content: [{ type: "text", text: truncate(prefix + text, this.hub.maxResponseBytes) }],
        };
    }
    // REST services expose tools only.
    listResources() {
        return [];
    }
    listResourceTemplates() {
        return [];
    }
    async readResource(uri) {
        throw new Error(`Resource not found: ${uri}`);
    }
    listPrompts() {
        return [];
    }
    async getPrompt(name) {
        throw new Error(`Prompt not found: ${name}`);
    }
}
function scalar(v) {
    return typeof v === "object" ? JSON.stringify(v) : String(v);
}
//# sourceMappingURL=rest.js.map