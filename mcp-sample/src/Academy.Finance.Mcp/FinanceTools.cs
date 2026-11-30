using System.ComponentModel;
using ModelContextProtocol.Server;

namespace Academy.Finance.Mcp;

/// <summary>
/// ابزارهای (Tools) MCP. هر ابزار یک API از سرویس مالی را صدا می‌زند.
/// توضیحات (Description) برای مدل زبانی است تا بداند کی و چطور از ابزار استفاده کند.
/// </summary>
[McpServerToolType]
public class FinanceTools(FinanceApiClient api)
{
    [McpServerTool(Name = "search_students", Title = "جستجوی دانشجو", ReadOnly = true, Idempotent = true, OpenWorld = false)]
    [Description("جستجوی دانشجویان آموزشگاه با نام، کد ملی یا شماره موبایل. شناسه (id) دانشجو را برمی‌گرداند که در ابزارهای دیگر لازم است. اگر query خالی باشد همه دانشجویان برگردانده می‌شوند.")]
    public Task<string> SearchStudents(
        [Description("بخشی از نام، کد ملی یا شماره موبایل دانشجو. مثال: «رضایی» یا «0012345678»")] string? query = null,
        CancellationToken cancellationToken = default) =>
        api.GetAsync($"api/students?search={Uri.EscapeDataString(query ?? "")}", cancellationToken);

    [McpServerTool(Name = "get_student_financial_status", Title = "وضعیت مالی دانشجو", ReadOnly = true, Idempotent = true, OpenWorld = false)]
    [Description("خلاصه وضعیت مالی یک دانشجو: کل شهریه، مبلغ پرداخت‌شده، مانده بدهی، مبلغ و تعداد اقساط معوق، قسط بعدی و خلاصه هر دوره. همه مبالغ به تومان است.")]
    public Task<string> GetFinancialStatus(
        [Description("شناسه دانشجو (از ابزار search_students)")] int studentId,
        CancellationToken cancellationToken = default) =>
        api.GetAsync($"api/students/{studentId}/financial-status", cancellationToken);

    [McpServerTool(Name = "get_student_payments", Title = "لیست پرداخت‌ها", ReadOnly = true, Idempotent = true, OpenWorld = false)]
    [Description("لیست همه پرداخت‌های یک دانشجو (جدیدترین اول) شامل مبلغ، تاریخ شمسی، روش پرداخت، شماره پیگیری و قسطی که پرداخت بابت آن بوده. همه مبالغ به تومان است.")]
    public Task<string> GetPayments(
        [Description("شناسه دانشجو (از ابزار search_students)")] int studentId,
        CancellationToken cancellationToken = default) =>
        api.GetAsync($"api/students/{studentId}/payments", cancellationToken);

    [McpServerTool(Name = "get_student_installments", Title = "لیست اقساط", ReadOnly = true, Idempotent = true, OpenWorld = false)]
    [Description("لیست اقساط یک دانشجو به همراه وضعیت پرداخت هر قسط: Paid (پرداخت شده)، PartiallyPaid (پرداخت ناقص)، Pending (در انتظار پرداخت)، Overdue (معوق). شامل تاریخ سررسید شمسی، مبلغ، پرداختی، مانده و تعداد روزهای تأخیر. همه مبالغ به تومان است.")]
    public Task<string> GetInstallments(
        [Description("شناسه دانشجو (از ابزار search_students)")] int studentId,
        [Description("فیلتر اختیاری وضعیت: Paid، PartiallyPaid، Pending یا Overdue. خالی = همه اقساط")] string? status = null,
        CancellationToken cancellationToken = default)
    {
        var path = $"api/students/{studentId}/installments";
        if (!string.IsNullOrWhiteSpace(status))
            path += $"?status={Uri.EscapeDataString(status)}";

        return api.GetAsync(path, cancellationToken);
    }
}
