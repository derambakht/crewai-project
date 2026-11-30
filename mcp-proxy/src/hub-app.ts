import type { Server as HttpServer } from "node:http";
import type { AddressInfo } from "node:net";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import type { HubConfig } from "./config.js";
import { RegistryStore } from "./registry/store.js";
import { Catalog } from "./hub/catalog.js";
import { AuditLog, RateLimiter } from "./hub/audit.js";
import { createHubServer, HubDeps } from "./hub/mcp-server.js";
import { FULL_ACCESS, principalFromConsumer } from "./hub/policy.js";
import { createHttpApp } from "./http/app.js";
import { logger } from "./logger.js";

export interface RunningHub {
  url: string;
  deps: HubDeps;
  store: RegistryStore;
  close(): Promise<void>;
}

async function createDeps(config: HubConfig): Promise<{ deps: HubDeps; store: RegistryStore }> {
  const store = new RegistryStore(config.registryFile);
  await store.load();
  const catalog = new Catalog(store, config);
  const audit = new AuditLog(config.auditFile, config.auditIncludeArgs);
  return { deps: { config, catalog, audit, rateLimiter: new RateLimiter() }, store };
}

/** Starts the hub over HTTP (MCP at /mcp, admin API at /admin/api, admin UI at /admin). */
export async function startHttpHub(config: HubConfig): Promise<RunningHub> {
  if (!config.adminToken) logger.warn("HUB_ADMIN_TOKEN is not set: the admin API and UI are disabled");
  if (config.allowAnonymous) logger.warn("HUB_ALLOW_ANONYMOUS=true: /mcp is open without authentication");

  const { deps, store } = await createDeps(config);
  await deps.catalog.init();
  const { app, endpoint } = createHttpApp(deps, store);

  const server: HttpServer = await new Promise((resolve, reject) => {
    const s = app.listen(config.port, config.host, () => resolve(s));
    s.on("error", reject);
  });
  const addr = server.address() as AddressInfo;
  const host = config.host === "0.0.0.0" || config.host === "::" ? "localhost" : config.host;
  const url = `http://${host}:${addr.port}`;
  logger.info({ mcp: `${url}/mcp`, admin: `${url}/admin/` }, "MCP hub listening");

  return {
    url,
    deps,
    store,
    async close() {
      await endpoint.closeAll();
      await new Promise<void>((r) => server.close(() => r()));
      server.closeAllConnections?.();
      await deps.catalog.shutdown();
      deps.audit.close();
    },
  };
}

/**
 * Serves the hub over stdio for a single local client (e.g. Claude Desktop).
 * Set HUB_STDIO_CONSUMER to apply a registered consumer's permissions.
 */
export async function startStdioHub(config: HubConfig): Promise<() => Promise<void>> {
  const { deps, store } = await createDeps(config);
  await deps.catalog.init();
  const consumerId = process.env.HUB_STDIO_CONSUMER;
  let principal = FULL_ACCESS("local");
  if (consumerId) {
    const c = store.getConsumer(consumerId);
    if (!c) throw new Error(`HUB_STDIO_CONSUMER "${consumerId}" not found in registry`);
    principal = principalFromConsumer(c);
  }
  const server = createHubServer(principal, deps);
  await server.connect(new StdioServerTransport());
  logger.info({ consumer: principal.id }, "MCP hub serving on stdio");
  return async () => {
    await server.close();
    await deps.catalog.shutdown();
    deps.audit.close();
  };
}
