import { EventEmitter } from "node:events";
import type { Prompt, Resource, ResourceTemplate, Tool } from "@modelcontextprotocol/sdk/types.js";
import type { HubConfig } from "../config.js";
import type { RegistryStore } from "../registry/store.js";
import type { ServiceConfig } from "../registry/types.js";
import type { Provider, ProviderStatus } from "../providers/provider.js";
import { RestProvider } from "../providers/rest.js";
import { McpUpstreamProvider } from "../providers/mcp-upstream.js";
import { logger } from "../logger.js";
import { errorMessage } from "../util/common.js";

/** Namespace reserved for the hub's own meta tools. */
export const HUB_NAMESPACE = "hub";
const RESOURCE_SCHEME = "hub://";

export interface CatalogTool {
  /** Name as exposed by the hub, e.g. `hr__get_employee`. */
  name: string;
  service: string;
  localName: string;
  tool: Tool;
}

export interface ServiceInfo {
  name: string;
  kind: ServiceConfig["kind"];
  title?: string;
  description?: string;
  owner?: string;
  tags: string[];
  enabled: boolean;
  status: ProviderStatus;
}

/**
 * Aggregates all providers into one namespaced catalog and keeps it in sync with the
 * registry. Emits `changed` (debounced) whenever tools/resources/prompts change.
 */
export class Catalog extends EventEmitter<{ changed: [] }> {
  private providers = new Map<string, Provider>();
  private changeTimer?: NodeJS.Timeout;

  constructor(
    private readonly store: RegistryStore,
    private readonly hub: HubConfig,
  ) {
    super();
    // one listener per connected MCP session
    this.setMaxListeners(0);
  }

  /**
   * Validates, persists and (re)activates a service. The registration is kept even
   * if the service cannot be reached yet; the returned `error` explains why.
   */
  async register(input: unknown): Promise<{ service: ServiceConfig; error?: string }> {
    const svc = await this.store.upsertService(input);
    try {
      await this.activate(svc);
      return { service: svc };
    } catch (err) {
      return { service: svc, error: errorMessage(err) };
    }
  }

  async unregister(name: string): Promise<boolean> {
    await this.deactivate(name);
    return this.store.removeService(name);
  }

  /** Starts all registered services. Failures are logged, not thrown. */
  async init(): Promise<void> {
    await Promise.all(this.store.listServices().map((s) => this.activate(s).catch(() => undefined)));
  }

  async shutdown(): Promise<void> {
    await Promise.all([...this.providers.keys()].map((n) => this.deactivate(n)));
  }

  qualify(service: string, local: string): string {
    return `${service}${this.hub.separator}${local}`;
  }

  /** (Re)starts the provider for a service. Throws if the initial load fails. */
  async activate(svc: ServiceConfig): Promise<void> {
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
    } catch (err) {
      logger.error({ service: svc.name, err: errorMessage(err) }, "service failed to start");
      throw err;
    } finally {
      this.notifyChanged();
    }
  }

  async deactivate(name: string, notify = true): Promise<void> {
    const p = this.providers.get(name);
    if (!p) return;
    this.providers.delete(name);
    p.onChange = undefined;
    await p.close().catch((e) => logger.warn({ service: name, err: errorMessage(e) }, "error closing provider"));
    if (notify) this.notifyChanged();
  }

  async refresh(name: string): Promise<void> {
    const p = this.providers.get(name);
    if (!p) throw new Error(`service "${name}" is not active`);
    await p.refresh();
  }

  getProvider(name: string): Provider | undefined {
    return this.providers.get(name);
  }

  services(): ServiceInfo[] {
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

  tools(): CatalogTool[] {
    const out: CatalogTool[] = [];
    for (const [service, p] of this.providers) {
      for (const tool of p.listTools()) {
        const name = this.qualify(service, tool.name);
        out.push({ name, service, localName: tool.name, tool: { ...tool, name } });
      }
    }
    return out;
  }

  /** Splits a qualified name into provider + local name. */
  resolve(qualified: string): { service: string; provider: Provider; localName: string } | undefined {
    const i = qualified.indexOf(this.hub.separator);
    if (i <= 0) return undefined;
    const service = qualified.slice(0, i);
    const provider = this.providers.get(service);
    if (!provider) return undefined;
    return { service, provider, localName: qualified.slice(i + this.hub.separator.length) };
  }

  // ---- resources: upstream URIs are wrapped as hub://<service>/<original-uri> ----

  resources(): Array<{ service: string; resource: Resource }> {
    const out: Array<{ service: string; resource: Resource }> = [];
    for (const [service, p] of this.providers) {
      for (const r of p.listResources()) {
        out.push({ service, resource: { ...r, uri: this.wrapUri(service, r.uri) } });
      }
    }
    return out;
  }

  resourceTemplates(): Array<{ service: string; template: ResourceTemplate }> {
    const out: Array<{ service: string; template: ResourceTemplate }> = [];
    for (const [service, p] of this.providers) {
      for (const t of p.listResourceTemplates()) {
        out.push({ service, template: { ...t, uriTemplate: this.wrapUri(service, t.uriTemplate) } });
      }
    }
    return out;
  }

  wrapUri(service: string, uri: string): string {
    return `${RESOURCE_SCHEME}${service}/${uri}`;
  }

  unwrapUri(uri: string): { service: string; provider: Provider; uri: string } | undefined {
    if (!uri.startsWith(RESOURCE_SCHEME)) return undefined;
    const rest = uri.slice(RESOURCE_SCHEME.length);
    const slash = rest.indexOf("/");
    if (slash <= 0) return undefined;
    const service = rest.slice(0, slash);
    const provider = this.providers.get(service);
    return provider ? { service, provider, uri: rest.slice(slash + 1) } : undefined;
  }

  prompts(): Array<{ service: string; localName: string; prompt: Prompt }> {
    const out: Array<{ service: string; localName: string; prompt: Prompt }> = [];
    for (const [service, p] of this.providers) {
      for (const pr of p.listPrompts()) {
        out.push({ service, localName: pr.name, prompt: { ...pr, name: this.qualify(service, pr.name) } });
      }
    }
    return out;
  }

  private createProvider(svc: ServiceConfig): Provider {
    if (svc.name === HUB_NAMESPACE) throw new Error(`namespace "${HUB_NAMESPACE}" is reserved`);
    return svc.kind === "rest" ? new RestProvider(svc, this.hub) : new McpUpstreamProvider(svc, this.hub);
  }

  private notifyChanged(): void {
    clearTimeout(this.changeTimer);
    this.changeTimer = setTimeout(() => this.emit("changed"), 100);
    this.changeTimer.unref();
  }
}
