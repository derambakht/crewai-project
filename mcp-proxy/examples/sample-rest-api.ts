/**
 * Sample internal REST API ("HR service") used to demonstrate and test the hub.
 * Requires `Authorization: Bearer demo-hr-token`. Serves its OpenAPI spec at /openapi.json.
 *
 *   npx tsx examples/sample-rest-api.ts            # port 4001
 */
import express from "express";
import type { Server } from "node:http";
import { pathToFileURL } from "node:url";

export const SAMPLE_API_TOKEN = "demo-hr-token";

interface Employee {
  id: number;
  name: string;
  department: string;
  email: string;
  leaveBalance: number;
}

export function createSampleApi() {
  const employees: Employee[] = [
    { id: 1, name: "Sara Ahmadi", department: "engineering", email: "sara@example.org", leaveBalance: 12 },
    { id: 2, name: "Reza Karimi", department: "finance", email: "reza@example.org", leaveBalance: 5 },
    { id: 3, name: "Neda Rahimi", department: "engineering", email: "neda@example.org", leaveBalance: 20 },
  ];
  let nextId = 4;

  const app = express();
  app.use(express.json());

  app.get("/openapi.json", (req, res) => {
    res.json(openApiSpec(`${req.protocol}://${req.get("host")}`));
  });

  app.use((req, res, next) => {
    if (req.header("authorization") !== `Bearer ${SAMPLE_API_TOKEN}`) {
      return void res.status(401).json({ error: "unauthorized" });
    }
    next();
  });

  app.get("/employees", (req, res) => {
    const dept = req.query.department as string | undefined;
    res.json(dept ? employees.filter((e) => e.department === dept) : employees);
  });

  app.get("/employees/:id", (req, res) => {
    const e = employees.find((x) => x.id === Number(req.params.id));
    if (!e) return void res.status(404).json({ error: "employee not found" });
    res.json({ ...e, requestedBy: req.header("x-mcp-hub-consumer") ?? null });
  });

  app.post("/employees", (req, res) => {
    const { name, department, email } = req.body ?? {};
    if (!name || !department) return void res.status(400).json({ error: "name and department are required" });
    const e: Employee = { id: nextId++, name, department, email: email ?? "", leaveBalance: 0 };
    employees.push(e);
    res.status(201).json(e);
  });

  app.delete("/employees/:id", (req, res) => {
    const i = employees.findIndex((x) => x.id === Number(req.params.id));
    if (i < 0) return void res.status(404).json({ error: "employee not found" });
    employees.splice(i, 1);
    res.status(204).end();
  });

  return app;
}

export function openApiSpec(serverUrl: string) {
  return {
    openapi: "3.0.3",
    info: { title: "HR API", version: "1.0.0" },
    servers: [{ url: serverUrl }],
    components: {
      securitySchemes: { bearer: { type: "http", scheme: "bearer" } },
      schemas: {
        Employee: {
          type: "object",
          properties: {
            id: { type: "integer" },
            name: { type: "string" },
            department: { type: "string", enum: ["engineering", "finance", "sales"] },
            email: { type: "string", format: "email", nullable: true },
            leaveBalance: { type: "integer", description: "Remaining leave days" },
          },
        },
        NewEmployee: {
          type: "object",
          required: ["name", "department"],
          properties: {
            name: { type: "string" },
            department: { type: "string", enum: ["engineering", "finance", "sales"] },
            email: { type: "string", format: "email" },
          },
        },
      },
    },
    security: [{ bearer: [] }],
    paths: {
      "/employees": {
        get: {
          operationId: "list_employees",
          summary: "List employees",
          description: "Returns all employees, optionally filtered by department.",
          tags: ["employees"],
          parameters: [
            { name: "department", in: "query", required: false, schema: { type: "string" }, description: "Department filter" },
          ],
          responses: { "200": { description: "OK", content: { "application/json": { schema: { type: "array", items: { $ref: "#/components/schemas/Employee" } } } } } },
        },
        post: {
          operationId: "create_employee",
          summary: "Create an employee",
          tags: ["employees", "admin"],
          requestBody: { required: true, content: { "application/json": { schema: { $ref: "#/components/schemas/NewEmployee" } } } },
          responses: { "201": { description: "Created" } },
        },
      },
      "/employees/{id}": {
        parameters: [{ name: "id", in: "path", required: true, schema: { type: "integer" }, description: "Employee id" }],
        get: {
          operationId: "get_employee",
          summary: "Get an employee by id",
          tags: ["employees"],
          responses: { "200": { description: "OK", content: { "application/json": { schema: { $ref: "#/components/schemas/Employee" } } } } },
        },
        delete: {
          operationId: "delete_employee",
          summary: "Delete an employee",
          tags: ["admin"],
          responses: { "204": { description: "Deleted" } },
        },
      },
    },
  };
}

export function startSampleApi(port = 4001): Promise<Server> {
  return new Promise((resolve) => {
    const s = createSampleApi().listen(port, () => resolve(s));
  });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const port = Number(process.env.PORT ?? 4001);
  startSampleApi(port).then(() => console.log(`Sample HR API on http://localhost:${port} (token: ${SAMPLE_API_TOKEN})`));
}
