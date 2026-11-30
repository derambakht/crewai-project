import type { Request, Response, NextFunction } from "express";
import type { HubConfig } from "../config.js";
import type { RegistryStore } from "../registry/store.js";
import { FULL_ACCESS, Principal, principalFromConsumer } from "../hub/policy.js";
import { safeEqual, sha256 } from "../util/common.js";

/** Extracts a credential from `Authorization: Bearer …` or `X-API-Key`. */
export function extractKey(req: Request): string | undefined {
  const auth = req.header("authorization");
  if (auth?.toLowerCase().startsWith("bearer ")) return auth.slice(7).trim();
  return req.header("x-api-key")?.trim() || undefined;
}

/**
 * Resolves the caller of the MCP endpoint. Consumers authenticate with their API key;
 * the admin token gets full access; anonymous access only if explicitly enabled.
 */
export function authenticateConsumer(
  req: Request,
  config: HubConfig,
  store: RegistryStore,
): Principal | undefined {
  const key = extractKey(req);
  if (key) {
    if (config.adminToken && safeEqual(key, config.adminToken)) return FULL_ACCESS("admin");
    const consumer = store.findConsumerByKeyHash(sha256(key));
    if (consumer?.enabled) return principalFromConsumer(consumer);
    return undefined;
  }
  return config.allowAnonymous ? FULL_ACCESS("anonymous") : undefined;
}

export function requireAdmin(config: HubConfig) {
  return (req: Request, res: Response, next: NextFunction) => {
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
