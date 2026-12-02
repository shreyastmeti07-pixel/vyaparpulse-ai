"""Database connection setup supporting Render Postgres, Render Persistent Disk, and local SQLite."""

import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base


def resolve_database_url() -> str:
    env_url = os.getenv("DATABASE_URL", "").strip()
    if env_url:
        if env_url.startswith("postgres://"):
            env_url = "postgresql://" + env_url[len("postgres://"):]
        return env_url

    disk_path = os.getenv("RENDER_DISK_PATH", "").strip()
    if disk_path:
        os.makedirs(disk_path, exist_ok=True)
        return f"sqlite:///{os.path.join(disk_path, 'vyaparplus.db')}"

    db_path = os.getenv("DB_PATH", "").strip()
    if db_path:
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        return f"sqlite:///{db_path}"

    return "sqlite:///./vyaparplus.db"


DATABASE_URL = resolve_database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine_kwargs = {"pool_pre_ping": True}
if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
