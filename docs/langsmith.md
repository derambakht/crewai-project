# مانیتورینگ چت‌بات با LangSmith

[LangSmith](https://smith.langchain.com) سرویس مشاهده‌پذیری (Observability) شرکت LangChain برای برنامه‌های LLM است.
در این پروژه LangSmith **کنار Langfuse** کار می‌کند: هر پیامی که به چت‌بات `crewai-core` می‌رسد یک trace می‌سازد و
همان trace هم‌زمان به هر دو سرویس فرستاده می‌شود. هر کدام را جداگانه هم می‌شود روشن یا خاموش کرد.

در هر trace می‌بینید:

- مراحل Flow، Crew، عامل و تسک (از instrumentor اوپن‌اینفرنس CrewAI)
- هر فراخوانی مدل با پرامپت، پاسخ و تعداد توکن (run از نوع `llm`)
- جستجوی پایگاه دانش (run از نوع `retriever`) و ابزارهای MCP
- تصمیم‌های گاردریل‌ها و نتیجهٔ نهایی (`handled_by`، `category`، `guardrails_blocked`، `run_tokens` در metadata)

کد این بخش در `crewai-core/backend/support_system/observability.py` است. تا `LANGSMITH_API_KEY` تنظیم نشود هیچ کاری
نمی‌کند.

---

## راه‌اندازی

۱. در [smith.langchain.com](https://smith.langchain.com) وارد شوید و از **Settings → API Keys** یک کلید بسازید.

۲. این متغیرها را در `crewai-core/backend/.env` بگذارید:

```env
LANGSMITH_API_KEY=lsv2_pt_...
LANGSMITH_PROJECT=crewai-support                     # پروژه با اولین trace ساخته می‌شود
LANGSMITH_ENDPOINT=https://api.smith.langchain.com   # حساب اروپا: https://eu.api.smith.langchain.com
```

۳. اتصال را بررسی کنید:

```bash
cd crewai-core/backend
python scripts/langsmith_check.py         # کلید + یک trace آزمایشی (بدون فراخوانی مدل)
python scripts/langsmith_check.py --llm   # به‌علاوهٔ یک فراخوانی کوچک OpenAI
```

۴. سرور را دوباره اجرا کنید. در LangSmith به **Tracing Projects → crewai-support** بروید. هر پیام یک run با نام
`support-chat` است. پیام‌های یک گفتگو با `session_id` در بخش **Threads** کنار هم قرار می‌گیرند.

وضعیت اتصال در `GET /api/health` زیر کلید `langsmith` هم دیده می‌شود (کلید API هرگز نمایش داده نمی‌شود).

## تنظیمات

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `LANGSMITH_API_KEY` | — | کلید API. بدون آن LangSmith خاموش است |
| `LANGSMITH_PROJECT` | `crewai-support` | پروژه‌ای که traceها در آن ذخیره می‌شوند |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | آدرس API (آمریکا، اروپا یا Self-hosted) |
| `LANGSMITH_ENABLED` | `true` | با `false` کلید می‌ماند ولی چیزی فرستاده نمی‌شود |
| `LANGSMITH_MASK_PII` | `true` | ماسک داده‌های شخصی و رمزها پیش از ارسال |

`LANGSMITH_TRACING=true` را تنظیم **نکنید**. ارسال از راه OpenTelemetry انجام می‌شود، نه SDK خود LangSmith.

## چطور کار می‌کند

```
CrewAI / OpenAI (OpenInference) ─┐
گاردریل، RAG، run ریشه (Langfuse) ┼─► TracerProvider ─┬─► Langfuse SDK      ─► Langfuse
                                  ┘                    └─► OTLP + ترجمه + ماسک ─► {LANGSMITH_ENDPOINT}/otel/v1/traces
```

- هر دو سرویس spanهای یکسانی از یک `TracerProvider` دریافت می‌کنند.
- LangSmith صفت‌های OpenInference (`input.value`، `output.value`، `llm.*`) را مستقیم می‌فهمد. صفت‌های `langfuse.*`
  مربوط به run ریشه، گاردریل و RAG پیش از ارسال به صفت‌های LangSmith ترجمه می‌شوند (`langsmith.span.kind`،
  `langsmith.metadata.*`). این کار در تابع `langsmith_attributes()` انجام می‌شود.
- اگر Langfuse خاموش باشد، همین observationها به شکل spanهای سادهٔ OpenTelemetry ساخته می‌شوند (`_OtelObservation`).
- امتیازهای Langfuse (scores) در LangSmith به صورت metadata روی run ریشه ذخیره می‌شوند.

## حریم خصوصی

پیش از ارسال، همهٔ صفت‌ها از آشکارساز PII گاردریل‌ها می‌گذرند. کد ملی، شماره کارت، شبا، موبایل، ایمیل، کلیدهای API
(از جمله خود `LANGSMITH_API_KEY`) و فیلدهای حساس نتایج ابزار با برچسب «محرمانه» جایگزین می‌شوند. runهایی که ماسک
شده‌اند `pii_masked: true` دارند. IP کاربر فرستاده نمی‌شود و به جای آن هش نمک‌دار آن (`user_id`) ارسال می‌شود.

## تست

```bash
cd crewai-core/backend
python -m pytest tests/observability -q   # آفلاین؛ چیزی به LangSmith فرستاده نمی‌شود
```
