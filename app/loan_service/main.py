import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import CheckConstraint, DateTime, Numeric, String, create_engine, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.common.security import authenticated_account, jwt_secret

DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL must be set for the loan service")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
CURRENCIES = {"in": "INR", "us": "USD", "uk": "GBP"}
PURPOSES = {
    "debt_consolidation",
    "home_improvement",
    "major_purchase",
    "medical",
    "other",
}


class Base(DeclarativeBase):
    pass


class LoanApplication(Base):
    __tablename__ = "loan_applications"
    __table_args__ = (
        CheckConstraint("amount >= 1 AND amount <= 10000", name="ck_loan_amount_range"),
        CheckConstraint("region IN ('in', 'us', 'uk')", name="ck_loan_region"),
        CheckConstraint(
            "(region = 'in' AND currency = 'INR') OR "
            "(region = 'us' AND currency = 'USD') OR "
            "(region = 'uk' AND currency = 'GBP')",
            name="ck_loan_region_currency",
        ),
        CheckConstraint(
            "purpose IN ('debt_consolidation', 'home_improvement', "
            "'major_purchase', 'medical', 'other')",
            name="ck_loan_purpose",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str] = mapped_column(String(25), nullable=False)
    region: Mapped[str] = mapped_column(String(2), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    jwt_secret()
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="ClearPath Lending Loan Service", lifespan=lifespan)


class LoanApplicationInput(BaseModel):
    region: Literal["in", "us", "uk"]
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=25)
    amount: Decimal = Field(ge=Decimal("1"), le=Decimal("10000"), max_digits=10, decimal_places=2)
    purpose: Literal[
        "debt_consolidation", "home_improvement", "major_purchase", "medical", "other"
    ]

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Please enter your full name.")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[+0-9][0-9 ()-]{5,23}[0-9]", value):
            raise ValueError("Enter a valid phone number.")
        return value


class LoanApplicationResponse(BaseModel):
    id: UUID
    region: str
    amount: Decimal
    currency: str
    created_at: datetime


@app.get("/health/live")
def liveness():
    return {"status": "ok"}


@app.get("/health/ready")
def readiness():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.post("/api/loans", response_model=LoanApplicationResponse, status_code=201)
def create_loan_application(data: LoanApplicationInput, request: Request):
    account = authenticated_account(request)
    currency = CURRENCIES[data.region]
    with SessionLocal() as session:
        application = LoanApplication(
            user_id=account["id"],
            email=account["email"],
            full_name=data.full_name,
            phone=data.phone,
            region=data.region,
            amount=data.amount,
            currency=currency,
            purpose=data.purpose,
        )
        session.add(application)
        session.commit()
        session.refresh(application)
        return LoanApplicationResponse(
            id=application.id,
            region=application.region,
            amount=application.amount,
            currency=application.currency,
            created_at=application.created_at,
        )


@app.get("/api/loans")
def list_my_applications(request: Request):
    account = authenticated_account(request)
    with SessionLocal() as session:
        applications = session.scalars(
            select(LoanApplication)
            .where(LoanApplication.user_id == account["id"])
            .order_by(LoanApplication.created_at.desc())
        ).all()
        return [
            LoanApplicationResponse(
                id=item.id,
                region=item.region,
                amount=item.amount,
                currency=item.currency,
                created_at=item.created_at,
            )
            for item in applications
        ]


@app.get("/api/loans/{application_id}", response_model=LoanApplicationResponse)
def get_my_application(application_id: UUID, request: Request):
    account = authenticated_account(request)
    with SessionLocal() as session:
        application = session.scalar(
            select(LoanApplication).where(
                LoanApplication.id == application_id,
                LoanApplication.user_id == account["id"],
            )
        )
        if application is None:
            raise HTTPException(status_code=404, detail="Loan request not found.")
        return LoanApplicationResponse(
            id=application.id,
            region=application.region,
            amount=application.amount,
            currency=application.currency,
            created_at=application.created_at,
        )


@app.get("/health")
def health():
    return {"status": "ok"}
