import { describe, expect, it } from "vitest";
import { buildInputSchema, operationsFromSpec } from "../src/providers/openapi.js";
import { globMatch, passesFilter, resolveEnv, sanitizeName } from "../src/util/common.js";
import { searchTools } from "../src/hub/mcp-server.js";
import { openApiSpec } from "../examples/sample-rest-api.js";
import SwaggerParser from "@apidevtools/swagger-parser";

describe("utils", () => {
  it("matches globs", () => {
    expect(globMatch("hr__*", "hr__get")).toBe(true);
    expect(globMatch("hr__*", "crm__get")).toBe(false);
    expect(globMatch("*delete*", "hr__delete_employee")).toBe(true);
    expect(globMatch("a.b", "axb")).toBe(false);
  });

  it("applies include/exclude filters", () => {
    expect(passesFilter({ include: ["get_*"], exclude: ["get_secret"] }, "get_user")).toBe(true);
    expect(passesFilter({ include: ["get_*"], exclude: ["get_secret"] }, "get_secret")).toBe(false);
    expect(passesFilter({ include: ["get_*"] }, "delete_user")).toBe(false);
    expect(passesFilter(undefined, "anything")).toBe(true);
  });

  it("resolves env placeholders", () => {
    const env = { A: "1", EMPTY: "" };
    expect(resolveEnv({ x: "${A}", y: ["pre-${A}"], z: "${B:-def}" }, env)).toEqual({ x: "1", y: ["pre-1"], z: "def" });
    expect(() => resolveEnv("${MISSING}", env)).toThrow(/MISSING/);
  });

  it("sanitizes tool names", () => {
    expect(sanitizeName("get_/users/{id}")).toBe("get_users_id");
    expect(sanitizeName("Users.Get All")).toBe("Users.Get_All");
  });
});

describe("OpenAPI conversion", () => {
  it("converts operations with parameters, bodies and hints", async () => {
    const spec = await (SwaggerParser as any).dereference(structuredClone(openApiSpec("http://x")));
    const ops = operationsFromSpec(spec);
    expect(ops.map((o) => o.name).sort()).toEqual(["create_employee", "delete_employee", "get_employee", "list_employees"]);

    const get = ops.find((o) => o.name === "get_employee")!;
    expect(get.method).toBe("GET");
    expect(get.readOnly).toBe(true);
    expect(get.parameters).toEqual([expect.objectContaining({ name: "id", in: "path", required: true })]);

    const del = ops.find((o) => o.name === "delete_employee")!;
    expect(del.destructive).toBe(true);

    const create = ops.find((o) => o.name === "create_employee")!;
    const { schema } = buildInputSchema(create);
    expect(schema.required).toEqual(["body"]);
    expect(schema.properties.body.properties.department.enum).toEqual(["engineering", "finance", "sales"]);
  });

  it("filters by tag and supports x-mcp extensions", () => {
    const spec: any = {
      openapi: "3.0.0",
      paths: {
        "/a": { get: { tags: ["public"], operationId: "a" } },
        "/b": { get: { tags: ["internal"], operationId: "b" } },
        "/c": { post: { tags: ["public"], "x-mcp-name": "custom_c", "x-mcp-read-only": true } },
        "/d": { get: { tags: ["public"], "x-mcp-hidden": true } },
      },
    };
    const ops = operationsFromSpec(spec, ["public"]);
    expect(ops.map((o) => o.name)).toEqual(["a", "custom_c"]);
    expect(ops[1].readOnly).toBe(true);
  });

  it("generates names when operationId is missing and de-duplicates", () => {
    const spec: any = { openapi: "3.0.0", paths: { "/users/{id}": { get: {}, put: { operationId: "get_users_id" } } } };
    expect(operationsFromSpec(spec).map((o) => o.name)).toEqual(["get_users_id", "get_users_id_2"]);
  });

  it("supports Swagger 2.0 body parameters", () => {
    const spec: any = {
      swagger: "2.0",
      paths: {
        "/items": {
          post: {
            operationId: "add",
            parameters: [
              { name: "payload", in: "body", required: true, schema: { type: "object", properties: { n: { type: "integer" } } } },
              { name: "dry", in: "query", type: "boolean" },
            ],
          },
        },
      },
    };
    const [op] = operationsFromSpec(spec);
    expect(op.body?.schema).toEqual({ type: "object", properties: { n: { type: "integer" } } });
    expect(op.parameters[0]).toMatchObject({ name: "dry", in: "query", schema: { type: "boolean" } });
  });

  it("keeps property names that look like OpenAPI keywords", () => {
    const { schema } = buildInputSchema({
      name: "x", method: "POST", path: "/x", parameters: [],
      body: { contentType: "application/json", schema: { type: "object", properties: { example: { type: "string", example: "e" } } } },
    });
    expect(schema.properties.body.properties.example).toEqual({ type: "string" });
  });
});

describe("tool search", () => {
  const tool = (name: string, description: string) => ({
    name, service: name.split("__")[0], localName: name, tool: { name, description, inputSchema: { type: "object" as const } },
  });
  it("ranks name matches above description matches", () => {
    const tools = [tool("crm__list_customers", "mentions employee"), tool("hr__get_employee", "Get one")];
    expect(searchTools(tools, "employee").map((t) => t.name)).toEqual(["hr__get_employee", "crm__list_customers"]);
    expect(searchTools(tools, "", "hr").map((t) => t.name)).toEqual(["hr__get_employee"]);
  });
});
