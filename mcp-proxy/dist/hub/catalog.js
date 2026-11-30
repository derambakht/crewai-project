import { EventEmitter } from "node:events";
import { RestProvider } from "../providers/rest.js";
import { McpUpstreamProvider } from "../providers/mcp-upstream.js";
import { logger } from "../logger.js";
import { errorMessage } from "../util/common.js";
/** Namespace reserved for the hub's own meta tools. */
export const HUB_NAMESPACE = "hub";
const RESOURCE_SCHEME = "hub://";
/**
 * Aggregates all providers into one namespaced catalog and keeps it in sync with the
 * registry. Emits `changed` (debounced) whenever tools/resources/prompts change.
 */
export class Catalog extends EventEmitter {
    store;
    hub;
    providers = new Map();
    changeTimer;
    constructor(store, hub) {
        super();
        this.store = store;
        this.hub = hub;
        // one listener per connected MCP session
        this.setMaxListeners(0);
    }
    /**
     * Validates, persists and (re)activates a service. The registration is kept even
     * if the service cannot be reached yet; the returned `error` explains why.
     */
    async register(input) {
        const svc = await this.store.upsertService(input);
        try {
            await this.activate(svc);
            return { service: svc };
        }
        catch (err) {
            return { service: svc, error: errorMessage(err) };
        }
    }
    async unregister(name) {
        await this.deactivate(name);
        return this.store.removeService(name);
    }
    /** Starts all registered services. Failures are logged, not thrown. */
    async init() {
        await Promise.all(this.store.listServices().map((s) => this.activate(s).catch(() => undefined)));
    }
    async shutdown() {
        await Promise.all([...this.providers.keys()].map((n) => this.deactivate(n)));
    }
    qualify(service, local) {
        return `${service}${this.hub.separator}${local}`;
    }
    /** (Re)starts the provider for a service. Throws if the initial load fails. */
    async activate(svc) {
        await this.deactivate(svc.name, false);
        if (!svc.enabled) {
            this.notifyChanged();
            return;
        }
        const provider = this.createProvider(svc);
        provider.onChange = () => this.notifyChanged();
        this.providers.set(svc.name, provider);
        try {
            await provider.start();
            logger.info({ service: svc.name, kind: svc.kind, tools: provider.listTools().length }, "service activated");
        }
        catch (err) {
            logger.error({ service: svc.name, err: errorMessage(err) }, "service failed to start");
            throw err;
        }
        finally {
            this.notifyChanged();
        }
    }
    async deactivate(name, notify = true) {
        const p = this.providers.get(name);
        if (!p)
            return;
        this.providers.delete(name);
        p.onChange = undefined;
        await p.close().catch((e) => logger.warn({ service: name, err: errorMessage(e) }, "error closing provider"));
        if (notify)
            this.notifyChanged();
    }
    async refresh(name) {
        const p = this.providers.get(name);
        if (!p)
            throw new Error(`service "${name}" is not active`);
        await p.refresh();
    }
    getProvider(name) {
        return this.providers.get(name);
    }
    services() {
        return this.store.listServices().map((s) => ({
            name: s.name,
            kind: s.kind,
            title: s.title,
            description: s.description,
            owner: s.owner,
            tags: s.tags,
            enabled: s.enabled,
            status: this.providers.get(s.name)?.status() ?? {
                state: "disabled",
                tools: 0,
                resources: 0,
                prompts: 0,
            },
        }));
    }
    tools() {
        const out = [];
        for (const [service, p] of this.providers) {
            for (const tool of p.listTools()) {
                const name = this.qualify(service, tool.name);
                out.push({ name, service, localName: tool.name, tool: { ...tool, name } });
            }
        }
        return out;
    }
    /** Splits a qualified name into provider + local name. */
    resolve(qualified) {
        const i = qualified.indexOf(this.hub.separator);
        if (i <= 0)
            return undefined;
        const service = qualified.slice(0, i);
        const provider = this.providers.get(service);
        if (!provider)
            return undefined;
        return { service, provider, localName: qualified.slice(i + this.hub.separator.length) };
    }
    // ---- resources: upstream URIs are wrapped as hub://<service>/<original-uri> ----
    resources() {
        const out = [];
        for (const [service, p] of this.providers) {
            for (const r of p.listResources()) {
                out.push({ service, resource: { ...r, uri: this.wrapUri(service, r.uri) } });
            }
        }
        return out;
    }
    resourceTemplates() {
        const out = [];
        for (const [service, p] of this.providers) {
            for (const t of p.listResourceTemplates()) {
                out.push({ service, template: { ...t, uriTemplate: this.wrapUri(service, t.uriTemplate) } });
            }
        }
        return out;
    }
    wrapUri(service, uri) {
        return `${RESOURCE_SCHEME}${service}/${uri}`;
    }
    unwrapUri(uri) {
        if (!uri.startsWith(RESOURCE_SCHEME))
            return undefined;
        const rest = uri.slice(RESOURCE_SCHEME.length);
        const slash = rest.indexOf("/");
        if (slash <= 0)
            return undefined;
        const service = rest.slice(0, slash);
        const provider = this.providers.get(service);
        return provider ? { service, provider, uri: rest.slice(slash + 1) } : undefined;
    }
    prompts() {
        const out = [];
        for (const [service, p] of this.providers) {
            for (const pr of p.listPrompts()) {
                out.push({ service, localName: pr.name, prompt: { ...pr, name: this.qualify(service, pr.name) } });
            }
        }
        return out;
    }
    createProvider(svc) {
        if (svc.name === HUB_NAMESPACE)
            throw new Error(`namespace "${HUB_NAMESPACE}" is reserved`);
        return svc.kind === "rest" ? new RestProvider(svc, this.hub) : new McpUpstreamProvider(svc, this.hub);
    }
    notifyChanged() {
        clearTimeout(this.changeTimer);
        this.changeTimer = setTimeout(() => this.emit("changed"), 100);
        this.changeTimer.unref();
    }
}
//# sourceMappingURL=catalog.js.map