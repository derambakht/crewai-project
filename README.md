# crewai-project

**پلتفرم پشتیبانی هوشمند آموزشگاه (Monorepo)**

این مخزن همه پروژه‌های سیستم را در یک جا نگه می‌دارد: یک چت‌بات چندعاملی با CrewAI که از طریق یک
**MCP hub** مرکزی به سیستم‌های منابع انسانی و مالی سازمان وصل می‌شود. همه پروژه‌ها با هم توسعه داده
می‌شوند، مستندات مشترک دارند و با یک دستور (`docker compose up`) کنار هم اجرا می‌شوند.

```
                 مرورگر ── http://localhost:8010
                                │
                    ┌───────────▼───────────┐
                    │  crewai-core          │  چت‌بات (React) + API و Flow (Python/CrewAI) + RAG
                    └───────────┬───────────┘
                                │ MCP (Streamable HTTP) + Bearer token
                    ┌───────────▼───────────┐
                    │  mcp-proxy (MCP hub)  │  auth · policy · audit · /admin
                    └─────┬───────────┬─────┘
              REST+OpenAPI│           │MCP
               ┌──────────▼──┐   ┌────▼─────────────┐   REST   ┌──────────────────┐
               │  hr-system  │   │ mcp-sample (MCP) ├─────────►│ mcp-sample (API) │
               │  FastAPI    │   │ finance-mcp      │          │ finance-api      │
               └─────────────┘   └──────────────────┘          └──────────────────┘
```

## پروژه‌ها

| پوشه | سرویس در Docker | پورت | فناوری | نقش |
|---|---|---|---|---|
| [`crewai-core/`](crewai-core/README.md) | `crewai` | 8010 | Python، CrewAI، FastAPI، React | چت‌بات پشتیبانی (فنی، حقوقی، مالی، منابع انسانی) و پایگاه دانش RAG |
| [`mcp-proxy/`](mcp-proxy/README.md) | `mcp-hub` | 3000 | Node.js، TypeScript | MCP hub سازمان: یک endpoint واحد برای همه سرویس‌ها |
| [`hr-system/`](hr-system/README.md) | `hr-system` | 8000 | Python، FastAPI، SQLite | API منابع انسانی (کارمندان، دپارتمان‌ها، مرخصی‌ها) |
| [`mcp-sample/`](mcp-sample/README.md) | `finance-api` | 5100 | .NET 10، EF Core، SQLite | API مالی (دانشجویان، اقساط، پرداخت‌ها) |
| [`mcp-sample/`](mcp-sample/README.md) | `finance-mcp` | 5200 | .NET 10، MCP C# SDK | سرور MCP روی API مالی |

## شروع سریع (Docker)

پیش‌نیاز: Docker Desktop (یا Docker Engine با Compose نسخه 2.24 به بالا).

```bash
cp .env.example .env                                            # HUB_ADMIN_TOKEN
cp crewai-core/backend/.env.example crewai-core/backend/.env    # OPENAI_API_KEY و MCP_HUB_TOKEN
docker compose up -d --build
```

| آدرس | چیست |
|---|---|
| http://localhost:8010 | چت‌بات |
| http://localhost:3000/admin | پنل مدیریت MCP hub (با `HUB_ADMIN_TOKEN`) |
| http://localhost:8000/docs | Swagger سیستم منابع انسانی |
| http://localhost:5100/api/students | API مالی |
| http://localhost:5200/mcp | سرور MCP مالی |

جزئیات، volumeها، توکن‌ها و رفع اشکال: [`docs/docker.md`](docs/docker.md).

## مستندات

| سند | موضوع |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | اجزای سیستم، مسیر یک درخواست، نام سرویس‌ها و ابزارها در hub |
| [`docs/docker.md`](docs/docker.md) | اجرای همه سرویس‌ها با Docker Compose |
| [`docs/development.md`](docs/development.md) | توسعه محلی بدون Docker، ساختار monorepo و قراردادها |
| [`docs/guardrails.md`](docs/guardrails.md) | ده گاردریل امنیتی چت‌بات با Guardrails AI (OWASP Top 10 for LLM، مجوز ابزار با RSA-2048) |
| [`docs/guardrails-visual.html`](docs/guardrails-visual.html) | راهنمای تصویری و تعاملی گاردریل‌ها: انیمیشن مسیر پیام در ۹ سناریو (در مرورگر باز کنید) |
| [`docs/guardrails-implementation.md`](docs/guardrails-implementation.md) | راهنمای پیاده‌سازی گاردریل‌ها: هر ویژگی در کدام فایل و تابع، به کدام بخش وصل شده، تنظیمات و تست‌ها |
| [`docker/server/README.md`](docker/server/README.md) | استقرار روی سرور اوبونتو با دامنه و HTTPS (Caddy، Basic Auth، Langfuse) با یک دستور |
| [`docs/langfuse.md`](docs/langfuse.md) | مانیتورینگ با Langfuse: trace هر پیام (Flow، عامل‌ها، فراخوانی مدل، ابزار، RAG، گاردریل)، راه‌اندازی Cloud یا Self-hosted، سناریوهای تست |
| [`docs/langsmith.md`](docs/langsmith.md) | مانیتورینگ با LangSmith کنار Langfuse (یا به‌تنهایی): همان traceها از راه OpenTelemetry، ماسک PII، اسکریپت بررسی اتصال |
| [`crewai-core/docs/rag-design.md`](crewai-core/docs/rag-design.md) | طراحی پایگاه دانش فارسی (RAG) |
| [`crewai-core/docs/rag-upload-design.md`](crewai-core/docs/rag-upload-design.md) | طراحی بارگذاری اسناد |

مستندات مخصوص هر پروژه در `README.md` همان پوشه است. موضوع‌هایی که به بیش از یک پروژه مربوط‌اند
(معماری، اجرا، قراردادها) در `docs/` نوشته می‌شوند.

## ساختار مخزن

```
.
├── README.md               همین فایل
├── docs/                   مستندات مشترک
├── docker-compose.yml      اجرای همه سرویس‌ها
├── .env.example            تنظیمات docker-compose (توکن ادمین hub)
├── docker/
│   └── mcp-hub/registry.json   registry اولیه hub در Docker (آدرس سرویس‌ها با نام کانتینر)
├── crewai-core/            Dockerfile ← frontend + backend در یک image
├── mcp-proxy/              Dockerfile
├── hr-system/              Dockerfile
└── mcp-sample/             Dockerfile ← دو target: api و mcp
```

## نکته امنیتی

چت‌بات یک لایه گاردریل کامل دارد (تزریق پرامپت مستقیم و غیرمستقیم، جیلبریک، توهم، اطلاعات حساس، محتوای
مضر، خروج از حوزه، اختیارات بیش از حد با مجوز امضاشده RSA-2048، مدیریت خروجی و سقف مصرف): [`docs/guardrails.md`](docs/guardrails.md).

این سیستم آموزشی است. API منابع انسانی و مالی احراز هویت ندارند و اطلاعات شخصی (از جمله حقوق
کارمندان و وضعیت مالی دانشجویان) را برمی‌گردانند. به همین دلیل در `docker-compose.yml` همه پورت‌ها
فقط روی `127.0.0.1` باز می‌شوند. قبل از قرار دادن روی شبکه، نکات امنیتی README هر پروژه را ببینید.
