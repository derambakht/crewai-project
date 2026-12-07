# استقرار روی سرور عمومی (HTTPS + Langfuse)

این پوشه کل پلتفرم را روی یک سرور اوبونتو با دامنه و HTTPS اجرا می‌کند:

| آدرس | سرویس | ورود |
|---|---|---|
| `https://<domain>` | چت‌بات (رابط وب + API) | صفحه عمومی معرفی + فرم ورود (کاربر `admin`) |
| `https://langfuse.<domain>` | Langfuse (مانیتورینگ) | حساب مدیر؛ ثبت‌نام عمومی بسته است |

چند نکته درباره دسترسی‌ها:

- **فقط Caddy به اینترنت باز است:** پورت‌های 80 و 443. Caddy گواهی Let's Encrypt را خودش می‌گیرد و تمدید
  می‌کند.
- **بقیه سرویس‌ها از اینترنت در دسترس نیستند:** hr-system، finance، mcp-hub و پایگاه‌های داده Langfuse فقط روی
  `127.0.0.1` یا داخل شبکه Docker هستند.
- **فایروال (ufw):** فقط SSH، HTTP و HTTPS باز است.

## پیش‌نیاز: DNS

در پنل DNS دامنه (مثلاً Cloudflare) سه رکورد **A** به IP سرور بسازید:

| نام | مقدار |
|---|---|
| `@` (خود دامنه) | IP سرور |
| `www` | IP سرور |
| `langfuse` | IP سرور |

در Cloudflare هر دو حالت کار می‌کند:

- **DNS only (ابر خاکستری):** ساده‌ترین حالت.
- **Proxy (ابر نارنجی):** حالت SSL/TLS باید **Full (strict)** باشد.
  - با حالت **Flexible**، Cloudflare با HTTP ساده به سرور وصل می‌شود. Caddy آن را به HTTPS می‌فرستد و سایت در
    حلقه بی‌پایان redirect می‌ماند (خطای `ERR_TOO_MANY_REDIRECTS`).
  - `Caddyfile` آدرس واقعی کاربر را از هدر `CF-Connecting-IP` می‌خواند. این هدر فقط وقتی پذیرفته می‌شود که درخواست
    واقعاً از IPهای Cloudflare بیاید. بنابراین سقف درخواست‌های گاردریل برای هر کاربر جداگانه حساب می‌شود.

تا رکوردها درست نباشند، Caddy گواهی نمی‌گیرد. هر چند دقیقه دوباره تلاش می‌کند، پس بعد از اصلاح DNS کاری لازم
نیست.

## نصب (یک دستور)

```bash
git clone https://github.com/derambakht/crewai-project.git /opt/crewai-project
cd /opt/crewai-project
cp crewai-core/backend/.env.example crewai-core/backend/.env   # OPENAI_API_KEY و MCP_HUB_TOKEN را پر کنید
# اختیاری: LANGSMITH_API_KEY (و LANGSMITH_PROJECT) برای ارسال traceها به LangSmith کنار Langfuse (docs/langsmith.md)
sudo bash docker/server/setup_server.sh example.com
```

اسکریپت `setup_server.sh` این کارها را انجام می‌دهد:

1. نصب Docker و فایروال (ufw)
2. ساخت رمزهای تصادفی:
   - `HUB_ADMIN_TOKEN`، هش رمز ورود سایت (`APP_AUTH_PASSWORD_HASH`) و کلید کوکی نشست (`APP_AUTH_SECRET`)
     در `.env` ریشه
   - رمزهای Langfuse و کلیدهای پروژه آن
3. اجرای Langfuse، سپس build و اجرای پلتفرم همراه Caddy

**رمزها:** همه در `/root/crewai-credentials.txt` نوشته می‌شوند و فقط root می‌تواند آن را بخواند:

```bash
sudo cat /root/crewai-credentials.txt
```

## به‌روزرسانی

```bash
cd /opt/crewai-project && git pull
sudo bash docker/server/setup_server.sh example.com      # رمزها حفظ می‌شوند
```

## دستورهای مفید

```bash
C="docker compose -f docker-compose.yml -f docker/server/docker-compose.server.yml"
$C ps                         # وضعیت
$C logs -f crewai             # لاگ چت‌بات
$C logs -f caddy              # گرفتن گواهی / خطاهای HTTPS
$C restart crewai             # بعد از تغییر crewai-core/backend/.env
docker compose -f docker/langfuse/docker-compose.yml logs -f langfuse-web
```

## فایل‌ها

| فایل | کار |
|---|---|
| `docker-compose.server.yml` | لایه روی `docker-compose.yml` ریشه (فایل override) |
| `Caddyfile` | دامنه‌ها، HTTPS، هدرهای امنیتی، IP واقعی پشت Cloudflare، پراکسی SSE |
| `setup_server.sh` | نصب و اجرای یک‌دستوری؛ اجرای دوباره آن امن است |

`docker-compose.server.yml` این تغییرها را روی فایل ریشه اعمال می‌کند:

- سرویس `caddy` اضافه می‌شود.
- `crewai` به شبکه Langfuse وصل می‌شود.
- `GUARDRAILS_TRUST_PROXY=true`: سقف درخواست بر اساس IP واقعی کاربر حساب می‌شود.
- `APP_ENV=production`

## ورود به سایت

سایت یک **صفحه عمومی** دارد: معرفی چت‌بات همراه فرم ورود. کد آن در `crewai-core/backend/api/auth.py` و
`api/landing.html` است. بعد از ورود، یک کوکی نشست امضاشده ساخته می‌شود و چت‌بات باز می‌شود.

جزئیات امنیتی:

- **کوکی نشست:** با HMAC امضا شده و این ویژگی‌ها را دارد: HttpOnly، Secure و SameSite=Lax. اعتبار آن ۱۲ ساعت
  است (`APP_AUTH_SESSION_HOURS`).
- **API:** بدون ورود، همه مسیرهای `/api/*` پاسخ 401 می‌دهند. ابزارهای MCP و کلید OpenAI بیرون از دسترس می‌مانند.
- **رمزهای اشتباه:** حداکثر ۵ تلاش ناموفق برای هر IP در ۵ دقیقه مجاز است.
- **دکمه خروج:** در نوار بالای چت‌بات است.

**تغییر رمز:** این مراحل را روی سرور انجام دهید:

1. دستور زیر را بزنید. رمز جدید را می‌پرسد و هش آن را چاپ می‌کند:

   ```bash
   docker compose -f docker-compose.yml -f docker/server/docker-compose.server.yml exec crewai python -m api.auth hash
   ```

2. هش چاپ‌شده را در `.env` ریشه به‌جای `APP_AUTH_PASSWORD_HASH` بگذارید.
3. `$C up -d crewai` بزنید.

**بدون ورود (دمو عمومی):** `APP_AUTH_PASSWORD_HASH` را خالی کنید. این کار توصیه نمی‌شود، چون هر کسی می‌تواند
کلید OpenAI را مصرف کند و ابزارهای HR و مالی را مستقیم از مسیر `/api/mcp/servers/{id}/call` صدا بزند.
