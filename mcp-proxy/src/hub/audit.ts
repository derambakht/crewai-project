import fs from "node:fs";
import path from "node:path";
import { logger } from "../logger.js";

export interface AuditEntry {
  ts: string;
  consumer: string;
  /** tools/call | resources/read | prompts/get */
  action: string;
  target: string;
  service?: string;
  ok: boolean;
  durationMs: number;
  error?: string;
  args?: unknown;
}

interface ToolStats {
  calls: number;
  errors: number;
  totalMs: number;
}

/** Audit trail of every call through the hub: JSON-lines file + in-memory ring buffer + stats. */
export class AuditLog {
  private recent: AuditEntry[] = [];
  private stats = new Map<string, ToolStats>();
  private stream?: fs.WriteStream;

  constructor(
    file: string,
    private readonly includeArgs: boolean,
    private readonly capacity = 1000,
  ) {
    if (file) {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      this.stream = fs.createWriteStream(file, { flags: "a" });
      this.stream.on("error", (err) => logger.error({ err: err.message }, "audit log write failed"));
    }
  }

  record(entry: Omit<AuditEntry, "ts" | "args"> & { args?: unknown }): void {
    const e: AuditEntry = { ts: new Date().toISOString(), ...entry };
    if (!this.includeArgs) delete e.args;
    this.recent.push(e);
    if (this.recent.length > this.capacity) this.recent.splice(0, this.recent.length - this.capacity);
    const key = `${e.action} ${e.target}`;
    const s = this.stats.get(key) ?? { calls: 0, errors: 0, totalMs: 0 };
    s.calls++;
    if (!e.ok) s.errors++;
    s.totalMs += e.durationMs;
    this.stats.set(key, s);
    this.stream?.write(JSON.stringify(e) + "\n");
  }

  list(opts: { limit?: number; consumer?: string; service?: string } = {}): AuditEntry[] {
    let rows = this.recent;
    if (opts.consumer) rows = rows.filter((r) => r.consumer === opts.consumer);
    if (opts.service) rows = rows.filter((r) => r.service === opts.service);
    return rows.slice(-(opts.limit ?? 100)).reverse();
  }

  summary() {
    return [...this.stats.entries()]
      .map(([key, s]) => ({
        key,
        calls: s.calls,
        errors: s.errors,
        avgMs: Math.round(s.totalMs / s.calls),
      }))
      .sort((a, b) => b.calls - a.calls);
  }

  close(): void {
    this.stream?.end();
  }
}

/** Fixed-window per-consumer rate limiter. */
export class RateLimiter {
  private windows = new Map<string, { start: number; count: number }>();

  /** Returns true when the call is allowed. */
  take(key: string, perMinute: number | undefined): boolean {
    if (!perMinute) return true;
    const now = Date.now();
    const w = this.windows.get(key);
    if (!w || now - w.start >= 60_000) {
      this.windows.set(key, { start: now, count: 1 });
      return true;
    }
    if (w.count >= perMinute) return false;
    w.count++;
    return true;
  }
}
