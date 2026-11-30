import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { StdioClientTransport, getDefaultEnvironment } from "@modelcontextprotocol/sdk/client/stdio.js";
import { ToolListChangedNotificationSchema } from "@modelcontextprotocol/sdk/types.js";
import { loadConfig } from "../src/config.js";
import { RunningHub, startHttpHub } from "../src/hub-app.js";
import { startSampleApi } from "../examples/sample-rest-api.js";
import { startSampleMcpHttp } from "../examples/sample-mcp-server.js";

const ROOT = path.resolve(__dirname, "..");
const ADMIN = "test-admin-token";

let hub: RunningHub;
let api: Server;
let wiki: Server;
let tmp: string;
let apiUrl: string;
let wikiUrl: string;
const clients: Client[] = [];
const issuedKeys: string[] = [];

const port = (s: Server) => (s.address() as AddressInfo).port;

async function admin(method: string, p: string, body?: unknown) {
  const res = await fetch(`${hub.url}/admin/api${p}`, {
    method,
    headers: { Authorization: `Bearer ${ADMIN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  return { status: res.status, body: text ? JSON.parse(text) : undefined };
}

async function connect(key: string): Promise<Client> {
  const client = new Client({ name: "test-client", version: "1.0.0" });
  await client.connect(
    new StreamableHTTPClientTransport(new URL(`${hub.url}/mcp`), {
      requestInit: { headers: { Authorization: `Bearer ${key}` } },
    }),
  );
  clients.push(client);
  return client;
}

async function createConsumer(body: Record<string, unknown>): Promise<string> {
  const r = await admin("POST", "/consumers", { name: body.id, ...body });
  expect(r.status).toBe(201);
  issuedKeys.push(r.body.apiKey);
  return r.body.apiKey;
}

const text = (r: any) => r.content.map((c: any) => c.text).join("\n");

beforeAll(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "mcp-hub-test-"));
  api = await startSampleApi(0);
  wiki = await startSampleMcpHttp(0, "wiki-token");
  apiUrl = `http://localhost:${port(api)}`;
  wikiUrl = `http://localhost:${port(wiki)}/mcp`;
  process.env.TEST_HR_TOKEN = "demo-hr-token";
  process.env.TEST_WIKI_TOKEN = "wiki-token";

  hub = await startHttpHub(
    loadConfig({ HUB_PORT: "0", HUB_HOST: "127.0.0.1", HUB_ADMIN_TOKEN: ADMIN, HUB_DATA_DIR: tmp, HUB_AUDIT_INCLUDE_ARGS: "true" }),
  );
});

afterAll(async () => {
  await Promise.all(clients.map((c) => c.close().catch(() => undefined)));
  await hub?.close();
  await new Promise((r) => api?.close(r));
  await new Promise((r) => wiki?.close(r));
  await fs.rm(tmp, { recursive: true, force: true });
});

describe("service registration", () => {
  it("registers a REST API from its OpenAPI spec", async () => {
    const r = await admin("POST", "/services", {
      name: "hr",
      kind: "rest",
      title: "HR API",
      description: "Employees and leave",
      baseUrl: apiUrl,
      auth: { type: "bearer", token: "${TEST_HR_TOKEN}" },
      openapi: { url: `${apiUrl}/openapi.json` },
    });
    expect(r.status).toBe(201);
    expect(r.body.warning).toBeUndefined();
    expect(r.body.service.auth.token).toBe("${TEST_HR_TOKEN}");

    const detail = await admin("GET", "/services/hr");
    expect(detail.body.status.state).toBe("ready");
    expect(detail.body.tools.map((t: any) => t.name).sort()).toEqual([
      "hr__create_employee",
      "hr__delete_employee",
      "hr__get_employee",
      "hr__list_employees",
    ]);
    const create = detail.body.tools.find((t: any) => t.name === "hr__create_employee");
    expect(create.inputSchema.required).toEqual(["body"]);
    expect(create.inputSchema.properties.body.required).toEqual(["name", "department"]);
  });

  it("registers a REST API from manually declared operations", async () => {
    const r = await admin("POST", "/services", {
      name: "hr-lite",
      kind: "rest",
      baseUrl: apiUrl,
      auth: { type: "bearer", token: "${TEST_HR_TOKEN}" },
      operations: [
        {
          name: "employees_by_department",
          description: "List employees of a department",
          method: "get",
          path: "/employees",
          parameters: [{ name: "department", in: "query", required: true, schema: { type: "string" } }],
        },
      ],
    });
    expect(r.status).toBe(201);
    const call = await admin("POST", "/tools/hr-lite__employees_by_department/call", {
      arguments: { department: "finance" },
    });
    expect(text(call.body)).toContain("Reza Karimi");
    expect(text(call.body)).not.toContain("Sara");
  });

  it("registers an existing MCP server over stdio", async () => {
    const r = await admin("POST", "/services", {
      name: "docs",
      kind: "mcp",
      title: "Docs",
      transport: {
        type: "stdio",
        command: process.execPath,
        args: ["--import", "tsx", path.join(ROOT, "examples", "sample-mcp-server.ts")],
        cwd: ROOT,
      },
    });
    expect(r.status).toBe(201);
    expect(r.body.warning).toBeUndefined();
  });

  it("registers an existing MCP server over Streamable HTTP with auth", async () => {
    const r = await admin("POST", "/services", {
      name: "wiki",
      kind: "mcp",
      transport: { type: "streamable-http", url: wikiUrl },
      auth: { type: "bearer", token: "${TEST_WIKI_TOKEN}" },
      tools: { exclude: ["echo_*"] },
    });
    expect(r.status).toBe(201);
    expect(r.body.warning).toBeUndefined();
    const tools = await admin("GET", "/tools?service=wiki");
    expect(tools.body.map((t: any) => t.name)).toEqual(["wiki__search_docs"]);
  });

  it("rejects invalid registrations", async () => {
    const r = await admin("POST", "/services", { name: "Bad Name", kind: "rest", baseUrl: "x" });
    expect(r.status).toBe(400);
    const reserved = await admin("POST", "/services", { name: "hub", kind: "rest", baseUrl: apiUrl, operations: [{ name: "x", method: "GET", path: "/" }] });
    expect(reserved.status).toBe(400);
  });

  it("a REST service that is down at registration recovers automatically", async () => {
    const probe = await startSampleApi(0);
    const p = port(probe);
    await new Promise((r) => probe.close(r));

    const r = await admin("POST", "/services", {
      name: "late",
      kind: "rest",
      baseUrl: `http://localhost:${p}`,
      auth: { type: "bearer", token: "${TEST_HR_TOKEN}" },
      openapi: { url: `http://localhost:${p}/openapi.json` },
    });
    expect(r.body.warning).toMatch(/could not be started/);

    const late = await startSampleApi(p);
    try {
      let state = "";
      for (let i = 0; i < 40 && state !== "ready"; i++) {
        await new Promise((res) => setTimeout(res, 250));
        state = (await admin("GET", "/services/late")).body.status.state;
      }
      expect(state).toBe("ready");
      expect((await admin("GET", "/tools?service=late")).body.length).toBe(4);
    } finally {
      await admin("DELETE", "/services/late");
      await new Promise((res) => late.close(res));
    }
  });

  it("keeps a registration whose upstream is down and reports a warning", async () => {
    const r = await admin("POST", "/services", {
      name: "offline",
      kind: "mcp",
      transport: { type: "streamable-http", url: "http://127.0.0.1:1/mcp" },
    });
    expect(r.status).toBe(201);
    expect(r.body.warning).toMatch(/could not be started/);
    const list = await admin("GET", "/services");
    expect(list.body.find((s: any) => s.name === "offline").status.state).toBe("error");
    expect((await admin("DELETE", "/services/offline")).status).toBe(204);
  });
});

describe("MCP endpoint for consumers", () => {
  let chatbot: Client;

  beforeAll(async () => {
    const key = await createConsumer({ id: "chatbot", allowedServices: ["hr", "docs"], deniedTools: ["hr__delete_*"] });
    chatbot = await connect(key);
  });

  it("rejects requests without a valid key", async () => {
    await expect(connect("wrong-key")).rejects.toThrow();
    const res = await fetch(`${hub.url}/mcp`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    expect(res.status).toBe(401);
  });

  it("announces the visible services in its instructions", () => {
    const instr = chatbot.getInstructions() ?? "";
    expect(instr).toContain("hr (HR API)");
    expect(instr).not.toContain("wiki");
  });

  it("lists only the tools the consumer may use", async () => {
    const names = (await chatbot.listTools()).tools.map((t) => t.name);
    expect(names).toContain("hr__get_employee");
    expect(names).toContain("hr__create_employee");
    expect(names).toContain("docs__search_docs");
    expect(names).not.toContain("hr__delete_employee");
    expect(names.some((n) => n.startsWith("wiki__"))).toBe(false);
    expect(names.some((n) => n.startsWith("hr-lite__"))).toBe(false);
  });

  it("calls REST tools with path params, auth and consumer forwarding", async () => {
    const r = await chatbot.callTool({ name: "hr__get_employee", arguments: { id: 1 } });
    expect(r.isError).toBeFalsy();
    const body = JSON.parse(text(r));
    expect(body.name).toBe("Sara Ahmadi");
    expect(body.requestedBy).toBe("chatbot");
  });

  it("calls REST tools with a JSON body", async () => {
    const r = await chatbot.callTool({
      name: "hr__create_employee",
      arguments: { body: { name: "Ali Moradi", department: "sales" } },
    });
    expect(r.isError).toBeFalsy();
    expect(JSON.parse(text(r)).id).toBe(4);
  });

  it("returns upstream HTTP errors as tool errors", async () => {
    const r = await chatbot.callTool({ name: "hr__get_employee", arguments: { id: 999 } });
    expect(r.isError).toBe(true);
    expect(text(r)).toContain("HTTP 404");
  });

  it("blocks denied tools", async () => {
    await expect(chatbot.callTool({ name: "hr__delete_employee", arguments: { id: 1 } })).rejects.toThrow(/Unknown tool/);
    await expect(chatbot.callTool({ name: "wiki__search_docs", arguments: { query: "x" } })).rejects.toThrow(/Unknown tool/);
  });

  it("proxies tools of upstream MCP servers", async () => {
    const r = await chatbot.callTool({ name: "docs__search_docs", arguments: { query: "leave" } });
    expect(text(r)).toContain("26 leave days");
  });

  it("proxies resources and resource templates", async () => {
    const { resources } = await chatbot.listResources();
    expect(resources.map((r) => r.uri)).toContain("hub://docs/docs://handbook");
    const read = await chatbot.readResource({ uri: "hub://docs/docs://handbook" });
    expect((read.contents[0] as any).text).toContain("MFA");
    expect(read.contents[0].uri).toBe("hub://docs/docs://handbook");

    const { resourceTemplates } = await chatbot.listResourceTemplates();
    expect(resourceTemplates.map((t) => t.uriTemplate)).toContain("hub://docs/docs://doc/{id}");
    const doc = await chatbot.readResource({ uri: "hub://docs/docs://doc/security-policy" });
    expect((doc.contents[0] as any).text).toContain("MFA");
  });

  it("proxies prompts", async () => {
    const { prompts } = await chatbot.listPrompts();
    expect(prompts.map((p) => p.name)).toContain("docs__summarize_policy");
    const p = await chatbot.getPrompt({ name: "docs__summarize_policy", arguments: { id: "leave-policy" } });
    expect((p.messages[0].content as any).text).toContain("26 leave days");
  });

  it("notifies connected clients when the catalog changes", async () => {
    const changed = new Promise<void>((resolve) =>
      chatbot.setNotificationHandler(ToolListChangedNotificationSchema, async () => resolve()),
    );
    await admin("POST", "/services/docs/disable");
    await changed;
    expect((await chatbot.listTools()).tools.some((t) => t.name.startsWith("docs__"))).toBe(false);
    await admin("POST", "/services/docs/enable");
    expect((await chatbot.listTools()).tools.some((t) => t.name === "docs__search_docs")).toBe(true);
  });

  it("writes an audit trail", async () => {
    const audit = await admin("GET", "/audit?consumer=chatbot");
    const calls = audit.body.filter((e: any) => e.action === "tools/call");
    expect(calls.length).toBeGreaterThan(0);
    expect(calls.some((e: any) => e.target === "hr__get_employee" && e.ok)).toBe(true);
    expect(calls.some((e: any) => e.target === "hr__get_employee" && !e.ok)).toBe(true);
  });
});

describe("consumer policies", () => {
  it("read-only consumers only see read-only tools", async () => {
    const c = await connect(await createConsumer({ id: "reporting", allowedServices: ["hr"], readOnly: true }));
    const names = (await c.listTools()).tools.map((t) => t.name).sort();
    expect(names).toEqual(["hr__get_employee", "hr__list_employees"]);
  });

  it("discovery mode exposes search/describe/call meta tools", async () => {
    const c = await connect(await createConsumer({ id: "agent", toolMode: "discovery" }));
    const names = (await c.listTools()).tools.map((t) => t.name).sort();
    expect(names).toEqual(["hub__call_tool", "hub__describe_tool", "hub__list_services", "hub__search_tools"]);

    const found = JSON.parse(text(await c.callTool({ name: "hub__search_tools", arguments: { query: "employee" } })));
    expect(found.map((t: any) => t.name)).toContain("hr__get_employee");

    const desc = JSON.parse(text(await c.callTool({ name: "hub__describe_tool", arguments: { name: "hr__get_employee" } })));
    expect(desc.inputSchema.required).toEqual(["id"]);

    const r = await c.callTool({ name: "hub__call_tool", arguments: { name: "hr__get_employee", arguments: { id: 2 } } });
    expect(JSON.parse(text(r)).name).toBe("Reza Karimi");

    const services = JSON.parse(text(await c.callTool({ name: "hub__list_services", arguments: {} })));
    expect(services.map((s: any) => s.name)).toEqual(expect.arrayContaining(["hr", "docs", "wiki"]));
  });

  it("enforces per-consumer rate limits", async () => {
    const c = await connect(await createConsumer({ id: "limited", allowedServices: ["hr"], rateLimitPerMinute: 2 }));
    for (let i = 0; i < 2; i++) {
      expect((await c.callTool({ name: "hr__list_employees", arguments: {} })).isError).toBeFalsy();
    }
    const r = await c.callTool({ name: "hr__list_employees", arguments: {} });
    expect(r.isError).toBe(true);
    expect(text(r)).toMatch(/Rate limit/);
  });

  it("revoking a consumer closes its access", async () => {
    const key = await createConsumer({ id: "temp" });
    const c = await connect(key);
    expect((await c.listTools()).tools.length).toBeGreaterThan(0);
    expect((await admin("DELETE", "/consumers/temp")).status).toBe(204);
    await expect(c.listTools()).rejects.toThrow();
    await expect(connect(key)).rejects.toThrow();
  });

  it("handles many concurrent sessions and releases them on termination", async () => {
    const before = hub.deps.catalog.listenerCount("changed");
    const key = await createConsumer({ id: "fleet", allowedServices: ["hr"] });
    const fleet = await Promise.all(Array.from({ length: 12 }, () => connect(key)));
    const results = await Promise.all(fleet.map((c) => c.callTool({ name: "hr__list_employees", arguments: {} })));
    expect(results.every((r) => !r.isError)).toBe(true);
    expect(hub.deps.catalog.listenerCount("changed")).toBe(before + 12);
    expect((await admin("GET", "/consumers")).body.find((c: any) => c.id === "fleet").activeSessions).toBe(12);

    await Promise.all(fleet.map((c) => (c.transport as StreamableHTTPClientTransport).terminateSession()));
    expect(hub.deps.catalog.listenerCount("changed")).toBe(before);
    expect((await admin("GET", "/consumers")).body.find((c: any) => c.id === "fleet").activeSessions).toBe(0);
  });

  it("admin token has full access over MCP", async () => {
    const c = await connect(ADMIN);
    const r = await c.callTool({ name: "wiki__search_docs", arguments: { query: "laptop" } });
    expect(text(r)).toContain("laptop");
  });
});

describe("persistence", () => {
  it("stores services and hashed consumer keys in the registry file", async () => {
    const file = JSON.parse(await fs.readFile(path.join(tmp, "registry.json"), "utf8"));
    expect(file.services.map((s: any) => s.name).sort()).toEqual(["docs", "hr", "hr-lite", "wiki"]);
    const chatbot = file.consumers.find((c: any) => c.id === "chatbot");
    expect(chatbot.keyHash).toMatch(/^[a-f0-9]{64}$/);
    const raw = JSON.stringify(file);
    expect(issuedKeys.length).toBeGreaterThan(0);
    for (const k of issuedKeys) expect(raw).not.toContain(k);
  });

  it("a new hub process in stdio mode reloads the registry and applies consumer permissions", async () => {
    const client = new Client({ name: "stdio-test", version: "1.0.0" });
    await client.connect(
      new StdioClientTransport({
        command: process.execPath,
        args: ["--import", "tsx", path.join(ROOT, "src", "index.ts"), "--stdio"],
        cwd: ROOT,
        env: {
          ...getDefaultEnvironment(),
          HUB_DATA_DIR: tmp,
          HUB_AUDIT_FILE: path.join(tmp, "audit-stdio.log"),
          HUB_STDIO_CONSUMER: "chatbot",
          HUB_LOG_LEVEL: "warn",
          TEST_HR_TOKEN: "demo-hr-token",
          TEST_WIKI_TOKEN: "wiki-token",
        },
        stderr: "ignore",
      }),
    );
    clients.push(client);
    const names = (await client.listTools()).tools.map((t) => t.name);
    expect(names).toContain("hr__list_employees");
    expect(names).toContain("docs__search_docs");
    expect(names).not.toContain("hr__delete_employee");
    expect(names.some((n) => n.startsWith("wiki__"))).toBe(false);
    const r = await client.callTool({ name: "hr__list_employees", arguments: { department: "engineering" } });
    expect(JSON.parse(text(r)).length).toBe(2);
  });
});
