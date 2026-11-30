import crypto from "node:crypto";

/** Matches a name against a glob with `*` wildcards (case-sensitive). */
export function globMatch(pattern: string, value: string): boolean {
  if (pattern === "*") return true;
  const re = new RegExp(
    "^" + pattern.split("*").map(escapeRegex).join(".*") + "$",
  );
  return re.test(value);
}

export function matchesAny(patterns: string[] | undefined, value: string): boolean {
  return !!patterns && patterns.some((p) => globMatch(p, value));
}

/** include/exclude filter: empty include list means "everything". */
export function passesFilter(
  filter: { include?: string[]; exclude?: string[] } | undefined,
  name: string,
): boolean {
  if (!filter) return true;
  if (filter.include?.length && !matchesAny(filter.include, name)) return false;
  if (matchesAny(filter.exclude, name)) return false;
  return true;
}

function escapeRegex(s: string): string {
  return s.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Replaces `${VAR}` and `${VAR:-default}` placeholders with environment values,
 * recursively for every string in the given value. Throws on missing variables
 * without default so that misconfiguration is reported clearly.
 */
export function resolveEnv<T>(value: T, env: NodeJS.ProcessEnv = process.env): T {
  if (typeof value === "string") {
    return value.replace(/\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}/g, (_m, name, def) => {
      const v = env[name];
      if (v !== undefined && v !== "") return v;
      if (def !== undefined) return def;
      throw new Error(`environment variable ${name} is not set`);
    }) as T;
  }
  if (Array.isArray(value)) return value.map((v) => resolveEnv(v, env)) as T;
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([k, v]) => [k, resolveEnv(v, env)]),
    ) as T;
  }
  return value;
}

export function sha256(s: string): string {
  return crypto.createHash("sha256").update(s).digest("hex");
}

export function generateApiKey(): string {
  return "mcphub_" + crypto.randomBytes(24).toString("base64url");
}

/** Constant-time string comparison. */
export function safeEqual(a: string, b: string): boolean {
  const ab = Buffer.from(a);
  const bb = Buffer.from(b);
  return ab.length === bb.length && crypto.timingSafeEqual(ab, bb);
}

export function truncate(text: string, maxBytes: number): string {
  if (Buffer.byteLength(text) <= maxBytes) return text;
  const cut = Buffer.from(text).subarray(0, maxBytes).toString("utf8");
  return `${cut}\n\n…[truncated: response exceeded ${maxBytes} bytes]`;
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

/** Converts arbitrary text into a valid MCP tool-name fragment. */
export function sanitizeName(s: string, maxLen = 64): string {
  const cleaned = s
    .replace(/[{}]/g, "")
    .replace(/[^A-Za-z0-9_.-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^[_.-]+|[_.-]+$/g, "");
  return cleaned.slice(0, maxLen) || "op";
}

export function withTimeout<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  let timer: NodeJS.Timeout;
  return Promise.race([
    p,
    new Promise<T>((_, reject) => {
      timer = setTimeout(() => reject(new Error(`${what} timed out after ${ms}ms`)), ms);
    }),
  ]).finally(() => clearTimeout(timer));
}
