import crypto from "node:crypto";
/** Matches a name against a glob with `*` wildcards (case-sensitive). */
export function globMatch(pattern, value) {
    if (pattern === "*")
        return true;
    const re = new RegExp("^" + pattern.split("*").map(escapeRegex).join(".*") + "$");
    return re.test(value);
}
export function matchesAny(patterns, value) {
    return !!patterns && patterns.some((p) => globMatch(p, value));
}
/** include/exclude filter: empty include list means "everything". */
export function passesFilter(filter, name) {
    if (!filter)
        return true;
    if (filter.include?.length && !matchesAny(filter.include, name))
        return false;
    if (matchesAny(filter.exclude, name))
        return false;
    return true;
}
function escapeRegex(s) {
    return s.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
}
/**
 * Replaces `${VAR}` and `${VAR:-default}` placeholders with environment values,
 * recursively for every string in the given value. Throws on missing variables
 * without default so that misconfiguration is reported clearly.
 */
export function resolveEnv(value, env = process.env) {
    if (typeof value === "string") {
        return value.replace(/\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}/g, (_m, name, def) => {
            const v = env[name];
            if (v !== undefined && v !== "")
                return v;
            if (def !== undefined)
                return def;
            throw new Error(`environment variable ${name} is not set`);
        });
    }
    if (Array.isArray(value))
        return value.map((v) => resolveEnv(v, env));
    if (value && typeof value === "object") {
        return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, resolveEnv(v, env)]));
    }
    return value;
}
export function sha256(s) {
    return crypto.createHash("sha256").update(s).digest("hex");
}
export function generateApiKey() {
    return "mcphub_" + crypto.randomBytes(24).toString("base64url");
}
/** Constant-time string comparison. */
export function safeEqual(a, b) {
    const ab = Buffer.from(a);
    const bb = Buffer.from(b);
    return ab.length === bb.length && crypto.timingSafeEqual(ab, bb);
}
export function truncate(text, maxBytes) {
    if (Buffer.byteLength(text) <= maxBytes)
        return text;
    const cut = Buffer.from(text).subarray(0, maxBytes).toString("utf8");
    return `${cut}\n\n…[truncated: response exceeded ${maxBytes} bytes]`;
}
export function errorMessage(err) {
    if (err instanceof Error)
        return err.message;
    return String(err);
}
/** Converts arbitrary text into a valid MCP tool-name fragment. */
export function sanitizeName(s, maxLen = 64) {
    const cleaned = s
        .replace(/[{}]/g, "")
        .replace(/[^A-Za-z0-9_.-]+/g, "_")
        .replace(/_+/g, "_")
        .replace(/^[_.-]+|[_.-]+$/g, "");
    return cleaned.slice(0, maxLen) || "op";
}
export function withTimeout(p, ms, what) {
    let timer;
    return Promise.race([
        p,
        new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error(`${what} timed out after ${ms}ms`)), ms);
        }),
    ]).finally(() => clearTimeout(timer));
}
//# sourceMappingURL=common.js.map