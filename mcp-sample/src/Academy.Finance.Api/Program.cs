using System.Text.Encodings.Web;
using System.Text.Json.Serialization;
using Academy.Finance.Api.Data;
using Academy.Finance.Api.Services;
using Microsoft.EntityFrameworkCore;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddDbContext<FinanceDbContext>(options =>
    options.UseSqlite(builder.Configuration.GetConnectionString("Finance")));
builder.Services.AddScoped<FinanceService>();

builder.Services.ConfigureHttpJsonOptions(options =>
{
    // enum ها به صورت متن (مثلاً "Overdue") برگردانده شوند، نه عدد
    options.SerializerOptions.Converters.Add(new JsonStringEnumConverter());
    // حروف فارسی به صورت \u06XX escape نشوند تا خروجی خوانا باشد
    options.SerializerOptions.Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping;
});

var app = builder.Build();

// ساخت دیتابیس SQLite و داده‌های نمونه در اولین اجرا
using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<FinanceDbContext>();
    db.Database.EnsureCreated();
    SeedData.Initialize(db);
}

var students = app.MapGroup("/api/students");

// جستجوی دانشجو با نام، کد ملی یا موبایل (بدون search همه را برمی‌گرداند)
students.MapGet("/", async (string? search, FinanceService finance) =>
    Results.Ok(await finance.SearchStudentsAsync(search)));

// اطلاعات پایه یک دانشجو
students.MapGet("/{id:int}", async (int id, FinanceService finance) =>
    await finance.GetStudentAsync(id) is { } student ? Results.Ok(student) : StudentNotFound(id));

// وضعیت مالی کلی دانشجو: کل شهریه، پرداختی، مانده، بدهی معوق و قسط بعدی
students.MapGet("/{id:int}/financial-status", async (int id, FinanceService finance) =>
    await finance.GetFinancialStatusAsync(id) is { } status ? Results.Ok(status) : StudentNotFound(id));

// لیست پرداخت‌های دانشجو (جدیدترین اول)
students.MapGet("/{id:int}/payments", async (int id, FinanceService finance) =>
    await finance.GetPaymentsAsync(id) is { } payments ? Results.Ok(payments) : StudentNotFound(id));

// لیست اقساط با وضعیت هر قسط؛ فیلتر اختیاری: ?status=Paid|PartiallyPaid|Pending|Overdue
students.MapGet("/{id:int}/installments", async (int id, string? status, FinanceService finance) =>
{
    InstallmentStatus? filter = null;
    if (!string.IsNullOrWhiteSpace(status))
    {
        if (!Enum.TryParse<InstallmentStatus>(status, ignoreCase: true, out var parsed))
            return Results.BadRequest(new
            {
                message = $"وضعیت «{status}» معتبر نیست. مقادیر مجاز: {string.Join(", ", Enum.GetNames<InstallmentStatus>())}"
            });
        filter = parsed;
    }

    return await finance.GetInstallmentsAsync(id, filter) is { } list ? Results.Ok(list) : StudentNotFound(id);
});

app.Run();

static IResult StudentNotFound(int id) =>
    Results.NotFound(new { message = $"دانشجویی با شناسه {id} پیدا نشد." });
