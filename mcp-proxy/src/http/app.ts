import path from "node:path";
import { fileURLToPath } from "node:url";
import express, { Express, NextFunction, Request, Response } from "express";
import type { RegistryStore } from "../registry/store.js";
import type { HubDeps } from "../hub/mcp-server.js";
import { HUB_VERSION } from "../hub/mcp-server.js";
import { McpEndpoint } from "./mcp-endpoint.js";
import { adminRouter } from "./admin.js";

const PUBLIC_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../public");

export function createHttpApp(deps: HubDeps, store: RegistryStore): { app: Express; endpoint: McpEndpoint } {
  const app = express();
  const endpoint = new McpEndpoint(deps, store);
  app.disable("x-powered-by");

  if (deps.config.corsOrigins.length) {
    const origins = deps.config.corsOrigins;
    app.use((req: Request, res: Response, next: NextFunction) => {
      const origin = req.header("origin");
      if (origin && (origins.includes("*") || origins.includes(origin))) {
        res.set({
          "Access-Control-Allow-Origin": origin,
          "Access-Control-Allow-Headers": "Content-Type, Authorization, X-API-Key, Mcp-Session-Id, Mcp-Protocol-Version, Last-Event-ID",
          "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
          "Access-Control-Expose-Headers": "Mcp-Session-Id",
          Vary: "Origin",
        });
      }
      if (req.method === "OPTIONS") return void res.status(204).end();
      next();
    });
  }

  app.get("/health", (_req, res) => {
    const services = deps.catalog.services();
    res.json({
      status: "ok",
      version: HUB_VERSION,
      services: {
        total: services.length,
        ready: services.filter((s) => s.status.state === "ready").length,
        error: services.filter((s) => s.status.state === "error").length,
      },
      tools: deps.catalog.tools().length,
      sessions: endpoint.sessionCount(),
    });
  });

  app.use("/mcp", express.json({ limit: "4mb" }), endpoint.router());
  app.use("/admin/api", express.json({ limit: "20mb" }), adminRouter(deps, store, endpoint));
  app.use("/admin", express.static(PUBLIC_DIR, { index: "admin.html" }));
  app.get("/", (_req, res) => res.redirect("/admin/"));

  return { app, endpoint };
}
