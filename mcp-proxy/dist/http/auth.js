import { FULL_ACCESS, principalFromConsumer } from "../hub/policy.js";
import { safeEqual, sha256 } from "../util/common.js";
/** Extracts a credential from `Authorization: Bearer …` or `X-API-Key`. */
export function extractKey(req) {
    const auth = req.header("authorization");
    if (auth?.toLowerCase().startsWith("bearer "))
        return auth.slice(7).trim();
    return req.header("x-api-key")?.trim() || undefined;
}
/**
 * Resolves the caller of the MCP endpoint. Consumers authenticate with their API key;
 * the admin token gets full access; anonymous access only if explicitly enabled.
 */
export function authenticateConsumer(req, config, store) {
    const key = extractKey(req);
    if (key) {
        if (config.adminToken && safeEqual(key, config.adminToken))
            return FULL_ACCESS("admin");
        const consumer = store.findConsumerByKeyHash(sha256(key));
        if (consumer?.enabled)
            return principalFromConsumer(consumer);
        return undefined;
    }
    return config.allowAnonymous ? FULL_ACCESS("anonymous") : undefined;
}
export function requireAdmin(config) {
    return (req, res, next) => {
        if (!config.adminToken) {
            res.status(503).json({ error: "admin API disabled: set HUB_ADMIN_TOKEN" });
            return;
        }
        const key = extractKey(req);
        if (!key || !safeEqual(key, config.adminToken)) {
            res.status(401).json({ error: "invalid admin token" });
            return;
        }
        next();
    };
}
//# sourceMappingURL=auth.js.map