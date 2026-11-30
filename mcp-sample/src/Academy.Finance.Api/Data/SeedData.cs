using Academy.Finance.Api.Models;

namespace Academy.Finance.Api.Data;

/// <summary>
/// داده‌های نمونه. تاریخ‌ها نسبت به «امروز» ساخته می‌شوند تا همیشه
/// ترکیبی از اقساط پرداخت‌شده، معوق و آینده وجود داشته باشد.
/// برای ساخت دوباره داده‌ها، فایل academy.db را حذف کنید.
/// </summary>
public static class SeedData
{
    public static void Initialize(FinanceDbContext db)
    {
        if (db.Students.Any()) return;

        var today = DateOnly.FromDateTime(DateTime.Today);

        var python = new Course { Title = "برنامه‌نویسی پایتون", Fee = 12_000_000 };
        var web = new Course { Title = "طراحی وب با ASP.NET Core", Fee = 18_000_000 };
        var ai = new Course { Title = "مبانی هوش مصنوعی", Fee = 15_000_000 };

        // ۱) خوش‌حساب: دو قسط پرداخت شده، قسط سوم در آینده
        var ali = new Student { FullName = "علی رضایی", NationalCode = "0012345678", Mobile = "09121234567" };
        ali.Enrollments.Add(Enroll(python, today.AddMonths(-2),
            Inst(1, today.AddMonths(-2), 4_000_000, Pay(4_000_000, today.AddMonths(-2), PaymentMethod.Card, "TRX-1001")),
            Inst(2, today.AddMonths(-1), 4_000_000, Pay(4_000_000, today.AddMonths(-1).AddDays(-2), PaymentMethod.Online, "TRX-1002")),
            Inst(3, today.AddMonths(1), 4_000_000)));

        // ۲) تسویه کامل: یک‌جا پرداخت کرده
        var sara = new Student { FullName = "سارا محمدی", NationalCode = "0023456789", Mobile = "09129876543" };
        sara.Enrollments.Add(Enroll(ai, today.AddMonths(-1),
            Inst(1, today.AddMonths(-1), 15_000_000, Pay(15_000_000, today.AddMonths(-1), PaymentMethod.Cash))));

        // ۳) بدهکار: قسط دوم ناقص پرداخت شده و سررسیدش گذشته
        var reza = new Student { FullName = "رضا کریمی", NationalCode = "0034567890", Mobile = "09351112233" };
        reza.Enrollments.Add(Enroll(web, today.AddMonths(-3),
            Inst(1, today.AddMonths(-3), 6_000_000, Pay(6_000_000, today.AddMonths(-3), PaymentMethod.Transfer, "TRF-2001")),
            Inst(2, today.AddMonths(-1), 6_000_000, Pay(2_000_000, today.AddMonths(-1).AddDays(3), PaymentMethod.Card, "TRX-2002")),
            Inst(3, today.AddMonths(1), 6_000_000)));

        // ۴) دو دوره: دوره اول تسویه، دوره دوم یک قسط با پرداخت جزئی که هنوز سررسید نشده
        var maryam = new Student { FullName = "مریم احمدی", NationalCode = "0045678901", Mobile = "09194445566" };
        maryam.Enrollments.Add(Enroll(python, today.AddMonths(-4),
            Inst(1, today.AddMonths(-4), 6_000_000, Pay(6_000_000, today.AddMonths(-4), PaymentMethod.Online, "TRX-3001")),
            Inst(2, today.AddMonths(-3), 6_000_000, Pay(6_000_000, today.AddMonths(-3), PaymentMethod.Online, "TRX-3002"))));
        maryam.Enrollments.Add(Enroll(ai, today.AddMonths(-1),
            Inst(1, today.AddMonths(-1), 5_000_000, Pay(5_000_000, today.AddMonths(-1), PaymentMethod.Card, "TRX-3003")),
            Inst(2, today.AddDays(10), 5_000_000, Pay(2_000_000, today.AddDays(-5), PaymentMethod.Cash)),
            Inst(3, today.AddDays(40), 5_000_000)));

        // ۵) بدهکار جدی: هیچ پرداختی نداشته و دو قسط معوق دارد
        var hamed = new Student { FullName = "حامد نوری", NationalCode = "0056789012", Mobile = "09367778899" };
        hamed.Enrollments.Add(Enroll(ai, today.AddMonths(-2),
            Inst(1, today.AddMonths(-2), 5_000_000),
            Inst(2, today.AddMonths(-1), 5_000_000),
            Inst(3, today.AddMonths(1), 5_000_000)));

        db.Students.AddRange(ali, sara, reza, maryam, hamed);
        db.SaveChanges();
    }

    private static Enrollment Enroll(Course course, DateOnly enrolledAt, params Installment[] installments) =>
        new() { Course = course, EnrolledAt = enrolledAt, Installments = [.. installments] };

    private static Installment Inst(int number, DateOnly dueDate, long amount, params Payment[] payments) =>
        new() { Number = number, DueDate = dueDate, Amount = amount, Payments = [.. payments] };

    private static Payment Pay(long amount, DateOnly date, PaymentMethod method, string? reference = null) =>
        new() { Amount = amount, PaidAt = date.ToDateTime(new TimeOnly(10, 30)), Method = method, ReferenceNumber = reference };
}
