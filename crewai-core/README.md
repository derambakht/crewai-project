# سیستم پشتیبانی فنی، حقوقی، مالی و منابع انسانی با CrewAI

یک پروژه نمونه که با **CrewAI Flow** پیام دانشجو را دریافت می‌کند، نوع آن را تشخیص می‌دهد و
به تیم مناسب (فنی، حقوقی، مالی یا منابع انسانی) می‌فرستد. تیم‌های مالی و منابع انسانی داده‌ها را از
**MCP hub سازمان** می‌گیرند.

پروژه دو بخش دارد: **`backend/`** (Python + CrewAI + FastAPI) و **`frontend/`** (React + Tailwind CSS)
که یک چت‌بات کامل با نمایش زنده و شماتیک مراحل پشت صحنه هر درخواست و فراخوانی ابزارهای MCP است.

## معماری

```
پیام دانشجو
    │
    ▼
IntakeCrew ── intake_agent  (فنی؟ شکایت؟ مالی؟ منابع انسانی؟ + استخراج شماره دانشجویی از پیام)
    │
    ├── technical ──► TechnicalCrew
    │                   support_agent   (بررسی سوال و انتخاب کارشناس)   + RAG: platform
    │                     ├── database ──► database_agent              + RAG: database, platform
    │                     └── network  ──► network_agent               + RAG: network, platform
    │
    ├── complaint ──► LawCrew
    │                   complaint_analyst (بررسی وضعیت شکایت)
    │                     ├── dissatisfaction      (دلخوری)        ──┐
    │                     ├── refund_request       (درخواست وجه)    ──┼─► legal_advisor (پاسخ نهایی) + RAG: policy
    │                     └── instructor_dismissal (اخراج استاد)     │
    │                              └──► 👤 بررسی انسانی (تصمیم نهایی) ─┘
    │
    ├── finance ───► دریافت و اعتبارسنجی شماره دانشجویی
    │                   ├── نامعتبر (۳ بار) ──► پاسخ «شماره دانشجویی لازم است»
    │                   └── معتبر ──► FinanceCrew
    │                                  finance_analyst ──MCP──► MCP hub › local-mcp-5200 (سیستم مالی)
    │                                    (وضعیت مالی / لیست پرداخت‌ها / لیست اقساط)
    │                                  finance_advisor (پاسخ نهایی)
    │
    └── hr ────────► HRCrew
                       hr_analyst ──MCP──► MCP hub › hr-system (سیستم منابع انسانی، فقط خواندنی)
                         (کارمندان / دپارتمان‌ها / مرخصی‌ها / گزارش خلاصه)
                       hr_responder (پاسخ نهایی)
```

- **۱۰ agent** در ۵ crew: `intake_agent` | `support_agent`، `database_agent`، `network_agent` |
  `complaint_analyst`، `legal_advisor` | `finance_analyst`، `finance_advisor` | `hr_analyst`، `hr_responder`
- مسیریابی با `@router` در Flow و خروجی ساختاریافته (Pydantic) انجام می‌شود، پس قطعی و قابل تست است.
- در حالت **اخراج استاد** هیچ agentی تصمیم نمی‌گیرد؛ Flow متوقف می‌شود و انسان یکی از گزینه‌های
  `approve` / `reject` / `investigate` را انتخاب می‌کند.
- پاسخ‌ها به زبان پیام دانشجو (فارسی یا انگلیسی) نوشته می‌شوند.

## پایگاه دانش (RAG فارسی)

تحلیل و طراحی کامل: [`docs/rag-design.md`](docs/rag-design.md). کد: `backend/support_system/rag/`.

```
پرسش ─► نرمال‌سازی فارسی ─► گسترش پرسش (۲ بازنویسی رسمی + ۱ ترجمه انگلیسی)
      ─► Semantic Search (embedding)  ┐
      ─► Keyword Search (BM25 فارسی)  ┴─► RRF ─► Rerank (bge-reranker-v2-m3) ─► آستانه ─► top 5 با منبع
```

- **متن فارسی:** `ي/ى`→`ی`، `ك`→`ک`، ارقام فارسی/عربی/لاتین یکسان، حذف اعراب، تطویل و کاراکترهای نامرئی،
  حروف Presentation Form (PDF)، اصلاح نیم‌فاصله (`می شود`→`می‌شود`، `کتاب ها`→`کتاب‌ها`). اعداد، تاریخ‌ها،
  نسخه‌ها، IP، URL و کدهایی مثل `ERR-504` هیچ‌وقت شکسته نمی‌شوند. متن PDFهای فارسی (که به ترتیب بصری
  استخراج می‌شود) به ترتیب منطقی برمی‌گردد.
- **تکه‌بندی ساختارمحور:** بر اساس سرتیترها و جمله‌ها (۸۰۰ تا ۱۲۰۰ کاراکتر)، جدول‌ها با سطر عنوان، و مسیر بخش
  (`ماده ۳ › تبصره ۱`) برای ذکر منبع.
- **دیتابیس برداری:** در `APP_ENV=development` یک **Qdrant محلی روی دیسک** (`backend/.rag/qdrant`، بدون سرور)
  و در `APP_ENV=production` **Qdrant سرور** (`QDRANT_URL` الزامی). هر نقطه یک بردار dense (Semantic Search)
  و یک بردار sparse (BM25، با IDF خود Qdrant) دارد. ایندکس idempotent است: فقط اسناد جدید یا تغییرکرده
  embedding می‌شوند.
- **اتصال به Flow:** مراحل `triage_technical`، `solve_technical` و `write_legal_response` قبل از اجرای crew
  با پیام دانشجو جستجو می‌کنند و گزیده‌ها را با `{kb_context}` به task می‌دهند. agentها ابزار
  `search_knowledge_base` هم دارند. سیاست بازگشت وجه از backstory به سند `knowledge/fa/refund_policy.md`
  منتقل شد.
- **اسناد:** در `backend/knowledge/manifest.yaml` با دامنه (`platform`، `database`، `network`، `policy`).
  نمونه‌های فارسی: آیین‌نامه بازگشت وجه (Markdown)، آیین‌نامه آزمون و گواهی‌نامه (PDF فارسی)، پرسش‌های
  متداول فنی (Markdown).

```bash
cd backend
python scripts/rag_ingest.py                          # ایندکس اسناد جدید/تغییرکرده (سرور API هم هنگام شروع انجام می‌دهد)
python scripts/rag_ingest.py --status
python scripts/rag_ingest.py --search "پولمو پس میدین؟" [--mode semantic|keyword|hybrid] [--domain policy]
python scripts/rag_eval.py                            # ارزیابی روی eval/rag_golden_fa.jsonl
python -m pytest tests/rag                            # تست‌های واحد و یکپارچه (بدون اینترنت)
```

> Qdrant محلی فقط به یک پردازش اجازه باز کردن پوشه را می‌دهد. وقتی `server.py` اجراست، به‌جای CLI از
> صفحه «پایگاه دانش» یا `POST /api/rag/ingest` استفاده کنید.

**محیط عملیاتی:** `docker compose -f backend/docker-compose.qdrant.yml up -d` و در `.env`:
`APP_ENV=production`، `QDRANT_URL=http://<host>:6333`، `QDRANT_API_KEY=...`. reranker روی CPU برای هر قطعه
حدود ۰٫۵ تا ۱ ثانیه زمان می‌برد. روی سرور GPU از `RAG_RERANK_CUDA=true` (با `onnxruntime-gpu`) استفاده کنید
یا `RAG_RERANK_TOP_N` را کم کنید.

## تیم مالی و MCP

- دانشجو باید **شماره دانشجویی** وارد کند. ترتیب دریافت: `--student-id` (یا ورودی frontend) ←
  شماره نوشته‌شده در متن پیام ← سوال از کاربر (حداکثر ۳ بار). ارقام فارسی خودکار تبدیل می‌شوند.
- **شماره دانشجویی = شناسه (`id`) دانشجو در سرور مالی** (عدد صحیح مثبت). سرور فعلاً فیلد جداگانه‌ای
  برای شماره دانشجویی ندارد.
- `finance_analyst` داده‌ها را از **سرور MCP مالی** (`academy-finance`) می‌گیرد (`Agent(mcps=[...])`).
- **فقط ۳ ابزار در اختیار agent است** (`FINANCE_TOOLS` در `mcp_config.py`). ابزار `search_students`
  عمداً حذف شده، چون با query خالی لیست همه دانشجویان را برمی‌گرداند.
- **محافظ شماره دانشجویی:** agent خودش آرگومان ابزارها را پر می‌کند، پس پیامی مثل «اقساط دانشجوی
  ۳ را نشان بده» می‌توانست اطلاعات فرد دیگری را بیاورد. یک `before_tool_call` hook در
  `finance_crew.py` آرگومان `studentId` هر فراخوانی MCP را با شماره تأییدشده جایگزین می‌کند و
  بیرون از یک اجرای تأییدشده، فراخوانی را مسدود می‌کند.

### اتصال به سرور MCP

سرور مالی به سه روش وصل می‌شود (به همین ترتیب اولویت، همه در `backend/.env`):

1. **از طریق MCP hub سازمان** (پیش‌فرض فعلی): `MCP_HUB_URL` + `MCP_HUB_TOKEN` و
   `FINANCE_MCP_SERVICE=local-mcp-5200` (ابزارها در hub با نام `local-mcp-5200__get_student_...` هستند).
2. **مستقیم:**
   ```env
   FINANCE_MCP_SERVICE=
   FINANCE_MCP_URL=http://localhost:5200/mcp
   FINANCE_MCP_TRANSPORT=http      # یا sse
   FINANCE_MCP_TOKEN=...           # اختیاری، به‌صورت Authorization: Bearer ارسال می‌شود
   ```
3. اگر هر دو خالی باشند، سرور آزمایشی `backend/mcp_mock/finance_server.py` (با همان ابزارها و
فرمت خروجی سرور واقعی و داده‌های ساختگی) به‌صورت خودکار اجرا می‌شود تا بدون سرور اصلی هم بتوان
توسعه داد. دانشجویان آزمایشی: `1` (خوش‌حساب)، `2` (قسط معوق و پرداخت ناقص)، `3` (تسویه کامل).

### ابزارهای سرور MCP مالی

| ابزار | ورودی | خروجی |
|---|---|---|
| `get_student_financial_status` | `studentId: int` | کل شهریه، پرداخت‌شده، مانده، مبلغ و تعداد اقساط معوق، وضعیت، قسط بعدی، خلاصه هر دوره |
| `get_student_payments` | `studentId: int` | پرداخت‌ها (جدیدترین اول): مبلغ، تاریخ شمسی، روش پرداخت، شماره پیگیری، قسط مربوطه |
| `get_student_installments` | `studentId: int`، `status?` | اقساط با وضعیت `Paid` / `PartiallyPaid` / `Pending` / `Overdue`، سررسید شمسی، مانده، روزهای تأخیر |
| `search_students` | `query?` | ❌ در اختیار agent قرار نمی‌گیرد |

- دانشجوی ناموجود: خطای ابزار با پیام «دانشجویی با شناسه X پیدا نشد.»
- اگر تیم سرور نام پارامتر `studentId` را تغییر دهد، hook در `finance_crew.py` هم باید به‌روز شود.

> شماره دانشجویی به‌تنهایی احراز هویت نیست (شناسه‌هایی مثل ۱، ۲، ۳ به‌راحتی حدس زده می‌شوند).
> در نسخه frontend باید شماره از کاربر لاگین‌شده گرفته شود و ترجیحاً سرور MCP هم با توکن،
> دسترسی را محدود کند.

## MCP hub سازمان و تیم منابع انسانی

MCP hub یک endpoint واحد است که ابزارهای چند سرویس را با نام `<service>__<tool>` ارائه می‌دهد:

```env
MCP_HUB_URL=http://localhost:3000/mcp
MCP_HUB_TOKEN=...                  # Authorization: Bearer <token>
FINANCE_MCP_SERVICE=local-mcp-5200 # سرویس مالی در hub
HR_MCP_SERVICE=hr-system           # سرویس منابع انسانی در hub
```

- اتصال در `backend/support_system/mcp_hub.py` است: `hub_server(service, tools)` یک
  `MCPServerHTTP` می‌سازد که با `tool_filter` **فقط ابزارهای مجاز همان سرویس** را به agent می‌دهد.
- **تیم منابع انسانی** (`HRCrew`): `hr_analyst` با ابزارهای `hr-system` جستجو می‌کند (مثلاً اول
  کارمند را با نام پیدا می‌کند و بعد با شناسه‌اش سابقه مرخصی را می‌خواند) و `hr_responder` پاسخ را می‌نویسد.
- **فقط ابزارهای خواندنی** (`HR_TOOLS` در `crews/hr_crew/mcp_config.py`): گزارش خلاصه، دپارتمان‌ها،
  کارمندان، مرخصی‌ها. ابزارهای تغییر داده (استخدام، ویرایش، پایان همکاری، حذف، ثبت/تأیید/رد مرخصی)
  عمداً به agent داده نمی‌شوند تا یک پیام چت نتواند داده‌ای را تغییر دهد.
- اگر `MCP_HUB_URL` خالی باشد، مسیر HR پاسخ «سیستم منابع انسانی متصل نیست» می‌دهد.
- اضافه کردن سرویس دیگر از hub: یک crew با `mcps=[hub_server("<service>", {...ابزارها})]` بسازید.

## گاردریل‌ها (Guardrails AI)

مستندات کامل: [`docs/guardrails.md`](../docs/guardrails.md) در ریشه مخزن. کد: `backend/support_system/guardrails/`.

```
پیام ─► rate limit/سهمیه (API) ─► screen_input ─► Flow و crewها ─► screen_output ─► پاسخ
            LLM10                  LLM01/02/10       │                LLM02/05/07/09
                                                     ├─ RAG: اسکن قطعه‌ها در ایندکس و گزیده‌ها در بازیابی (LLM01/04/08)
                                                     ├─ ابزارها: مجوز امضاشده RSA-2048 (PS256) + ماسک فیلدهای حساس (LLM06/02)
                                                     ├─ LLM: بودجه هر اجرا در before_llm_call (LLM10)
                                                     └─ Task guardrail: عدد/استناد بی‌پشتوانه ← اصلاح توسط agent (LLM09)
```

| # | گاردریل | Validator (Guardrails AI) |
|---|---|---|
| 1 | تزریق پرامپت | `academy/prompt_injection` |
| 2 | تزریق غیرمستقیم (PDF، Word، صفحه وب، داده ابزار) | `academy/indirect_injection` |
| 3 | جیلبریک | `academy/jailbreak` |
| 4 | توهم | `academy/grounded` + گاردریل Task در CrewAI |
| 5 | اطلاعات حساس | `academy/sensitive_info` + ماسک فیلدهای خروجی ابزار |
| 6 | محتوای مضر | `academy/harmful_content` (OpenAI moderation + واژه‌نامه محلی) |
| 7 | خروج از حوزه | `academy/scope` |
| 8 | اختیارات بیش از حد | مجوز ابزار امضاشده RSA-2048، سیاست آرگومان، لاگ ممیزی و تصمیم انسانی امضاشده |
| 9 | مدیریت خروجی | `academy/safe_markdown` + رندر امن در فرانت‌اند |
| 10 | مصرف بی‌حد | `academy/max_input_size`، rate limit، سهمیه توکن، بودجه اجرا، سقف agentها |

```bash
cd backend
python -m pytest tests/guardrails             # تست‌های آفلاین
python scripts/guardrails_eval.py             # ارزیابی روی eval/guardrails_cases.jsonl
python scripts/guardrails_keys.py show        # کلید RSA-2048 (در اولین اجرا خودکار ساخته می‌شود)
```

## ساختار پروژه

```
backend/                          Python: CrewAI + API
  main.py                         نقطه ورود CLI
  server.py                       نقطه ورود API (FastAPI) برای frontend
  api/
    app.py                        مسیرهای HTTP (چت، اجراها، SSE، MCP، گفتگوها)
    runs.py                       اجرای SupportFlow در پس‌زمینه + human-in-the-loop از طریق UI
    trace.py                      Event Listener روی Event Bus در CrewAI ← رویدادهای پشت صحنه
    flow_graph.py                 گراف Flow (از build_flow_structure خود CrewAI) + برچسب‌ها
    mcp_registry.py               سرورهای MCP قابل فراخوانی از UI
    store.py                      ذخیره گفتگوها و trace اجراها (JSON در backend/data)
  support_system/
    flow.py                       SupportFlow: اتصال crewها و مسیریابی
    models.py                     مدل‌های Pydantic (خروجی taskها و state)
    human_review.py               مرحله بررسی انسانی (کنسول؛ در API با UI جایگزین می‌شود)
    student_identity.py           دریافت و اعتبارسنجی شماره دانشجویی
    samples.py                    پیام‌های نمونه (CLI و UI)
    crews/
      intake_crew/                agent مسیریاب
      technical_crew/             تیم فنی (۳ agent + knowledge)
      law_crew/                   تیم حقوقی
      finance_crew/               تیم مالی (۲ agent + MCP)
        mcp_config.py             تنظیمات اتصال به سرور MCP مالی (hub / مستقیم / mock)
      hr_crew/                    تیم منابع انسانی (۲ agent + MCP hub)
        mcp_config.py             ابزارهای مجاز (فقط خواندنی) سرویس hr-system
    mcp_hub.py                    اتصال به MCP hub سازمان و فیلتر ابزارها برای هر سرویس
        config/agents.yaml, tasks.yaml   ← تعریف نقش‌ها و پرامپت‌ها
    guardrails/                   گاردریل‌ها (Guardrails AI + hookهای CrewAI) - docs/guardrails.md
      validators.py, guards.py    Validatorها و Guardهای ورودی / context / خروجی
      detectors/                  تشخیص‌دهنده‌های آفلاین فارسی/انگلیسی
      agency/                     کلید RSA-2048، مجوز امضاشده ابزار، hook ابزار، لاگ ممیزی
      consumption.py, web.py      سقف مصرف؛ دریافت امن صفحه وب (SSRF)
    rag/                          پایگاه دانش (RAG فارسی)
      persian/                    نرمال‌سازی، توکن‌ساز، جمله‌بندی، ایست‌واژه‌ها
      loaders.py, chunker.py      خواندن md/txt/pdf (با اصلاح متن RTL) و تکه‌بندی ساختارمحور
      embeddings.py, sparse.py    Semantic Search (dense) و BM25 فارسی (sparse)
      store.py                    Qdrant محلی (development) / سرور (production)
      query_expansion.py          بازنویسی رسمی و ترجمه پرسش
      reranker.py                 bge-reranker-v2-m3 / LLM / none
      service.py                  ایندکس idempotent و پایپ‌لاین جستجو + رویدادهای rag_search_*
      formatting.py, tool.py      {kb_context} با منبع و ابزار search_knowledge_base
  knowledge/                      اسناد پایگاه دانش + manifest.yaml (دامنه هر سند)
  scripts/rag_ingest.py, rag_eval.py, generate_persian_pdf.py
  eval/rag_golden_fa.jsonl        پرسش‌های طلایی ارزیابی بازیابی
  tests/rag/                      تست‌های pytest
  docker-compose.qdrant.yml       Qdrant سرور برای محیط عملیاتی
  mcp_mock/finance_server.py      سرور MCP مالی آزمایشی
  scripts/generate_knowledge_pdfs.py   ساخت PDFهای نمونه
  requirements.txt, .env.example
frontend/                         React 19 + TypeScript + Tailwind CSS 4 (Vite)
  src/
    App.tsx                       چیدمان: گفتگوها | چت | پنل پشت صحنه
    components/
      Chat.tsx                    پیام‌ها، پیشرفت زنده، کارت‌های ورودی انسانی، ورودی پیام
      TracePanel.tsx              پنل «پشت صحنه»: نمودار جریان، مراحل اجرا، State، رویدادها
      FlowDiagram.tsx             نمودار شماتیک Flow (React Flow + dagre)
      Timeline.tsx                درخت مراحل (Flow ← Crew ← Task ← Agent ← LLM/ابزار/MCP) و جزئیات
      McpBrowser.tsx              سرورها و ابزارهای MCP
      McpToolRunner.tsx           فرم فراخوانی ابزار (از روی JSON Schema) و نمایش نتیجه
      McpRoute.tsx                مسیر هر فراخوانی (Agent › hub › سرویس › ابزار) و پنل داده‌های دریافتی
      DataView.tsx                نمایش داده‌ها: جدول (جستجو، مرتب‌سازی، صفحه‌بندی) و کارت جزئیات
      Sidebar.tsx                 لیست گفتگوها، جستجو، تغییر نام، حذف، حالت تیره
    lib/
      api.ts, types.ts            ارتباط با backend
      runStore.ts                 دریافت رویدادهای زنده (SSE) هر اجرا
      trace.ts                    ساخت درخت مراحل و وضعیت گره‌های Flow از روی رویدادها
```

## نصب و اجرا

### ۱) Backend

```bash
cd backend
python -m venv .venv               # یا: uv venv .venv
.venv\Scripts\activate             # لینوکس/مک: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env             # لینوکس/مک: cp .env.example .env
```

کلید OpenAI را در `backend/.env` قرار دهید (`OPENAI_API_KEY=...`). این کلید علاوه بر LLM برای ساخت
embedding فایل‌های PDF هم استفاده می‌شود. `main.py` و `server.py` خودشان پوشه کاری را روی `backend/`
تنظیم می‌کنند تا CrewAI پوشه `knowledge/` را پیدا کند.

> اگر سرور MCP مالی واقعی در دسترس نیست، `FINANCE_MCP_URL` را در `.env` خالی بگذارید تا سرور
> آزمایشی به‌طور خودکار اجرا شود.

```bash
python server.py                   # API روی http://127.0.0.1:8010  (مستندات: /docs)
```

### ۲) Frontend

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173  (درخواست‌های /api به پورت 8010 پروکسی می‌شوند)
```

نسخه production: با `npm run build` پوشه `frontend/dist` ساخته می‌شود و از آن به بعد `python server.py`
رابط کاربری را هم روی همان آدرس `http://127.0.0.1:8010` سرو می‌کند.

### CLI (بدون UI)

```bash
cd backend
python main.py --sample database         # مشکل دیتابیس (پیشرفت دوره و گواهی)
python main.py --sample network          # مشکل شبکه (بافر ویدیو / timeout)
python main.py --sample dissatisfaction  # شکایت - دلخوری
python main.py --sample refund           # شکایت - درخواست بازگشت وجه
python main.py --sample dismissal        # شکایت - اخراج استاد (نیاز به تصمیم انسانی)
python main.py --sample finance          # مالی - شماره دانشجویی داخل پیام است
python main.py --sample installments     # مالی - شماره دانشجویی پرسیده می‌شود
python main.py --sample installments --student-id 2

python main.py -m "متن پیام دلخواه" [--student-id 1]
python main.py                           # پیام را از ورودی می‌خواند
python main.py --plot                    # نمودار HTML از Flow
```

## رابط کاربری وب

### چت‌بات

- چند گفتگو با تاریخچه ماندگار (جستجو، تغییر نام، حذف)، پیام‌های نمونه، پاسخ Markdown (جدول، لیست)،
  کپی پاسخ، تلاش دوباره در صورت خطا، حالت تیره و چیدمان راست‌به‌چپ.
- **شماره دانشجویی** در بالای صفحه نقش «کاربر لاگین‌شده» را دارد و به Flow داده می‌شود؛ شماره‌ای که
  Flow تأیید کند برای ادامه گفتگو ذخیره می‌شود.
- دو پیام قبلی گفتگو به‌عنوان زمینه به crewها داده می‌شود تا سؤال‌های ادامه‌دار معنا داشته باشند.
- **داده‌های دریافت‌شده از سیستم‌ها:** زیر هر پاسخ، نتیجه هر فراخوانی MCP (یک تب برای هر فراخوانی)
  با کامپوننت‌های `DataView` نمایش داده می‌شود:
  - **جدول (grid)** برای لیست‌ها: جستجو، مرتب‌سازی با کلیک روی ستون، صفحه‌بندی، ستون‌های مهم (ایمیل،
    تلفن و شناسه‌ها در جزئیات هر ردیف)، و با کلیک روی هر ردیف، کارت جزئیات کامل آن.
  - **کارت جزئیات (details)** برای یک رکورد: سربرگ با نام، سمت/دپارتمان و وضعیت، و فیلدها در کارت‌های
    جدا؛ زیرمجموعه‌ها (مثل اقساط یک دانشجو یا آمار هر دپارتمان) به‌صورت جدول.
  - نام فیلدها فارسی (`FIELD_LABELS`)، وضعیت‌ها به‌صورت برچسب رنگی (فعال، در مرخصی، معوق…)، تاریخ‌ها
    به تقویم شمسی و مبالغ با جداکننده هزارگان.
- **سرویس‌ها و ابزارهای MCP فراخوانی‌شده:** برای هر پاسخ مشخص است کدام agent، از کدام hub و سرویس،
  کدام ابزار را با چه آرگومانی و در چه مدتی فراخوانده (این لیست همراه پیام ذخیره می‌شود).
- **Human-in-the-loop:** وقتی Flow شماره دانشجویی لازم دارد یا درخواست اخراج استاد به بررسی انسانی
  می‌رسد، اجرای Flow منتظر می‌ماند و یک کارت در چت ظاهر می‌شود (ورود شماره / تصمیم approve، reject،
  investigate). توابع کنسولی `student_id_provider` و `reviewer` در API با نسخه UI جایگزین شده‌اند
  (`backend/api/runs.py`)؛ کد Flow تغییری نکرده است.

### پشت صحنه هر درخواست (Event Listener در CrewAI)

CrewAI برای هر قدم یک رویداد روی **Event Bus** خود منتشر می‌کند. `backend/api/trace.py` یک
`BaseEventListener` ثبت می‌کند که این رویدادها را می‌گیرد و از طریق **SSE** (`/api/runs/{id}/stream`)
به‌صورت زنده به UI می‌فرستد:

| رویداد CrewAI | در UI |
|---|---|
| `FlowStarted/Finished`، `MethodExecutionStarted/Finished/Failed` | گره‌های نمودار Flow و مسیر router انتخاب‌شده |
| `CrewKickoff*`، `TaskStarted/Completed`، `AgentExecution*` | Crew ← Task ← Agent با پرامپت و خروجی |
| `LLMCallStarted/Completed/Failed` | پیام‌های ارسالی به مدل، پاسخ و مصرف توکن |
| `ToolUsage*` | ابزارهای فراخوانی‌شده توسط agent |
| `MCPConnection*`، `MCPToolExecution*` | اتصال و فراخوانی ابزارهای MCP با مسیر کامل **Agent › hub › سرویس › ابزار**، آرگومان و نتیجه (جدول/جزئیات) |
| `rag_search_*` (رویداد سفارشی پایپ‌لاین RAG) | جستجو در پایگاه دانش: پرسش نرمال‌شده، بازنویسی‌ها، کلیدواژه‌ها، رتبه هر نامزد در شاخه معنایی/کلیدواژه‌ای/RRF، امتیاز rerank و زمان هر مرحله |

- ساختار درختی از فیلدهای `parent_event_id` و `started_event_id` خود CrewAI ساخته می‌شود و هر رویداد
  با یک `ContextVar` به درخواست مربوطش نسبت داده می‌شود، پس درخواست‌های هم‌زمان قاطی نمی‌شوند.
- نمودار جریان مستقیماً از `build_flow_structure` (همان داده `flow.plot()`) ساخته می‌شود و همیشه با
  `flow.py` هماهنگ است.
- پنل «پشت صحنه» چهار نما دارد: **نمودار جریان** (گره فعال، مسیر طی‌شده، agentها، تعداد فراخوانی
  LLM/MCP/PDF)، **مراحل اجرا** (درخت با زمان هر مرحله و جزئیات پرامپت/پاسخ/آرگومان/نتیجه)، **State**
  نهایی Flow و **رویدادهای خام**. trace هر اجرا در `backend/data/runs/` ذخیره می‌شود.

### فراخوانی MCP

- صفحه **«سرورها و ابزارهای MCP»** و دکمه **«ابزارهای MCP»** در چت: اتصال به سرور، لیست ابزارها و
  فراخوانی آن‌ها با فرمی که از JSON Schema ابزار ساخته می‌شود؛ نتیجه به‌صورت جدول نمایش داده می‌شود.
  فراخوانی از داخل چت در تاریخچه گفتگو ثبت می‌شود.
- سرورهای داخلی از طریق MCP hub وصل می‌شوند و **همان محدودیت‌های agentها** اعمال می‌شود:
  `academy-finance` فقط `FINANCE_TOOLS` با قفل `studentId` روی شماره دانشجویی کاربر، و `hr-system` فقط
  ابزارهای خواندنی `HR_TOOLS`.
- سرورهای دیگر (Streamable HTTP / SSE) را می‌توان از UI اضافه کرد (`backend/data/mcp_servers.json`).
  سرورهای stdio یک دستور محلی اجرا می‌کنند و فقط با `MCP_ALLOW_STDIO=true` فعال می‌شوند.
- هدرها و متغیرهای محیطی سرورها (مثل توکن) هیچ‌وقت به مرورگر فرستاده نمی‌شوند.

### API

| مسیر | کار |
|---|---|
| `POST /api/chat` | ارسال پیام (`message`، `conversation_id`، `student_id`) ← شروع یک اجرا |
| `GET /api/runs/{id}/stream` | رویدادهای زنده اجرا (SSE) |
| `POST /api/runs/{id}/input` | پاسخ به درخواست ورودی انسانی |
| `GET /api/flow/graph` | گراف SupportFlow |
| `/api/conversations` | لیست، ایجاد، تغییر نام/شماره دانشجویی، حذف گفتگو |
| `/api/mcp/servers`، `.../tools`، `.../call` | سرورها و ابزارهای MCP |
| `GET /api/rag/status`، `GET /api/rag/documents` | وضعیت پایگاه دانش و اسناد ایندکس‌شده |
| `POST /api/rag/search` | جستجو (`query`، `mode`، `domains`، `top_k`، `rerank`، `expand`) با جزئیات هر مرحله |
| `POST /api/rag/ingest` | ایندکس دوباره (از localhost یا با هدر `X-RAG-Admin-Token`) |

## شخصی‌سازی

- **اسناد پایگاه دانش:** فایل‌های `.md`، `.txt` یا `.pdf` را در `backend/knowledge/` بگذارید و در
  `knowledge/manifest.yaml` با دامنه ثبت کنید؛ سرور هنگام شروع (یا `scripts/rag_ingest.py`) فقط اسناد
  جدید/تغییرکرده را ایندکس می‌کند. PDFهای نمونه با `scripts/generate_knowledge_pdfs.py` و
  `scripts/generate_persian_pdf.py` ساخته می‌شوند. دامنه‌های هر agent در `technical_crew.py` و `law_crew.py`.
- **سیاست بازگشت وجه و قوانین حقوقی:** در سند `backend/knowledge/fa/refund_policy.md` (قواعد رفتاری
  `legal_advisor` در `law_crew/config/agents.yaml`).
- **RAG:** حالت جستجو، مدل embedding، reranker، آستانه و اندازه قطعه‌ها با متغیرهای `RAG_*` در `.env`
  (فهرست کامل در `.env.example`).
- **فرمت شماره دانشجویی:** متغیر `STUDENT_ID_PATTERN` در `backend/.env` (پیش‌فرض: عدد صحیح مثبت).
- **مدل زبانی:** متغیر `MODEL` در `backend/.env`.
- **برچسب‌های نمودار Flow:** `METHOD_INFO` در `backend/api/flow_graph.py`.
- **ابزارهای مجاز منابع انسانی:** `HR_TOOLS` و عنوان فارسی آن‌ها `HR_TOOL_TITLES` در
  `backend/support_system/crews/hr_crew/mcp_config.py`.
- **نام فارسی فیلدها و رنگ وضعیت‌ها در جدول‌ها:** `FIELD_LABELS` و `ENUMS` در
  `frontend/src/components/DataView.tsx`.
- **پورت API:** پیش‌فرض `8010` (پورت `8000` را API سیستم منابع انسانی استفاده می‌کند)؛ با `API_PORT`.
- **محل ذخیره‌سازی CrewAI** (embedding فایل‌های PDF، لاگ taskها): به‌طور پیش‌فرض `backend/.crewai`
  (متغیر `CREWAI_STORAGE_DIR`). CrewAI نام این پوشه را از نام پوشه جاری می‌گیرد و نام `backend` با
  پروژه‌های دیگر مشترک می‌شد.

## نکات امنیتی

- شماره دانشجویی به‌تنهایی احراز هویت نیست؛ در محیط واقعی باید از کاربر لاگین‌شده گرفته شود.
- سیستم منابع انسانی شامل اطلاعات شخصی و **حقوق** کارمندان است. گاردریل‌ها فیلدهای حساس (حقوق، کد ملی،
  موبایل، ایمیل… `GUARDRAILS_SENSITIVE_FIELDS`) را قبل از رسیدن به agent، در trace و در صفحه MCP ماسک می‌کنند؛
  برای استفاده واقعی، دسترسی را بر اساس نقش کاربر هم محدود کنید. ابزارهای تغییر داده در اختیار agent نیستند و
  مجوز امضاشده RSA هم فقط ابزارهای خواندنی را پوشش می‌دهد.
- کلید خصوصی RSA گاردریل‌ها در `backend/.guardrails/keys` است (در git نیست)؛ در محیط واقعی
  `GUARDRAILS_KEY_PASSPHRASE` را تنظیم کنید.
- `MCP_HUB_TOKEN` فقط در `backend/.env` است و به مرورگر فرستاده نمی‌شود.
- API فعلاً احراز هویت ندارد و به‌طور پیش‌فرض فقط روی `127.0.0.1` اجرا می‌شود. قبل از انتشار،
  احراز هویت و سطح دسترسی (به‌خصوص برای بررسی انسانی و صفحه MCP) اضافه کنید.
