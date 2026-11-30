# سیستم مالی ساده آموزشگاه + سرور MCP (ASP.NET Core)

این نمونه دو بخش دارد:

| پروژه | آدرس | توضیح |
|---|---|---|
| `src/Academy.Finance.Api` | `http://localhost:5100` | API مالی (Minimal API + EF Core + SQLite) |
| `src/Academy.Finance.Mcp` | `http://localhost:5200/mcp` | سرور MCP که روی همان API ها ساخته شده و از طریق HTTP قابل فراخوانی است |

```
[سیستم دیگر / عامل هوش مصنوعی]  --MCP over HTTP-->  [Academy.Finance.Mcp]  --REST-->  [Academy.Finance.Api]  -->  academy.db (SQLite)
```

سرور MCP خودش به دیتابیس دسترسی ندارد و فقط API ها را صدا می‌زند؛ پس می‌توان API را جداگانه مستقر کرد یا بعداً با هر سیستم دیگری جایگزین کرد.

## پیش‌نیاز

- .NET SDK 10

## اجرا

در دو ترمینال جداگانه:

```bash
dotnet run --project src/Academy.Finance.Api
dotnet run --project src/Academy.Finance.Mcp
```

در اولین اجرای API، فایل `academy.db` داخل پوشه پروژه API ساخته و با داده‌های نمونه پر می‌شود.
تاریخ اقساط نمونه نسبت به «روز ساخت دیتابیس» تنظیم می‌شوند. برای ساخت دوباره داده‌ها، کافی است `academy.db` را پاک کنید.

## مدل داده

- **Student** (دانشجو) ← چند **Enrollment** (ثبت‌نام در دوره)
- **Enrollment** ← چند **Installment** (قسط)
- **Installment** ← چند **Payment** (پرداخت؛ یک قسط می‌تواند چند پرداخت جزئی داشته باشد)

همه مبالغ به **تومان** هستند. وضعیت هر قسط ذخیره نمی‌شود و هر بار محاسبه می‌شود:

| وضعیت | معنی |
|---|---|
| `Paid` | پرداخت شده |
| `PartiallyPaid` | بخشی پرداخت شده، سررسید نگذشته |
| `Pending` | پرداخت نشده، سررسید نگذشته |
| `Overdue` | سررسید گذشته و کامل پرداخت نشده (معوق) |

وضعیت مالی کلی دانشجو: `Settled` (تسویه)، `OnTrack` (بدهکار ولی بدون معوقه)، `HasOverdue` (دارای قسط معوق).

## API ها

| متد | مسیر | توضیح |
|---|---|---|
| GET | `/api/students?search=` | جستجو با نام، کد ملی یا موبایل |
| GET | `/api/students/{id}` | اطلاعات پایه دانشجو |
| GET | `/api/students/{id}/financial-status` | وضعیت مالی: کل شهریه، پرداختی، مانده، معوقه، قسط بعدی، خلاصه هر دوره |
| GET | `/api/students/{id}/payments` | لیست پرداخت‌ها (جدیدترین اول) |
| GET | `/api/students/{id}/installments?status=` | لیست اقساط با وضعیت هر قسط؛ `status` اختیاری است |

نمونه درخواست‌ها در فایل [Academy.Finance.Api.http](src/Academy.Finance.Api/Academy.Finance.Api.http) هست (در VS Code با افزونه REST Client یا در Visual Studio اجرا می‌شود).

داده‌های نمونه:

| id | نام | وضعیت |
|---|---|---|
| 1 | علی رضایی | خوش‌حساب، یک قسط آینده |
| 2 | سارا محمدی | تسویه کامل |
| 3 | رضا کریمی | یک قسط معوق با پرداخت ناقص |
| 4 | مریم احمدی | دو دوره، یکی تسویه و دیگری با پرداخت جزئی |
| 5 | حامد نوری | دو قسط معوق، بدون هیچ پرداختی |

## ابزارهای MCP

| ابزار | API متناظر |
|---|---|
| `search_students(query?)` | `/api/students?search=` |
| `get_student_financial_status(studentId)` | `/api/students/{id}/financial-status` |
| `get_student_payments(studentId)` | `/api/students/{id}/payments` |
| `get_student_installments(studentId, status?)` | `/api/students/{id}/installments` |

همه ابزارها فقط‌خواندنی (`readOnlyHint`) هستند. توضیح هر ابزار و پارامترهایش به فارسی نوشته شده تا مدل زبانی بداند کی از آن استفاده کند.
خطاها (مثلاً دانشجوی ناموجود یا در دسترس نبودن API) به صورت `isError` با پیام فارسی برگردانده می‌شوند.

کد ابزارها: [FinanceTools.cs](src/Academy.Finance.Mcp/FinanceTools.cs)

## فراخوانی MCP از سیستم‌های دیگر

نوع انتقال: **Streamable HTTP**، آدرس: `http://localhost:5200/mcp`

### Claude Code

```bash
claude mcp add --transport http academy-finance http://localhost:5200/mcp
```

### VS Code (فایل `.vscode/mcp.json`)

```json
{
  "servers": {
    "academy-finance": {
      "type": "http",
      "url": "http://localhost:5200/mcp"
    }
  }
}
```

### MCP Inspector (برای تست دستی)

```bash
npx @modelcontextprotocol/inspector
```

سپس Transport را `Streamable HTTP` و URL را `http://localhost:5200/mcp` بگذارید.

### از یک برنامه #C دیگر

بسته `ModelContextProtocol` را اضافه کنید:

```csharp
using ModelContextProtocol.Client;

var transport = new HttpClientTransport(new() { Endpoint = new Uri("http://localhost:5200/mcp") });
await using var client = await McpClient.CreateAsync(transport);

foreach (var tool in await client.ListToolsAsync())
    Console.WriteLine($"{tool.Name}: {tool.Description}");

var result = await client.CallToolAsync("get_student_financial_status",
    new Dictionary<string, object?> { ["studentId"] = 3 });
Console.WriteLine(result.Content.OfType<ModelContextProtocol.Protocol.TextContentBlock>().First().Text);
```

## تنظیمات

- رشته اتصال دیتابیس: `ConnectionStrings:Finance` در [appsettings.json](src/Academy.Finance.Api/appsettings.json) پروژه API
- آدرس API که سرور MCP صدا می‌زند: `FinanceApi:BaseUrl` در [appsettings.json](src/Academy.Finance.Mcp/appsettings.json) پروژه MCP

## نکته امنیتی

این نمونه آموزشی است و هیچ احراز هویتی ندارد. قبل از قرار دادن روی شبکه، حداقل برای API و endpoint `/mcp` احراز هویت (مثلاً API Key یا OAuth) اضافه کنید، چون اطلاعات مالی دانشجویان در آن است.
