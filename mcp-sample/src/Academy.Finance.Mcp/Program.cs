using Academy.Finance.Mcp;

var builder = WebApplication.CreateBuilder(args);

// آدرس API مالی از appsettings.json خوانده می‌شود
builder.Services.AddHttpClient<FinanceApiClient>(client =>
    client.BaseAddress = new Uri(builder.Configuration["FinanceApi:BaseUrl"]!));

builder.Services
    .AddMcpServer(options =>
    {
        options.ServerInfo = new() { Name = "academy-finance", Version = "1.0.0" };
        options.ServerInstructions =
            "این سرور اطلاعات مالی دانشجویان آموزشگاه را ارائه می‌دهد. " +
            "ابتدا با search_students شناسه دانشجو را پیدا کنید، سپس از ابزارهای وضعیت مالی، پرداخت‌ها و اقساط استفاده کنید. " +
            "همه مبالغ به تومان و تاریخ‌ها هم میلادی و هم شمسی هستند.";
    })
    .WithHttpTransport()   // انتقال Streamable HTTP تا سیستم‌های دیگر از طریق شبکه وصل شوند
    .WithTools<FinanceTools>();

var app = builder.Build();

// نقطه اتصال MCP:  http://localhost:5200/mcp
app.MapMcp("/mcp");

app.Run();
