using System.Globalization;
using Academy.Finance.Api.Models;

namespace Academy.Finance.Api.Services;

public static class PersianHelpers
{
    private static readonly PersianCalendar Calendar = new();

    /// <summary>تبدیل تاریخ میلادی به رشته شمسی مثل 1405/08/11</summary>
    public static string ToPersianDate(DateTime date) =>
        $"{Calendar.GetYear(date):0000}/{Calendar.GetMonth(date):00}/{Calendar.GetDayOfMonth(date):00}";

    public static string ToPersianDate(DateOnly date) => ToPersianDate(date.ToDateTime(TimeOnly.MinValue));

    /// <summary>یکسان‌سازی «ي» و «ك» عربی با «ی» و «ک» فارسی برای جستجو</summary>
    public static string NormalizeText(string text) => text.Replace('ي', 'ی').Replace('ك', 'ک').Trim();

    public static string ToTitle(this InstallmentStatus status) => status switch
    {
        InstallmentStatus.Paid => "پرداخت شده",
        InstallmentStatus.PartiallyPaid => "پرداخت ناقص",
        InstallmentStatus.Pending => "در انتظار پرداخت",
        InstallmentStatus.Overdue => "معوق",
        _ => status.ToString()
    };

    public static string ToTitle(this FinancialState state) => state switch
    {
        FinancialState.Settled => "تسویه شده",
        FinancialState.OnTrack => "خوش‌حساب (بدون قسط معوق)",
        FinancialState.HasOverdue => "دارای قسط معوق",
        _ => state.ToString()
    };

    public static string ToTitle(this PaymentMethod method) => method switch
    {
        PaymentMethod.Cash => "نقدی",
        PaymentMethod.Card => "کارتخوان",
        PaymentMethod.Transfer => "کارت به کارت / واریز",
        PaymentMethod.Online => "درگاه اینترنتی",
        _ => method.ToString()
    };
}
