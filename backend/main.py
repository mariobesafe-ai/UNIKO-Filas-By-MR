
import os
from datetime import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

DATABASE_URL = os.getenv("DATABASE_URL")

engine = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global engine

    if DATABASE_URL:
        engine = create_engine(DATABASE_URL, pool_pre_ping=True)

    yield

    if engine:
        engine.dispose()

app = FastAPI(
    title="UNIKO Filas",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {
        "system": "UNIKO Filas",
        "brand": "By MR",
        "status": "online",
        "message": "Servidor iniciado com sucesso"
    }

@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat()
    }

@app.get("/api/database")
def database_status():
    if not engine:
        return {
            "status": "not_configured",
            "message": "Base de dados ainda não configurada"
        }

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {"status": "connected"}

    except SQLAlchemyError:
        return {"status": "error"}
