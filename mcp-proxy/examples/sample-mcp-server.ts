/**
 * Sample existing MCP server ("docs service") used to demonstrate and test the hub.
 *
 *   npx tsx examples/sample-mcp-server.ts                # stdio
 *   npx tsx examples/sample-mcp-server.ts --http 4002    # Streamable HTTP at /mcp
 */
import { randomUUID } from "node:crypto";
import type { Server } from "node:http";
import { pathToFileURL } from "node:url";
import express from "express";
import { z } from "zod";
import { McpServer, ResourceTemplate } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { isInitializeRequest } from "@modelcontextprotocol/sdk/types.js";

const DOCS: Record<string, string> = {
  "leave-policy": "Employees get 26 leave days per year. Requests must be filed 7 days in advance.",
  "security-policy": "Use MFA everywhere. Never share credentials. Report incidents to security@example.org.",
  "onboarding": "New hires receive a laptop on day one and complete security training in week one.",
};

export function createSampleMcpServer(): McpServer {
  const server = new McpServer({ name: "docs-service", version: "1.0.0" });

  server.registerTool(
    "search_docs",
    {
      title: "Search internal documents",
      description: "Full-text search over the internal policy documents.",
      inputSchema: { query: z.string().describe("Search keywords") },
      annotations: { readOnlyHint: true },
    },
    async ({ query }) => {
      const q = query.toLowerCase();
      const hits = Object.entries(DOCS).filter(([id, text]) => id.includes(q) || text.toLowerCase().includes(q));
      return {
        content: [{ type: "text", text: hits.length ? hits.map(([id, t]) => `[${id}] ${t}`).join("\n") : "No results." }],
      };
    },
  );

  server.registerTool(
    "echo_header",
    {
      description: "Echoes a message (used to test argument forwarding).",
      inputSchema: { message: z.string() },
    },
    async ({ message }) => ({ content: [{ type: "text", text: `echo: ${message}` }] }),
  );

  server.registerResource(
    "handbook",
    "docs://handbook",
    { title: "Employee handbook", mimeType: "text/plain" },
    async (uri) => ({ contents: [{ uri: uri.href, text: Object.values(DOCS).join("\n\n") }] }),
  );

  server.registerResource(
    "doc",
    new ResourceTemplate("docs://doc/{id}", { list: undefined }),
    { title: "A policy document", mimeType: "text/plain" },
    async (uri, { id }) => ({ contents: [{ uri: uri.href, text: DOCS[String(id)] ?? "not found" }] }),
  );

  server.registerPrompt(
    "summarize_policy",
    {
      description: "Summarize a policy document for an employee.",
      argsSchema: { id: z.string().describe("Document id, e.g. leave-policy") },
    },
    ({ id }) => ({
      messages: [{ role: "user", content: { type: "text", text: `Summarize this policy in 3 bullet points:\n\n${DOCS[id] ?? "unknown"}` } }],
    }),
  );

  return server;
}

/** Streamable HTTP variant, optionally protected by a bearer token. */
export function startSampleMcpHttp(port: number, token?: string): Promise<Server> {
  const app = express();
  app.use(express.json());
  const transports = new Map<string, StreamableHTTPServerTransport>();

  app.all("/mcp", async (req, res) => {
    if (token && req.header("authorization") !== `Bearer ${token}`) {
      return void res.status(401).json({ error: "unauthorized" });
    }
    const sid = req.header("mcp-session-id");
    let transport = sid ? transports.get(sid) : undefined;
    if (!transport) {
      if (req.method !== "POST" || !isInitializeRequest(req.body)) {
        return void res.status(400).json({ jsonrpc: "2.0", error: { code: -32000, message: "no session" }, id: null });
      }
      transport = new StreamableHTTPServerTransport({
        sessionIdGenerator: () => randomUUID(),
        onsessioninitialized: (id) => void transports.set(id, transport!),
      });
      transport.onclose = () => transport?.sessionId && transports.delete(transport.sessionId);
      await createSampleMcpServer().connect(transport);
    }
    await transport.handleRequest(req, res, req.body);
  });

  return new Promise((resolve) => {
    const s = app.listen(port, () => resolve(s));
  });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const i = process.argv.indexOf("--http");
  if (i >= 0) {
    const port = Number(process.argv[i + 1] ?? 4002);
    startSampleMcpHttp(port, process.env.SAMPLE_MCP_TOKEN).then(() =>
      console.error(`Sample docs MCP server on http://localhost:${port}/mcp`),
    );
  } else {
    createSampleMcpServer().connect(new StdioServerTransport());
  }
}
