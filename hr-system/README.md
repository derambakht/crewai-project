# HR System API

سیستم ساده منابع انسانی (فقط Backend) با FastAPI + SQLite.

## اجرا

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload
```

- Swagger: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

در اولین اجرا فایل `hr.db` ساخته می‌شود و ۶ دپارتمان، ۵۰ کارمند و ۱۲ درخواست مرخصی نمونه در آن ثبت می‌شود.
برای بازگشت به داده‌های پیش‌فرض، `hr.db` را پاک کنید و سرور را دوباره اجرا کنید.

## سرویس‌ها

| Method | Path | توضیح |
|---|---|---|
| GET / POST | `/departments` | لیست / ایجاد دپارتمان |
| GET / PUT / DELETE | `/departments/{id}` | مشاهده / ویرایش / حذف (فقط اگر خالی باشد) |
| GET | `/departments/{id}/employees` | کارمندان یک دپارتمان |
| GET | `/employees` | لیست با جستجو (`search`)، فیلتر `department_id` و `status`، صفحه‌بندی `skip` / `limit` |
| POST | `/employees` | استخدام کارمند جدید (کد پرسنلی خودکار) |
| GET / PATCH / DELETE | `/employees/{id}` | مشاهده / ویرایش جزئی / حذف |
| POST | `/employees/{id}/terminate` | پایان همکاری |
| GET | `/employees/{id}/leaves` | سابقه مرخصی کارمند |
| GET / POST | `/leaves` | لیست / ثبت درخواست مرخصی (با بررسی تداخل تاریخ) |
| GET / DELETE | `/leaves/{id}` | مشاهده / لغو درخواست در انتظار |
| POST | `/leaves/{id}/approve` ، `/leaves/{id}/reject` | تأیید / رد درخواست |
| GET | `/reports/summary` | خلاصه آماری (تعداد کارمندان، حقوق، مرخصی‌های در انتظار) |
