import os, secrets
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from models import Base, Establishment

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("A variável DATABASE_URL não está configurada.")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def create_tables():
    Base.metadata.create_all(bind=engine)
    # Migração aditiva: preserva os IDs, balcões e senhas que já existem.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE establishments ADD COLUMN IF NOT EXISTS public_key VARCHAR(64)"))
        rows = conn.execute(text("SELECT id FROM establishments WHERE public_key IS NULL OR public_key = ''")).fetchall()
        for row in rows:
            conn.execute(text("UPDATE establishments SET public_key = :key WHERE id = :id"),
                         {"key": secrets.token_urlsafe(24), "id": row[0]})
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_establishments_public_key ON establishments (public_key)"))
        conn.execute(text("ALTER TABLE establishments ADD COLUMN IF NOT EXISTS primary_color VARCHAR(7) NOT NULL DEFAULT '#1d7549'"))
        # A Ótica de Braga recebe a paleta azul por defeito, sem substituir outras cores personalizadas.
        conn.execute(text("UPDATE establishments SET primary_color = '#2468A5' WHERE lower(name) LIKE '%ótica%' AND primary_color = '#1d7549'"))
        conn.execute(text("UPDATE establishments SET primary_color = '#2468A5' WHERE lower(name) LIKE '%otica%' AND primary_color = '#1d7549'"))
        conn.execute(text("ALTER TABLE counters ADD COLUMN IF NOT EXISTS staff_key VARCHAR(64)"))
        conn.execute(text("ALTER TABLE counters ADD COLUMN IF NOT EXISTS deleted BOOLEAN NOT NULL DEFAULT FALSE"))
        rows = conn.execute(text("SELECT id FROM counters WHERE staff_key IS NULL OR staff_key = ''")).fetchall()
        for row in rows:
            conn.execute(text("UPDATE counters SET staff_key = :key WHERE id = :id"),
                         {"key": secrets.token_urlsafe(24), "id": row[0]})
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_counters_staff_key ON counters (staff_key)"))

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
