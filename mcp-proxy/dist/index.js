#!/usr/bin/env node
import { loadConfig } from "./config.js";
import { startHttpHub, startStdioHub } from "./hub-app.js";
import { logger } from "./logger.js";
import { errorMessage } from "./util/common.js";
async function main() {
    const config = loadConfig();
    const stdio = process.argv.includes("--stdio");
    const close = stdio ? await startStdioHub(config) : (await startHttpHub(config)).close;
    let stopping = false;
    const shutdown = async (signal) => {
        if (stopping)
            return;
        stopping = true;
        logger.info({ signal }, "shutting down");
        const force = setTimeout(() => process.exit(1), 10_000);
        force.unref();
        await close().catch((e) => logger.error({ err: errorMessage(e) }, "error during shutdown"));
        process.exit(0);
    };
    process.on("SIGINT", () => void shutdown("SIGINT"));
    process.on("SIGTERM", () => void shutdown("SIGTERM"));
    if (stdio)
        process.stdin.on("close", () => void shutdown("stdin closed"));
}
main().catch((err) => {
    logger.fatal({ err: errorMessage(err) }, "failed to start MCP hub");
    process.exit(1);
});
//# sourceMappingURL=index.js.map