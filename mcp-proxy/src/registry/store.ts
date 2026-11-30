import fs from "node:fs/promises";
import path from "node:path";
import { EventEmitter } from "node:events";
import {
  ConsumerConfig,
  ConsumerSchema,
  RegistryFileSchema,
  ServiceConfig,
  ServiceSchema,
} from "./types.js";
import { logger } from "../logger.js";
import { errorMessage } from "../util/common.js";

export interface RegistryEvents {
  "service:upserted": [ServiceConfig];
  "service:removed": [string];
  "consumers:changed": [string];
}

/**
 * Persistent registry of services and consumers, backed by a JSON file.
 * Writes are atomic (temp file + rename) and serialized.
 */
export class RegistryStore extends EventEmitter<RegistryEvents> {
  private services = new Map<string, ServiceConfig>();
  private consumers = new Map<string, ConsumerConfig>();
  private writeChain: Promise<void> = Promise.resolve();
  /** Services in the file that failed validation; kept so they are not lost on save. */
  private invalidRaw: unknown[] = [];

  constructor(private readonly file: string) {
    super();
  }

  async load(): Promise<void> {
    let raw: string;
    try {
      raw = await fs.readFile(this.file, "utf8");
    } catch (err: any) {
      if (err?.code === "ENOENT") {
        logger.info({ file: this.file }, "registry file not found, starting empty");
        await this.save();
        return;
      }
      throw err;
    }
    const parsed = RegistryFileSchema.parse(JSON.parse(raw));
    for (const s of parsed.services) {
      const r = ServiceSchema.safeParse(s);
      if (r.success) {
        this.services.set(r.data.name, r.data);
      } else {
        this.invalidRaw.push(s);
        logger.error(
          { service: (s as any)?.name, issues: r.error.issues },
          "invalid service in registry file (ignored)",
        );
      }
    }
    for (const c of parsed.consumers) this.consumers.set(c.id, c);
    logger.info(
      { services: this.services.size, consumers: this.consumers.size },
      "registry loaded",
    );
  }

  listServices(): ServiceConfig[] {
    return [...this.services.values()];
  }

  getService(name: string): ServiceConfig | undefined {
    return this.services.get(name);
  }

  /** Validates and stores a service definition. Returns the normalized config. */
  async upsertService(input: unknown): Promise<ServiceConfig> {
    const svc = ServiceSchema.parse(input);
    this.services.set(svc.name, svc);
    await this.save();
    this.emit("service:upserted", svc);
    return svc;
  }

  async removeService(name: string): Promise<boolean> {
    if (!this.services.delete(name)) return false;
    await this.save();
    this.emit("service:removed", name);
    return true;
  }

  listConsumers(): ConsumerConfig[] {
    return [...this.consumers.values()];
  }

  getConsumer(id: string): ConsumerConfig | undefined {
    return this.consumers.get(id);
  }

  findConsumerByKeyHash(hash: string): ConsumerConfig | undefined {
    for (const c of this.consumers.values()) if (c.keyHash === hash) return c;
    return undefined;
  }

  async upsertConsumer(input: ConsumerConfig): Promise<ConsumerConfig> {
    const c = ConsumerSchema.parse(input);
    this.consumers.set(c.id, c);
    await this.save();
    this.emit("consumers:changed", c.id);
    return c;
  }

  async removeConsumer(id: string): Promise<boolean> {
    if (!this.consumers.delete(id)) return false;
    await this.save();
    this.emit("consumers:changed", id);
    return true;
  }

  private save(): Promise<void> {
    const snapshot = {
      version: 1,
      services: [...this.services.values(), ...this.invalidRaw],
      consumers: [...this.consumers.values()],
    };
    this.writeChain = this.writeChain
      .catch(() => undefined)
      .then(async () => {
        await fs.mkdir(path.dirname(this.file), { recursive: true });
        const tmp = `${this.file}.${process.pid}.tmp`;
        await fs.writeFile(tmp, JSON.stringify(snapshot, null, 2), "utf8");
        await fs.rename(tmp, this.file);
      })
      .catch((err) => {
        logger.error({ err: errorMessage(err) }, "failed to persist registry");
        throw err;
      });
    return this.writeChain;
  }
}
