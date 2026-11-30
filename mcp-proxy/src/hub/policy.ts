import type { Tool } from "@modelcontextprotocol/sdk/types.js";
import type { ToolExposureMode } from "../config.js";
import type { ConsumerConfig } from "../registry/types.js";
import { matchesAny } from "../util/common.js";

/** The authenticated caller of the hub's MCP endpoint. */
export interface Principal {
  id: string;
  name: string;
  allowedServices: string[];
  deniedTools: string[];
  readOnly: boolean;
  toolMode?: ToolExposureMode;
  rateLimitPerMinute?: number;
}

export const FULL_ACCESS = (id: string): Principal => ({
  id,
  name: id,
  allowedServices: ["*"],
  deniedTools: [],
  readOnly: false,
});

export function principalFromConsumer(c: ConsumerConfig): Principal {
  return {
    id: c.id,
    name: c.name,
    allowedServices: c.allowedServices,
    deniedTools: c.deniedTools,
    readOnly: c.readOnly,
    toolMode: c.toolMode,
    rateLimitPerMinute: c.rateLimitPerMinute,
  };
}

export function canSeeService(p: Principal, service: string): boolean {
  return matchesAny(p.allowedServices, service);
}

export function canUseTool(p: Principal, service: string, qualifiedName: string, tool: Tool): boolean {
  if (!canSeeService(p, service)) return false;
  if (matchesAny(p.deniedTools, qualifiedName)) return false;
  if (p.readOnly && tool.annotations?.readOnlyHint !== true) return false;
  return true;
}
