import { z } from "zod";

/**
 * A namespace prefixes every tool/prompt exposed by a service (e.g. `hr__get_employee`).
 * Lowercase letters, digits and hyphens only so that it never collides with the separator.
 */
export const NamespaceSchema = z
  .string()
  .regex(/^[a-z][a-z0-9-]{0,31}$/, "namespace must match ^[a-z][a-z0-9-]{0,31}$")
  .refine((n) => n !== "hub", "namespace \"hub\" is reserved for the hub's own tools");

/**
 * String fields that may hold secrets support `${ENV_VAR}` / `${ENV_VAR:-default}`
 * placeholders, resolved at runtime so secrets never have to be stored in the registry.
 */
const Secret = z.string();

export const AuthSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("none") }),
  z.object({ type: z.literal("bearer"), token: Secret }),
  z.object({ type: z.literal("basic"), username: Secret, password: Secret }),
  z.object({
    type: z.literal("apiKey"),
    in: z.enum(["header", "query"]).default("header"),
    name: z.string(),
    value: Secret,
  }),
  z.object({
    type: z.literal("oauth2_client_credentials"),
    tokenUrl: Secret,
    clientId: Secret,
    clientSecret: Secret,
    scope: z.string().optional(),
    audience: z.string().optional(),
  }),
]);
export type AuthConfig = z.infer<typeof AuthSchema>;

export const ToolFilterSchema = z
  .object({
    /** Glob patterns (`*` wildcard) of upstream tool names to include. Empty = all. */
    include: z.array(z.string()).optional(),
    /** Glob patterns of upstream tool names to hide. */
    exclude: z.array(z.string()).optional(),
  })
  .optional();

const JsonSchemaObject = z.record(z.string(), z.unknown());

export const ParameterSchema = z.object({
  name: z.string().min(1),
  in: z.enum(["path", "query", "header"]),
  required: z.boolean().optional(),
  description: z.string().optional(),
  schema: JsonSchemaObject.optional(),
});
export type ParameterDef = z.infer<typeof ParameterSchema>;

export const OperationSchema = z.object({
  /** Tool name (without namespace). */
  name: z.string().regex(/^[A-Za-z0-9_.-]{1,64}$/),
  title: z.string().optional(),
  description: z.string().optional(),
  method: z
    .string()
    .transform((m) => m.toUpperCase())
    .pipe(z.enum(["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])),
  /** Path relative to baseUrl, with `{param}` placeholders. */
  path: z.string().startsWith("/"),
  parameters: z.array(ParameterSchema).default([]),
  body: z
    .object({
      required: z.boolean().optional(),
      description: z.string().optional(),
      contentType: z.string().default("application/json"),
      schema: JsonSchemaObject.optional(),
    })
    .optional(),
  /** Hint to AI clients that the operation has no side effects. Defaults to true for GET/HEAD. */
  readOnly: z.boolean().optional(),
  /** Hint that the operation may delete/overwrite data. */
  destructive: z.boolean().optional(),
});
export type OperationDef = z.infer<typeof OperationSchema>;

const BaseServiceSchema = z.object({
  /** Unique id; also the tool namespace. */
  name: NamespaceSchema,
  title: z.string().optional(),
  description: z.string().optional(),
  owner: z.string().optional(),
  tags: z.array(z.string()).default([]),
  enabled: z.boolean().default(true),
  timeoutMs: z.number().int().positive().optional(),
  tools: ToolFilterSchema,
});

export const RestServiceSchema = BaseServiceSchema.extend({
  kind: z.literal("rest"),
  baseUrl: z.string().url(),
  auth: AuthSchema.default({ type: "none" }),
  headers: z.record(z.string(), z.string()).default({}),
  /** Generate tools from an OpenAPI 3.x / Swagger 2.0 document. */
  openapi: z
    .object({
      /** URL or file path of the spec (JSON or YAML). */
      url: z.string().optional(),
      /** Inline spec (object or JSON/YAML string). */
      spec: z.union([z.record(z.string(), z.unknown()), z.string()]).optional(),
      /** Only include operations having at least one of these tags. */
      includeTags: z.array(z.string()).optional(),
      /** Send the auth header when downloading the spec URL. */
      useAuthForSpec: z.boolean().default(false),
    })
    .refine((o) => o.url || o.spec, "openapi.url or openapi.spec is required")
    .optional(),
  /** Manually declared operations (merged with / overriding OpenAPI ones by name). */
  operations: z.array(OperationSchema).default([]),
  /** Add `X-MCP-Hub-Consumer` header with the calling consumer id to upstream requests. */
  forwardConsumer: z.boolean().default(true),
}).refine((s) => s.openapi || s.operations.length > 0, {
  message: "a REST service needs `openapi` and/or `operations`",
});
export type RestServiceConfig = z.infer<typeof RestServiceSchema>;

export const McpTransportSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("stdio"),
    command: z.string(),
    args: z.array(z.string()).default([]),
    env: z.record(z.string(), z.string()).default({}),
    cwd: z.string().optional(),
  }),
  z.object({
    type: z.literal("streamable-http"),
    url: z.string().url(),
    headers: z.record(z.string(), z.string()).default({}),
  }),
  z.object({
    type: z.literal("sse"),
    url: z.string().url(),
    headers: z.record(z.string(), z.string()).default({}),
  }),
]);
export type McpTransportConfig = z.infer<typeof McpTransportSchema>;

export const McpServiceSchema = BaseServiceSchema.extend({
  kind: z.literal("mcp"),
  transport: McpTransportSchema,
  /** Auth applied as HTTP headers for http/sse transports. */
  auth: AuthSchema.default({ type: "none" }),
  exposeResources: z.boolean().default(true),
  exposePrompts: z.boolean().default(true),
});
export type McpServiceConfig = z.infer<typeof McpServiceSchema>;

export const ServiceSchema = z.union([RestServiceSchema, McpServiceSchema]);
export type ServiceConfig = RestServiceConfig | McpServiceConfig;

export const ConsumerSchema = z.object({
  id: z.string().regex(/^[a-z0-9][a-z0-9_-]{0,63}$/),
  name: z.string(),
  description: z.string().optional(),
  /** sha256 of the API key; the key itself is never stored. */
  keyHash: z.string(),
  /** First characters of the key, for identification in the UI. */
  keyPrefix: z.string(),
  /** Service namespaces (globs) this consumer can see. `*` = all. */
  allowedServices: z.array(z.string()).default(["*"]),
  /** Optional namespaced tool globs to deny, e.g. `hr__delete_*`. */
  deniedTools: z.array(z.string()).default([]),
  /** Only expose read-only tools to this consumer. */
  readOnly: z.boolean().default(false),
  toolMode: z.enum(["direct", "discovery", "both"]).optional(),
  rateLimitPerMinute: z.number().int().positive().optional(),
  enabled: z.boolean().default(true),
  createdAt: z.string(),
});
export type ConsumerConfig = z.infer<typeof ConsumerSchema>;

/** Input accepted by the admin API when creating/updating a consumer (no key fields). */
export const ConsumerInputSchema = ConsumerSchema.omit({
  keyHash: true,
  keyPrefix: true,
  createdAt: true,
});

export const RegistryFileSchema = z.object({
  version: z.literal(1).default(1),
  services: z.array(z.unknown()).default([]),
  consumers: z.array(ConsumerSchema).default([]),
});
