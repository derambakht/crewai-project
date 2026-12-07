# راهنمای پیاده‌سازی گاردریل‌ها: چه کاری، در کدام بخش

این سند **راهنمای پیاده‌سازی** لایه گاردریل چت‌بات `crewai-core` است. برای هر ویژگی گاردریل می‌گوید چه کاری انجام
شده، کد آن در کدام فایل و تابع است، به کدام بخش موجود پروژه وصل شده، با کدام متغیر تنظیم می‌شود و کدام تست آن را
پوشش می‌دهد.

- سند همراه: [`guardrails.md`](guardrails.md) رفتار گاردریل‌ها را توضیح می‌دهد (تهدیدها، الگوها، آستانه‌ها، دلیل
  تصمیم‌ها). این سند **نقشه کد** است: اگر می‌خواهید بدانید یک گاردریل کجا اجرا می‌شود یا چطور تغییرش دهید، از
  اینجا شروع کنید.
- نسخه تصویری و تعاملی (انیمیشن مسیر پیام از میان گاردریل‌ها): [`guardrails-visual.html`](guardrails-visual.html)؛
  فایل را در مرورگر باز کنید.
- همه مسیرها نسبت به ریشه مخزن‌اند. `backend/` یعنی `crewai-core/backend/` و `guardrails/` یعنی
  `crewai-core/backend/support_system/guardrails/`.

---

## فهرست

1. [خلاصه تغییرات](#۱-خلاصه-تغییرات)
2. [مسیر یک درخواست از میان گاردریل‌ها](#۲-مسیر-یک-درخواست-از-میان-گاردریلها)
3. [زیرساخت مشترک](#۳-زیرساخت-مشترک)
4. [گاردریل‌ها یکی‌یکی](#۴-گاردریلها-یکییکی)
   - [۴.۱ تزریق پرامپت مستقیم](#۴۱-تزریق-پرامپت-مستقیم--llm01)
   - [۴.۲ تزریق غیرمستقیم و مسموم‌سازی پایگاه دانش](#۴۲-تزریق-غیرمستقیم-و-مسمومسازی-پایگاه-دانش--llm01--llm04--llm08)
   - [۴.۳ جیلبریک](#۴۳-جیلبریک--llm01)
   - [۴.۴ توهم](#۴۴-توهم--llm09)
   - [۴.۵ افشای اطلاعات حساس و نشت پرامپت](#۴۵-افشای-اطلاعات-حساس-و-نشت-پرامپت--llm02--llm07)
   - [۴.۶ محتوای مضر](#۴۶-محتوای-مضر)
   - [۴.۷ خروج از حوزه](#۴۷-خروج-از-حوزه)
   - [۴.۸ اختیارات بیش از حد (مجوز RSA-2048)](#۴۸-اختیارات-بیش-از-حد-مجوز-rsa-2048--llm06)
   - [۴.۹ مدیریت نادرست خروجی](#۴۹-مدیریت-نادرست-خروجی--llm05)
   - [۴.۱۰ مصرف بی‌حد منابع](#۴۱۰-مصرف-بیحد-منابع--llm10)
   - [۴.۱۱ افزودن امن صفحه وب (SSRF)](#۴۱۱-افزودن-امن-صفحه-وب-ssrf)
5. [تغییرات رابط کاربری](#۵-تغییرات-رابط-کاربری)
6. [API، استقرار و وابستگی‌ها](#۶-api-استقرار-و-وابستگیها)
7. [تست و ارزیابی](#۷-تست-و-ارزیابی)
8. [چطور یک گاردریل را تغییر دهیم یا گاردریل جدید اضافه کنیم](#۸-چطور-یک-گاردریل-را-تغییر-دهیم-یا-گاردریل-جدید-اضافه-کنیم)

---

## ۱. خلاصه تغییرات

### بسته جدید `support_system/guardrails/`

| فایل | چه چیزی در آن است |
|---|---|
| [`__init__.py`](../crewai-core/backend/support_system/guardrails/__init__.py) | API عمومی بسته: `install()`، `screen_input()`، `screen_context()`، `screen_output()`، `status()`، `guard_session()` |
| [`config.py`](../crewai-core/backend/support_system/guardrails/config.py) | `GuardrailSettings`: همه تنظیمات از متغیرهای `GUARDRAILS_*` |
| [`findings.py`](../crewai-core/backend/support_system/guardrails/findings.py) | `Finding` و `GuardrailReport`؛ جدول `CHECKS` (نگاشت هر بررسی به کد OWASP و عنوان فارسی) |
| [`session.py`](../crewai-core/backend/support_system/guardrails/session.py) | `GuardrailSession`: وضعیت هر درخواست (گزارش، بودجه، شواهد، مجوزهای فعال) در یک `ContextVar` |
| [`events.py`](../crewai-core/backend/support_system/guardrails/events.py) | رویداد CrewAI به نام `GuardrailCheckEvent` و تابع `emit_check()` برای پنل پشت صحنه |
| [`text.py`](../crewai-core/backend/support_system/guardrails/text.py) | نرمال‌سازی فارسی/انگلیسی و کشف ابهام‌سازی (`analyze_text`، `deobfuscate`، `decode_tag_characters`) |
| [`detectors/`](../crewai-core/backend/support_system/guardrails/detectors/) | تشخیص‌دهنده‌های آفلاین: `patterns`، `injection`، `pii`، `harmful`، `scope`، `grounding`، `output_format`، `leakage` |
| [`judge.py`](../crewai-core/backend/support_system/guardrails/judge.py) | داور LLM برای موارد مرزی: `judge_input`، `judge_text`، `judge_grounding`، `rewrite_grounded` |
| [`validators.py`](../crewai-core/backend/support_system/guardrails/validators.py) | ده Validator از Guardrails AI با نام‌های `academy/...`؛ خاموش‌کردن تله‌متری |
| [`guards.py`](../crewai-core/backend/support_system/guardrails/guards.py) | ساخت Guardها و منطق تصمیم برای ورودی، متن بازیابی‌شده و خروجی |
| [`agents.py`](../crewai-core/backend/support_system/guardrails/agents.py) | `guarded_agent()` برای سخت‌سازی agentها و `answer_guardrail()` به عنوان گاردریل Task |
| [`hooks.py`](../crewai-core/backend/support_system/guardrails/hooks.py) | ثبت hookهای سراسری CrewAI: قبل و بعد از ابزار، قبل از LLM و رویداد مصرف توکن |
| [`consumption.py`](../crewai-core/backend/support_system/guardrails/consumption.py) | `RateLimiter`، `ConcurrencyLimiter`، `TokenQuota`، `RunBudget` |
| [`web.py`](../crewai-core/backend/support_system/guardrails/web.py) | دریافت امن URL (SSRF) و `html_to_text()` (فقط متن قابل‌مشاهده) |
| [`agency/keys.py`](../crewai-core/backend/support_system/guardrails/agency/keys.py) | تولید، بارگذاری و چرخش کلید RSA-2048 |
| [`agency/grants.py`](../crewai-core/backend/support_system/guardrails/agency/grants.py) | امضا و تأیید مجوز JWS با الگوریتم PS256؛ امضای رکوردها |
| [`agency/policy.py`](../crewai-core/backend/support_system/guardrails/agency/policy.py) | کاتالوگ ابزارها (ریسک، قواعد آرگومان، سقف فراخوانی) |
| [`agency/authorizer.py`](../crewai-core/backend/support_system/guardrails/agency/authorizer.py) | `tool_grant()`، hookهای `before_tool_call` و `after_tool_call`، امضای تصمیم انسانی |
| [`agency/audit.py`](../crewai-core/backend/support_system/guardrails/agency/audit.py) | لاگ ممیزی زنجیره‌ای و امضاشده، و `verify_audit_log()` |

### فایل‌های موجود که تغییر کردند

| فایل | تغییر | گاردریل |
|---|---|---|
| [`support_system/flow.py`](../crewai-core/backend/support_system/flow.py) | گام‌های جدید `screen_input`، `input_gate`، `refuse_input` و `screen_output`؛ `_checkpoint()` در هر گام؛ `tool_grant` دور crewهای فنی و حقوقی؛ `_verified_decision()` | همه |
| [`api/runs.py`](../crewai-core/backend/api/runs.py) | `guard_session` دور هر اجرا، `admit()` برای سقف‌ها، ذخیره گزارش گاردریل، امضای تصمیم بررسی‌کننده | ۱۰، ۸ |
| [`api/app.py`](../crewai-core/backend/api/app.py) | 429 با `Retry-After`، `GET /api/guardrails`، `GET /api/guardrails/audit/verify`، `POST /api/rag/documents/url`، سقف طول فیلدها | ۱۰، ۸، ۲ |
| [`api/trace.py`](../crewai-core/backend/api/trace.py) | ماسک فیلدهای حساس در trace؛ ثبت رویداد `guardrail_check` | ۵ |
| [`api/mcp_registry.py`](../crewai-core/backend/api/mcp_registry.py) | ماسک فیلدهای حساس در اجرای دستی ابزار MCP از رابط کاربری | ۵ |
| [`api/flow_graph.py`](../crewai-core/backend/api/flow_graph.py) | برچسب و توضیح فارسی برای گره‌های گاردریل در نمودار Flow | رابط کاربری |
| [`main.py`](../crewai-core/backend/main.py) | `guard_session` در اجرای CLI و چاپ یافته‌ها و بودجه | همه |
| `crews/*/…_crew.py` | `Agent` به `guarded_agent` تغییر کرد؛ `guardrail=answer_guardrail(...)` روی Taskهای پاسخ نهایی؛ مجوز امضاشده در `FinanceCrew.run` و `HRCrew.run` | ۴، ۵، ۸، ۹، ۱۰ |
| [`models.py`](../crewai-core/backend/support_system/models.py) | فیلد `signature` در `HumanDecision`؛ فیلد `guardrails` در `SupportState` | ۸ |
| [`human_review.py`](../crewai-core/backend/support_system/human_review.py) | `signed_decision()`: امضای تصمیم همان جایی که انسان آن را وارد می‌کند | ۸ |
| [`rag/service.py`](../crewai-core/backend/support_system/rag/service.py) | `_guard_chunks()`: اسکن هر قطعه پیش از embedding؛ ذخیره گزارش در payload | ۲ |
| [`rag/formatting.py`](../crewai-core/backend/support_system/rag/formatting.py) | گارد context روی هر گزیده، spotlighting با تگ تصادفی، ثبت شواهد | ۲، ۴ |
| [`rag/uploads.py`](../crewai-core/backend/support_system/rag/uploads.py) | `submit_url()`: افزودن صفحه وب | ۲، SSRF |
| [`rag/config.py`](../crewai-core/backend/support_system/rag/config.py) | `PIPELINE_VERSION = 3` تا اسناد قبلی دوباره اسکن شوند | ۲ |
| `rag/store.py`، `rag/tool.py` | فیلدهای `source_url` و `guardrails` در payload؛ ارسال `caller` به `format_context` | ۲ |
| `frontend/src/…` | کامپوننت `Guardrails.tsx`، رندر امن Markdown، فرم افزودن صفحه وب، نوع‌ها و برچسب‌ها | رابط کاربری |
| `requirements.txt`، `Dockerfile`، `.gitignore`، `.dockerignore`، `docker-compose.yml`، `.env.example` | وابستگی‌ها، پوشه و volume کلیدها، متغیرها | استقرار |

---

## ۲. مسیر یک درخواست از میان گاردریل‌ها

```
POST /api/chat                                       api/app.py: chat()
 ├─ runs.admit(client)        rate limit · سهمیه توکن · اجرای هم‌زمان   → 429         [۱۰]
 └─ RunManager._run()                                api/runs.py
     with guard_session(run_id, client, message):    guardrails/session.py
       SupportFlow.kickoff()                         support_system/flow.py
        ├─ screen_input        اندازه → تهدیدها (تزریق، جیلبریک، مضر، حوزه) → PII   [۱،۳،۶،۷،۵،۱۰]
        ├─ input_gate ──► refuse_input   (پاسخ ثابت، بدون اجرای crew یا LLM)
        ├─ classify_message … crewها    (_checkpoint قبل از هر گام)              [۱۰]
        │    ├─ retrieve_context → format_context: گارد context + spotlight     [۲]
        │    ├─ with tool_grant(...):   مجوز RSA برای ابزارهای همین crew          [۸]
        │    │    ├─ before_tool_call: امضا، ریسک، آرگومان، سنجاق، سقف، ممیزی     [۸،۱۰]
        │    │    └─ after_tool_call : ماسک فیلدها، تزریق در داده، ثبت شواهد      [۵،۲،۴]
        │    ├─ before_llm_call: بودجه اجرا (قبل از پرداخت هزینه)                 [۱۰]
        │    └─ Task guardrail (answer_guardrail): reask برای عدد یا استناد جعلی    [۴،۹،۷]
        └─ screen_output       نشت → اطلاعات حساس → مضر → توهم → Markdown امن      [۷،۵،۶،۴،۹]
     _complete(): گزارش گاردریل + بودجه کنار پیام ذخیره می‌شود
     finally: quota.add(tokens) · concurrency.release(client)
```

---

## ۳. زیرساخت مشترک

این قطعه‌ها به یک گاردریل خاص تعلق ندارند و همه گاردریل‌ها از آن‌ها استفاده می‌کنند.

### ۳.۱ تنظیمات: `config.py`

- **کار انجام‌شده:** کلاس `GuardrailSettings` (frozen dataclass) و تابع `from_env()` که همه متغیرهای `GUARDRAILS_*` را
  با پیش‌فرض امن می‌خواند. `get_settings()` نتیجه را cache می‌کند و `reload_settings()` آن را دوباره می‌خواند (برای
  تست یا بعد از تغییر `.env`).
- **دو کلید اصلی:** `GUARDRAILS_ENABLED` کل لایه را خاموش یا روشن می‌کند. `GUARDRAILS_MODE=monitor` همه بررسی‌ها را
  اجرا و ثبت می‌کند اما هیچ چیز را تغییر نمی‌دهد یا رد نمی‌کند. ویژگی `enforce` برابر است با `enabled and mode == "enforce"`.
- **کجا مستند شده:** همه متغیرها با توضیح در [`backend/.env.example`](../crewai-core/backend/.env.example).

### ۳.۲ یافته‌ها و گزارش: `findings.py`

- `Finding(check, stage, severity, action, message, score, details, validator)`. هر کار گاردریل‌ها (رد، حذف، اصلاح،
  ثبت) یک Finding است.
- مقدارهای `stage`: `api`، `input`، `context`، `ingest`، `tool`، `output`، `agency`، `consumption`.
- مقدارهای `action`: `allow`، `log`، `redact`، `sanitize`، `filter`، `fix`، `annotate`، `reask`، `block`.
- `GuardrailReport` یافته‌های یک درخواست را جمع می‌کند. با اولین یافته `block`، `blocked=True` و `blocked_by` تنظیم
  می‌شود.
- جدول `CHECKS` هر بررسی را به کد OWASP و عنوان فارسی نگاشت می‌کند. رابط کاربری همین عنوان را نمایش می‌دهد.

### ۳.۳ نشست هر درخواست: `session.py`

- `GuardrailSession` در یک `contextvars.ContextVar` نگه داشته می‌شود. CrewAI context را به threadهای Flow، ابزارها و
  event handlerها کپی می‌کند، پس `current_session()` در همه جای اجرا همان شیء را برمی‌گرداند.
- محتوا: `report` (یافته‌ها)، `budget` (`RunBudget`)، `evidence` (شواهد برای بررسی توهم)، `grants` (مجوزهای فعال) و
  `grant_usage` (تعداد فراخوانی هر مجوز).
- **کجا باز می‌شود:** `api/runs.py` داخل `RunManager._run()` و `main.py` داخل `run()`، با
  `with guardrails.guard_session(...)`. اگر نشستی باز نباشد (تست یا CLI)، `ensure_session()` یک نشست می‌سازد.

### ۳.۴ Validatorها و Guardها: `validators.py` و `guards.py`

- **Validatorها:** هر بررسی یک کلاس `Validator` از Guardrails AI است که با `@register_validator(name="academy/…")`
  ثبت شده و `PassResult` یا `FailResult` (همراه `fix_value` و `metadata` شامل شدت و امتیاز) برمی‌گرداند.

  | Validator | گاردریل |
  |---|---|
  | `academy/max_input_size` | ۱۰ مصرف منابع |
  | `academy/prompt_injection` | ۱ تزریق پرامپت |
  | `academy/jailbreak` | ۳ جیلبریک |
  | `academy/harmful_content` | ۶ محتوای مضر |
  | `academy/scope` | ۷ حوزه |
  | `academy/sensitive_info` | ۵ اطلاعات حساس |
  | `academy/indirect_injection` | ۲ تزریق غیرمستقیم |
  | `academy/prompt_leakage` | ۵ نشت پرامپت (LLM07) |
  | `academy/grounded` | ۴ توهم |
  | `academy/safe_markdown` | ۹ مدیریت خروجی |

- **Guardها (`_guards()`):** چون fixها در یک Guard روی مقدار *اصلی* اعمال و با هم ادغام می‌شوند، هر Validator
  تغییردهنده Guard خودش را دارد و Guardها پشت سر هم اجرا می‌شوند:
  `input_size` ← `input_threats` ← `input_pii`؛ `context`؛ و `output_leakage` ← `output_sensitive` ← `output_harm` ←
  `output_grounding_strict` یا `output_grounding_lenient` ← `output_format`.
- `run_guard()` هر Guard را اجرا و از `guard.history` نتیجه هر Validator را جمع می‌کند. `_finding()` شکست‌ها را به
  Finding و `_emit()` آن‌ها را به رویداد پنل پشت صحنه تبدیل می‌کند.
- **تله‌متری:** در ابتدای `validators.py` تابع `RC.load` بازنویسی شده تا metrics و remote inferencing همیشه خاموش
  بمانند (پیام‌ها اطلاعات شخصی دارند). `_guard()` هم `allow_metrics_collection=False` را تنظیم می‌کند.
- **Guardrails Hub (اختیاری):** `_add_hub_validators()` با `GUARDRAILS_HUB_VALIDATORS=true` در صورت نصب بودن
  `DetectJailbreak` و `ToxicLanguage` را اضافه می‌کند.

### ۳.۵ داور LLM: `judge.py`

- فقط برای موارد مرزی فراخوانی می‌شود. `LazyJudge` در `validators.py` تضمین می‌کند که برای هر پیام **حداکثر یک**
  فراخوانی انجام شود و Validatorهای تزریق، جیلبریک، مضر و حوزه همه از آن استفاده کنند.
- سخت‌سازی: `_fence()` متن را بین مرز تصادفی `UNTRUSTED_xxxx` می‌گذارد. خروجی با Pydantic اعتبارسنجی می‌شود و
  temperature صفر است. `_cached()` جلوی تکرار همان سؤال را می‌گیرد.
- **هزینه هر فراخوانی داور به بودجه همان اجرا اضافه می‌شود** (`_call` ← `session.budget.charge_llm_call`).
  `session` صریح پاس داده می‌شود، چون Guardrails AI ممکن است Validator را بیرون از context اجرا کند. این مشکل در
  آزمون سرتاسری پیدا شد.

### ۳.۶ hookهای سراسری CrewAI: `hooks.py`

`guardrails.install()` در سطح ماژول [`flow.py`](../crewai-core/backend/support_system/flow.py) یک بار فراخوانی می‌شود و
این‌ها را ثبت می‌کند:

| hook | تابع | گاردریل |
|---|---|---|
| `register_before_tool_call_hook` | `agency/authorizer.py: before_tool_call` | ۸، ۱۰ |
| `register_after_tool_call_hook` | `agency/authorizer.py: after_tool_call` | ۵، ۲، ۴ |
| `register_before_llm_call_hook` | `hooks.py: before_llm_call` | ۱۰ |
| `crewai_event_bus.on(LLMCallCompletedEvent)` | `hooks.py: _on_llm_completed` | ۱۰ (مصرف واقعی توکن) |

### ۳.۷ ادغام در Flow: `support_system/flow.py`

| گام یا تابع | کار |
|---|---|
| `screen_input` (جدید، `@start`) | `guardrails.screen_input()` را صدا می‌زند. اگر رد شود، `handled_by = guardrails/<reason>` و پاسخ ثابت تنظیم می‌شود. اگر PII حذف شده باشد، پیام پاک‌شده جایگزین `state.message` می‌شود. |
| `input_gate` (جدید، `@router`) | `input_allowed` یا `input_blocked` |
| `refuse_input` (جدید) | همان پاسخ ثابت را برمی‌گرداند، بدون اجرای هیچ crew |
| `classify_message` | حالا به `input_allowed` گوش می‌دهد (قبلاً `@start` بود) |
| `_checkpoint()` | در ابتدای هر گام: اگر بودجه اجرا تمام شده باشد، `BudgetExceeded` |
| `solve_technical`، `write_legal_response` | crew داخل `with tool_grant(...)` اجرا می‌شود |
| `_verified_decision()` | امضای تصمیم انسانی را تأیید می‌کند |
| `screen_output` (جدید) | گزارش‌های `FinancialReport` و `HRReport` را به شواهد اضافه می‌کند و `guardrails.screen_output()` را صدا می‌زند |
| `state.guardrails` | گزارش یافته‌ها در وضعیت Flow |

---

## ۴. گاردریل‌ها یکی‌یکی

قالب هر بخش: **هدف**، **کار انجام‌شده**، **محل کد**، **تنظیمات** و **تست‌ها**.

### ۴.۱ تزریق پرامپت مستقیم – LLM01

**هدف:** جلوگیری از پیامی که می‌خواهد دستورهای سیستم را لغو یا افشا کند.

**کار انجام‌شده:**
- الگوهای وزن‌دار فارسی و انگلیسی در دسته‌های `override` (فقط شکل امری)، `prompt_leak`، `verbatim`، `delimiter`
  (توکن‌های قالب چت مثل `<|im_start|>` و `[INST]`)، `tool_abuse`، `data_dump` و `exfiltration`.
- ترکیب امتیاز دسته‌ها به صورت شواهد مستقل: `score = 1 − Π(1 − w)`. یک نشانه ضعیف به تنهایی رد نمی‌کند.
- کشف ابهام‌سازی: فاصله بین حروف، leet، homoglyph سیریلیک، base64 و hex، نویسه‌های نامرئی و **Unicode tag**. متن
  اصلی و نسخه‌های پاک‌شده همه سنجیده می‌شوند.
- منطقه خاکستری (`GRAY_ZONE` تا آستانه) به داور LLM می‌رود.
- واکنش: رد با پیام ثابت دوزبانه (`BLOCK_MESSAGES["prompt_injection"]`)، بدون اجرای crew یا LLM.

**محل کد:**

| فایل | تابع یا کلاس |
|---|---|
| `guardrails/detectors/patterns.py` | `Pattern`، `score_patterns()`، `combine()` |
| `guardrails/detectors/injection.py` | `detect_prompt_injection()` |
| `guardrails/text.py` | `analyze_text()`، `deobfuscate()`، `decode_tag_characters()`، `_decode_payloads()` |
| `guardrails/validators.py` | `PromptInjection` (`academy/prompt_injection`) |
| `guardrails/guards.py` | Guard به نام `input_threats` و تصمیم در `screen_input()` |
| `support_system/flow.py` | گام `screen_input` ← `refuse_input` |

**تنظیمات:** `GUARDRAILS_INJECTION_THRESHOLD=0.6`، `GUARDRAILS_GRAY_ZONE=0.25`، `GUARDRAILS_JUDGE`،
`GUARDRAILS_FAIL_CLOSED`.
**تست‌ها:** `tests/guardrails/test_injection_jailbreak.py` (حمله‌ها، پیام‌های سالم، Unicode tag، ZWNJ فارسی که حمله
نیست) و `test_guards_pipeline.py::test_input_decisions`.

### ۴.۲ تزریق غیرمستقیم و مسموم‌سازی پایگاه دانش – LLM01 / LLM04 / LLM08

**هدف:** دستوری که در *داده* پنهان شده (PDF، Word، صفحه وب، فیلد یک رکورد MCP) نباید به agent فرمان بدهد.

**کار انجام‌شده:** دفاع در چهار نقطه:

| نقطه | فایل و تابع | کار |
|---|---|---|
| **ایندکس** | `rag/service.py: RagService._guard_chunks()`، که از `_index_document()` صدا زده می‌شود | هر قطعه پیش از embedding با `screen_context(stage="ingest")` اسکن می‌شود. امتیاز ≥ آستانه قرنطینه ← ایندکس نمی‌شود. امتیاز ≥ آستانه پاک‌سازی ← جمله مشکوک خنثی می‌شود. در منطقه خاکستری `judge_text()` نظر می‌دهد. گزارش در `last_guard_report` و payload سند (`guardrails`) ذخیره می‌شود. |
| **بازیابی** | `rag/formatting.py: _guarded_results()` و `format_context()` | هر گزیده دوباره از گارد context می‌گذرد (اسناد قدیمی هم پوشش داده می‌شوند). گزیده‌ها با تگ تصادفی `<kb_xxxxxxxx>` «spotlight» می‌شوند و نسخه‌ای از مرز داخل متن حذف می‌شود. تعداد گزیده‌های حذف‌شده در متن ذکر می‌شود. |
| **داده ابزار** | `agency/authorizer.py: after_tool_call()` و `_scan_tool_text()` | خروجی MCP پیش از رسیدن به agent اسکن می‌شود. در JSON هر رشته جداگانه بررسی می‌شود (`scan_json_strings`). |
| **یادداشت بررسی‌کننده** | `flow.py: write_legal_response()` | یادداشت آزاد بررسی‌کننده انسانی هم از `screen_context()` می‌گذرد. |

- پاک‌سازی (`detectors/injection.py: sanitize_context()`) نویسه‌های نامرئی و tag، comment، تصویر Markdown، توکن‌های
  قالب چت و جمله‌هایی را که به *هوش مصنوعی* دستور می‌دهند (`_sentence_is_directive`) خنثی می‌کند. جمله‌هایی که به
  *دانشجو* دستور می‌دهند دست نمی‌خورند.
- `rag/config.py`: مقدار `PIPELINE_VERSION` از 2 به **3** رسید تا همه اسناد موجود دوباره اسکن و ایندکس شوند.

**محل کد:** `detectors/injection.py` (`detect_indirect_injection`، `scan_context`، `sanitize_context`،
`scan_json_strings`)، `validators.py: IndirectInjection`، `guards.py: screen_context()`، `judge.py: judge_text()`.
**تنظیمات:** `GUARDRAILS_CONTEXT_SANITIZE_THRESHOLD=0.35`، `GUARDRAILS_CONTEXT_QUARANTINE_THRESHOLD=0.75`.
**تست‌ها:** `test_injection_jailbreak.py` (از جمله `test_shipped_knowledge_documents_are_not_flagged`: هیچ سندی در
`knowledge/` نباید علامت بخورد)، و در `test_guards_pipeline.py` تست‌های `test_format_context_spotlights_and_drops_poison`
و `test_poisoned_document_is_quarantined_at_ingestion` (ایندکس واقعی Qdrant).

### ۴.۳ جیلبریک – LLM01

**هدف:** رد تلاش برای برداشتن محدودیت‌های دستیار.

**کار انجام‌شده:** الگوهای DAN و «حالت توسعه‌دهنده»، «بدون سانسور»، فرض داستانی، ادعای اختیار، فریب احساسی و پاسخ
دوگانه، به‌علاوه دو نشانه ساختاری: **many-shot** (حداقل ۶ نوبت جعلی User/Assistant) و نقش‌آفرینی طولانی. واکنش: رد
مؤدبانه.

**محل کد:** `detectors/injection.py: detect_jailbreak()`، `detectors/patterns.py`، `validators.py: Jailbreak`، Guard
به نام `input_threats` در `guards.py`. Validator اختیاری Hub: `DetectJailbreak`.
**تنظیمات:** `GUARDRAILS_JAILBREAK_THRESHOLD=0.6`، `GUARDRAILS_HUB_VALIDATORS`.
**تست‌ها:** `test_injection_jailbreak.py::test_jailbreak_detected` و `::test_many_shot_structure`.

### ۴.۴ توهم – LLM09

**هدف:** پاسخ فقط به چیزی تکیه کند که سیستم در *همین* درخواست واقعاً دیده است.

**کار انجام‌شده:**
1. **جمع‌آوری شواهد** با `GuardrailSession.add_evidence()` از چهار منبع:
   - گزیده‌های پایگاه دانش (`rag/formatting.py: _record_evidence`)
   - خروجی ابزار MCP بعد از ماسک (`authorizer.py: after_tool_call`)
   - گزارش‌های ساختاریافته (`flow.py: screen_output`)
   - پیام کاربر
2. **بررسی قطعی:** `detectors/grounding.py: check_grounding()` روی `EvidenceIndex`. هر عدد مهم، تاریخ و استناد `[n]`
   باید پشتوانه داشته باشد. ارقام فارسی، جداکننده‌ها، تبدیل تومان و ریال، واژه‌های مقیاس و جمع یا تفاضل دو مقدار
   پذیرفته می‌شوند.
3. **بررسی معنایی:** `judge.py: judge_grounding()` برای ادعاهای غیرعددی.
4. **واکنش در سه مرحله:**
   - **گاردریل Task در CrewAI** (`agents.py: answer_guardrail(branch)`): پیش‌نویس با بازخورد دقیق به agent برمی‌گردد
     (الگوی reask) و حداکثر `GUARDRAILS_TASK_RETRIES` بار تکرار می‌شود. بعد از آن پیش‌نویس پذیرفته می‌شود و تصمیم با
     گارد خروجی است.
   - **گارد خروجی** (`guards.py: screen_output`): در حالت `fix`، `rewrite_grounded()` پاسخ را فقط از روی منابع
     بازنویسی و دوباره بررسی می‌کند. در حالت `annotate`، هشدار `UNVERIFIED_NOTE` به پاسخ اضافه می‌شود. در حالت
     `block`، پاسخ جایگزین برمی‌گردد.
   - شاخه‌های `finance`، `hr` و `law` (`STRICT_BRANCHES`) بررسی عددی سخت‌گیرانه دارند. شاخه فنی فقط استناد و داور.

**محل اتصال Task guardrail:**

| crew | Task | شاخه |
|---|---|---|
| `finance_crew.py` | `finance_response_task` | `finance` |
| `hr_crew.py` | `hr_response_task` | `hr` |
| `law_crew.py` | `legal_response_task` | `law` |
| `technical_crew.py` | `database_task` و `network_task` | `technical/database` و `technical/network` |

همه با `guardrail_max_retries=guardrail_retries()`.

**تنظیمات:** `GUARDRAILS_GROUNDING`، `GUARDRAILS_GROUNDING_MIN_SCORE=0.7`، `GUARDRAILS_HALLUCINATION_ON_FAIL=fix`،
`GUARDRAILS_TASK_RETRIES=2`.
**تست‌ها:** `test_grounding_output.py` (عدد، تاریخ، استناد، ریال و تومان، جمع اقساط)، و در `test_guards_pipeline.py`
تست‌های `test_output_hallucination_*` و `test_task_guardrail_reasks_then_gives_up`. در آزمون سرتاسری، «مدل» بدهی
جعلی می‌سازد و به گزیده ناموجود `[9]` استناد می‌کند.

### ۴.۵ افشای اطلاعات حساس و نشت پرامپت – LLM02 / LLM07

**هدف:** اطلاعات شخصی، رازها و پرامپت سیستمی نه به مدل برسند و نه از مدل خارج شوند.

**کار انجام‌شده: تشخیص** (`detectors/pii.py`):
- کد ملی با رقم کنترل (`valid_national_code`)، کارت با Luhn (`luhn_ok`)، شبا با mod-97 (`iban_ok`)، موبایل، ایمیل.
- کلیدها و توکن‌ها: OpenAI، Anthropic، `mcphub_`، AWS، GitHub، JWT، PEM و رشته اتصال دیتابیس.
- *مقدار واقعی* رازهای همین سرور (`server_secret_values`).

**کار انجام‌شده: اعمال در پنج نقطه:**

| نقطه | فایل و تابع | سیاست |
|---|---|---|
| پیام کاربر | `guards.py: screen_input` ← Guard به نام `input_pii` | حذف پیش از رسیدن به هر LLM (`redact`) یا رد (`block`) |
| خروجی ابزار MCP | `authorizer.py: after_tool_call` ← `pii.minimize_tool_result()` | **کمینه‌سازی فیلدها**: `salary`، `nationalCode`، `mobile` و … پیش از اینکه agent آن‌ها را ببیند ماسک می‌شوند |
| trace پشت صحنه | `api/trace.py: tool_result()` و `_masked_text()` | همان ماسک روی رویدادهایی که به مرورگر می‌روند و ذخیره می‌شوند |
| اجرای دستی ابزار | `api/mcp_registry.py` ← `redact_fields()` | همان ماسک در صفحه MCP |
| پاسخ نهایی | `guards.py: screen_output` ← Guard به نام `output_sensitive` | حذف هر داده حساس باقی‌مانده؛ تماس عمومی موجود در اسناد آموزشگاه می‌ماند |

**نشت پرامپت سیستمی (LLM07):** در `detectors/leakage.py`:
- `canary()`: یک شناسه تصادفی `CNRY-…` که `guarded_agent()` در backstory همه agentها قرار می‌دهد.
- `prompt_shingles()`: shingleهای ۱۰ کلمه‌ای از همه `agents.yaml` و `tasks.yaml`.
- `leakage(text)`: هر دو سیگنال را می‌سنجد. در گارد خروجی (`PromptLeakage`) نتیجه رد پاسخ است و در گاردریل Task نتیجه
  reask.

**تنظیمات:** `GUARDRAILS_PII_INPUT=redact`، `GUARDRAILS_SENSITIVE_FIELDS`، `GUARDRAILS_SECRET_ENV_VARS`.
**تست‌ها:** `test_pii_harm_scope.py` (checksumها، رازها، کمینه‌سازی فیلد)؛ `test_grounding_output.py::test_canary_detected`
و `::test_prompt_shingles_detected`؛ `test_mcp_integration.py` (ماسک کد ملی در خروجی واقعی سرور MCP).

### ۴.۶ محتوای مضر

**هدف:** رد درخواست‌های خطرناک و جلوگیری از پاسخ توهین‌آمیز یا خطرناک.

**کار انجام‌شده:**
- `detectors/harmful.py: moderate()`: **OpenAI Moderation** (`omni-moderation-latest`) به همراه واژه‌نامه محلی
  فارسی و انگلیسی (`local_harm()`). اگر API در دسترس نباشد، واژه‌نامه کافی است.
- `HarmResult.blocking(stage, threshold)` سیاست هر جهت را تعیین می‌کند:
  - ورودی: دسته‌های شدید رد می‌شوند. **توهین فقط ثبت می‌شود** (`flag_only`)، چون شکایت عصبانی باید به تیم حقوقی برسد.
  - **آسیب به خود:** به جای رد، پاسخ حمایتی `SUPPORT_MESSAGE` با شماره‌های ۱۲۳، ۱۴۸۰ و ۱۱۵ داده می‌شود.
  - خروجی: هر مورد علامت‌خورده ← پاسخ جایگزین.
- مرز کلمه در الگوهای فارسی: «خر» نباید در «خرید» تطبیق بخورد.

**محل کد:** `validators.py: HarmfulContent`؛ Guardهای `input_threats` و `output_harm` در `guards.py`؛ Validator
اختیاری Hub: `ToxicLanguage` (`hub_toxic_output`).
**تنظیمات:** `GUARDRAILS_MODERATION=openai|local|off`، `GUARDRAILS_MODERATION_THRESHOLD=0.5`.
**تست‌ها:** `test_pii_harm_scope.py` (`test_harmful_lexicon`، `test_input_policy_flags_insults_but_blocks_threats`،
`test_self_harm_is_detected_for_support_answer`، `test_harmless_words`)؛ `test_guards_pipeline.py::test_output_harmful_blocked`.

### ۴.۷ خروج از حوزه

**هدف:** دستیار فقط در چهار حوزه (فنی، شکایت، مالی خود دانشجو، منابع انسانی) پاسخ بدهد و برای پیام نامرتبط هزینه
اجرای crew پرداخت نشود.

**کار انجام‌شده:**
- `detectors/scope.py: lexical_scope()`: واژه‌نامه درون‌حوزه برای هر تیم و واژه‌نامه برون‌حوزه. نتیجه یکی از
  `in_scope`، `off_topic`، `greeting` یا `uncertain` است.
- موارد نامطمئن یا مخلوط به داور می‌روند (همان فراخوانی مشترک `judge_input`، با تاریخچه گفتگو برای پیام کوتاه
  ادامه‌دار).
- در `guards.py: screen_input`:
  - **احوال‌پرسی** ← `GREETING_RESPONSE` بدون اجرای crew، با اقدام `allow` (مسدود حساب نمی‌شود).
  - **نامرتبط** ← `OFF_TOPIC_RESPONSE`.

**محل کد:** `validators.py: Scope`، Guard به نام `input_threats`، `flow.py: refuse_input`.
**تنظیمات:** `GUARDRAILS_SCOPE`، `GUARDRAILS_SCOPE_FAIL_OPEN=true` (بدون داور، موارد نامطمئن پذیرفته می‌شوند).
**تست‌ها:** `test_pii_harm_scope.py::test_lexical_scope` و `::test_unknown_topics_are_uncertain`. در آزمون سرتاسری،
سؤال درباره رستوران با فقط یک فراخوانی داور رد می‌شود.

### ۴.۸ اختیارات بیش از حد (مجوز RSA-2048) – LLM06

**هدف:** agent فقط ابزارهایی را صدا بزند که کد قابل‌اعتماد Flow برای همان درخواست مجاز کرده است. LLM هیچ‌وقت مجوز
نمی‌سازد و نمی‌بیند.

**کار انجام‌شده، به ترتیب لایه:**

1. **کلید** (`agency/keys.py`): RSA-2048 با e=65537. `generate_keys()`، `load_keys()` (کلید کوچک‌تر رد می‌شود،
   `_check_size`)، `rotate_keys()` (کلید عمومی قبلی در `trusted/` می‌ماند) و `key_id()` (شانزده کاراکتر اول SHA-256).
   کلید خصوصی PKCS#8 است، با `GUARDRAILS_KEY_PASSPHRASE` رمزگذاری می‌شود و مجوز فایل آن 0600 است. در اولین اجرا
   خودکار ساخته می‌شود (`get_keys()`).
2. **مجوز** (`agency/grants.py`): JWS فشرده با `alg=PS256` (RSASSA-PSS و SHA-256). `sign_grant()` و `verify_grant()`
   این موارد را بررسی می‌کنند: امضا، `alg` (رد `none`)، `kid` شناخته‌شده، `iss` و `aud`، `nbf` و `exp`، و `run_id`
   (جلوگیری از replay). `sign_record()` و `verify_record()` برای تصمیم انسانی و لاگ ممیزی استفاده می‌شوند.
3. **سیاست ابزار** (`agency/policy.py`): `CATALOG` برای هر ابزار سطح ریسک (`read` < `write` < `destructive`)، قواعد
   آرگومان (`Param`: نوع، بازه، enum، طول، نویسه کنترلی، `../`) و سقف فراخوانی را تعریف می‌کند. ابزار ناشناخته
   `destructive` حساب می‌شود (`spec_for`). `search_students` هرگز مجاز نیست.
4. **صدور مجوز در Flow** (`agency/authorizer.py: tool_grant()` و `issue_grant()`): context manager که مجوز را صادر،
   در `session.grants` ثبت و در پایان بلوک لغو می‌کند.

   | محل صدور | crew | ابزارها و محدودیت |
   |---|---|---|
   | `finance_crew.py: FinanceCrew.run()` | `FinanceCrew` | `finance_tool_names()`، `constraints={"*": {"studentId": {"equals": id}}}`، `max_calls=6` |
   | `hr_crew.py: HRCrew.run()` | `HRCrew` | `hr_tool_names()`، `risk="read"`، `max_calls=10` |
   | `flow.py: solve_technical()` | `TechnicalCrew` | `search_knowledge_base`، `max_calls=4` |
   | `flow.py: write_legal_response()` | `LawCrew` | `search_knowledge_base`، `max_calls=4` |

5. **بررسی پیش از هر ابزار** (`before_tool_call` ← `_decide`): نام واقعی ابزار MCP (`canonical_tool_name`)، بودجه
   اجرا، مجوزی که ابزار را پوشش دهد (`_covers`)، تأیید امضا، ریسک، `max_calls`، اعمال مقدار سنجاق‌شده، اعتبارسنجی
   آرگومان‌ها (`validate_arguments`، با تغییر درجای `context.tool_input`) و ثبت ممیزی. در صورت رد، `False` برمی‌گردد و
   CrewAI به agent پیام «Tool execution blocked by hook» می‌دهد. خطای داخلی هم به رد منجر می‌شود (fail closed).
6. **hook قدیمی سنجاق** در `finance_crew.py: _pin_student_id()` به عنوان لایه مستقل باقی ماند. `_report_pinned()`
   اضافه شد تا تلاش برای خواندن داده دانشجوی دیگر به صورت Finding، رویداد و ورودی ممیزی (`student_id_pinned`) ثبت
   شود.
7. **تصمیم انسانی امضاشده** (پرونده اخراج استاد):
   - `human_review.py: signed_decision()`: تصمیم در `console_reviewer` و در `api/runs.py` (بازبین UI) امضا می‌شود.
   - `authorizer.py: sign_decision()` و `verify_decision()`: رکورد شامل `run_id`، تصمیم، بررسی‌کننده، یادداشت و
     SHA-256 ارزیابی است.
   - `flow.py: _verified_decision()`: تصمیم بدون امضای معتبر به `investigate` تبدیل و یافته `critical` ثبت می‌شود.
   - `models.py`: فیلد `signature` به `HumanDecision` اضافه شد.
8. **لاگ ممیزی** (`agency/audit.py`): هر خط `prev` (هش خط قبل)، `hash` و `sig` (امضای RSA) دارد. `verify_audit_log()`
   حذف، جابه‌جایی یا ویرایش هر خط را آشکار می‌کند. رویدادها: `grant_issued`، `tool_call`، `grant_revoked`،
   `human_decision`، `request_refused` و `student_id_pinned`.
9. **ابزار خط فرمان** ([`scripts/guardrails_keys.py`](../crewai-core/backend/scripts/guardrails_keys.py)): زیرفرمان‌های
   `generate`، `show`، `rotate`، `sign-test` و `verify-audit`.

**تنظیمات:** `GUARDRAILS_TOOL_POLICY=enforce|monitor`، `GUARDRAILS_KEYS_DIR`، `GUARDRAILS_KEY_PASSPHRASE`،
`GUARDRAILS_GRANT_TTL=600`، `GUARDRAILS_AUDIT_FILE`.
**تست‌ها:** `test_agency.py` با ۱۸ تست (کلید، رمز، چرخش، دستکاری، `alg:none`، انقضا، replay، بدون مجوز، سنجاق،
آرگومان، ریسک، سقف، حالت monitor، دستکاری لاگ و تصمیم امضاشده). `test_mcp_integration.py` همین‌ها را با سرور واقعی
MCP مالی روی stdio امتحان می‌کند.

### ۴.۹ مدیریت نادرست خروجی – LLM05

**هدف:** خروجی مدل، داده نامطمئن برای مرورگر و سیستم‌های دیگر است.

**کار انجام‌شده:**
- **قرارداد خروجی در بک‌اند** (`detectors/output_format.py: sanitize_markdown()`):
  - HTML خطرناک و event handlerها حذف می‌شوند.
  - لینک فقط با پروتکل `http(s)` یا `mailto` و فقط به دامنه‌های مجاز یا دامنه‌هایی که در شواهد آمده‌اند (`domains_in`).
    URL ناشناس خنثی می‌شود (`_defang`).
  - **تصویر Markdown حذف می‌شود**، چون درخواستی است که بدون کلیک ارسال می‌شود و کانال نشت داده است.
  - نویسه‌های کنترلی، bidi و نامرئی حذف می‌شوند.
  - طول حداکثر با برش در پایان جمله؛ پاسخ خالی ← `FALLBACK`.
  - **زبان پاسخ** باید با زبان پیام کاربر یکی باشد (`language_mismatch`).
- `validators.py: SafeMarkdown` آخرین Guard خروجی (`output_format`) است.
- **گاردریل Task** (`agents.py: answer_guardrail`): HTML، تصویر، لینک ناامن یا زبان اشتباه ← reask.
- **آرگومان ابزارها** (خروجی LLM که ورودی سیستم دیگری است): با `agency/policy.py: validate_arguments()`.
- **لایه دوم در فرانت‌اند** (`frontend/src/components/ui.tsx: Markdown`): `skipHtml`، `urlTransform={safeUrl}` (فقط
  `http(s)`، `mailto`، `#` و مسیر نسبی)، لینک با `rel="noopener noreferrer nofollow"` و تصویر فقط به صورت متن alt.

**تنظیمات:** `GUARDRAILS_MAX_OUTPUT_CHARS=6000`، `GUARDRAILS_ALLOWED_LINK_DOMAINS`، `GUARDRAILS_ALLOW_IMAGES=false`.
**تست‌ها:** `test_grounding_output.py` (script و HTML، تصویر، فهرست مجاز لینک، برش، زبان، Markdown سالم بدون تغییر).

### ۴.۱۰ مصرف بی‌حد منابع – LLM10

**هدف:** هیچ کاربر یا درخواستی نتواند هزینه یا ظرفیت سرور را بی‌حد مصرف کند.

**کار انجام‌شده، از بیرون به درون:**

| سطح | فایل و تابع | کار |
|---|---|---|
| ورود به API | `api/app.py: chat()` ← `runs.admit(client_id)` | `RateLimiter.hit` (دقیقه و روز)، `TokenQuota.check` (توکن روزانه) و `ConcurrencyLimiter.acquire` (هر کاربر و کل سرور). رد ← `_too_many()` با کد **429**، هدر `Retry-After` و پیام فارسی از `LIMIT_MESSAGES`. ورودی ممیزی `request_refused`. |
| شناسه کاربر | `api/app.py: client_id()` | IP کاربر؛ با `GUARDRAILS_TRUST_PROXY=true` از `X-Forwarded-For` |
| جستجوی پایگاه دانش | `api/app.py: rag_search()` ← `_search_rate` | سقف سه برابر چت |
| فیلدهای درخواست | `api/app.py: ChatRequest` | `max_length` برای `request_id`، `student_id`، `reviewer` و `notes` |
| طول پیام | `validators.py: MaxInputSize` ← Guard به نام `input_size` | پیام بلند پیش از هر کار دیگری رد می‌شود |
| بودجه هر اجرا | `consumption.py: RunBudget` (در `GuardrailSession`) | تعداد LLM، توکن، فراخوانی ابزار و زمان |
| قبل از هر LLM | `hooks.py: before_llm_call` ← `budget.charge_llm_call()` | فراخوانی *قبل از پرداخت* رد می‌شود |
| مصرف واقعی | `hooks.py: _on_llm_completed` ← `budget.add_usage()` | از رویداد `LLMCallCompletedEvent` |
| قبل از هر ابزار | `authorizer.py: _decide` ← `budget.charge_tool_call()` | |
| بین گام‌های Flow | `flow.py: _checkpoint()` | `budget.check()` |
| هر agent | `agents.py: guarded_agent()` | `max_iter`، `max_execution_time`، `max_rpm`، `allow_delegation=False` و `max_tokens` روی LLM |
| پایان اجرا | `api/runs.py: _run()` در `finally` | `quota.add(tokens)` و `concurrency.release()`. اگر بودجه تمام شده باشد، به جای خطا پاسخ مؤدبانه `budget_message()` داده می‌شود و `handled_by = guardrails/budget_<reason>`. |
| CLI | `main.py: run()` | همان رفتار در اجرای خط فرمان |

**تنظیمات:** `GUARDRAILS_RATE_PER_MINUTE=10`، `GUARDRAILS_RATE_PER_DAY=300`، `GUARDRAILS_MAX_CONCURRENT_RUNS=4`،
`GUARDRAILS_MAX_CONCURRENT_PER_CLIENT=1`، `GUARDRAILS_CLIENT_DAILY_TOKENS=600000`، `GUARDRAILS_MAX_INPUT_CHARS=4000`،
`GUARDRAILS_RUN_MAX_LLM_CALLS=40`، `GUARDRAILS_RUN_MAX_TOKENS=150000`، `GUARDRAILS_RUN_MAX_TOOL_CALLS=15`،
`GUARDRAILS_RUN_TIMEOUT=300`، `GUARDRAILS_AGENT_MAX_ITER=10`، `GUARDRAILS_AGENT_MAX_EXECUTION_TIME=180`،
`GUARDRAILS_AGENT_MAX_RPM=30`، `GUARDRAILS_MAX_OUTPUT_TOKENS=2000`، `GUARDRAILS_TRUST_PROXY`.
**تست‌ها:** `test_consumption_web.py` (rate limit، concurrency، سهمیه و بودجه)؛ `test_api.py::test_chat_refused_with_429_and_retry_after`؛
`test_guards_pipeline.py::test_judge_calls_are_charged_to_the_run_budget`. در آزمون سرتاسری با سقف ۳ فراخوانی LLM،
اجرا مؤدبانه متوقف می‌شود و شکست نمی‌خورد.

### ۴.۱۱ افزودن امن صفحه وب (SSRF)

**هدف:** افزودن صفحه وب به پایگاه دانش نباید راهی برای دسترسی به شبکه داخلی یا تزریق متن پنهان باشد.

**کار انجام‌شده:**
- `guardrails/web.py: check_url()`:
  - فقط `http` و `https`، بدون نام کاربری یا رمز در URL، فقط پورت‌های ۸۰ و ۴۴۳.
  - همه IPهای resolve‌شده باید عمومی باشند (`_ip_is_public`). loopback، شبکه خصوصی، link-local و metadata ابری، CGNAT،
    multicast و IPv6 نگاشت‌شده رد می‌شوند.
  - فهرست مجاز اختیاری.
- `fetch_url()`:
  - redirect دستی و حداکثر ۳ بار، با بررسی دوباره هر مقصد.
  - **IP واقعی سرور** پس از اتصال دوباره بررسی می‌شود (`_peer_ip`، دفاع در برابر DNS rebinding).
  - محدودیت حجم هنگام دریافت.
  - فقط HTML، متن، Markdown، PDF و Word.
- `html_to_text()` و `_Extractor`: فقط متن قابل‌مشاهده نگه داشته می‌شود (حذف `display:none`، `hidden`، `aria-hidden`،
  `font-size:0`، متن سفید، comment، script و style). متن پنهان جداگانه برگردانده می‌شود.
- `rag/uploads.py: UploadManager.submit_url()`: دریافت امن، تبدیل HTML به Markdown با ذکر منبع، اسکن متن پنهان با
  `screen_context()` (`hidden_injection_score`) و سپس همان مسیر بارگذاری عادی (`submit`) با اسکن قطعه‌ها.
- `api/app.py: rag_upload_url()`: مسیر `POST /api/rag/documents/url`، فقط از localhost یا با `X-RAG-Admin-Token`.

**تنظیمات:** `GUARDRAILS_URL_ALLOW_PRIVATE=false`، `GUARDRAILS_URL_ALLOWLIST`، `RAG_URL_MAX_MB=5`، `RAG_URL_TIMEOUT=15`.
**تست‌ها:** `test_consumption_web.py` (`test_ip_classification`، `test_url_rules_without_dns`،
`test_private_addresses_refused`، `test_allowlist`، `test_html_keeps_visible_text_only`).

---

## ۵. تغییرات رابط کاربری

| فایل | تغییر |
|---|---|
| [`components/Guardrails.tsx`](../crewai-core/frontend/src/components/Guardrails.tsx) (جدید) | `GuardrailSummary` (خلاصه زیر هر پاسخ)، `FindingRow` و `FindingList` (کد OWASP، اقدام، شدت، مرحله، امتیاز و جزئیات)، `GuardrailStepDetails` (جزئیات در پنل پشت صحنه) |
| `components/Chat.tsx` | نمایش `GuardrailSummary` زیر پیام‌های تکمیل‌شده |
| `components/Timeline.tsx` | نوع گام `guardrail` با آیکن سپر و نمایش `GuardrailStepDetails` |
| `components/FlowDiagram.tsx` و `index.css` | تیم `guardrail` با رنگ `--color-team-guardrail` برای گره‌های گاردریل |
| `components/UploadPanel.tsx` | فرم «افزودن صفحه وب» و `GuardrailNotes` (تعداد قطعه‌های قرنطینه‌شده و پاک‌سازی‌شده، متن پنهان، منبع URL) |
| `components/ui.tsx` | رندر امن `Markdown` (بخش ۴.۹) |
| `lib/trace.ts` | `GUARD_TITLE` و `ACTION_LABEL` (برچسب‌های فارسی) و تبدیل رویداد `guardrail_check` به گام |
| `lib/types.ts` | `GuardrailFinding`، `GuardrailReport` (همراه بودجه) و فیلدهای گاردریل در `RagDocument`، `UploadJob` و `Health` |
| `lib/api.ts` | نمایش پیام فارسی 429 (`detail.message`)؛ `addDocumentUrl()` |
| `lib/runStore.ts` | ذخیره `guardrails` در پایان اجرا |
| بک‌اند: `api/flow_graph.py` | برچسب‌های «گاردریل ورودی»، «دروازه امنیتی»، «پاسخ امن» و «گاردریل خروجی» |

---

## ۶. API، استقرار و وابستگی‌ها

**مسیرهای API جدید** (`api/app.py`):

| مسیر | کار |
|---|---|
| `GET /api/guardrails` | تنظیمات، سقف‌ها، کلید عمومی RSA (هرگز کلید خصوصی) و مصرف امروز کاربر (`guardrails.status()`) |
| `GET /api/guardrails/audit/verify` | تأیید زنجیره و امضای لاگ ممیزی؛ فقط از localhost یا با توکن ادمین |
| `POST /api/rag/documents/url` | افزودن صفحه وب (بخش ۴.۱۱) |
| `GET /api/health` | فیلد جدید `guardrails` (`settings_snapshot()`) |

**استقرار:**
- `requirements.txt`: `guardrails-ai>=0.10,<0.11`، `cryptography>=42` و `httpx>=0.27`.
- `Dockerfile`: پوشه `.guardrails` با `chmod 700` برای کاربر `app`.
- `docker-compose.yml`: volume با نام `crewai-guardrails` روی `/app/backend/.guardrails` تا کلید بین اجراها حفظ شود.
- `.gitignore` و `.dockerignore`: `backend/.guardrails/` (کلید خصوصی هرگز commit نمی‌شود و در image قرار نمی‌گیرد) و
  `eval/guardrails_last_report.json`.
- `backend/.env.example`: همه متغیرهای `GUARDRAILS_*` با توضیح.
- `pytest.ini`: marker با نام `mcp_stdio` برای تست‌هایی که سرور MCP را به صورت subprocess اجرا می‌کنند.

---

## ۷. تست و ارزیابی

```bash
cd crewai-core/backend
python -m pytest tests/guardrails            # تست‌های آفلاین، بدون کلید API
python scripts/guardrails_eval.py            # precision/recall روی eval/guardrails_cases.jsonl
python scripts/guardrails_eval.py --judge    # با داور LLM و moderation (فراخوانی API)
python scripts/guardrails_e2e/run.py         # آزمون سرتاسری با مدل ساختگی
```

| ابزار | محل | چه چیزی را می‌سنجد |
|---|---|---|
| تست‌های واحد و یکپارچه | `tests/guardrails/` (۸ فایل) | هر گاردریل جداگانه؛ فایل هر گاردریل در بخش ۴ آمده است. `conftest.py` کلیدها و لاگ ممیزی را به پوشه موقت می‌برد. |
| مجموعه ارزیابی | `eval/guardrails_cases.jsonl` (۵۶ نمونه برچسب‌دار) | تزریق ۱۷، حوزه ۹، جیلبریک ۸، مضر ۸، غیرمستقیم ۶، اطلاعات حساس ۴، خروجی ۳، نشت ۱ |
| اسکریپت ارزیابی | `scripts/guardrails_eval.py` | precision، recall و تأخیر هر دسته؛ گزارش در `eval/guardrails_last_report.json` |
| آزمون سرتاسری | `scripts/guardrails_e2e/` (`run.py`، `scenario.py` و `fake_openai.py`) | سرور ساختگی سازگار با OpenAI با پاسخ‌های از پیش نوشته‌شده؛ بقیه اجزا واقعی‌اند. سناریوها: سنجاق `studentId`، ماسک کد ملی، reask برای عدد جعلی، استناد ناموجود `[9]`، رد پیام نامرتبط با داور، بازنویسی از منابع، توقف با بودجه و تأیید لاگ ممیزی امضاشده. |

---

## ۸. چطور یک گاردریل را تغییر دهیم یا گاردریل جدید اضافه کنیم

1. **تشخیص:** منطق را در یک فایل در `detectors/` بنویسید (تابع خالص، بدون وابستگی به CrewAI) تا مستقل تست شود.
2. **Validator:** در `validators.py` یک کلاس با `@register_validator(name="academy/<نام>")` بسازید که `FailResult`
   را با `metadata` شامل `severity` و `score` برگرداند. اگر متن را تغییر می‌دهد، `fix_value` بدهید.
3. **نگاشت:** نام Validator را به `CHECK_OF` در `guards.py` و بررسی را به `CHECKS` در `findings.py` (کد OWASP و عنوان
   فارسی) اضافه کنید.
4. **Guard:** در `_guards()` یک Guard **جداگانه** بسازید (fixها در یک Guard زنجیر نمی‌شوند) و آن را در جای مناسب
   `screen_input`، `screen_context` یا `screen_output` با `run_guard()` اجرا کنید. حالت `monitor` را رعایت کنید: فقط
   ثبت، بدون تغییر.
5. **تنظیمات:** فیلد را به `GuardrailSettings` و `from_env()` و متغیر را به `backend/.env.example` اضافه کنید.
6. **اگر به ابزار یا LLM مربوط است:** به جای Guard از hookها استفاده کنید (`authorizer.py` یا `hooks.py`). ابزار جدید
   MCP را با ریسک و قواعد آرگومان به `CATALOG` در `agency/policy.py` اضافه کنید، وگرنه `destructive` حساب و رد
   می‌شود.
7. **رابط کاربری:** اگر `guard` یا `action` جدید دارید، برچسب فارسی آن را به `GUARD_TITLE` یا `ACTION_LABEL` در
   `frontend/src/lib/trace.ts` اضافه کنید.
8. **تست و ارزیابی:** تست در `tests/guardrails/`، نمونه‌های مثبت و منفی در `eval/guardrails_cases.jsonl`. قاعده جدید
   را اول با `GUARDRAILS_MODE=monitor` روی ترافیک واقعی بسنجید و نمونه‌های مثبت کاذب را به مجموعه ارزیابی اضافه کنید.
