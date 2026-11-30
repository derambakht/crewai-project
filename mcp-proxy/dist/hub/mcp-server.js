import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ErrorCode, GetPromptRequestSchema, ListPromptsRequestSchema, ListResourcesRequestSchema, ListResourceTemplatesRequestSchema, ListToolsRequestSchema, McpError, ReadResourceRequestSchema, } from "@modelcontextprotocol/sdk/types.js";
import { HUB_NAMESPACE } from "./catalog.js";
import { canSeeService, canUseTool } from "./policy.js";
import { errorMessage } from "../util/common.js";
import { logger } from "../logger.js";
export const HUB_VERSION = "1.0.0";
/**
 * Creates the MCP server instance for one client session. Everything it exposes is
 * filtered by the caller's permissions, and it follows catalog changes live.
 */
export function createHubServer(principal, deps) {
    const { config, catalog, audit, rateLimiter } = deps;
    const mode = principal.toolMode ?? config.toolMode;
    const sep = config.separator;
    const meta = metaTools(sep);
    const server = new Server({ name: config.serverName, title: "Organization MCP Hub", version: HUB_VERSION }, {
        capabilities: {
            tools: { listChanged: true },
            resources: { listChanged: true },
            prompts: { listChanged: true },
        },
        instructions: buildInstructions(principal, deps, mode),
    });
    const visibleTools = () => catalog.tools().filter((t) => canUseTool(principal, t.service, t.name, t.tool));
    const findTool = (name) => visibleTools().find((t) => t.name === name);
    /** Runs a hub tool with rate limiting and auditing. */
    async function invoke(name, args, signal) {
        const entry = findTool(name);
        if (!entry)
            throw new McpError(ErrorCode.InvalidParams, `Unknown tool: ${name}`);
        if (!rateLimiter.take(principal.id, principal.rateLimitPerMinute)) {
            audit.record({ consumer: principal.id, action: "tools/call", target: name, service: entry.service, ok: false, durationMs: 0, error: "rate limited" });
            return { isError: true, content: [{ type: "text", text: `Rate limit exceeded (${principal.rateLimitPerMinute}/min). Try again later.` }] };
        }
        const resolved = catalog.resolve(name);
        const started = Date.now();
        try {
            const result = await resolved.provider.callTool(resolved.localName, args, { consumerId: principal.id, signal });
            audit.record({
                consumer: principal.id, action: "tools/call", target: name, service: entry.service,
                ok: !result.isError, durationMs: Date.now() - started, args,
                error: result.isError ? firstText(result).slice(0, 500) : undefined,
            });
            return result;
        }
        catch (err) {
            audit.record({ consumer: principal.id, action: "tools/call", target: name, service: entry.service, ok: false, durationMs: Date.now() - started, args, error: errorMessage(err) });
            return { isError: true, content: [{ type: "text", text: errorMessage(err) }] };
        }
    }
    // ---------------- tools ----------------
    server.setRequestHandler(ListToolsRequestSchema, async () => {
        const tools = [];
        if (mode !== "discovery")
            tools.push(...visibleTools().map((t) => t.tool));
        if (mode !== "direct")
            tools.push(...meta.list);
        return { tools };
    });
    server.setRequestHandler(CallToolRequestSchema, async (req, extra) => {
        const { name } = req.params;
        const args = (req.params.arguments ?? {});
        if (mode !== "direct" && meta.names.has(name)) {
            const local = name.slice(HUB_NAMESPACE.length + sep.length);
            switch (local) {
                case "list_services":
                    return json(catalog
                        .services()
                        .filter((s) => s.enabled && canSeeService(principal, s.name))
                        .map((s) => ({
                        name: s.name, title: s.title, description: s.description, kind: s.kind, tags: s.tags,
                        state: s.status.state,
                        tools: visibleTools().filter((t) => t.service === s.name).length,
                    })));
                case "search_tools": {
                    const results = searchTools(visibleTools(), String(args.query ?? ""), args.service)
                        .slice(0, Math.min(Number(args.limit ?? 20), 100))
                        .map((t) => ({
                        name: t.name, service: t.service, title: t.tool.title,
                        description: (t.tool.description ?? "").slice(0, 300),
                        readOnly: t.tool.annotations?.readOnlyHint === true,
                    }));
                    return json(results);
                }
                case "describe_tool": {
                    const t = findTool(String(args.name));
                    if (!t)
                        return { isError: true, content: [{ type: "text", text: `Unknown tool: ${args.name}` }] };
                    return json(t.tool);
                }
                case "call_tool":
                    return invoke(String(args.name), (args.arguments ?? {}), extra.signal);
            }
        }
        if (mode === "discovery")
            throw new McpError(ErrorCode.InvalidParams, `Unknown tool: ${name}. Use ${HUB_NAMESPACE}${sep}call_tool.`);
        return invoke(name, args, extra.signal);
    });
    // ---------------- resources ----------------
    server.setRequestHandler(ListResourcesRequestSchema, async () => ({
        resources: catalog.resources().filter((r) => canSeeService(principal, r.service)).map((r) => r.resource),
    }));
    server.setRequestHandler(ListResourceTemplatesRequestSchema, async () => ({
        resourceTemplates: catalog
            .resourceTemplates()
            .filter((r) => canSeeService(principal, r.service))
            .map((r) => r.template),
    }));
    server.setRequestHandler(ReadResourceRequestSchema, async (req, extra) => {
        const target = catalog.unwrapUri(req.params.uri);
        if (!target || !canSeeService(principal, target.service)) {
            throw new McpError(ErrorCode.InvalidParams, `Resource not found: ${req.params.uri}`);
        }
        const started = Date.now();
        try {
            const result = await target.provider.readResource(target.uri, { consumerId: principal.id, signal: extra.signal });
            audit.record({ consumer: principal.id, action: "resources/read", target: req.params.uri, service: target.service, ok: true, durationMs: Date.now() - started });
            return {
                ...result,
                contents: result.contents.map((c) => ({ ...c, uri: catalog.wrapUri(target.service, c.uri) })),
            };
        }
        catch (err) {
            audit.record({ consumer: principal.id, action: "resources/read", target: req.params.uri, service: target.service, ok: false, durationMs: Date.now() - started, error: errorMessage(err) });
            throw err;
        }
    });
    // ---------------- prompts ----------------
    server.setRequestHandler(ListPromptsRequestSchema, async () => ({
        prompts: catalog.prompts().filter((p) => canSeeService(principal, p.service)).map((p) => p.prompt),
    }));
    server.setRequestHandler(GetPromptRequestSchema, async (req, extra) => {
        const entry = catalog.prompts().find((p) => p.prompt.name === req.params.name);
        if (!entry || !canSeeService(principal, entry.service)) {
            throw new McpError(ErrorCode.InvalidParams, `Prompt not found: ${req.params.name}`);
        }
        const provider = catalog.getProvider(entry.service);
        const started = Date.now();
        try {
            const result = await provider.getPrompt(entry.localName, req.params.arguments ?? {}, { consumerId: principal.id, signal: extra.signal });
            audit.record({ consumer: principal.id, action: "prompts/get", target: req.params.name, service: entry.service, ok: true, durationMs: Date.now() - started });
            return result;
        }
        catch (err) {
            audit.record({ consumer: principal.id, action: "prompts/get", target: req.params.name, service: entry.service, ok: false, durationMs: Date.now() - started, error: errorMessage(err) });
            throw err;
        }
    });
    // ---------------- live updates ----------------
    const onChanged = () => {
        if (!server.transport)
            return;
        Promise.all([
            server.sendToolListChanged(),
            server.sendResourceListChanged(),
            server.sendPromptListChanged(),
        ]).catch((err) => logger.debug({ err: errorMessage(err) }, "failed to send list_changed"));
    };
    catalog.on("changed", onChanged);
    server.onclose = () => catalog.off("changed", onChanged);
    return server;
}
function metaTools(sep) {
    const n = (s) => `${HUB_NAMESPACE}${sep}${s}`;
    const list = [
        {
            name: n("list_services"),
            title: "List services",
            description: "List the organization services (APIs and MCP servers) available through this hub.",
            inputSchema: { type: "object", properties: {} },
            annotations: { readOnlyHint: true, openWorldHint: false },
        },
        {
            name: n("search_tools"),
            title: "Search tools",
            description: "Search the hub's tool catalog by keywords. Returns tool names and short descriptions. " +
                `Use ${n("describe_tool")} to get the input schema, then ${n("call_tool")} to run it.`,
            inputSchema: {
                type: "object",
                properties: {
                    query: { type: "string", description: "Keywords, e.g. 'employee leave balance'. Empty = list all." },
                    service: { type: "string", description: "Optional service name to restrict the search." },
                    limit: { type: "number", description: "Max results (default 20, max 100)." },
                },
            },
            annotations: { readOnlyHint: true, openWorldHint: false },
        },
        {
            name: n("describe_tool"),
            title: "Describe tool",
            description: "Get the full definition (description + JSON input schema) of a hub tool.",
            inputSchema: {
                type: "object",
                properties: { name: { type: "string", description: "Fully qualified tool name, e.g. hr__get_employee" } },
                required: ["name"],
            },
            annotations: { readOnlyHint: true, openWorldHint: false },
        },
        {
            name: n("call_tool"),
            title: "Call tool",
            description: "Invoke any hub tool by its fully qualified name with the given arguments.",
            inputSchema: {
                type: "object",
                properties: {
                    name: { type: "string", description: "Fully qualified tool name" },
                    arguments: { type: "object", description: "Arguments matching the tool's input schema" },
                },
                required: ["name"],
            },
            annotations: { openWorldHint: false },
        },
    ];
    return { list, names: new Set(list.map((t) => t.name)) };
}
export function searchTools(tools, query, service) {
    const pool = service ? tools.filter((t) => t.service === service) : tools;
    const tokens = query.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    if (!tokens.length)
        return pool;
    return pool
        .map((t) => {
        const name = t.name.toLowerCase();
        const title = (t.tool.title ?? "").toLowerCase();
        const desc = (t.tool.description ?? "").toLowerCase();
        let score = 0;
        for (const tok of tokens) {
            if (name.includes(tok))
                score += 3;
            if (title.includes(tok))
                score += 2;
            if (desc.includes(tok))
                score += 1;
        }
        return { t, score };
    })
        .filter((x) => x.score > 0)
        .sort((a, b) => b.score - a.score)
        .map((x) => x.t);
}
function buildInstructions(principal, deps, mode) {
    const services = deps.catalog
        .services()
        .filter((s) => s.enabled && canSeeService(principal, s.name))
        .map((s) => `- ${s.name}${s.title ? ` (${s.title})` : ""}: ${s.description ?? "no description"}`);
    const sep = deps.config.separator;
    return [
        "This is the organization's central MCP hub. It exposes internal APIs and MCP servers as tools.",
        `Tool names are namespaced as <service>${sep}<tool>.`,
        mode !== "direct"
            ? `Use ${HUB_NAMESPACE}${sep}search_tools to find tools, ${HUB_NAMESPACE}${sep}describe_tool for their schema and ${HUB_NAMESPACE}${sep}call_tool to run them.`
            : "",
        services.length ? "Available services:\n" + services.join("\n") : "No services are available to you yet.",
    ]
        .filter(Boolean)
        .join("\n");
}
function json(value) {
    return { content: [{ type: "text", text: JSON.stringify(value, null, 2) }] };
}
function firstText(r) {
    const c = r.content?.find((x) => x.type === "text");
    return c && c.type === "text" ? c.text : "";
}
//# sourceMappingURL=mcp-server.js.map