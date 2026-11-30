import { randomUUID } from "node:crypto";
import type { Request, Response, Router } from "express";
import express from "express";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { isInitializeRequest } from "@modelcontextprotocol/sdk/types.js";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";
import type { RegistryStore } from "../registry/store.js";
import { createHubServer, HubDeps } from "../hub/mcp-server.js";
import type { Principal } from "../hub/policy.js";
import { authenticateConsumer } from "./auth.js";
import { logger } from "../logger.js";
import { errorMessage } from "../util/common.js";

interface Session {
  transport: StreamableHTTPServerTransport;
  server: Server;
  principal: Principal;
  lastSeen: number;
}

const SESSION_IDLE_MS = 60 * 60 * 1000;

/**
 * Streamable HTTP MCP endpoint. Each initialize creates a session bound to the
 * authenticated consumer; later requests must present the same credentials.
 */
export class McpEndpoint {
  private sessions = new Map<string, Session>();
  private sweeper: NodeJS.Timeout;

  constructor(
    private readonly deps: HubDeps,
    private readonly store: RegistryStore,
  ) {
    // Permissions changed or consumer removed: drop its sessions so clients reconnect with fresh rights.
    store.on("consumers:changed", (id) => this.closeSessionsOf(id));
    this.sweeper = setInterval(() => this.sweep(), 60_000);
    this.sweeper.unref();
  }

  router(): Router {
    const r = express.Router();
    r.post("/", (req, res) => this.handle(req, res));
    r.get("/", (req, res) => this.handle(req, res));
    r.delete("/", (req, res) => this.handle(req, res));
    return r;
  }

  sessionCount(): number {
    return this.sessions.size;
  }

  sessionsByConsumer(): Record<string, number> {
    const out: Record<string, number> = {};
    for (const s of this.sessions.values()) out[s.principal.id] = (out[s.principal.id] ?? 0) + 1;
    return out;
  }

  async closeAll(): Promise<void> {
    clearInterval(this.sweeper);
    await Promise.all([...this.sessions.values()].map((s) => s.transport.close().catch(() => undefined)));
    this.sessions.clear();
  }

  private async handle(req: Request, res: Response): Promise<void> {
    const principal = authenticateConsumer(req, this.deps.config, this.store);
    if (!principal) {
      res
        .status(401)
        .set("WWW-Authenticate", 'Bearer realm="mcp-hub"')
        .json(rpcError("Unauthorized: provide a valid API key (Authorization: Bearer <key> or X-API-Key)"));
      return;
    }

    try {
      const sessionId = req.header("mcp-session-id");
      if (sessionId) {
        const session = this.sessions.get(sessionId);
        if (!session) {
          res.status(404).json(rpcError("Session not found or expired; re-initialize"));
          return;
        }
        if (session.principal.id !== principal.id) {
          res.status(403).json(rpcError("Session belongs to another consumer"));
          return;
        }
        session.lastSeen = Date.now();
        await session.transport.handleRequest(req, res, req.body);
        return;
      }

      if (req.method !== "POST" || !isInitializeRequest(req.body)) {
        res.status(400).json(rpcError("Bad Request: missing Mcp-Session-Id (send initialize first)"));
        return;
      }

      const { allowedHosts } = this.deps.config;
      const server = createHubServer(principal, this.deps);
      const transport: StreamableHTTPServerTransport = new StreamableHTTPServerTransport({
        sessionIdGenerator: () => randomUUID(),
        enableDnsRebindingProtection: allowedHosts.length > 0,
        allowedHosts: allowedHosts.length ? allowedHosts : undefined,
        onsessioninitialized: (id) => {
          this.sessions.set(id, { transport, server, principal, lastSeen: Date.now() });
          logger.info({ session: id, consumer: principal.id }, "MCP session opened");
        },
      });
      transport.onclose = () => {
        const id = transport.sessionId;
        if (id && this.sessions.delete(id)) {
          logger.info({ session: id, consumer: principal.id }, "MCP session closed");
        }
      };
      await server.connect(transport);
      await transport.handleRequest(req, res, req.body);
    } catch (err) {
      logger.error({ err: errorMessage(err) }, "error handling MCP request");
      if (!res.headersSent) res.status(500).json(rpcError("Internal server error"));
    }
  }

  private closeSessionsOf(consumerId: string): void {
    for (const [id, s] of this.sessions) {
      if (s.principal.id === consumerId) {
        this.sessions.delete(id);
        s.transport.close().catch(() => undefined);
      }
    }
  }

  private sweep(): void {
    const now = Date.now();
    for (const [id, s] of this.sessions) {
      if (now - s.lastSeen > SESSION_IDLE_MS) {
        this.sessions.delete(id);
        s.transport.close().catch(() => undefined);
        logger.info({ session: id }, "MCP session expired (idle)");
      }
    }
  }
}

function rpcError(message: string) {
  return { jsonrpc: "2.0", error: { code: -32000, message }, id: null };
}
