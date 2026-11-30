using Academy.Finance.Api.Models;
using Microsoft.EntityFrameworkCore;

namespace Academy.Finance.Api.Data;

public class FinanceDbContext(DbContextOptions<FinanceDbContext> options) : DbContext(options)
{
    public DbSet<Student> Students => Set<Student>();
    public DbSet<Course> Courses => Set<Course>();
    public DbSet<Enrollment> Enrollments => Set<Enrollment>();
    public DbSet<Installment> Installments => Set<Installment>();
    public DbSet<Payment> Payments => Set<Payment>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Student>().HasIndex(s => s.NationalCode).IsUnique();
        modelBuilder.Entity<Installment>().HasIndex(i => new { i.EnrollmentId, i.Number }).IsUnique();

        // روش پرداخت به صورت متن ذخیره شود تا دیتابیس خواناتر باشد
        modelBuilder.Entity<Payment>().Property(p => p.Method).HasConversion<string>();
    }
}
