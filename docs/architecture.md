# معماری

## اجزا

| جزء | پروژه | وظیفه | وابسته به |
|---|---|---|---|
| چت‌بات | `crewai-core` | دریافت پیام، تشخیص نوع (فنی / شکایت / مالی / منابع انسانی) و اجرای crew مناسب؛ نمایش زنده مراحل در UI | OpenAI API، `mcp-hub` |
| MCP hub | `mcp-proxy` | یک endpoint MCP برای همه سرویس‌ها؛ احراز هویت consumerها، محدودیت دسترسی، audit | `hr-system`، `finance-mcp` |
| سیستم منابع انسانی | `hr-system` | REST API با OpenAPI؛ hub از روی spec آن ابزار MCP می‌سازد | — |
| سرور MCP مالی | `mcp-sample/src/Academy.Finance.Mcp` | ابزارهای MCP وضعیت مالی، پرداخت‌ها و اقساط | `finance-api` |
| API مالی | `mcp-sample/src/Academy.Finance.Api` | REST API و دیتابیس SQLite مالی | — |

## مسیر یک درخواست

نمونه: «اقساط من چقدر مانده؟» با شماره دانشجویی ۳

1. مرورگر پیام را به `POST /api/chat` در `crewai` می‌فرستد و رویدادها را از `/api/runs/{id}/stream` (SSE) می‌خواند.
2. `IntakeCrew` نوع پیام را `finance` تشخیص می‌دهد و Flow شماره دانشجویی را اعتبارسنجی می‌کند.
3. `finance_analyst` با MCP به `http://mcp-hub:3000/mcp` وصل می‌شود (هدر `Authorization: Bearer <MCP_HUB_TOKEN>`).
4. hub کلید را با consumer `crewai` تطبیق می‌دهد، ابزار `local-mcp-5200__get_student_installments` را
   به `finance-mcp` می‌فرستد و فراخوانی را audit می‌کند.
5. `finance-mcp` از `finance-api` (`GET /api/students/3/installments`) داده را می‌گیرد.
6. `finance_advisor` پاسخ نهایی را می‌نویسد و UI جدول اقساط را نمایش می‌دهد.

مسیر منابع انسانی هم همین‌طور است، با این تفاوت که hub مستقیماً REST API `hr-system` را صدا می‌زند
(ابزارهای `hr-system__*` از روی `openapi.json` ساخته شده‌اند).

## نام سرویس‌ها و ابزارها در hub

ابزارها در hub به شکل `<service>__<tool>` نام‌گذاری می‌شوند. چت‌بات با این متغیرها (در `crewai-core/backend/.env`)
سرویس‌ها را پیدا می‌کند:

| متغیر | مقدار | ابزارهای مجاز برای agent |
|---|---|---|
| `FINANCE_MCP_SERVICE` | `local-mcp-5200` | `FINANCE_TOOLS` در `crewai-core/backend/support_system/crews/finance_crew/mcp_config.py` |
| `HR_MCP_SERVICE` | `hr-system` | `HR_TOOLS` (فقط خواندنی) در `crewai-core/backend/support_system/crews/hr_crew/mcp_config.py` |

اگر نام سرویسی را در registry hub عوض کنید، این متغیرها را هم عوض کنید.

## پیکربندی hub در دو محیط

| محیط | فایل registry | آدرس سرویس‌ها |
|---|---|---|
| توسعه محلی | `mcp-proxy/data/registry.json` (در git نیست) | `127.0.0.1:8000`، `localhost:5200` |
| Docker | `docker/mcp-hub/registry.json` ← در اولین اجرا به volume `hub-data` کپی می‌شود | `hr-system:8000`، `finance-mcp:5200` |

اعتبارسنجی registry، آدرس‌ها را URL کامل می‌خواهد. به همین دلیل نمی‌شود از یک فایل با `${ENV}` برای
هر دو محیط استفاده کرد و دو فایل جدا داریم. سرویس جدید را در هر دو اضافه کنید.

## پورت‌ها

| پورت | سرویس |
|---|---|
| 3000 | `mcp-hub` (`/mcp`، `/admin`، `/health`) |
| 5100 | `finance-api` |
| 5200 | `finance-mcp` (`/mcp`) |
| 5173 | Vite dev server فرانت‌اند (فقط توسعه محلی) |
| 8000 | `hr-system` |
| 8010 | `crewai` (UI + `/api`) |
| 6333 | Qdrant سرور (اختیاری، `crewai-core/backend/docker-compose.qdrant.yml`) |
