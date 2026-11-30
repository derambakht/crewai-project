from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from .database import Base, SessionLocal, engine
from .routers import departments, employees, leaves, reports
from .seed import seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed(db)
    yield


app = FastAPI(
    title="HR System API",
    description="سیستم ساده منابع انسانی: مدیریت دپارتمان‌ها، کارمندان، درخواست‌های مرخصی و گزارش‌ها",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(departments.router)
app.include_router(employees.router)
app.include_router(leaves.router)
app.include_router(reports.router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")


@app.get("/health", tags=["System"], summary="Health check")
def health():
    return {"status": "ok"}
