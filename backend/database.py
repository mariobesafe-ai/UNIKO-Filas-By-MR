
import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from models import Base

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("A variável DATABASE_URL não está configurada.")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://", "postgresql+psycopg://", 1
    )
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


def create_tables():
    Base.metadata.create_all(bind=engine)
    # Compatibilidade com instalações em que a tabela já exista.
    columns = {column["name"] for column in inspect(engine).get_columns("establishments")}
    if "primary_color" not in columns:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE establishments ADD COLUMN primary_color VARCHAR(7) NOT NULL DEFAULT '#174b35'"
            ))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
