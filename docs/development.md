# توسعه

## ساختار monorepo

همه پروژه‌ها در یک مخزن git هستند و با هم تغییر می‌کنند. اگر تغییری به چند پروژه مربوط است (مثلاً
ابزار جدید در `hr-system` که چت‌بات از آن استفاده می‌کند)، همه را در یک commit یا PR بیاورید.

| فایل ریشه | کاربرد |
|---|---|
| `docker-compose.yml`، `.env.example` | اجرای همه سرویس‌ها |
| `docker/` | پیکربندی مخصوص Docker که به یک پروژه تعلق ندارد (registry اولیه hub) |
| `docs/` | مستندات مشترک |
| `.gitignore`، `.gitattributes`، `.editorconfig` | قواعد مشترک؛ هر پروژه `.gitignore` خودش را هم دارد |

قراردادها:

- **secretها** فقط در فایل‌های `.env` (که در git نیستند). هر متغیر جدید را در `.env.example` همان پروژه با توضیح اضافه کنید.
- **پورت ثابت هر سرویس** ([`architecture.md`](architecture.md#پورتها)). پورت جدید را آنجا ثبت کنید.
- **سرویس جدید:** پوشه با `Dockerfile` و `.dockerignore` و `README.md`، یک بلوک در `docker-compose.yml`،
  یک ردیف در جدول پروژه‌های `README.md` ریشه، و اگر از طریق hub در دسترس است، در هر دو registry
  (`mcp-proxy/data/registry.json` و `docker/mcp-hub/registry.json`).
- **مستندات:** چیزی که فقط به یک پروژه مربوط است در README همان پروژه؛ چیزی که چند پروژه را درگیر می‌کند در `docs/`.

## اجرای محلی (بدون Docker)

هر سرویس در یک ترمینال. ترتیب پیشنهادی:

```bash
# 1) سیستم منابع انسانی  → http://127.0.0.1:8000/docs
cd hr-system
python -m venv .venv && .venv\Scripts\activate && pip install -r requirements.txt
uvicorn app.main:app --reload

# 2) API مالی  → http://localhost:5100
cd mcp-sample && dotnet run --project src/Academy.Finance.Api

# 3) سرور MCP مالی  → http://localhost:5200/mcp
cd mcp-sample && dotnet run --project src/Academy.Finance.Mcp

# 4) MCP hub  → http://localhost:3000/admin
cd mcp-proxy
npm install && npm run build
$env:HUB_ADMIN_TOKEN="dev-admin"; npm start          # PowerShell
# HUB_ADMIN_TOKEN=dev-admin npm start                # bash

# 5) چت‌بات: backend  → http://127.0.0.1:8010
cd crewai-core/backend
python -m venv .venv && .venv\Scripts\activate && pip install -r requirements.txt
python server.py

# 6) چت‌بات: frontend با hot reload  → http://localhost:5173
cd crewai-core/frontend && npm install && npm run dev
```

پیش‌نیازها: Python 3.13، Node.js 20 به بالا، .NET SDK 10.

جزئیات بیشتر در README هر پروژه:
[`crewai-core`](../crewai-core/README.md) ·
[`mcp-proxy`](../mcp-proxy/README.md) ·
[`hr-system`](../hr-system/README.md) ·
[`mcp-sample`](../mcp-sample/README.md)

## تست‌ها

| پروژه | دستور |
|---|---|
| `crewai-core/backend` | `python -m pytest tests -m "not ocr and not network and not qdrant_server"` |
| `crewai-core/backend` (گاردریل‌ها) | `python -m pytest tests/guardrails` و `python scripts/guardrails_eval.py` ([`guardrails.md`](guardrails.md#۷-تست-و-ارزیابی)) |
| `crewai-core/frontend` | `npm run typecheck` |
| `mcp-proxy` | `npm test`، `npm run typecheck` |
| `mcp-sample` | `dotnet build AcademyFinance.slnx` |
