namespace Academy.Finance.Api.Models;

// همه مبالغ در این سیستم به «تومان» هستند.

/// <summary>دانشجو (هنرجو) آموزشگاه</summary>
public class Student
{
    public int Id { get; set; }
    public string FullName { get; set; } = "";
    public string NationalCode { get; set; } = "";
    public string Mobile { get; set; } = "";

    public List<Enrollment> Enrollments { get; set; } = [];
}

/// <summary>دوره آموزشی</summary>
public class Course
{
    public int Id { get; set; }
    public string Title { get; set; } = "";

    /// <summary>شهریه پایه دوره</summary>
    public long Fee { get; set; }
}

/// <summary>ثبت‌نام یک دانشجو در یک دوره. شهریه قابل پرداخت = مجموع اقساط</summary>
public class Enrollment
{
    public int Id { get; set; }
    public int StudentId { get; set; }
    public Student Student { get; set; } = null!;
    public int CourseId { get; set; }
    public Course Course { get; set; } = null!;
    public DateOnly EnrolledAt { get; set; }

    public List<Installment> Installments { get; set; } = [];
}

/// <summary>یک قسط از شهریه ثبت‌نام</summary>
public class Installment
{
    public int Id { get; set; }
    public int EnrollmentId { get; set; }
    public Enrollment Enrollment { get; set; } = null!;

    /// <summary>شماره قسط (۱، ۲، ۳، ...)</summary>
    public int Number { get; set; }
    public DateOnly DueDate { get; set; }
    public long Amount { get; set; }

    /// <summary>پرداخت‌هایی که بابت این قسط انجام شده (ممکن است چند پرداخت جزئی باشد)</summary>
    public List<Payment> Payments { get; set; } = [];
}

/// <summary>یک پرداخت انجام‌شده توسط دانشجو بابت یک قسط</summary>
public class Payment
{
    public int Id { get; set; }
    public int InstallmentId { get; set; }
    public Installment Installment { get; set; } = null!;
    public long Amount { get; set; }
    public DateTime PaidAt { get; set; }
    public PaymentMethod Method { get; set; }

    /// <summary>شماره پیگیری / رسید بانکی</summary>
    public string? ReferenceNumber { get; set; }
}

public enum PaymentMethod
{
    Cash,
    Card,
    Transfer,
    Online
}
