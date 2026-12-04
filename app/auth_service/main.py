import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from pwdlib import PasswordHash
from sqlalchemy import DateTime, String, create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.common.security import authenticated_account, create_access_token, jwt_secret

DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL must be set for the authentication service")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
password_hash = PasswordHash.recommended()


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    jwt_secret()
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="ClearPath Lending Authentication Service", lifespan=lifespan)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class AccountResponse(BaseModel):
    token: str
    email: EmailStr


def normalize_email(email: str) -> str:
    return email.strip().lower()


@app.get("/health/live")
def liveness():
    return {"status": "ok"}


@app.get("/health/ready")
def readiness():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.post("/api/auth/register", response_model=AccountResponse, status_code=201)
def register(credentials: Credentials):
    email = normalize_email(str(credentials.email))
    with SessionLocal() as session:
        if session.scalar(select(Account.id).where(Account.email == email)):
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        account = Account(email=email, password_hash=password_hash.hash(credentials.password))
        session.add(account)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(
                status_code=409, detail="An account with this email already exists."
            ) from None
        session.refresh(account)
        token = create_access_token(account.id, account.email)
        return AccountResponse(token=token, email=account.email)


@app.post("/api/auth/login", response_model=AccountResponse)
def login(credentials: Credentials):
    email = normalize_email(str(credentials.email))
    with SessionLocal() as session:
        account = session.scalar(select(Account).where(Account.email == email))
        if account is None or not password_hash.verify(credentials.password, account.password_hash):
            raise HTTPException(status_code=401, detail="Email or password is incorrect.")
        token = create_access_token(account.id, account.email)
        return AccountResponse(token=token, email=account.email)


@app.get("/api/auth/me")
def current_account(request: Request):
    account = authenticated_account(request)
    return {"email": account["email"]}


@app.get("/health")
def health():
    return {"status": "ok"}
