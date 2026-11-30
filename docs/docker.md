# اجرا با Docker Compose

فایل `docker-compose.yml` در ریشه مخزن همه سرویس‌ها را می‌سازد و کنار هم اجرا می‌کند. هر پروژه
`Dockerfile` خودش را دارد، پس می‌توان هر کدام را جداگانه هم ساخت.

## راه‌اندازی

```bash
cp .env.example .env
cp crewai-core/backend/.env.example crewai-core/backend/.env
```

| فایل | چه چیزی را پر کنید |
|---|---|
| `.env` (ریشه) | `HUB_ADMIN_TOKEN`: توکن پنل مدیریت hub (اجباری؛ بدون آن compose اجرا نمی‌شود) |
| `crewai-core/backend/.env` | `OPENAI_API_KEY`، `MCP_HUB_TOKEN` (کلید consumer `crewai` در hub)، `MODEL` |

```bash
docker compose up -d --build     # ساخت و اجرای همه سرویس‌ها
docker compose ps                # وضعیت و health
docker compose logs -f crewai    # لاگ یک سرویس
docker compose down              # توقف (داده‌ها در volumeها می‌مانند)
docker compose down -v           # توقف و پاک کردن همه داده‌ها
```

اولین ساخت چند دقیقه طول می‌کشد (وابستگی‌های Python برای RAG و OCR سنگین‌اند). در اولین اجرای
`crewai`، اسناد پایگاه دانش ایندکس می‌شوند (به `OPENAI_API_KEY` برای embedding نیاز دارد) و مدل
reranker دانلود می‌شود. هر دو در volume `crewai-rag` می‌مانند.

## ترتیب اجرا

```
hr-system (healthy) ─┐
finance-api ─► finance-mcp ─┴─► mcp-hub (healthy) ─► crewai
```

`depends_on` این ترتیب را رعایت می‌کند. اگر سرویسی بعداً بالا بیاید، hub خودش با backoff دوباره وصل می‌شود.

## تنظیمات هر سرویس در Docker

compose آدرس‌هایی را که در محیط محلی `localhost` هستند با نام سرویس‌ها جایگزین می‌کند:

| سرویس | تنظیم | مقدار در Docker |
|---|---|---|
| `crewai` | `MCP_HUB_URL` | `http://mcp-hub:3000/mcp` |
| `crewai` | `FINANCE_MCP_URL` | `http://finance-mcp:5200/mcp` (فقط وقتی `FINANCE_MCP_SERVICE` خالی است) |
| `crewai` | `API_HOST` | `0.0.0.0` |
| `finance-mcp` | `FinanceApi__BaseUrl` | `http://finance-api:5100/` |
| `finance-api` | `ConnectionStrings__Finance` | `Data Source=/data/academy.db` |
| `hr-system` | `HR_DATABASE_URL` | `sqlite:////data/hr.db` |
| `mcp-hub` | registry | `docker/mcp-hub/registry.json` (فقط در اولین اجرا) |

بقیه تنظیمات `crewai` از `crewai-core/backend/.env` خوانده می‌شود (`env_file`). این فایل وارد image نمی‌شود.

## داده‌ها (volumeها)

| volume | سرویس | محتوا |
|---|---|---|
| `hr-data` | `hr-system` | `hr.db` |
| `finance-data` | `finance-api` | `academy.db` |
| `hub-data` | `mcp-hub` | `registry.json` (سرویس‌ها و consumerها)، `audit.log` |
| `crewai-data` | `crewai` | گفتگوها و trace اجراها |
| `crewai-rag` | `crewai` | دیتابیس برداری Qdrant (محلی) و مدل‌های دانلودشده |
| `crewai-storage` | `crewai` | حافظه CrewAI |
| `crewai-uploads` | `crewai` | اسناد بارگذاری‌شده از UI |

داده‌های Docker از داده‌های توسعه محلی جدا هستند. مثلاً `hr-system/hr.db` و `mcp-proxy/data` در Docker استفاده نمی‌شوند.

برای برگرداندن یک سرویس به داده‌های نمونه، volume آن را پاک کنید:

```bash
docker compose rm -sf hr-system && docker volume rm crewai-project_hr-data && docker compose up -d hr-system
```

## توکن‌های MCP hub

- `seed` اولیه registry یک consumer به نام `crewai` دارد. اگر `MCP_HUB_TOKEN` شما در
  `crewai-core/backend/.env` همان کلیدی است که در توسعه محلی ساخته‌اید، بدون تغییر کار می‌کند.
- اگر کلید ندارید: http://localhost:3000/admin ← توکن `HUB_ADMIN_TOKEN` ← تب **Consumers** ← consumer
  `crewai` ← **rotate key**. کلید جدید را در `MCP_HUB_TOKEN` بگذارید و `docker compose up -d crewai` بزنید.
- تغییرات پنل در volume `hub-data` ذخیره می‌شود. `docker/mcp-hub/registry.json` فقط وقتی دوباره کپی
  می‌شود که volume خالی باشد. پس اگر آن فایل را تغییر دادید: `docker compose down` و
  `docker volume rm crewai-project_hub-data`.

## ترکیب Docker با توسعه محلی

سرویس‌ها روی همان پورت‌های توسعه محلی منتشر می‌شوند، پس می‌توانید بخشی را در Docker و بخشی را محلی اجرا کنید:

```bash
# همه چیز در Docker به‌جز چت‌بات
docker compose up -d hr-system finance-api finance-mcp mcp-hub
# فرانت‌اند با hot reload، backend در Docker (Vite درخواست‌های /api را به 127.0.0.1:8010 می‌فرستد)
docker compose up -d && cd crewai-core/frontend && npm run dev
```

> یک سرویس را هم‌زمان در Docker و محلی اجرا نکنید؛ پورت‌ها تداخل دارند.

## ساخت جداگانه هر image

```bash
docker build -t crewai-project/hr-system   hr-system
docker build -t crewai-project/mcp-hub     mcp-proxy
docker build -t crewai-project/crewai      crewai-core
docker build -t crewai-project/finance-api --target api mcp-sample
docker build -t crewai-project/finance-mcp --target mcp mcp-sample
```

## رفع اشکال

| مشکل | راه‌حل |
|---|---|
| `set HUB_ADMIN_TOKEN in .env` | `.env` را از `.env.example` بسازید |
| چت مالی یا منابع انسانی: «سیستم متصل نیست» / 401 | `MCP_HUB_TOKEN` با consumer `crewai` نمی‌خواند؛ بخش «توکن‌های MCP hub» |
| سرویس در hub با وضعیت `error` | `docker compose logs mcp-hub`؛ از پنل `/admin` دکمه refresh سرویس |
| `POST /api/rag/ingest` خطای 403 می‌دهد | در Docker درخواست از localhost کانتینر نیست؛ `RAG_ADMIN_TOKEN` را در `backend/.env` بگذارید و هدر `X-RAG-Admin-Token` بفرستید |
| `port is already allocated` | همان سرویس محلی در حال اجراست؛ آن را ببندید |
