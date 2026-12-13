import os, secrets, hashlib, re
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import select, func
import jwt
from pwdlib import PasswordHash

from database import create_tables, get_db, SessionLocal
from models import Establishment, Counter, Ticket, User, MediaItem

JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("Configure JWT_SECRET no Railway antes de iniciar.")
JWT_ALGORITHM = "HS256"
TOKEN_HOURS = int(os.getenv("TOKEN_HOURS", "12"))
password_hash = PasswordHash.recommended()

def hash_password(value: str) -> str:
    return password_hash.hash(value)

def verify_password(value: str, hashed: str) -> bool:
    try:
        return password_hash.verify(value, hashed)
    except Exception:
        return False

def token_for(user: User):
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "sub": str(user.id), "role": user.role,
        "establishment_id": user.establishment_id,
        "iat": now, "exp": now + timedelta(hours=TOKEN_HOURS)
    }, JWT_SECRET, algorithm=JWT_ALGORITHM)

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    # Cria o primeiro administrador apenas se ainda não existir.
    email = os.getenv("SUPERADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SUPERADMIN_PASSWORD", "")
    if email and password:
        db = SessionLocal()
        try:
            existing = db.scalar(select(User).where(User.email == email))
            if not existing:
                db.add(User(name="Administrador UNIKO", email=email,
                            password_hash=hash_password(password), role="superadmin"))
                db.commit()
        finally:
            db.close()
    yield

app = FastAPI(title="UNIKO Filas", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])

class LoginInput(BaseModel):
    email: EmailStr
    password: str
class EstablishmentInput(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    manager_name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
class CounterInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    prefix: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
class ManagerInput(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
class TicketInput(BaseModel):
    counter_id: int
class VirtualTicketInput(BaseModel):
    counter_id: int
    phone: str = Field(min_length=8, max_length=24)
class ThemeInput(BaseModel):
    primary_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
class BrandingInput(BaseModel):
    image_data: str = Field(min_length=30, max_length=2200000)
    enabled: bool = True
class MediaInput(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    media_type: str = Field(pattern=r"^(image|video|youtube)$")
    url: str = Field(min_length=8, max_length=2000)
    duration: int = Field(default=10, ge=3, le=300)
    active: bool = True

def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sessão não iniciada.")
    try:
        payload = jwt.decode(authorization.split(" ", 1)[1], JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user = db.get(User, int(payload["sub"]))
    except Exception:
        raise HTTPException(401, "Sessão inválida ou expirada.")
    if not user or not user.active:
        raise HTTPException(401, "Utilizador inativo.")
    return user

def require_superadmin(user: User = Depends(current_user)):
    if user.role != "superadmin":
        raise HTTPException(403, "Acesso reservado à administração geral.")
    return user

def require_manager(user: User = Depends(current_user)):
    if user.role not in ("manager", "superadmin"):
        raise HTTPException(403, "Sem permissões para esta operação.")
    return user

def manager_establishment(user: User, establishment_id: int):
    if user.role != "superadmin" and user.establishment_id != establishment_id:
        raise HTTPException(403, "Não tem acesso a este estabelecimento.")

def public_establishment(db: Session, public_key: str):
    est = db.scalar(select(Establishment).where(
        Establishment.public_key == public_key, Establishment.active.is_(True)))
    if not est:
        raise HTTPException(404, "Estabelecimento não encontrado ou inativo.")
    return est

def ticket_label(ticket: Ticket, counter: Counter):
    return {"id": ticket.id, "ticket": f"{counter.prefix}{ticket.number:03d}",
            "counter": counter.name, "status": ticket.status,
            "called_at": ticket.called_at.isoformat() if ticket.called_at else None}

@app.get("/")
def home():
    return {"system":"UNIKO Filas","brand":"By MR","status":"online","version":"2.0.0"}
@app.get("/api/health")
def health():
    return {"status":"ok","timestamp":datetime.utcnow().isoformat()}

@app.post("/api/auth/login")
def login(data: LoginInput, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if not user or not user.active or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Email ou palavra-passe incorretos.")
    return {"access_token":token_for(user),"token_type":"bearer",
            "user":{"id":user.id,"name":user.name,"email":user.email,
                    "role":user.role,"establishment_id":user.establishment_id}}

@app.get("/api/auth/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    est = db.get(Establishment, user.establishment_id) if user.establishment_id else None
    return {"id":user.id,"name":user.name,"email":user.email,"role":user.role,
            "establishment_id":user.establishment_id,
            "establishment":est.name if est else None}

@app.get("/api/admin/establishments")
def list_establishments(user: User = Depends(require_superadmin), db: Session = Depends(get_db)):
    items = db.scalars(select(Establishment).order_by(Establishment.id)).all()
    result=[]
    for e in items:
        manager=db.scalar(select(User).where(User.establishment_id==e.id, User.role=="manager"))
        result.append({"id":e.id,"name":e.name,"active":e.active,
                       "public_key":e.public_key,"manager_email":manager.email if manager else None})
    return result

@app.post("/api/admin/establishments")
def create_establishment(data: EstablishmentInput, user: User = Depends(require_superadmin),
                         db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email==data.email.lower())):
        raise HTTPException(409,"Este email já está associado a um utilizador.")
    est=Establishment(name=data.name.strip(), public_key=secrets.token_urlsafe(24))
    db.add(est); db.flush()
    manager=User(name=data.manager_name.strip(),email=data.email.lower(),
                 password_hash=hash_password(data.password),role="manager",establishment_id=est.id)
    db.add(manager); db.commit(); db.refresh(est)
    return {"id":est.id,"name":est.name,"active":est.active,"public_key":est.public_key,
            "manager":{"name":manager.name,"email":manager.email}}


@app.post("/api/admin/establishments/{establishment_id}/manager")
def create_manager_for_existing(establishment_id:int, data:ManagerInput, user:User=Depends(require_superadmin), db:Session=Depends(get_db)):
    payload=data.model_dump()
    name=str(payload.get("name","")).strip()
    email=str(payload.get("email","")).strip().lower()
    password=str(payload.get("password",""))
    if len(name)<2 or len(password)<10 or "@" not in email:
        raise HTTPException(422,"Indique nome, email válido e palavra-passe com pelo menos 10 caracteres.")
    est=db.get(Establishment,establishment_id)
    if not est: raise HTTPException(404,"Estabelecimento não encontrado.")
    if db.scalar(select(User).where(User.email==email)):
        raise HTTPException(409,"Este email já está associado a um utilizador.")
    manager=User(name=name,email=email,password_hash=hash_password(password),role="manager",establishment_id=est.id)
    db.add(manager); db.commit()
    return {"id":manager.id,"name":manager.name,"email":manager.email,"establishment_id":est.id}

@app.patch("/api/admin/establishments/{establishment_id}")
def update_establishment(establishment_id: int, active: bool,
                         user: User = Depends(require_superadmin), db: Session = Depends(get_db)):
    est=db.get(Establishment,establishment_id)
    if not est: raise HTTPException(404,"Estabelecimento não encontrado.")
    est.active=active; db.commit()
    return {"id":est.id,"active":est.active}

@app.get("/api/establishment")
def get_my_establishment(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role=="superadmin": raise HTTPException(400,"Escolha um estabelecimento na administração geral.")
    est=db.get(Establishment,user.establishment_id)
    return {"id":est.id,"name":est.name,"public_key":est.public_key,"active":est.active,"primary_color":est.primary_color}

@app.put("/api/establishment/theme")
def update_establishment_theme(data: ThemeInput, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role == "superadmin": raise HTTPException(400, "Aceda primeiro a um estabelecimento.")
    est = db.get(Establishment, user.establishment_id)
    est.primary_color = data.primary_color.upper()
    db.commit()
    return {"primary_color": est.primary_color}

@app.get("/api/establishment/branding")
def get_establishment_branding(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role == "superadmin":
        raise HTTPException(400, "Aceda primeiro a um estabelecimento.")
    est = db.get(Establishment, user.establishment_id)
    return {"image_data": est.logo_data, "enabled": bool(est.logo_enabled)}

@app.put("/api/establishment/branding")
def save_establishment_branding(data: BrandingInput, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role != "manager" or not user.establishment_id:
        raise HTTPException(403, "Apenas o responsável do estabelecimento pode alterar a imagem.")
    import base64, re
    match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})", data.image_data)
    if not match:
        raise HTTPException(400, "Formato inválido. Utiliza PNG, JPG ou WEBP.")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except Exception:
        raise HTTPException(400, "A imagem enviada não é válida.")
    if len(raw) > 1_500_000:
        raise HTTPException(413, "A imagem deve ter no máximo 1,5 MB.")
    est = db.get(Establishment, user.establishment_id)
    if not est or not est.active:
        raise HTTPException(404, "Estabelecimento não encontrado ou inativo.")
    est.logo_data = data.image_data
    est.logo_enabled = data.enabled
    db.commit()
    return {"ok": True, "enabled": est.logo_enabled}

@app.delete("/api/establishment/branding")
def delete_establishment_branding(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role != "manager" or not user.establishment_id:
        raise HTTPException(403, "Apenas o responsável do estabelecimento pode remover a imagem.")
    est = db.get(Establishment, user.establishment_id)
    if not est:
        raise HTTPException(404, "Estabelecimento não encontrado.")
    est.logo_data = None
    est.logo_enabled = False
    db.commit()
    return {"ok": True}

@app.post("/api/establishment/close-day")
def close_establishment_day(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Fecho manual do dia: preserva histórico, encerra pendentes e reinicia sequências."""
    if user.role != "manager" or not user.establishment_id:
        raise HTTPException(403, "O fecho do dia está disponível apenas na administração do estabelecimento.")

    est = db.get(Establishment, user.establishment_id)
    if not est or not est.active:
        raise HTTPException(403, "Estabelecimento não encontrado ou inativo.")

    counters = db.scalars(
        select(Counter).where(Counter.establishment_id == est.id).order_by(Counter.id)
    ).all()
    counter_ids = [counter.id for counter in counters]

    waiting_count = 0
    called_count = 0
    if counter_ids:
        pending = db.scalars(
            select(Ticket).where(
                Ticket.establishment_id == est.id,
                Ticket.counter_id.in_(counter_ids),
                Ticket.status.in_(["waiting", "called"])
            ).with_for_update()
        ).all()
        now = datetime.utcnow()
        for ticket in pending:
            if ticket.status == "waiting":
                waiting_count += 1
            else:
                called_count += 1
            ticket.status = "not_attended"
            ticket.finished_at = now

    for counter in counters:
        counter.next_number = 1

    db.commit()
    return {
        "message": "Dia fechado. As sequências foram reiniciadas.",
        "establishment": est.name,
        "closed_at": datetime.now(timezone.utc).isoformat(),
        "waiting_closed": waiting_count,
        "called_closed": called_count,
        "counters_reset": len(counters),
        "next_number": 1
    }


@app.get("/api/media")
def list_media(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role == "superadmin":
        raise HTTPException(400, "Abre a conta de um estabelecimento para gerir conteúdos.")
    items = db.scalars(select(MediaItem).where(MediaItem.establishment_id == user.establishment_id).order_by(MediaItem.sort_order, MediaItem.id)).all()
    return [{"id":x.id,"title":x.title,"media_type":x.media_type,"url":x.url,"duration":x.duration,"active":x.active} for x in items]

@app.post("/api/media")
def create_media(data: MediaInput, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role == "superadmin" or not user.establishment_id:
        raise HTTPException(403, "Apenas o responsável do estabelecimento pode adicionar conteúdos.")
    from urllib.parse import urlparse
    parsed = urlparse(data.url.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise HTTPException(400, "Utiliza um endereço HTTPS válido.")
    if data.media_type == "youtube" and not any(h in parsed.netloc.lower() for h in ("youtube.com", "youtu.be")):
        raise HTTPException(400, "Para YouTube, indica um link youtube.com ou youtu.be.")
    item = MediaItem(establishment_id=user.establishment_id, title=data.title.strip(), media_type=data.media_type,
                     url=data.url.strip(), duration=data.duration, active=data.active,
                     sort_order=db.scalar(select(func.max(MediaItem.sort_order)).where(MediaItem.establishment_id==user.establishment_id)) or 0)
    db.add(item); db.commit(); db.refresh(item)
    return {"id":item.id,"title":item.title,"media_type":item.media_type,"url":item.url,"duration":item.duration,"active":item.active}

@app.patch("/api/media/{media_id}")
def update_media(media_id: int, active: bool, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    item=db.get(MediaItem,media_id)
    if not item: raise HTTPException(404,"Conteúdo não encontrado.")
    manager_establishment(user,item.establishment_id); item.active=active; db.commit()
    return {"id":item.id,"active":item.active}

@app.delete("/api/media/{media_id}")
def delete_media(media_id: int, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    item=db.get(MediaItem,media_id)
    if not item: raise HTTPException(404,"Conteúdo não encontrado.")
    manager_establishment(user,item.establishment_id); db.delete(item); db.commit()
    return {"ok":True}

@app.get("/api/public/media")
def public_media(key: str, db: Session = Depends(get_db)):
    est=public_establishment(db,key)
    items=db.scalars(select(MediaItem).where(MediaItem.establishment_id==est.id,MediaItem.active.is_(True)).order_by(MediaItem.sort_order,MediaItem.id)).all()
    return [{"title":x.title,"media_type":x.media_type,"url":x.url,"duration":x.duration} for x in items]

@app.get("/api/public/branding")
def public_establishment_branding(key: str, db: Session = Depends(get_db)):
    est = public_establishment(db, key)
    return {"image_data": est.logo_data if est.logo_enabled else None,
            "enabled": bool(est.logo_enabled and est.logo_data)}

@app.get("/api/public/theme")
def public_theme(key: str, db: Session = Depends(get_db)):
    est = public_establishment(db, key)
    return {"establishment": est.name, "primary_color": est.primary_color or "#1D7549"}

@app.get("/api/counters")
def list_counters(establishment_id: int, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    manager_establishment(user,establishment_id)
    items=db.scalars(select(Counter).where(Counter.establishment_id==establishment_id, Counter.deleted.is_(False)).order_by(Counter.id)).all()
    return [{"id":c.id,"name":c.name,"prefix":c.prefix,"active":c.active,"staff_key":c.staff_key} for c in items]

@app.post("/api/counters")
def create_counter(data: CounterInput, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    if user.role=="superadmin": raise HTTPException(400,"A criação de balcões deve ser feita dentro da conta do estabelecimento.")
    est=db.get(Establishment,user.establishment_id)
    if not est or not est.active: raise HTTPException(403,"Estabelecimento inativo.")
    item=Counter(establishment_id=est.id,name=data.name.strip(),prefix=data.prefix.upper(),next_number=1,staff_key=secrets.token_urlsafe(24))
    db.add(item); db.commit(); db.refresh(item)
    return {"id":item.id,"name":item.name,"prefix":item.prefix,"active":item.active}

@app.patch("/api/counters/{counter_id}")
def set_counter(counter_id:int, active:bool, user:User=Depends(require_manager), db:Session=Depends(get_db)):
    c=db.get(Counter,counter_id)
    if not c: raise HTTPException(404,"Balcão não encontrado.")
    manager_establishment(user,c.establishment_id); c.active=active; db.commit()
    return {"id":c.id,"active":c.active}

@app.delete("/api/counters/{counter_id}")
def delete_counter(counter_id:int, user:User=Depends(require_manager), db:Session=Depends(get_db)):
    c=db.get(Counter,counter_id)
    if not c or c.deleted:
        raise HTTPException(404,"Balcão não encontrado.")
    manager_establishment(user,c.establishment_id)
    # Arquiva em vez de apagar: as senhas antigas continuam ligadas ao balcão.
    c.active=False
    c.deleted=True
    db.commit()
    return {"id":c.id,"deleted":True,"history_preserved":True}

# Rotas públicas: apenas a chave aleatória do estabelecimento identifica o espaço.
@app.get("/api/public/counters")
def public_counters(key:str, db:Session=Depends(get_db)):
    est=public_establishment(db,key)
    items=db.scalars(select(Counter).where(Counter.establishment_id==est.id,Counter.active.is_(True)).order_by(Counter.id)).all()
    return {"establishment":est.name,"counters":[{"id":c.id,"name":c.name,"prefix":c.prefix} for c in items]}

@app.post("/api/public/tickets")
def public_issue_ticket(data:TicketInput,key:str,db:Session=Depends(get_db)):
    est=public_establishment(db,key)
    counter=db.get(Counter,data.counter_id)
    if not counter or not counter.active or counter.establishment_id!=est.id:
        raise HTTPException(404,"Balcão indisponível para este estabelecimento.")
    number=counter.next_number; counter.next_number+=1
    ticket=Ticket(establishment_id=est.id,counter_id=counter.id,number=number,status="waiting")
    db.add(ticket); db.commit(); db.refresh(ticket)
    return {"id":ticket.id,"ticket":f"{counter.prefix}{number:03d}","status":ticket.status}

@app.post("/api/public/virtual-tickets")
def public_issue_virtual_ticket(data: VirtualTicketInput, key: str, db: Session = Depends(get_db)):
    est = public_establishment(db, key)
    counter = db.get(Counter, data.counter_id)
    if not counter or not counter.active or counter.establishment_id != est.id:
        raise HTTPException(404, "Balcão indisponível para este estabelecimento.")
    digits = re.sub(r"\D", "", data.phone)
    if len(digits) < 9 or len(digits) > 15:
        raise HTTPException(400, "Indica um número de telemóvel válido.")
    phone_hash = hashlib.sha256((est.public_key + ":" + digits).encode()).hexdigest()
    active = db.scalar(select(Ticket).where(Ticket.establishment_id == est.id,
        Ticket.phone_hash == phone_hash, Ticket.status.in_(["waiting", "called"])))
    if active:
        raise HTTPException(409, "Já tens uma senha ativa neste estabelecimento.")
    number = counter.next_number
    counter.next_number += 1
    vtoken = secrets.token_urlsafe(32)
    ptoken = secrets.token_urlsafe(32)
    ticket = Ticket(establishment_id=est.id, counter_id=counter.id, number=number,
        status="waiting", is_virtual=True, phone_hash=phone_hash,
        virtual_token=vtoken, presence_token=ptoken, presence_confirmed=False)
    db.add(ticket); db.commit(); db.refresh(ticket)
    return {"ticket": f"{counter.prefix}{number:03d}", "virtual_token": vtoken,
        "presence_url": "/presence.html?e=" + est.public_key,
        "status": ticket.status}

@app.get("/api/public/virtual-tickets/{token}")
def public_virtual_ticket_status(token: str, db: Session = Depends(get_db)):
    ticket = db.scalar(select(Ticket).where(Ticket.virtual_token == token))
    if not ticket:
        raise HTTPException(404, "Senha virtual não encontrada.")
    counter = db.get(Counter, ticket.counter_id)
    est = db.get(Establishment, ticket.establishment_id)
    ahead = db.scalar(select(func.count(Ticket.id)).where(Ticket.counter_id == ticket.counter_id,
        Ticket.status == "waiting", Ticket.created_at < ticket.created_at)) or 0
    current = db.scalar(select(Ticket).where(Ticket.counter_id == ticket.counter_id,
        Ticket.status == "called").order_by(Ticket.called_at.desc()).limit(1))
    avg = db.scalar(select(func.avg(Ticket.finished_at - Ticket.called_at)).where(
        Ticket.counter_id == ticket.counter_id, Ticket.finished_at.is_not(None),
        Ticket.called_at.is_not(None)))
    estimate = max(0, int(ahead * 5))
    status = ticket.status
    return {"establishment": est.name, "ticket": f"{counter.prefix}{ticket.number:03d}",
        "counter": counter.name, "status": status, "people_ahead": ahead,
        "estimated_minutes": estimate, "current": f"{counter.prefix}{current.number:03d}" if current else None,
        "presence_confirmed": bool(ticket.presence_confirmed),
        "called": status == "called", "message": "É a tua vez! Dirige-te ao balcão." if status == "called" else ("Presença confirmada." if ticket.presence_confirmed else "Acompanha a fila e confirma a presença ao chegar." )}

@app.post("/api/public/presence")
def public_confirm_presence(key: str, token: str, db: Session = Depends(get_db)):
    est = public_establishment(db, key)
    ticket = db.scalar(select(Ticket).where(Ticket.virtual_token == token,
        Ticket.establishment_id == est.id, Ticket.status == "waiting"))
    if not ticket:
        raise HTTPException(404, "Código de presença inválido ou senha já chamada.")
    ticket.presence_confirmed = True
    db.commit()
    return {"ok": True, "message": "Presença confirmada. Podes acompanhar a tua senha no telemóvel."}


@app.get("/api/public/tv")
def public_tv(key:str,db:Session=Depends(get_db)):
    est=public_establishment(db,key)
    latest=db.scalars(select(Ticket).where(Ticket.establishment_id==est.id,
        Ticket.called_at.is_not(None),Ticket.status.in_(["called","finished"]))
        .order_by(Ticket.called_at.desc(),Ticket.id.desc()).limit(6)).all()
    waiting=db.scalars(select(Ticket).where(Ticket.establishment_id==est.id,Ticket.status=="waiting")
        .order_by(Ticket.created_at,Ticket.id).limit(12)).all()
    def fmt(t):
        c=db.get(Counter,t.counter_id); return ticket_label(t,c)
    return {"establishment":est.name,"current":fmt(latest[0]) if latest else None,
            "history":[fmt(t) for t in latest[1:4]],"waiting":[fmt(t) for t in waiting]}

def public_staff_counter(db: Session, key: str):
    counter = db.scalar(select(Counter).where(Counter.staff_key == key, Counter.active.is_(True)))
    if not counter:
        raise HTTPException(404, "Link de balcão inválido ou balcão inativo.")
    est = db.get(Establishment, counter.establishment_id)
    if not est or not est.active:
        raise HTTPException(404, "Estabelecimento inativo.")
    return counter

@app.get("/api/public/staff")
def public_staff_info(key: str, db: Session = Depends(get_db)):
    c = public_staff_counter(db, key)
    est = db.get(Establishment, c.establishment_id)
    return {"establishment": est.name, "counter": c.name, "prefix": c.prefix}

@app.get("/api/public/staff/theme")
def public_staff_theme(key: str, db: Session = Depends(get_db)):
    c = public_staff_counter(db, key)
    est = db.get(Establishment, c.establishment_id)
    return {"primary_color": est.primary_color or "#1D7549"}

@app.get("/api/public/staff/queues")
def public_staff_queues(key: str, db: Session = Depends(get_db)):
    own = public_staff_counter(db, key)
    est = db.get(Establishment, own.establishment_id)
    counters = db.scalars(select(Counter).where(Counter.establishment_id == est.id, Counter.active.is_(True)).order_by(Counter.id)).all()
    result = []
    for c in counters:
        count = db.scalar(select(func.count(Ticket.id)).where(Ticket.counter_id == c.id, Ticket.status == "waiting")) or 0
        tickets = db.scalars(select(Ticket).where(Ticket.counter_id == c.id, Ticket.status == "waiting").order_by(Ticket.created_at, Ticket.id).limit(30)).all()
        result.append({"counter_id": c.id, "name": c.name, "prefix": c.prefix, "waiting_count": count, "waiting": [ticket_label(t, c) for t in tickets]})
    return {"establishment": est.name, "queues": result}

@app.post("/api/public/staff/counters/{counter_id}/call-next")
def public_staff_call_counter(counter_id: int, key: str, db: Session = Depends(get_db)):
    own = public_staff_counter(db, key)
    target = db.get(Counter, counter_id)
    if not target or not target.active or target.establishment_id != own.establishment_id:
        raise HTTPException(403, "Este balcão não pertence ao mesmo estabelecimento ou está inativo.")
    t = db.scalars(select(Ticket).where(Ticket.counter_id == target.id, Ticket.status == "waiting").order_by(Ticket.created_at, Ticket.id).limit(1)).first()
    while t and t.is_virtual and not t.presence_confirmed:
        t.status = "not_attended"; t.finished_at = datetime.utcnow(); db.flush()
        t = db.scalars(select(Ticket).where(Ticket.counter_id == target.id, Ticket.status == "waiting").order_by(Ticket.created_at, Ticket.id).limit(1)).first()
    if not t:
        db.commit()
        return {"message": "Não existem senhas em espera com presença confirmada neste balcão."}
    t.status = "called"; t.called_at = datetime.utcnow(); db.commit()
    return ticket_label(t, target)

@app.post("/api/public/staff/call-next")
def public_staff_call_next(key: str, db: Session = Depends(get_db)):
    c = public_staff_counter(db, key)
    t = db.scalars(select(Ticket).where(Ticket.counter_id == c.id, Ticket.status == "waiting")
        .order_by(Ticket.created_at, Ticket.id).limit(1)).first()
    while t and t.is_virtual and not t.presence_confirmed:
        t.status = "not_attended"; t.finished_at = datetime.utcnow(); db.flush()
        t = db.scalars(select(Ticket).where(Ticket.counter_id == c.id, Ticket.status == "waiting")
            .order_by(Ticket.created_at, Ticket.id).limit(1)).first()
    if not t:
        db.commit()
        return {"message": "Não existem senhas em espera com presença confirmada."}
    t.status = "called"; t.called_at = datetime.utcnow(); db.commit()
    return ticket_label(t, c)

@app.post("/api/public/staff/tickets/{ticket_id}/repeat")
def public_staff_repeat(ticket_id: int, key: str, db: Session = Depends(get_db)):
    c = public_staff_counter(db, key)
    t = db.get(Ticket, ticket_id)
    if not t or t.establishment_id != c.establishment_id or t.status != "called":
        raise HTTPException(404, "Senha não encontrada ou não está em atendimento neste estabelecimento.")
    t.called_at = datetime.utcnow(); db.commit()
    return ticket_label(t, db.get(Counter, t.counter_id))

@app.post("/api/public/staff/tickets/{ticket_id}/finish")
def public_staff_finish(ticket_id: int, key: str, db: Session = Depends(get_db)):
    c = public_staff_counter(db, key)
    t = db.get(Ticket, ticket_id)
    if not t or t.establishment_id != c.establishment_id or t.status != "called":
        raise HTTPException(404, "Senha não encontrada ou não está em atendimento neste estabelecimento.")
    t.status = "finished"; t.finished_at = datetime.utcnow(); db.commit()
    return {"id": t.id, "status": "finished"}

@app.post("/api/staff/counters/{counter_id}/call-next")
def call_next(counter_id:int,user:User=Depends(require_manager),db:Session=Depends(get_db)):
    c=db.get(Counter,counter_id)
    if not c or not c.active: raise HTTPException(404,"Balcão indisponível.")
    manager_establishment(user,c.establishment_id)
    t=db.scalars(select(Ticket).where(Ticket.counter_id==c.id,Ticket.status=="waiting")
        .order_by(Ticket.created_at,Ticket.id).limit(1)).first()
    while t and t.is_virtual and not t.presence_confirmed:
        t.status="not_attended"; t.finished_at=datetime.utcnow(); db.flush()
        t=db.scalars(select(Ticket).where(Ticket.counter_id==c.id,Ticket.status=="waiting")
            .order_by(Ticket.created_at,Ticket.id).limit(1)).first()
    if not t:
        db.commit()
        return {"message":"Não existem senhas em espera com presença confirmada."}
    t.status="called"; t.called_at=datetime.utcnow(); db.commit()
    return ticket_label(t,c)

@app.post("/api/staff/tickets/{ticket_id}/repeat")
def repeat_ticket(ticket_id:int,user:User=Depends(require_manager),db:Session=Depends(get_db)):
    t=db.get(Ticket,ticket_id)
    if not t or t.status!="called": raise HTTPException(404,"Senha não encontrada ou não está em atendimento.")
    manager_establishment(user,t.establishment_id)
    t.called_at=datetime.utcnow(); db.commit()
    return ticket_label(t,db.get(Counter,t.counter_id))

@app.post("/api/staff/tickets/{ticket_id}/finish")
def finish_ticket(ticket_id:int,user:User=Depends(require_manager),db:Session=Depends(get_db)):
    t=db.get(Ticket,ticket_id)
    if not t or t.status!="called": raise HTTPException(404,"Senha não encontrada ou não está em atendimento.")
    manager_establishment(user,t.establishment_id)
    t.status="finished"; t.finished_at=datetime.utcnow(); db.commit()
    return {"id":t.id,"status":"finished"}
