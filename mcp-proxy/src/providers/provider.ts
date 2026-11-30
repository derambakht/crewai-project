import type {
  CallToolResult,
  GetPromptResult,
  Prompt,
  ReadResourceResult,
  Resource,
  ResourceTemplate,
  Tool,
} from "@modelcontextprotocol/sdk/types.js";
import type { ServiceConfig } from "../registry/types.js";

export interface CallContext {
  /** Id of the consumer making the call ("anonymous"/"local" when unauthenticated). */
  consumerId: string;
  signal?: AbortSignal;
}

export type ProviderState = "starting" | "ready" | "error" | "disabled" | "closed";

export interface ProviderStatus {
  state: ProviderState;
  error?: string;
  /** ISO time of the last successful (re)load of the tool list. */
  lastLoadedAt?: string;
  tools: number;
  resources: number;
  prompts: number;
}

/**
 * A provider turns one registered service into MCP primitives.
 * Names returned here are *local* (without namespace); the catalog adds the prefix.
 */
export interface Provider {
  readonly config: ServiceConfig;
  start(): Promise<void>;
  refresh(): Promise<void>;
  close(): Promise<void>;
  status(): ProviderStatus;

  listTools(): Tool[];
  callTool(name: string, args: Record<string, unknown>, ctx: CallContext): Promise<CallToolResult>;

  listResources(): Resource[];
  listResourceTemplates(): ResourceTemplate[];
  readResource(uri: string, ctx: CallContext): Promise<ReadResourceResult>;

  listPrompts(): Prompt[];
  getPrompt(name: string, args: Record<string, string>, ctx: CallContext): Promise<GetPromptResult>;

  /** Set by the catalog; providers call it when their lists change. */
  onChange?: () => void;
}

export function errorResult(message: string): CallToolResult {
  return { isError: true, content: [{ type: "text", text: message }] };
}
