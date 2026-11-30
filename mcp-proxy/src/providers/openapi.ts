import fs from "node:fs/promises";
import SwaggerParser from "@apidevtools/swagger-parser";
import YAML from "yaml";
import type { OperationDef, ParameterDef } from "../registry/types.js";
import { sanitizeName } from "../util/common.js";

const METHODS = ["get", "post", "put", "patch", "delete", "head"] as const;
const MAX_DESCRIPTION = 1500;

type Json = Record<string, any>;

/** Loads an OpenAPI/Swagger document from a URL, file path, object or JSON/YAML string. */
export async function loadSpec(
  source: { url?: string; spec?: unknown },
  fetchHeaders: Record<string, string> = {},
): Promise<Json> {
  let doc: unknown = source.spec;
  if (typeof doc === "string") {
    doc = YAML.parse(doc);
  } else if (doc === undefined && source.url) {
    let text: string;
    if (/^https?:\/\//i.test(source.url)) {
      const res = await fetch(source.url, {
        headers: { Accept: "application/json, application/yaml, */*", ...fetchHeaders },
        signal: AbortSignal.timeout(30_000),
      });
      if (!res.ok) throw new Error(`failed to download OpenAPI spec: HTTP ${res.status}`);
      text = await res.text();
    } else {
      text = await fs.readFile(source.url, "utf8");
    }
    doc = YAML.parse(text); // YAML is a superset of JSON
  }
  if (!doc || typeof doc !== "object") throw new Error("OpenAPI spec is empty or invalid");
  // dereference mutates its input, so hand it a copy. Circular refs are left as $ref.
  const clone = structuredClone(doc) as any;
  return (await (SwaggerParser as any).dereference(clone, {
    dereference: { circular: "ignore" },
  })) as Json;
}

/** Converts every operation of an OpenAPI 3.x / Swagger 2.0 document into an OperationDef. */
export function operationsFromSpec(spec: Json, includeTags?: string[]): OperationDef[] {
  const ops: OperationDef[] = [];
  const used = new Set<string>();
  const isSwagger2 = typeof spec.swagger === "string";

  for (const [path, pathItem] of Object.entries<Json>(spec.paths ?? {})) {
    if (!pathItem || typeof pathItem !== "object") continue;
    for (const method of METHODS) {
      const op: Json | undefined = pathItem[method];
      if (!op) continue;
      if (op["x-mcp-hidden"] === true) continue;
      if (includeTags?.length && !(op.tags ?? []).some((t: string) => includeTags.includes(t))) {
        continue;
      }

      let name = sanitizeName(op["x-mcp-name"] ?? op.operationId ?? `${method}_${path}`);
      for (let i = 2; used.has(name); i++) name = `${name}_${i}`;
      used.add(name);

      const parameters: ParameterDef[] = [];
      let body: OperationDef["body"];
      const merged = mergeParameters(pathItem.parameters ?? [], op.parameters ?? []);
      for (const p of merged) {
        if (isSwagger2 && p.in === "body") {
          body = { required: !!p.required, description: p.description, contentType: "application/json", schema: p.schema };
          continue;
        }
        if (!["path", "query", "header"].includes(p.in)) continue; // cookie/formData unsupported
        if (p.in === "header" && /^(authorization|content-type|accept)$/i.test(p.name)) continue;
        parameters.push({
          name: p.name,
          in: p.in,
          required: p.in === "path" ? true : !!p.required,
          description: p.description,
          schema: p.schema ?? swagger2ParamSchema(p),
        });
      }

      if (op.requestBody?.content) {
        const content: Json = op.requestBody.content;
        const ct =
          Object.keys(content).find((c) => /json/i.test(c)) ??
          Object.keys(content).find((c) => c === "application/x-www-form-urlencoded") ??
          Object.keys(content).find((c) => c.startsWith("text/"));
        if (ct) {
          body = {
            required: !!op.requestBody.required,
            description: op.requestBody.description,
            contentType: ct,
            schema: content[ct]?.schema,
          };
        }
      }

      const upper = method.toUpperCase() as OperationDef["method"];
      ops.push({
        name,
        title: op.summary,
        description: buildDescription(op, upper, path),
        method: upper,
        path,
        parameters,
        body,
        readOnly: op["x-mcp-read-only"] ?? (upper === "GET" || upper === "HEAD"),
        destructive: op["x-mcp-destructive"] ?? upper === "DELETE",
      });
    }
  }
  return ops;
}

function mergeParameters(pathLevel: Json[], opLevel: Json[]): Json[] {
  const map = new Map<string, Json>();
  for (const p of [...pathLevel, ...opLevel]) {
    if (p && p.name && p.in) map.set(`${p.in}:${p.name}`, p);
  }
  return [...map.values()];
}

function swagger2ParamSchema(p: Json): Json | undefined {
  if (!p.type) return undefined;
  const s: Json = { type: p.type };
  for (const k of ["format", "items", "enum", "default", "minimum", "maximum", "pattern"]) {
    if (p[k] !== undefined) s[k] = p[k];
  }
  return s;
}

function buildDescription(op: Json, method: string, path: string): string {
  const parts = [op.summary, op.description].filter(
    (x, i, arr) => typeof x === "string" && x.trim() && arr.indexOf(x) === i,
  );
  let text = parts.join("\n\n") || `${method} ${path}`;
  if (op.deprecated) text = `[DEPRECATED] ${text}`;
  return text.length > MAX_DESCRIPTION ? text.slice(0, MAX_DESCRIPTION) + "…" : text;
}

/**
 * Builds the JSON Schema used as MCP tool input for an operation, plus a map from
 * argument name to the parameter it feeds. Request bodies are passed as `body`.
 */
export function buildInputSchema(op: OperationDef): {
  schema: { type: "object"; properties: Json; required?: string[] };
  argMap: Map<string, ParameterDef>;
} {
  const properties: Json = {};
  const required: string[] = [];
  const argMap = new Map<string, ParameterDef>();

  for (const p of op.parameters) {
    let key = p.name;
    if (key in properties || key === "body") key = `${p.in}_${p.name}`;
    properties[key] = stripSchema({
      ...(p.schema ?? { type: "string" }),
      ...(p.description ? { description: p.description } : {}),
    });
    argMap.set(key, p);
    if (p.required) required.push(key);
  }

  if (op.body) {
    properties.body = stripSchema({
      ...(op.body.schema ?? { type: "object" }),
      ...(op.body.description ? { description: op.body.description } : {}),
    });
    if (op.body.required) required.push("body");
  }

  return {
    schema: { type: "object", properties, ...(required.length ? { required } : {}) },
    argMap,
  };
}

/** Removes OpenAPI-only keywords that confuse JSON Schema consumers. */
function stripSchema(schema: any): any {
  if (Array.isArray(schema)) return schema.map((s) => (s && typeof s === "object" ? stripSchema(s) : s));
  const out: Json = {};
  for (const [k, v] of Object.entries<any>(schema)) {
    if (["xml", "externalDocs", "example", "examples", "discriminator"].includes(k)) continue;
    if (k === "nullable") continue;
    if ((k === "properties" || k === "patternProperties" || k === "$defs" || k === "definitions") && v && typeof v === "object") {
      // keys here are property names, not keywords: keep them all
      out[k] = Object.fromEntries(Object.entries<any>(v).map(([pk, pv]) => [pk, pv && typeof pv === "object" ? stripSchema(pv) : pv]));
      continue;
    }
    if (k === "enum" || k === "const" || k === "default" || k === "required") {
      out[k] = v;
      continue;
    }
    out[k] = v && typeof v === "object" ? stripSchema(v) : v;
  }
  return out;
}
