import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Docker sets HR_DATABASE_URL=sqlite:////data/hr.db (a volume); locally hr.db is in the current folder.
DATABASE_URL = os.getenv("HR_DATABASE_URL", "sqlite:///./hr.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
