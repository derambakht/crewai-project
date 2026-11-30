import express from "express";
import { ZodError } from "zod";
import { ConsumerInputSchema } from "../registry/types.js";
import { requireAdmin } from "./auth.js";
import { errorMessage, generateApiKey, sha256 } from "../util/common.js";
const MASK = "********";
const SECRET_FIELDS = ["token", "password", "value", "clientSecret"];
/** REST API used by operators (and the admin UI) to manage services and consumers. */
export function adminRouter(deps, store, endpoint) {
    const { catalog, audit } = deps;
    const r = express.Router();
    r.use(requireAdmin(deps.config));
    // ------------------------------ services ------------------------------
    r.get("/services", (_req, res) => {
        res.json(catalog.services());
    });
    r.get("/services/:name", (req, res) => {
        const svc = store.getService(req.params.name);
        if (!svc)
            return void res.status(404).json({ error: "service not found" });
        const provider = catalog.getProvider(svc.name);
        res.json({
            config: maskSecrets(svc),
            status: provider?.status() ?? { state: "disabled" },
            tools: (provider?.listTools() ?? []).map((t) => ({
                name: catalog.qualify(svc.name, t.name),
                title: t.title,
                description: t.description,
                readOnly: t.annotations?.readOnlyHint === true,
                inputSchema: t.inputSchema,
            })),
            resources: provider?.listResources().length ?? 0,
            prompts: (provider?.listPrompts() ?? []).map((p) => catalog.qualify(svc.name, p.name)),
        });
    });
    r.post("/services", async (req, res) => {
        const name = req.body?.name;
        if (name && store.getService(name) && req.query.overwrite !== "true") {
            return void res.status(409).json({ error: `service "${name}" already exists (use PUT or ?overwrite=true)` });
        }
        const { service, error } = await catalog.register(req.body);
        res.status(201).json(registrationResponse(service, error));
    });
    r.put("/services/:name", async (req, res) => {
        const existing = store.getService(req.params.name);
        const body = { ...req.body, name: req.params.name };
        if (existing)
            restoreMaskedSecrets(body, existing);
        const { service, error } = await catalog.register(body);
        res.status(existing ? 200 : 201).json(registrationResponse(service, error));
    });
    for (const action of ["enable", "disable"]) {
        r.post(`/services/:name/${action}`, async (req, res) => {
            const existing = store.getService(req.params.name);
            if (!existing)
                return void res.status(404).json({ error: "service not found" });
            const { service, error } = await catalog.register({ ...existing, enabled: action === "enable" });
            res.json(registrationResponse(service, error));
        });
    }
    r.post("/services/:name/refresh", async (req, res) => {
        if (!store.getService(req.params.name))
            return void res.status(404).json({ error: "service not found" });
        try {
            await catalog.refresh(req.params.name);
            res.json({ status: catalog.getProvider(req.params.name)?.status() });
        }
        catch (err) {
            res.status(502).json({ error: errorMessage(err), status: catalog.getProvider(req.params.name)?.status() });
        }
    });
    r.delete("/services/:name", async (req, res) => {
        const ok = await catalog.unregister(req.params.name);
        res.status(ok ? 204 : 404).end();
    });
    // ------------------------------ tools ------------------------------
    r.get("/tools", (req, res) => {
        const service = req.query.service;
        res.json(catalog
            .tools()
            .filter((t) => !service || t.service === service)
            .map((t) => ({
            name: t.name,
            service: t.service,
            title: t.tool.title,
            description: t.tool.description,
            readOnly: t.tool.annotations?.readOnlyHint === true,
            inputSchema: t.tool.inputSchema,
        })));
    });
    /** Test-call a tool as the admin (audited as consumer "admin"). */
    r.post("/tools/:name/call", async (req, res) => {
        const target = catalog.resolve(req.params.name);
        if (!target || !target.provider.listTools().some((t) => t.name === target.localName)) {
            return void res.status(404).json({ error: "tool not found" });
        }
        const started = Date.now();
        const args = req.body?.arguments ?? {};
        const result = await target.provider.callTool(target.localName, args, { consumerId: "admin" });
        audit.record({
            consumer: "admin", action: "tools/call", target: req.params.name, service: target.service,
            ok: !result.isError, durationMs: Date.now() - started, args,
        });
        res.json(result);
    });
    // ------------------------------ consumers ------------------------------
    r.get("/consumers", (_req, res) => {
        const sessions = endpoint.sessionsByConsumer();
        res.json(store.listConsumers().map((c) => ({ ...publicConsumer(c), activeSessions: sessions[c.id] ?? 0 })));
    });
    r.post("/consumers", async (req, res) => {
        const input = ConsumerInputSchema.parse(req.body);
        if (store.getConsumer(input.id))
            return void res.status(409).json({ error: `consumer "${input.id}" already exists` });
        const apiKey = generateApiKey();
        const c = await store.upsertConsumer({
            ...input,
            keyHash: sha256(apiKey),
            keyPrefix: apiKey.slice(0, 14),
            createdAt: new Date().toISOString(),
        });
        res.status(201).json({ ...publicConsumer(c), apiKey, note: "Store this key now; it cannot be retrieved again." });
    });
    r.put("/consumers/:id", async (req, res) => {
        const existing = store.getConsumer(req.params.id);
        if (!existing)
            return void res.status(404).json({ error: "consumer not found" });
        const input = ConsumerInputSchema.parse({ ...existing, ...req.body, id: existing.id });
        const c = await store.upsertConsumer({ ...existing, ...input });
        res.json(publicConsumer(c));
    });
    r.post("/consumers/:id/rotate-key", async (req, res) => {
        const existing = store.getConsumer(req.params.id);
        if (!existing)
            return void res.status(404).json({ error: "consumer not found" });
        const apiKey = generateApiKey();
        const c = await store.upsertConsumer({ ...existing, keyHash: sha256(apiKey), keyPrefix: apiKey.slice(0, 14) });
        res.json({ ...publicConsumer(c), apiKey });
    });
    r.delete("/consumers/:id", async (req, res) => {
        const ok = await store.removeConsumer(req.params.id);
        res.status(ok ? 204 : 404).end();
    });
    // ------------------------------ observability ------------------------------
    r.get("/audit", (req, res) => {
        res.json(audit.list({
            limit: req.query.limit ? Number(req.query.limit) : 100,
            consumer: req.query.consumer,
            service: req.query.service,
        }));
    });
    r.get("/stats", (_req, res) => {
        res.json({
            sessions: endpoint.sessionCount(),
            sessionsByConsumer: endpoint.sessionsByConsumer(),
            services: catalog.services().length,
            tools: catalog.tools().length,
            calls: audit.summary(),
        });
    });
    r.use((err, _req, res, _next) => {
        if (err instanceof ZodError) {
            res.status(400).json({ error: "validation failed", issues: err.issues });
            return;
        }
        res.status(500).json({ error: errorMessage(err) });
    });
    return r;
}
function registrationResponse(service, error) {
    return {
        service: maskSecrets(service),
        ...(error ? { warning: `registered, but the service could not be started: ${error}` } : {}),
    };
}
function publicConsumer(c) {
    const { keyHash: _h, ...rest } = c;
    return rest;
}
function isPlaceholder(v) {
    return typeof v === "string" && /^\$\{[^}]+\}$/.test(v);
}
/** Hides literal secrets in auth config; env placeholders like ${HR_TOKEN} are shown as-is. */
function maskSecrets(svc) {
    const auth = { ...svc.auth };
    for (const f of SECRET_FIELDS) {
        if (auth[f] !== undefined && !isPlaceholder(auth[f]))
            auth[f] = MASK;
    }
    return { ...svc, auth };
}
/** When the UI sends back a masked secret, keep the stored value. */
function restoreMaskedSecrets(body, existing) {
    if (!body?.auth || body.auth.type !== existing.auth.type)
        return;
    for (const f of SECRET_FIELDS) {
        if (body.auth[f] === MASK)
            body.auth[f] = existing.auth[f];
    }
}
//# sourceMappingURL=admin.js.map