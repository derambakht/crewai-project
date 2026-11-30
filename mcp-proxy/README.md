# MCP Hub — هاب مرکزی MCP سازمان

یک **MCP Server مرکزی** که هر سرویس سازمان را از طریق **یک endpoint واحد، امن و قابل‌مدیریت** در اختیار سیستم‌های هوش مصنوعی (Claude، ChatGPT، Cursor، Agentها و …) قرار می‌دهد:

1. **APIهای REST داخلی** → ثبت با OpenAPI/Swagger (ابزارها خودکار ساخته می‌شوند) یا تعریف دستی endpointها → به‌صورت **Tool** در MCP عرضه می‌شوند.
2. **پروژه‌هایی که خودشان MCP Server دارند** (stdio / Streamable HTTP / SSE) → هاب به آن‌ها وصل می‌شود و Tools، Resources و Promptsشان را با **namespace** دوباره عرضه می‌کند.
3. **مصرف‌کننده‌ها (Consumers)** → هر سیستم AI کلید API خودش را می‌گیرد و فقط سرویس‌ها و ابزارهای مجاز را می‌بیند. همه‌ی فراخوانی‌ها **audit** می‌شوند.

```
           ┌──────────── AI systems (Claude, Agents, Copilot, …) ────────────┐
           │  Authorization: Bearer <consumer-key>                            │
           └──────────────────────────────┬───────────────────────────────────┘
                                          │  MCP (Streamable HTTP)  /mcp
                              ┌───────────▼───────────┐
                              │        MCP Hub        │  ← Admin UI / API  /admin
                              │ auth · policy · audit │
                              │ rate-limit · catalog  │
                              └──┬─────────┬───────┬──┘
              REST + OpenAPI     │         │       │   MCP client
        ┌────────────────────────┘         │       └──────────────────────┐
        ▼                                  ▼                              ▼
  HR API (OpenAPI)              CRM API (manual ops)          Wiki MCP / Files MCP (stdio/http)
  hr__get_employee              crm__get_customer             wiki__search, files__read_file
```

---

## امکانات

| قابلیت | توضیح |
|---|---|
| تبدیل REST به MCP | از OpenAPI 3.x و Swagger 2.0 (URL، فایل یا inline، JSON/YAML)؛ پارامترهای path/query/header و body؛ `$ref`ها resolve می‌شوند |
| تعریف دستی operation | برای APIهایی که spec ندارند؛ قابل ترکیب با OpenAPI و override کردن آن |
| Proxy کردن MCP Serverها | stdio، Streamable HTTP و SSE؛ tools + resources + resource templates + prompts؛ اتصال مجدد خودکار با backoff |
| Namespace | همه‌ی ابزارها به شکل `<service>__<tool>` نام‌گذاری می‌شوند تا تداخلی پیش نیاید |
| احراز هویت به سمت upstream | `bearer`، `basic`، `apiKey` (header/query)، `oauth2_client_credentials` (با cache توکن) |
| مدیریت secret | مقادیر به‌صورت `${ENV_VAR}` یا `${ENV_VAR:-default}` نوشته می‌شوند و secret داخل registry ذخیره نمی‌شود |
| کنترل دسترسی | برای هر consumer: سرویس‌های مجاز (glob)، ابزارهای ممنوع (glob)، حالت فقط‌خواندنی، rate limit |
| حالت Discovery | برای catalogهای بزرگ: به‌جای صدها ابزار، فقط `hub__search_tools`، `hub__describe_tool`، `hub__call_tool` و `hub__list_services` |
| تغییرات زنده | با ثبت، حذف یا غیرفعال کردن سرویس، به کلاینت‌های متصل `list_changed` ارسال می‌شود |
| فیلتر ابزار | `tools.include` / `tools.exclude` برای هر سرویس (مثلاً حذف `*delete*`) |
| Audit | فایل JSON-lines و API و پنل وب؛ ثبت آرگومان‌ها اختیاری است (به‌خاطر PII) |
| پنل مدیریت وب | `/admin`: ثبت سرویس، تست ابزار، صدور/چرخش کلید، مشاهده‌ی audit |
| دو حالت اجرا | HTTP (برای سازمان) و stdio (برای استفاده‌ی محلی، مثل Claude Desktop) |

---

## شروع سریع

پیش‌نیاز: Node.js 20 یا بالاتر.

```bash
npm install
cp .env.example .env          # HUB_ADMIN_TOKEN را تنظیم کنید
npm run build
npm start                     # http://localhost:3000/mcp  و  http://localhost:3000/admin
```

حالت توسعه: `npm run dev`. تست‌ها: `npm test`.

> برنامه فایل `.env` را خودکار نمی‌خواند. یا آن را با `node --env-file=.env dist/index.js` اجرا کنید، یا متغیرها را export کنید، یا از Docker Compose استفاده کنید.
> در PowerShell: `$env:HUB_ADMIN_TOKEN="..."; npm start`

### دموی کامل با سرویس‌های نمونه

```bash
# ترمینال 1: یک REST API نمونه (HR) با OpenAPI
npm run example:api                    # http://localhost:4001

# ترمینال 2: هاب با registry نمونه (HR از طریق OpenAPI + یک MCP Server نمونه از طریق stdio)
mkdir -p data && cp examples/registry.example.json data/registry.json
HUB_ADMIN_TOKEN=dev-admin npm run dev
```

بعد `http://localhost:3000/admin` را باز کنید، توکن `dev-admin` را وارد کنید و از تب **Consumers** یک کلید بسازید.

---

## ثبت سرویس‌ها

سرویس‌ها را می‌توانید از پنل وب (تب **Register**، با چند قالب آماده)، از Admin API یا با ویرایش `data/registry.json` (قبل از اجرای هاب) ثبت کنید.
فیلد `name` همان namespace است: حروف کوچک، عدد و `-`. نام `hub` رزرو شده است.

### 1) REST API با OpenAPI

```bash
curl -X POST http://localhost:3000/admin/api/services \
  -H "Authorization: Bearer $HUB_ADMIN_TOKEN" -H "Content-Type: application/json" -d '{
  "name": "hr",
  "kind": "rest",
  "title": "HR API",
  "description": "Employees, leave balances and org chart",
  "owner": "hr-team@example.org",
  "baseUrl": "https://hr.internal.example.org/api",
  "auth": { "type": "bearer", "token": "${HR_API_TOKEN}" },
  "openapi": { "url": "https://hr.internal.example.org/api/openapi.json", "includeTags": ["public"] },
  "tools": { "exclude": ["*delete*"] }
}'
```

- `openapi.url` می‌تواند URL یا مسیر فایل باشد. `openapi.spec` هم spec را inline (به‌صورت object یا رشته‌ی JSON/YAML) می‌گیرد.
- `useAuthForSpec: true` یعنی برای دانلود spec هم احراز هویت انجام شود.
- نام ابزار از `operationId` گرفته می‌شود. اگر نباشد، از `method_path` ساخته می‌شود.
- body درخواست به‌صورت آرگومان `body` به مدل داده می‌شود.
- متدهای GET/HEAD با `readOnlyHint` و DELETE با `destructiveHint` علامت می‌خورند.
- **افزونه‌های اختیاری در spec:** `x-mcp-name` (نام دلخواه ابزار)، `x-mcp-hidden: true` (عرضه نشود)، `x-mcp-read-only` و `x-mcp-destructive`.
- اگر API موقع ثبت در دسترس نباشد، سرویس ثبت می‌شود و هاب به‌طور خودکار (با backoff) دوباره تلاش می‌کند.

### 2) REST API با تعریف دستی operationها

```json
{
  "name": "crm",
  "kind": "rest",
  "baseUrl": "https://crm.internal.example.org",
  "auth": { "type": "apiKey", "in": "header", "name": "X-Api-Key", "value": "${CRM_API_KEY}" },
  "operations": [
    {
      "name": "get_customer",
      "description": "Get a customer by id",
      "method": "GET",
      "path": "/customers/{id}",
      "parameters": [{ "name": "id", "in": "path", "required": true, "schema": { "type": "string" } }]
    },
    {
      "name": "create_ticket",
      "description": "Open a support ticket for a customer",
      "method": "POST",
      "path": "/tickets",
      "body": { "required": true, "schema": { "type": "object", "required": ["customerId", "subject"],
        "properties": { "customerId": { "type": "string" }, "subject": { "type": "string" } } } }
    }
  ]
}
```

### 3) پروژه‌ای که خودش MCP Server دارد

```jsonc
// Streamable HTTP (recommended)
{ "name": "wiki", "kind": "mcp",
  "transport": { "type": "streamable-http", "url": "https://wiki-mcp.internal/mcp" },
  "auth": { "type": "bearer", "token": "${WIKI_MCP_TOKEN}" } }

// SSE (legacy servers)
{ "name": "legacy", "kind": "mcp", "transport": { "type": "sse", "url": "http://legacy:8080/sse" } }

// stdio: the hub starts the process itself
{ "name": "files", "kind": "mcp",
  "transport": { "type": "stdio", "command": "npx",
                 "args": ["-y", "@modelcontextprotocol/server-filesystem", "/srv/shared"],
                 "env": { "SOME_TOKEN": "${FILES_TOKEN}" } },
  "tools": { "include": ["read_*", "list_*", "search_*"] },
  "exposeResources": true, "exposePrompts": true }
```

Resourceهای upstream با URI به شکل `hub://<service>/<original-uri>` عرضه می‌شوند (مثلاً `hub://docs/docs://handbook`). Promptها هم مثل ابزارها namespace می‌گیرند.

### انواع `auth`

| type | فیلدها |
|---|---|
| `none` | — |
| `bearer` | `token` |
| `basic` | `username`, `password` |
| `apiKey` | `in` (`header`/`query`), `name`, `value` |
| `oauth2_client_credentials` | `tokenUrl`, `clientId`, `clientSecret`, `scope?`, `audience?` |

فیلدهای دیگر سرویس: `headers` (هدرهای ثابت)، `timeoutMs`، `tags`، `owner`، `enabled`. در REST هم `forwardConsumer` (پیش‌فرض true) هدر `X-MCP-Hub-Consumer` را با شناسه‌ی مصرف‌کننده به API می‌فرستد تا API بتواند لاگ یا مجوز خودش را اعمال کند.

---

## مصرف‌کننده‌ها (Consumers) و کنترل دسترسی

```bash
curl -X POST http://localhost:3000/admin/api/consumers \
  -H "Authorization: Bearer $HUB_ADMIN_TOKEN" -H "Content-Type: application/json" -d '{
  "id": "support-bot",
  "name": "Customer support chatbot",
  "allowedServices": ["crm", "wiki"],
  "deniedTools": ["crm__delete_*"],
  "readOnly": false,
  "toolMode": "direct",
  "rateLimitPerMinute": 120
}'
# → { ..., "apiKey": "mcphub_..." }   این کلید فقط یک بار نمایش داده می‌شود
```

- فقط hash کلید (sha256) ذخیره می‌شود. کلید را می‌توانید با `POST /admin/api/consumers/:id/rotate-key` عوض کنید.
- با تغییر مجوزها یا حذف consumer، sessionهای فعالش بسته می‌شوند تا مجوزهای جدید فوراً اعمال شوند.
- توکن ادمین هم روی `/mcp` دسترسی کامل دارد (برای تست).

### حالت‌های عرضه‌ی ابزار (`toolMode`)

| حالت | رفتار |
|---|---|
| `direct` (پیش‌فرض) | همه‌ی ابزارهای مجاز مستقیماً در `tools/list` می‌آیند |
| `discovery` | فقط ۴ ابزار متا: `hub__list_services`، `hub__search_tools`، `hub__describe_tool`، `hub__call_tool`. مناسب وقتی صدها ابزار دارید و نمی‌خواهید context مدل پر شود |
| `both` | هر دو |

پیش‌فرض کل هاب با `HUB_TOOL_MODE` تعیین می‌شود و برای هر consumer قابل override است.

---

## اتصال سیستم‌های AI به هاب

Endpoint: `https://mcp-hub.example.org/mcp` (Streamable HTTP) با هدر `Authorization: Bearer <consumer-key>` (یا `X-API-Key`).

**Claude Code**
```bash
claude mcp add --transport http org-hub https://mcp-hub.example.org/mcp \
  --header "Authorization: Bearer mcphub_xxx"
```

**کلاینت‌هایی که اتصال HTTP را از فایل config می‌خوانند** (مثل `.mcp.json` در Claude Code یا Cursor):
```json
{
  "mcpServers": {
    "org-hub": {
      "type": "http",
      "url": "https://mcp-hub.example.org/mcp",
      "headers": { "Authorization": "Bearer mcphub_xxx" }
    }
  }
}
```

**کلاینتی که فقط stdio پشتیبانی می‌کند (مثل Claude Desktop)** — هاب را محلی در حالت stdio اجرا کنید (همان registry را می‌خواند):
```json
{
  "mcpServers": {
    "org-hub": {
      "command": "node",
      "args": ["/opt/mcp-hub/dist/index.js", "--stdio"],
      "env": { "HUB_DATA_DIR": "/opt/mcp-hub/data", "HUB_STDIO_CONSUMER": "support-bot" }
    }
  }
}
```

**کد (TypeScript SDK)**
```ts
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

const client = new Client({ name: "my-agent", version: "1.0.0" });
await client.connect(new StreamableHTTPClientTransport(new URL("https://mcp-hub.example.org/mcp"), {
  requestInit: { headers: { Authorization: "Bearer mcphub_xxx" } },
}));
const { tools } = await client.listTools();
const r = await client.callTool({ name: "hr__get_employee", arguments: { id: 1 } });
```

---

## Admin API

همه‌ی مسیرها زیر `/admin/api` هستند و هدر `Authorization: Bearer <HUB_ADMIN_TOKEN>` لازم دارند.

| Method | Path | کار |
|---|---|---|
| GET | `/services` | لیست سرویس‌ها و وضعیت (ready/error/…) |
| GET | `/services/:name` | جزئیات، ابزارها و config (secretهای literal ماسک می‌شوند) |
| POST | `/services` | ثبت سرویس (`?overwrite=true` برای جایگزینی) |
| PUT | `/services/:name` | ثبت یا به‌روزرسانی |
| POST | `/services/:name/enable` \| `/disable` | فعال/غیرفعال کردن |
| POST | `/services/:name/refresh` | بارگذاری مجدد spec یا لیست ابزارهای upstream |
| DELETE | `/services/:name` | حذف |
| GET | `/tools?service=` | catalog ابزارها |
| POST | `/tools/:name/call` | تست یک ابزار: `{ "arguments": {...} }` |
| GET/POST | `/consumers` | لیست / ساخت (کلید را برمی‌گرداند) |
| PUT/DELETE | `/consumers/:id` | ویرایش مجوزها / حذف |
| POST | `/consumers/:id/rotate-key` | صدور کلید جدید |
| GET | `/audit?limit=&consumer=&service=` | آخرین فراخوانی‌ها |
| GET | `/stats` | sessionها و آمار فراخوانی هر ابزار |

`GET /health` بدون احراز هویت در دسترس است (برای load balancer و Kubernetes).

---

## پیکربندی (متغیرهای محیطی)

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `HUB_PORT` / `HUB_HOST` | `3000` / `0.0.0.0` | |
| `HUB_ADMIN_TOKEN` | — | **الزامی** برای Admin API و پنل |
| `HUB_DATA_DIR` | `./data` | محل `registry.json` و `audit.log` |
| `HUB_REGISTRY_FILE` / `HUB_AUDIT_FILE` | داخل data dir | `HUB_AUDIT_FILE=` (خالی) لاگ فایل را خاموش می‌کند |
| `HUB_AUDIT_INCLUDE_ARGS` | `false` | ثبت آرگومان‌ها در audit |
| `HUB_TOOL_MODE` | `direct` | `direct` \| `discovery` \| `both` |
| `HUB_TOOL_SEPARATOR` | `__` | جداکننده‌ی namespace |
| `HUB_ALLOW_STDIO` | `true` | اجازه‌ی ثبت MCP Serverهای stdio (اجرای پروسس روی سرور هاب) |
| `HUB_ALLOW_ANONYMOUS` | `false` | فقط برای توسعه: `/mcp` بدون کلید |
| `HUB_DEFAULT_TIMEOUT_MS` | `30000` | timeout فراخوانی upstream |
| `HUB_MAX_RESPONSE_BYTES` | `200000` | پاسخ‌های بزرگ‌تر کوتاه می‌شوند |
| `HUB_ALLOWED_HOSTS` | — | محافظت در برابر DNS rebinding (مثلاً `mcp-hub.example.org`) |
| `HUB_CORS_ORIGINS` | — | برای کلاینت‌های مرورگری |
| `HUB_STDIO_CONSUMER` | — | در حالت `--stdio`، مجوزهای این consumer اعمال می‌شود |
| `HUB_LOG_LEVEL` | `info` | لاگ‌ها روی stderr و با فرمت JSON (pino) |

---

## استقرار با Docker

```bash
cp .env.example .env    # HUB_ADMIN_TOKEN و secretها را پر کنید
docker compose up -d --build
```

داده‌ها در volume `/data` می‌مانند. برای MCP Serverهای stdio، دستور مربوطه (مثل `npx` یا `python`) باید داخل image وجود داشته باشد. در image پیش‌فرض فقط Node موجود است. برای بقیه یا image را گسترش دهید یا آن سرویس‌ها را جداگانه با HTTP اجرا کنید.

### نکات امنیتی برای production

- هاب را پشت **TLS** (reverse proxy یا ingress) قرار دهید.
- `HUB_ADMIN_TOKEN` قوی بگذارید و `/admin` را فقط در شبکه‌ی داخلی یا از طریق VPN در دسترس بگذارید.
- secretها را فقط با `${ENV}` در registry بنویسید و از secret manager (Vault، Kubernetes Secrets، …) تزریق کنید.
- اگر لازم ندارید، `HUB_ALLOW_STDIO=false` کنید. ثبت stdio یعنی اجرای فرمان روی سرور هاب (فقط ادمین می‌تواند).
- برای ابزارهای خطرناک از `tools.exclude` روی سرویس یا از `deniedTools` و `readOnly` روی consumer استفاده کنید.
- `HUB_ALLOWED_HOSTS` را تنظیم کنید.

### مقیاس‌پذیری

sessionهای MCP در حافظه‌ی هر instance نگه داشته می‌شوند. اگر چند replica اجرا می‌کنید، در load balancer از **sticky session** (بر اساس هدر `Mcp-Session-Id`) استفاده کنید. registry یک فایل JSON است. برای چند replica آن را روی volume مشترک بگذارید یا در گام بعد `RegistryStore` را به دیتابیس منتقل کنید (اینترفیس آن مستقل است).

---

## ساختار پروژه

```
src/
  index.ts                 entry point (HTTP or --stdio)
  hub-app.ts               wiring: registry + catalog + HTTP/stdio
  config.ts                environment config
  registry/types.ts        zod schemas: services, auth, operations, consumers
  registry/store.ts        persistent registry (atomic JSON file)
  providers/
    provider.ts            Provider interface
    openapi.ts             OpenAPI/Swagger → operations → JSON Schema
    rest.ts                REST provider: executes HTTP calls
    mcp-upstream.ts        MCP client to existing servers (stdio/http/sse) with reconnect
    auth.ts                bearer/basic/apiKey/OAuth2 client-credentials
  hub/
    catalog.ts             aggregation + namespacing of all providers
    mcp-server.ts          MCP server per session: filtering, meta tools, audit, rate limit
    policy.ts              consumer permissions
    audit.ts               audit log + rate limiter
  http/
    app.ts                 express app (/mcp, /admin, /health)
    mcp-endpoint.ts        Streamable HTTP session management
    admin.ts               Admin REST API
    auth.ts                consumer/admin authentication
public/admin.html          admin web UI
examples/                  sample REST API, sample MCP server, sample registry
test/                      unit and end-to-end tests (vitest)
```

برای افزودن نوع جدیدی از سرویس (مثلاً GraphQL، gRPC یا دیتابیس)، یک کلاس جدید با پیاده‌سازی اینترفیس `Provider` بسازید و آن را در `Catalog.createProvider` ثبت کنید.
