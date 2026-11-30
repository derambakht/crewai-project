using Academy.Finance.Api.Data;
using Academy.Finance.Api.Models;
using Microsoft.EntityFrameworkCore;

namespace Academy.Finance.Api.Services;

/// <summary>
/// منطق محاسبات مالی. وضعیت هر قسط ذخیره نمی‌شود و هر بار از روی
/// مبلغ قسط، پرداخت‌های آن و تاریخ امروز محاسبه می‌شود.
/// </summary>
public class FinanceService(FinanceDbContext db)
{
    private static DateOnly Today => DateOnly.FromDateTime(DateTime.Today);

    public async Task<List<StudentDto>> SearchStudentsAsync(string? search)
    {
        var query = db.Students.AsNoTracking();

        if (!string.IsNullOrWhiteSpace(search))
        {
            var term = PersianHelpers.NormalizeText(search);
            query = query.Where(s =>
                s.FullName.Contains(term) || s.NationalCode.Contains(term) || s.Mobile.Contains(term));
        }

        return await query
            .OrderBy(s => s.Id)
            .Select(s => new StudentDto(s.Id, s.FullName, s.NationalCode, s.Mobile))
            .ToListAsync();
    }

    public async Task<StudentDto?> GetStudentAsync(int studentId) =>
        await db.Students.AsNoTracking()
            .Where(s => s.Id == studentId)
            .Select(s => new StudentDto(s.Id, s.FullName, s.NationalCode, s.Mobile))
            .FirstOrDefaultAsync();

    public async Task<FinancialStatusDto?> GetFinancialStatusAsync(int studentId)
    {
        var student = await LoadStudentAsync(studentId);
        if (student is null) return null;

        var installments = BuildInstallments(student);

        var courses = student.Enrollments
            .Select(e =>
            {
                var items = installments.Where(i => i.EnrollmentId == e.Id).ToList();
                return new CourseFinanceDto(
                    e.Id,
                    e.Course.Title,
                    items.Sum(i => i.Amount),
                    items.Sum(i => i.PaidAmount),
                    items.Sum(i => i.RemainingAmount),
                    items.Count,
                    items.Count(i => i.Status == InstallmentStatus.Paid));
            })
            .ToList();

        var overdue = installments.Where(i => i.Status == InstallmentStatus.Overdue).ToList();
        var totalRemaining = installments.Sum(i => i.RemainingAmount);

        // نزدیک‌ترین قسطی که هنوز سررسیدش نرسیده و تسویه نشده
        var next = installments
            .Where(i => i.Status is InstallmentStatus.Pending or InstallmentStatus.PartiallyPaid)
            .MinBy(i => i.DueDate);

        var state = totalRemaining == 0 ? FinancialState.Settled
            : overdue.Count > 0 ? FinancialState.HasOverdue
            : FinancialState.OnTrack;

        return new FinancialStatusDto(
            student.Id,
            student.FullName,
            student.NationalCode,
            installments.Sum(i => i.Amount),
            installments.Sum(i => i.PaidAmount),
            totalRemaining,
            overdue.Sum(i => i.RemainingAmount),
            overdue.Count,
            state,
            state.ToTitle(),
            next,
            courses);
    }

    public async Task<InstallmentListDto?> GetInstallmentsAsync(int studentId, InstallmentStatus? status)
    {
        var student = await LoadStudentAsync(studentId);
        if (student is null) return null;

        var installments = BuildInstallments(student)
            .Where(i => status is null || i.Status == status)
            .ToList();

        return new InstallmentListDto(
            student.Id,
            student.FullName,
            installments.Count,
            installments.Sum(i => i.Amount),
            installments.Sum(i => i.RemainingAmount),
            installments);
    }

    public async Task<PaymentListDto?> GetPaymentsAsync(int studentId)
    {
        var student = await LoadStudentAsync(studentId);
        if (student is null) return null;

        var payments = student.Enrollments
            .SelectMany(e => e.Installments.SelectMany(i => i.Payments.Select(p => new PaymentDto(
                p.Id,
                e.Course.Title,
                i.Id,
                i.Number,
                p.Amount,
                p.PaidAt,
                PersianHelpers.ToPersianDate(p.PaidAt),
                p.Method,
                p.Method.ToTitle(),
                p.ReferenceNumber))))
            .OrderByDescending(p => p.PaidAt)
            .ToList();

        return new PaymentListDto(student.Id, student.FullName, payments.Count, payments.Sum(p => p.Amount), payments);
    }

    private Task<Student?> LoadStudentAsync(int studentId) =>
        db.Students.AsNoTracking()
            .Include(s => s.Enrollments).ThenInclude(e => e.Course)
            .Include(s => s.Enrollments).ThenInclude(e => e.Installments).ThenInclude(i => i.Payments)
            .AsSplitQuery()
            .FirstOrDefaultAsync(s => s.Id == studentId);

    private static List<InstallmentDto> BuildInstallments(Student student) =>
        student.Enrollments
            .SelectMany(e => e.Installments.Select(i => ToDto(i, e.Course.Title)))
            .OrderBy(i => i.DueDate)
            .ThenBy(i => i.Number)
            .ToList();

    private static InstallmentDto ToDto(Installment installment, string courseTitle)
    {
        var paid = installment.Payments.Sum(p => p.Amount);
        var remaining = Math.Max(0, installment.Amount - paid);
        var today = Today;

        var status = remaining == 0 ? InstallmentStatus.Paid
            : installment.DueDate < today ? InstallmentStatus.Overdue
            : paid > 0 ? InstallmentStatus.PartiallyPaid
            : InstallmentStatus.Pending;

        int? daysOverdue = status == InstallmentStatus.Overdue
            ? today.DayNumber - installment.DueDate.DayNumber
            : null;

        return new InstallmentDto(
            installment.Id,
            installment.EnrollmentId,
            courseTitle,
            installment.Number,
            installment.DueDate,
            PersianHelpers.ToPersianDate(installment.DueDate),
            installment.Amount,
            paid,
            remaining,
            status,
            status.ToTitle(),
            daysOverdue);
    }
}
