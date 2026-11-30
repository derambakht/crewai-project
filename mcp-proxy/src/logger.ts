import { pino } from "pino";

/**
 * Logs always go to stderr so that stdout stays clean for the stdio MCP transport.
 */
export const logger = pino(
  { level: process.env.HUB_LOG_LEVEL ?? "info", base: { svc: "mcp-hub" } },
  pino.destination(2),
);

export type Logger = typeof logger;
