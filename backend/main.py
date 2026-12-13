
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import select

from database import create_tables, get_db
from models import Establishment, Counter, Ticket


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    yield


app = FastAPI(
    title="UNIKO Filas",
    version="1.1.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class EstablishmentInput(BaseModel):
    name: str


class EstablishmentBrandingInput(BaseModel):
    primary_color: str


def validate_hex_color(value: str) -> str:
    import re
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise HTTPException(status_code=422, detail="A cor deve estar em formato HEX, por exemplo #174B35.")
    return value.upper()


class CounterInput(BaseModel):
    establishment_id: int
    name: str
    prefix: str


class TicketInput(BaseModel):
    counter_id: int


@app.get("/")
def home():
    return {
        "system": "UNIKO Filas",
        "brand": "By MR",
        "status": "online"
    }


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat()
    }


@app.post("/api/establishments")
def create_establishment(
    data: EstablishmentInput,
    db: Session = Depends(get_db)
):
    item = Establishment(name=data.name)

    db.add(item)
    db.commit()
    db.refresh(item)

    return {
        "id": item.id,
        "name": item.name,
        "active": item.active,
        "primary_color": item.primary_color
    }


@app.get("/api/establishments/{establishment_id}")
def get_establishment(establishment_id: int, db: Session = Depends(get_db)):
    item = db.get(Establishment, establishment_id)
    if not item:
        raise HTTPException(status_code=404, detail="Estabelecimento não encontrado")
    return {
        "id": item.id,
        "name": item.name,
        "active": item.active,
        "primary_color": item.primary_color
    }


@app.patch("/api/establishments/{establishment_id}/branding")
def update_establishment_branding(
    establishment_id: int,
    data: EstablishmentBrandingInput,
    db: Session = Depends(get_db)
):
    item = db.get(Establishment, establishment_id)
    if not item:
        raise HTTPException(status_code=404, detail="Estabelecimento não encontrado")
    item.primary_color = validate_hex_color(data.primary_color)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "name": item.name,
        "primary_color": item.primary_color
    }


@app.post("/api/counters")
def create_counter(
    data: CounterInput,
    db: Session = Depends(get_db)
):
    establishment = db.get(Establishment, data.establishment_id)

    if not establishment:
        raise HTTPException(
            status_code=404,
            detail="Estabelecimento não encontrado"
        )

    item = Counter(
        establishment_id=data.establishment_id,
        name=data.name,
        prefix=data.prefix,
        next_number=1
    )

    db.add(item)
    db.commit()
    db.refresh(item)

    return {
        "id": item.id,
        "name": item.name,
        "prefix": item.prefix,
        "active": item.active
    }


@app.get("/api/counters")
def list_counters(
    establishment_id: int,
    db: Session = Depends(get_db)
):
    items = db.scalars(
        select(Counter).where(
            Counter.establishment_id == establishment_id
        )
    ).all()

    return [
        {
            "id": item.id,
            "name": item.name,
            "prefix": item.prefix,
            "active": item.active
        }
        for item in items
    ]


@app.post("/api/tickets")
def issue_ticket(
    data: TicketInput,
    db: Session = Depends(get_db)
):
    counter = db.get(Counter, data.counter_id)

    if not counter or not counter.active:
        raise HTTPException(
            status_code=404,
            detail="Balcão indisponível"
        )

    number = counter.next_number
    counter.next_number += 1

    ticket = Ticket(
        establishment_id=counter.establishment_id,
        counter_id=counter.id,
        number=number,
        status="waiting"
    )

    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    return {
        "id": ticket.id,
        "ticket": f"{counter.prefix}{number:03d}",
        "status": ticket.status
    }


@app.post("/api/counters/{counter_id}/call-next")
def call_next(
    counter_id: int,
    db: Session = Depends(get_db)
):
    counter = db.get(Counter, counter_id)

    if not counter or not counter.active:
        raise HTTPException(
            status_code=404,
            detail="Balcão indisponível"
        )

    ticket = db.scalars(
        select(Ticket)
        .where(
            Ticket.counter_id == counter_id,
            Ticket.status == "waiting"
        )
        .order_by(Ticket.created_at, Ticket.id)
        .limit(1)
    ).first()

    if not ticket:
        return {"message": "Não existem senhas em espera"}

    ticket.status = "called"
    ticket.called_at = datetime.utcnow()

    db.commit()

    return {
        "id": ticket.id,
        "ticket": f"{counter.prefix}{ticket.number:03d}",
        "counter": counter.name,
        "status": ticket.status
    }


@app.post("/api/tickets/{ticket_id}/repeat")
def repeat_ticket(
    ticket_id: int,
    db: Session = Depends(get_db)
):
    ticket = db.get(Ticket, ticket_id)

    if not ticket or ticket.status != "called":
        raise HTTPException(
            status_code=404,
            detail="Senha não encontrada ou não está chamada"
        )

    ticket.called_at = datetime.utcnow()
    db.commit()

    counter = db.get(Counter, ticket.counter_id)

    return {
        "ticket": f"{counter.prefix}{ticket.number:03d}",
        "counter": counter.name,
        "status": "called"
    }


@app.post("/api/tickets/{ticket_id}/finish")
def finish_ticket(
    ticket_id: int,
    db: Session = Depends(get_db)
):
    ticket = db.get(Ticket, ticket_id)

    if not ticket or ticket.status != "called":
        raise HTTPException(
            status_code=404,
            detail="Senha não encontrada ou não está em atendimento"
        )

    ticket.status = "finished"
    ticket.finished_at = datetime.utcnow()

    db.commit()

    return {
        "id": ticket.id,
        "status": "finished"
    }


@app.get("/api/tv")
def tv_data(
    establishment_id: int = 2,
    db: Session = Depends(get_db)
):
    establishment = db.get(Establishment, establishment_id)

    if not establishment:
        raise HTTPException(
            status_code=404,
            detail="Estabelecimento não encontrado"
        )

    def format_ticket(ticket):
        counter = db.get(Counter, ticket.counter_id)

        return {
            "id": ticket.id,
            "ticket": f"{counter.prefix}{ticket.number:03d}",
            "counter": counter.name,
            "status": ticket.status,
            "called_at": (
                ticket.called_at.isoformat()
                if ticket.called_at else None
            )
        }

    # Última senha chamada, incluindo a última já terminada
    latest_tickets = db.scalars(
        select(Ticket)
        .where(
            Ticket.establishment_id == establishment_id,
            Ticket.called_at.is_not(None),
            Ticket.status.in_(["called", "finished"])
        )
        .order_by(
            Ticket.called_at.desc(),
            Ticket.id.desc()
        )
        .limit(6)
    ).all()

    current = (
        format_ticket(latest_tickets[0])
        if latest_tickets else None
    )

    previous = [
        format_ticket(ticket)
        for ticket in latest_tickets[1:]
    ]

    # Senhas ainda à espera
    waiting_tickets = db.scalars(
        select(Ticket)
        .where(
            Ticket.establishment_id == establishment_id,
            Ticket.status == "waiting"
        )
        .order_by(Ticket.created_at, Ticket.id)
    ).all()

    waiting = [
        format_ticket(ticket)
        for ticket in waiting_tickets
    ]

    return {
        "establishment": establishment.name,
        "primary_color": establishment.primary_color,
        "current": current,
        "previous": previous,
        "waiting": waiting
    }
