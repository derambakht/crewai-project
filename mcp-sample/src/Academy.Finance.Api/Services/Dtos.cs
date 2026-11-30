using Academy.Finance.Api.Models;

namespace Academy.Finance.Api.Services;

// مدل‌هایی که از API برگردانده می‌شوند. همه مبالغ به تومان است.
// کنار هر وضعیت/روش پرداخت، عنوان فارسی آن (Title) و کنار هر تاریخ، معادل شمسی آن هم آمده است.

public record StudentDto(int Id, string FullName, string NationalCode, string Mobile);

public enum InstallmentStatus
{
    /// <summary>کامل پرداخت شده</summary>
    Paid,
    /// <summary>بخشی پرداخت شده و هنوز سررسید نگذشته</summary>
    PartiallyPaid,
    /// <summary>پرداخت نشده و هنوز سررسید نگذشته</summary>
    Pending,
    /// <summary>سررسید گذشته و کامل پرداخت نشده</summary>
    Overdue
}

public enum FinancialState
{
    /// <summary>همه اقساط پرداخت شده</summary>
    Settled,
    /// <summary>بدهی دارد ولی قسط معوق ندارد</summary>
    OnTrack,
    /// <summary>حداقل یک قسط معوق دارد</summary>
    HasOverdue
}

public record FinancialStatusDto(
    int StudentId,
    string FullName,
    string NationalCode,
    long TotalAmount,
    long TotalPaid,
    long TotalRemaining,
    long OverdueAmount,
    int OverdueInstallmentsCount,
    FinancialState Status,
    string StatusTitle,
    InstallmentDto? NextInstallment,
    IReadOnlyList<CourseFinanceDto> Courses);

public record CourseFinanceDto(
    int EnrollmentId,
    string CourseTitle,
    long TotalAmount,
    long PaidAmount,
    long RemainingAmount,
    int InstallmentsCount,
    int PaidInstallmentsCount);

public record InstallmentDto(
    int Id,
    int EnrollmentId,
    string CourseTitle,
    int Number,
    DateOnly DueDate,
    string DueDatePersian,
    long Amount,
    long PaidAmount,
    long RemainingAmount,
    InstallmentStatus Status,
    string StatusTitle,
    int? DaysOverdue);

public record InstallmentListDto(
    int StudentId,
    string FullName,
    int Count,
    long TotalAmount,
    long TotalRemaining,
    IReadOnlyList<InstallmentDto> Installments);

public record PaymentDto(
    int Id,
    string CourseTitle,
    int InstallmentId,
    int InstallmentNumber,
    long Amount,
    DateTime PaidAt,
    string PaidAtPersian,
    PaymentMethod Method,
    string MethodTitle,
    string? ReferenceNumber);

public record PaymentListDto(
    int StudentId,
    string FullName,
    int Count,
    long TotalAmount,
    IReadOnlyList<PaymentDto> Payments);
