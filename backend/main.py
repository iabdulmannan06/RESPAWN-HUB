from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import math
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from pwdlib import PasswordHash
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    inspect,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
LOGGER = logging.getLogger(__name__)
AREAS = {
    "Gulberg": (31.5204, 74.3587),
    "DHA": (31.4697, 74.4094),
    "Johar Town": (31.4697, 74.2728),
    "Model Town": (31.4840, 74.3210),
    "Bahria Town": (31.3670, 74.1850),
}
SEED_ARENAS = (
    {
        "id": "a1",
        "name": "Nexus Arena",
        "area": "Gulberg",
        "lat": 31.5156,
        "lng": 74.3520,
        "address": "Main Boulevard, Gulberg III",
    },
    {
        "id": "a2",
        "name": "Pixel Pit",
        "area": "DHA",
        "lat": 31.4710,
        "lng": 74.4035,
        "address": "Phase 5 Commercial",
    },
    {
        "id": "a3",
        "name": "Respawn Lounge",
        "area": "Johar Town",
        "lat": 31.4690,
        "lng": 74.2790,
        "address": "Block R2, Johar Town",
    },
)
SEED_CONSOLES = (
    ("c1", "a1", "PS5 #1", "PlayStation 5", "active"),
    ("c2", "a1", "Xbox Series X #1", "Xbox Series X", "active"),
    ("c3", "a1", "PC Rig #1", "PC", "active"),
    ("c4", "a2", "PS5 #1", "PlayStation 5", "active"),
    ("c5", "a2", "PS4 #1", "PlayStation 4", "maintenance"),
    ("c6", "a3", "PS5 #1", "PlayStation 5", "active"),
    ("c7", "a3", "Xbox One #1", "Xbox One", "active"),
)
MAX_LOGIN_FAILURES = 3
LOGIN_LOCK_SECONDS = 60
MAX_OTP_TRIES = 3
OTP_LIFETIME = timedelta(minutes=5)
RESEND_COOLDOWN = timedelta(seconds=30)
TRUSTED_DEVICE_DAYS = 30
TRUSTED_DEVICE_COOKIE = "rh_trusted_device"
MAX_AVATAR_BYTES = 48_000
SLOT_START = 10
SLOT_END = 23
PASSWORD_HASHER = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("not-a-real-account-password")
FRONTEND_FILES = {
    "index.html",
    "login.html",
    "home.html",
    "owner.html",
    "auth.js",
    "core.js",
    "script.js",
    "style.css",
    "bg-shapes.js",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = ""
    jwt_secret_key: str = ""
    emailjs_service_id: str = ""
    emailjs_template_id: str = ""
    emailjs_public_key: str = ""
    emailjs_private_key: str = ""
    whatsapp_otp_enabled: bool = False
    waha_base_url: str = "http://localhost:3000"
    waha_api_key: str = ""
    waha_session: str = "default"
    cors_origins: str = "http://localhost:5500,http://127.0.0.1:5500"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    area: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    avatar_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False
    )


class Arena(Base):
    __tablename__ = "arenas"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    area: Mapped[str] = mapped_column(String(40), nullable=False)
    lat: Mapped[float] = mapped_column(nullable=False)
    lng: Mapped[float] = mapped_column(nullable=False)
    address: Mapped[str] = mapped_column(String(200), nullable=False)
class Console(Base):
    __tablename__ = "consoles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    arena_id: Mapped[str] = mapped_column(ForeignKey("arenas.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint(
            "console_id",
            "booking_date",
            "hour",
            "active_slot",
            name="uq_console_active_booking_slot",
        ),
        UniqueConstraint(
            "user_id",
            "booking_date",
            "hour",
            "active_slot",
            name="uq_user_active_booking_slot",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    arena_id: Mapped[str] = mapped_column(ForeignKey("arenas.id"), nullable=False)
    console_id: Mapped[str | None] = mapped_column(
        ForeignKey("consoles.id", ondelete="SET NULL"), index=True, nullable=True
    )
    booking_date: Mapped[date] = mapped_column(Date, nullable=False)
    hour: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="confirmed", nullable=False)
    active_slot: Mapped[bool | None] = mapped_column(Boolean, default=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False
    )


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(10), nullable=False)
    email: Mapped[str] = mapped_column(String(254), index=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    area: Mapped[str | None] = mapped_column(String(40), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    remember: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    code_salt: Mapped[str] = mapped_column(String(32), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    tries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TrustedDevice(Base):
    __tablename__ = "trusted_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    role: Literal["player", "admin"]
    area: str | None
    avatar_data: str | None
    created_at: datetime
    avatar_data: str | None
    created_at: datetime


class LoginStart(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=128)
    role: Literal["player", "admin"]
    remember: bool = False

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not valid_email(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized


class RegistrationStart(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    email: str
    phone: str = Field(max_length=32)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["player", "admin"]
    area: str | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter your full name.")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not valid_email(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        normalized = re.sub(r"[\s-]", "", value)
        if not re.fullmatch(r"\+[1-9]\d{7,14}", normalized):
            raise ValueError("Enter a phone number in international format, e.g. +923001234567.")
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if not any(char.islower() for char in value) or not any(char.isupper() for char in value) or not any(
            char.isdigit() for char in value
        ):
            raise ValueError("Use upper and lower case letters plus a number.")
        return value

    @field_validator("area")
    @classmethod
    def validate_area(cls, value: str | None) -> str | None:
        if value is not None and value not in AREAS:
            raise ValueError("Choose your area.")
        return value

    @model_validator(mode="after")
    def validate_role_area(self):
        if self.role == "player" and not self.area:
            raise ValueError("Choose your area.")
        return self


class VerifyCodeInput(BaseModel):
    challenge_id: str
    code: str = Field(pattern=r"^\d{6}$")


class ResendCodeInput(BaseModel):
    challenge_id: str


class BookingCreate(BaseModel):
    console_id: str
    date: date
    hour: int = Field(ge=SLOT_START, lt=SLOT_END)


class AreaUpdate(BaseModel):
    area: str

    @field_validator("area")
    @classmethod
    def validate_area(cls, value: str) -> str:
        if value not in AREAS:
            raise ValueError("Choose a valid area.")
        return value


class PlayerProfileUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    area: str
    avatar_data: str | None = Field(default=None, max_length=65000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter your full name.")
        return value

    @field_validator("area")
    @classmethod
    def validate_area(cls, value: str) -> str:
        if value not in AREAS:
            raise ValueError("Choose a valid area.")
        return value

    @field_validator("avatar_data")
    @classmethod
    def validate_avatar_data(cls, value: str | None) -> str | None:
        if value is None:
            return None
        prefix, separator, encoded_image = value.partition(",")
        match = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64", prefix, re.IGNORECASE)
        if not separator or not match:
            raise ValueError("Upload a JPEG, PNG, or WebP profile picture.")
        if len(encoded_image) > ((MAX_AVATAR_BYTES + 2) // 3) * 4:
            raise ValueError("Profile pictures must be 48 KB or smaller after compression.")
        try:
            image_bytes = base64.b64decode(encoded_image, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("The profile picture is not valid base64 image data.") from error
        if len(image_bytes) > MAX_AVATAR_BYTES:
            raise ValueError("Profile pictures must be 48 KB or smaller after compression.")

        mime_type = match.group(1).lower()
        is_valid_image = {
            "image/jpeg": image_bytes.startswith(b"\xff\xd8\xff"),
            "image/png": image_bytes.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/webp": (
                len(image_bytes) >= 12
                and image_bytes[:4] == b"RIFF"
                and image_bytes[8:12] == b"WEBP"
            ),
        }[mime_type]
        if not is_valid_image:
            raise ValueError("The profile picture does not match its image format.")
        normalized_image = base64.b64encode(image_bytes).decode("ascii")
        return f"data:{mime_type};base64,{normalized_image}"


class PasswordChangeInput(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        if not any(char.islower() for char in value) or not any(char.isupper() for char in value) or not any(
            char.isdigit() for char in value
        ):
            raise ValueError("Use upper and lower case letters plus a number.")
        return value


class ConsoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    type: str = Field(min_length=1, max_length=40)

    @field_validator("name", "type")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name and type are required.")
        return value


class OwnerArenaDetails(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    address: str = Field(min_length=3, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

    @field_validator("name", "address")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if len(value) < 2:
            raise ValueError("Enter a valid arena name.")
        return value

    @field_validator("address")
    @classmethod
    def validate_address(cls, value: str) -> str:
        if len(value) < 3:
            raise ValueError("Enter a valid street address.")
        return value


class OwnerArenaCreate(OwnerArenaDetails):
    area: str | None = None

    @field_validator("area")
    @classmethod
    def validate_area(cls, value: str | None) -> str | None:
        if value is not None and value not in AREAS:
            raise ValueError("Choose a valid area.")
        return value


class ConsoleUpdate(BaseModel):
    status: Literal["active", "maintenance"]


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    remember: bool
    user: UserOut


def valid_email(value: str) -> bool:
    import re

    return bool(re.fullmatch(r"[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}", value))


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def mask_email(email: str) -> str:
    local, domain = email.split("@", 1)
    return f"{local[:2]}•••@{domain}" if len(local) > 2 else f"{local[0]}•••@{domain}"


def distance_km(origin: tuple[float, float], destination: tuple[float, float]) -> float:
    lat1, lng1 = map(math.radians, origin)
    lat2, lng2 = map(math.radians, destination)
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(value))


def nearest_area(latitude: float, longitude: float) -> str:
    return min(
        AREAS,
        key=lambda candidate: distance_km(AREAS[candidate], (latitude, longitude)),
    )


def is_past_slot(day: date, hour: int) -> bool:
    current = datetime.now().astimezone()
    return datetime.combine(day, datetime.min.time()).replace(hour=hour) <= current.replace(tzinfo=None)


def normalize_database_url(database_url: str) -> str:
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://"):]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://"):]
    return database_url


def create_app(
    *,
    database_url: str | None = None,
    jwt_secret_key: str | None = None,
    email_sender=None,
) -> FastAPI:
    settings = Settings()
    db_url = database_url if database_url is not None else settings.database_url
    if db_url:
        db_url = normalize_database_url(db_url)
    signing_key = jwt_secret_key if jwt_secret_key is not None else settings.jwt_secret_key
    engine = None
    session_factory = None
    if db_url:
        engine_options = {"pool_pre_ping": True}
        if db_url.startswith("sqlite"):
            engine_options["connect_args"] = {"check_same_thread": False}
            if ":memory:" in db_url or db_url.endswith("sqlite://"):
                engine_options["poolclass"] = StaticPool
        engine = create_engine(db_url, **engine_options)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def send_otp_email(email: str, name: str, code: str) -> None:
        if not all((settings.emailjs_service_id, settings.emailjs_template_id, settings.emailjs_public_key)):
            raise HTTPException(
                status_code=503,
                detail="Email verification is not configured. Set the EmailJS service, template, and public key in backend/.env.",
            )
        if not settings.emailjs_private_key:
            raise HTTPException(
                status_code=503,
                detail="Set EMAILJS_PRIVATE_KEY in backend/.env for server-side email sending.",
            )
        try:
            response = httpx.post(
                "https://api.emailjs.com/api/v1.0/email/send",
                json={
                    "service_id": settings.emailjs_service_id,
                    "template_id": settings.emailjs_template_id,
                    "user_id": settings.emailjs_public_key,
                    "accessToken": settings.emailjs_private_key,
                    "template_params": {
                        "to_email": email,
                        "to_name": name,
                        "otp_code": code,
                        "expires_minutes": 5,
                        "app_name": "Respawn Hub",
                    },
                },
                timeout=15,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            response_text = re.sub(
                r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",
                "[redacted email]",
                error.response.text,
                flags=re.IGNORECASE,
            )[:300]
            LOGGER.error(
                "EmailJS rejected delivery with HTTP %s: %s",
                error.response.status_code,
                response_text,
            )
            if (
                error.response.status_code == 403
                and "server-side environments is disabled" in error.response.text.lower()
            ):
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "EmailJS server-side sending is disabled. In your EmailJS account security settings, "
                        "enable API access from server-side environments, then retry."
                    ),
                ) from error
            raise HTTPException(status_code=502, detail="Email delivery failed. Please try again.") from error
        except httpx.RequestError as error:
            LOGGER.error("EmailJS request failed: %s", type(error).__name__)
            raise HTTPException(
                status_code=502,
                detail="Could not reach EmailJS. Check the server's internet connection and try again.",
            ) from error

    def send_whatsapp_otp(phone: str, otp_code: str, name: str) -> bool:
        if not settings.whatsapp_otp_enabled:
            return False
        if not settings.waha_api_key:
            LOGGER.error("WAHA OTP delivery is enabled but WAHA_API_KEY is not configured.")
            return False
        try:
            response = httpx.post(
                f"{settings.waha_base_url.rstrip('/')}/api/sendText",
                headers={"X-Api-Key": settings.waha_api_key},
                json={
                    "session": settings.waha_session,
                    "chatId": f"{phone.removeprefix('+')}@c.us",
                    "text": (
                        f"Hi {name}, your Respawn Hub verification code is {otp_code}. "
                        "It expires in 5 minutes."
                    ),
                },
                timeout=15,
            )
            response.raise_for_status()
            return True
        except httpx.HTTPStatusError as error:
            LOGGER.error("WAHA rejected WhatsApp OTP delivery with HTTP %s.", error.response.status_code)
        except httpx.RequestError as error:
            LOGGER.error("WAHA WhatsApp OTP request failed: %s", type(error).__name__)
        return False

    deliver_email = email_sender or send_otp_email
    bearer_scheme = HTTPBearer(auto_error=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if not signing_key or len(signing_key) < 32:
            raise RuntimeError("Set JWT_SECRET_KEY to a random value of at least 32 characters in backend/.env.")
        if engine is None or session_factory is None:
            raise RuntimeError("Set DATABASE_URL in backend/.env before starting the API.")
        Base.metadata.create_all(engine)
        migrate_owner_arena_schema(engine)
        migrate_user_avatar_schema(engine)
        migrate_user_token_version_schema(engine)
        migrate_user_phone_schema(engine)
        seed_database(session_factory)
        yield

    app = FastAPI(title="Respawn Hub API", version="1.0.0", lifespan=lifespan)
    origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.engine = engine
    app.state.session_factory = session_factory

    def get_db():
        if session_factory is None:
            raise HTTPException(status_code=503, detail="Set DATABASE_URL in backend/.env.")
        with session_factory() as db:
            yield db

    def current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
        db: Session = Depends(get_db),
    ) -> User:
        if not credentials:
            raise HTTPException(status_code=401, detail="Please log in.")
        try:
            payload = jwt.decode(credentials.credentials, signing_key, algorithms=["HS256"])
            user_id = int(payload["sub"])
            token_version = int(payload.get("ver", 0))
        except (jwt.PyJWTError, KeyError, TypeError, ValueError) as error:
            raise HTTPException(status_code=401, detail="Your session expired. Please log in again.") from error
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(status_code=401, detail="Account not found. Please log in again.")
        if token_version != user.token_version:
            raise HTTPException(status_code=401, detail="Your session expired. Please log in again.")
        return user

    def require_owner(user: User = Depends(current_user)) -> User:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Arena owner access is required.")
        return user

    def owned_arena(db: Session, user: User) -> Arena:
        arena = db.scalar(select(Arena).where(Arena.owner_id == user.id))
        if not arena:
            raise HTTPException(status_code=409, detail="Create your arena before managing consoles or bookings.")
        return arena

    def create_challenge(
        db: Session,
        *,
        purpose: str,
        email: str,
        name: str,
        role: str,
        area: str | None,
        phone: str | None,
        password_hash: str | None,
        user_id: int | None,
        remember: bool,
    ) -> tuple[OtpChallenge, bool]:
        for old in db.scalars(
            select(OtpChallenge).where(OtpChallenge.email == email, OtpChallenge.purpose == purpose)
        ):
            db.delete(old)
        code = f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        challenge = OtpChallenge(
            id=str(uuid.uuid4()),
            purpose=purpose,
            email=email,
            phone=phone,
            name=name,
            role=role,
            area=area,
            password_hash=password_hash,
            user_id=user_id,
            remember=remember,
            code_salt=salt,
            code_hash=hashlib.sha256(f"{salt}:{code}".encode()).hexdigest(),
            expires_at=utcnow() + OTP_LIFETIME,
            last_sent_at=utcnow(),
            tries=0,
        )
        db.add(challenge)
        db.commit()
        try:
            deliver_email(email, name, code)
        except HTTPException:
            db.delete(challenge)
            db.commit()
            raise
        whatsapp_sent = purpose == "register" and bool(phone) and send_whatsapp_otp(phone, code, name)
        return challenge, whatsapp_sent

    def make_token(user: User, remember: bool) -> str:
        lifetime = timedelta(days=7) if remember else timedelta(minutes=30)
        expires = datetime.now(timezone.utc) + lifetime
        return jwt.encode(
            {"sub": str(user.id), "ver": user.token_version, "exp": expires},
            signing_key,
            algorithm="HS256",
        )

    def auth_result(user: User, remember: bool) -> dict:
        return {
            "access_token": make_token(user, remember),
            "token_type": "bearer",
            "remember": remember,
            "user": UserOut.model_validate(user).model_dump(),
        }

    def trusted_device_cookie_is_valid(db: Session, user: User, cookie: str | None) -> bool:
        if not cookie:
            return False
        token_hash = hashlib.sha256(cookie.encode()).hexdigest()
        device = db.scalar(select(TrustedDevice).where(TrustedDevice.token_hash == token_hash))
        if not device or device.user_id != user.id:
            return False
        now = utcnow()
        if device.expires_at <= now:
            db.delete(device)
            db.commit()
            return False
        device.last_used_at = now
        db.commit()
        return True

    @app.get("/api/health")
    def health(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}

    @app.post("/api/auth/login")
    def start_login(
        payload: LoginStart,
        request: Request,
        db: Session = Depends(get_db),
    ):
        now = utcnow()
        attempt = db.get(LoginAttempt, payload.email)
        if attempt and attempt.locked_until and attempt.locked_until > now:
            seconds = max(1, math.ceil((attempt.locked_until - now).total_seconds()))
            raise HTTPException(status_code=429, detail=f"Too many failed attempts. Try again in {seconds}s.")

        user = db.scalar(select(User).where(User.email == payload.email, User.role == payload.role))
        stored_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
        if not PASSWORD_HASHER.verify(payload.password, stored_hash) or user is None:
            if attempt is None:
                attempt = LoginAttempt(email=payload.email, failures=0)
                db.add(attempt)
            attempt.failures += 1
            if attempt.failures >= MAX_LOGIN_FAILURES:
                attempt.failures = 0
                attempt.locked_until = now + timedelta(seconds=LOGIN_LOCK_SECONDS)
                db.commit()
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed attempts. Try again in {LOGIN_LOCK_SECONDS}s.",
                )
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid email or password.")

        if attempt:
            db.delete(attempt)
            db.commit()
        if payload.remember and trusted_device_cookie_is_valid(
            db,
            user,
            request.cookies.get(TRUSTED_DEVICE_COOKIE),
        ):
            return auth_result(user, remember=True)
        challenge, _ = create_challenge(
            db,
            purpose="login",
            email=user.email,
            name=user.name,
            role=user.role,
            area=user.area,
            phone=None,
            password_hash=None,
            user_id=user.id,
            remember=payload.remember,
        )
        return {"challenge_id": challenge.id, "email": mask_email(user.email)}

    @app.post("/api/auth/register")
    def start_registration(payload: RegistrationStart, db: Session = Depends(get_db)):
        if db.scalar(select(User.id).where(User.email == payload.email)):
            raise HTTPException(
                status_code=409,
                detail="Could not create this account. If you already have one, log in.",
            )
        if payload.role == "player" and payload.area not in AREAS:
            raise HTTPException(status_code=422, detail="Choose your area.")
        password_hash = PASSWORD_HASHER.hash(payload.password)
        challenge, whatsapp_sent = create_challenge(
            db,
            purpose="register",
            email=payload.email,
            name=payload.name,
            role=payload.role,
            area=payload.area if payload.role == "player" else None,
            phone=payload.phone,
            password_hash=password_hash,
            user_id=None,
            remember=False,
        )
        return {
            "challenge_id": challenge.id,
            "email": mask_email(payload.email),
            "whatsapp_sent": whatsapp_sent,
        }

    @app.post("/api/auth/resend")
    def resend_code(payload: ResendCodeInput, db: Session = Depends(get_db)):
        challenge = db.get(OtpChallenge, payload.challenge_id)
        if not challenge or challenge.expires_at <= utcnow():
            raise HTTPException(status_code=400, detail="Your verification session expired. Please start again.")
        remaining = RESEND_COOLDOWN - (utcnow() - challenge.last_sent_at)
        if remaining.total_seconds() > 0:
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {math.ceil(remaining.total_seconds())}s before requesting another code.",
            )
        code = f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        deliver_email(challenge.email, challenge.name, code)
        whatsapp_sent = (
            challenge.purpose == "register"
            and bool(challenge.phone)
            and send_whatsapp_otp(challenge.phone, code, challenge.name)
        )
        challenge.code_salt = salt
        challenge.code_hash = hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()
        challenge.expires_at = utcnow() + OTP_LIFETIME
        challenge.last_sent_at = utcnow()
        challenge.tries = 0
        db.commit()
        return {"email": mask_email(challenge.email), "whatsapp_sent": whatsapp_sent}

    @app.post("/api/auth/verify", response_model=TokenOut)
    def verify_code(
        payload: VerifyCodeInput,
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
    ):
        challenge = db.scalar(
            select(OtpChallenge).where(OtpChallenge.id == payload.challenge_id).with_for_update()
        )
        if not challenge:
            raise HTTPException(status_code=400, detail="No active code. Please start again.")
        if challenge.expires_at <= utcnow():
            db.delete(challenge)
            db.commit()
            raise HTTPException(status_code=400, detail="This code has expired. Request a new one.")
        if challenge.tries >= MAX_OTP_TRIES:
            raise HTTPException(status_code=429, detail="Too many wrong attempts. Request a new code.")
        code_hash = hashlib.sha256(f"{challenge.code_salt}:{payload.code}".encode()).hexdigest()
        if not secrets.compare_digest(code_hash, challenge.code_hash):
            challenge.tries += 1
            db.commit()
            if challenge.tries >= MAX_OTP_TRIES:
                raise HTTPException(status_code=429, detail="Wrong code. Request a new code.")
            raise HTTPException(
                status_code=400,
                detail=f"Wrong code. {MAX_OTP_TRIES - challenge.tries} attempt(s) left.",
            )

        trusted_device_token = None
        if challenge.purpose == "register":
            if db.scalar(select(User.id).where(User.email == challenge.email)):
                db.delete(challenge)
                db.commit()
                raise HTTPException(
                    status_code=409,
                    detail="Could not create this account. If you already have one, log in.",
                )
            user = User(
                name=challenge.name,
                email=challenge.email,
                password_hash=challenge.password_hash or "",
                role=challenge.role,
                area=challenge.area,
                phone=challenge.phone,
            )
            db.add(user)
            try:
                db.flush()
            except IntegrityError as error:
                db.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="Could not create this account. If you already have one, log in.",
                ) from error
            remember = False
        else:
            user = db.get(User, challenge.user_id)
            if not user:
                db.delete(challenge)
                db.commit()
                raise HTTPException(status_code=404, detail="Account not found. Please start again.")
            remember = challenge.remember
            if remember:
                trusted_device_token = secrets.token_urlsafe(32)
                now = utcnow()
                db.add(
                    TrustedDevice(
                        user_id=user.id,
                        token_hash=hashlib.sha256(trusted_device_token.encode()).hexdigest(),
                        expires_at=now + timedelta(days=TRUSTED_DEVICE_DAYS),
                        last_used_at=now,
                    )
                )

        db.delete(challenge)
        db.commit()
        db.refresh(user)
        result = auth_result(user, remember)
        if trusted_device_token:
            response.set_cookie(
                TRUSTED_DEVICE_COOKIE,
                trusted_device_token,
                max_age=TRUSTED_DEVICE_DAYS * 24 * 60 * 60,
                httponly=True,
                secure=request.url.scheme == "https",
                samesite="lax",
                path="/api/auth",
            )
        return result

    @app.get("/api/auth/me", response_model=UserOut)
    def get_me(user: User = Depends(current_user)):
        return user

    @app.get("/api/areas")
    def get_areas():
        return list(AREAS)

    @app.get("/api/arenas")
    def get_arenas(area: str = Query(default="Gulberg")):
        if area not in AREAS:
            raise HTTPException(status_code=422, detail="Choose a valid area.")
        origin = AREAS[area]
        with session_factory() as db:
            arenas = list(db.scalars(select(Arena)))
            return [
                {
                    "id": arena.id,
                    "name": arena.name,
                    "area": arena.area,
                    "lat": arena.lat,
                    "lng": arena.lng,
                    "address": arena.address,
                    "km": distance_km(origin, (arena.lat, arena.lng)),
                }
                for arena in sorted(arenas, key=lambda item: distance_km(origin, (item.lat, item.lng)))
            ]

    @app.get("/api/arenas/{arena_id}/consoles")
    def get_consoles(arena_id: str, db: Session = Depends(get_db)):
        if not db.get(Arena, arena_id):
            raise HTTPException(status_code=404, detail="Arena not found.")
        return list(db.scalars(select(Console).where(Console.arena_id == arena_id).order_by(Console.name)))

    @app.patch("/api/profile/area", response_model=UserOut)
    def update_area(payload: AreaUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
        if user.role != "player":
            raise HTTPException(status_code=403, detail="Only player accounts can change their area.")
        user.area = payload.area
        db.commit()
        db.refresh(user)
        return user

    @app.patch("/api/profile", response_model=UserOut)
    def update_profile(
        payload: PlayerProfileUpdate,
        db: Session = Depends(get_db),
        user: User = Depends(current_user),
    ):
        if user.role != "player":
            raise HTTPException(status_code=403, detail="Only player accounts can update a player profile.")
        user.name = payload.name
        user.area = payload.area
        if "avatar_data" in payload.model_fields_set:
            user.avatar_data = payload.avatar_data
        db.commit()
        db.refresh(user)
        return user

    @app.patch("/api/profile/password")
    def change_password(
        payload: PasswordChangeInput,
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
        user: User = Depends(current_user),
    ):
        if user.role != "player":
            raise HTTPException(status_code=403, detail="Only player accounts can change a password here.")
        if not PASSWORD_HASHER.verify(payload.current_password, user.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        user.password_hash = PASSWORD_HASHER.hash(payload.new_password)
        user.token_version += 1
        for device in db.scalars(select(TrustedDevice).where(TrustedDevice.user_id == user.id)):
            db.delete(device)
        db.commit()
        response.delete_cookie(
            TRUSTED_DEVICE_COOKIE,
            path="/api/auth",
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="lax",
        )
        return {"status": "password_updated"}

    @app.get("/api/availability")
    def get_availability(
        console_id: str,
        booking_date: date = Query(alias="date"),
        db: Session = Depends(get_db),
        _: User = Depends(current_user),
    ):
        if not db.get(Console, console_id):
            raise HTTPException(status_code=404, detail="Console not found.")
        taken = db.scalars(
            select(Booking.hour).where(
                Booking.console_id == console_id,
                Booking.booking_date == booking_date,
                Booking.active_slot.is_not(None),
            )
        )
        return {"hours": list(taken)}

    @app.get("/api/bookings/mine")
    def get_my_bookings(db: Session = Depends(get_db), user: User = Depends(current_user)):
        rows = db.execute(
            select(Booking, Arena.name, Console.name)
            .join(Arena, Arena.id == Booking.arena_id)
            .outerjoin(Console, Console.id == Booking.console_id)
            .where(Booking.user_id == user.id)
            .order_by(Booking.booking_date.desc(), Booking.hour.desc())
        )
        return [
            booking_dict(booking, arena_name, console_name)
            for booking, arena_name, console_name in rows
        ]

    @app.post("/api/bookings")
    def create_booking(
        payload: BookingCreate,
        db: Session = Depends(get_db),
        user: User = Depends(current_user),
    ):
        if user.role != "player":
            raise HTTPException(status_code=403, detail="Player access is required to book a session.")
        today = datetime.now().astimezone().date()
        if payload.date < today or payload.date > today + timedelta(days=7):
            raise HTTPException(status_code=400, detail="Bookings are open for the next 7 days.")
        if is_past_slot(payload.date, payload.hour):
            raise HTTPException(status_code=400, detail="That time has already passed.")
        console = db.scalar(select(Console).where(Console.id == payload.console_id).with_for_update())
        if not console:
            raise HTTPException(status_code=404, detail="Console not found.")
        if console.status != "active":
            raise HTTPException(status_code=409, detail="That console is under maintenance.")
        booking = Booking(
            id=str(uuid.uuid4()),
            user_id=user.id,
            arena_id=console.arena_id,
            console_id=console.id,
            booking_date=payload.date,
            hour=payload.hour,
            status="confirmed",
            active_slot=True,
        )
        db.add(booking)
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="That slot is taken or you already have a booking at this time.",
            ) from error
        db.refresh(booking)
        return booking_dict(booking, db.get(Arena, booking.arena_id).name, console.name)

    @app.delete("/api/bookings/{booking_id}")
    def cancel_my_booking(
        booking_id: str,
        db: Session = Depends(get_db),
        user: User = Depends(current_user),
    ):
        booking = db.get(Booking, booking_id)
        if not booking or booking.user_id != user.id:
            raise HTTPException(status_code=404, detail="Booking not found.")
        if booking.status != "confirmed":
            return {"status": booking.status}
        if is_past_slot(booking.booking_date, booking.hour):
            raise HTTPException(status_code=400, detail="Past bookings cannot be cancelled.")
        booking.status = "cancelled"
        booking.active_slot = None
        db.commit()
        return {"status": booking.status}

    @app.post("/api/owner/arena")
    def create_owner_arena(
        payload: OwnerArenaCreate,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        if db.scalar(select(Arena.id).where(Arena.owner_id == owner.id)):
            raise HTTPException(status_code=409, detail="Your account already has an arena.")
        area = payload.area or nearest_area(payload.lat, payload.lng)
        arena = Arena(
            id=str(uuid.uuid4()),
            owner_id=owner.id,
            name=payload.name,
            area=area,
            lat=payload.lat,
            lng=payload.lng,
            address=payload.address,
        )
        db.add(arena)
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            raise HTTPException(status_code=409, detail="Your account already has an arena.") from error
        db.refresh(arena)
        return arena

    @app.patch("/api/owner/arena")
    def update_owner_arena(
        payload: OwnerArenaDetails,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        arena = db.scalar(select(Arena).where(Arena.owner_id == owner.id))
        if not arena:
            raise HTTPException(status_code=404, detail="Arena not found.")
        arena.name = payload.name
        arena.address = payload.address
        arena.lat = payload.lat
        arena.lng = payload.lng
        arena.area = nearest_area(payload.lat, payload.lng)
        db.commit()
        db.refresh(arena)
        return arena

    @app.get("/api/owner/dashboard")
    def owner_dashboard(
        booking_date: date | None = Query(default=None, alias="date"),
        status: Literal["confirmed", "cancelled"] | None = None,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        today = datetime.now().astimezone().date()
        arena = db.scalar(select(Arena).where(Arena.owner_id == owner.id))
        if not arena:
            return {
                "needs_arena": True,
                "stats": {
                    "arenas": 0,
                    "active_consoles": 0,
                    "maintenance_consoles": 0,
                    "bookings_today": 0,
                    "upcoming": 0,
                    "players": 0,
                },
                "arenas": [],
                "consoles": [],
                "bookings": [],
            }
        arenas = [arena]
        consoles = list(db.scalars(
            select(Console).where(Console.arena_id == arena.id).order_by(Console.name)
        ))
        confirmed = list(db.scalars(
            select(Booking).where(Booking.arena_id == arena.id, Booking.status == "confirmed")
        ))
        players = db.scalar(
            select(func.count(func.distinct(Booking.user_id)))
            .join(User, User.id == Booking.user_id)
            .where(Booking.arena_id == arena.id, User.role == "player")
        ) or 0
        booking_query = (
            select(Booking, User.name, Arena.name, Console.name)
            .join(User, User.id == Booking.user_id)
            .join(Arena, Arena.id == Booking.arena_id)
            .outerjoin(Console, Console.id == Booking.console_id)
            .where(Booking.arena_id == arena.id)
        )
        if booking_date:
            booking_query = booking_query.where(Booking.booking_date == booking_date)
        if status:
            booking_query = booking_query.where(Booking.status == status)
        booking_rows = db.execute(
            booking_query.order_by(Booking.booking_date.desc(), Booking.hour.desc()).limit(200)
        )
        return {
            "needs_arena": False,
            "stats": {
                "arenas": len(arenas),
                "active_consoles": sum(console.status == "active" for console in consoles),
                "maintenance_consoles": sum(console.status != "active" for console in consoles),
                "bookings_today": sum(
                    booking.booking_date == today and booking.status == "confirmed" for booking in confirmed
                ),
                "upcoming": sum(
                    booking.booking_date >= today
                    and booking.status == "confirmed"
                    and not is_past_slot(booking.booking_date, booking.hour)
                    for booking in confirmed
                ),
                "players": players,
            },
            "arenas": [
                {
                    "id": arena.id,
                    "name": arena.name,
                    "area": arena.area,
                    "address": arena.address,
                    "lat": arena.lat,
                    "lng": arena.lng,
                }
                for arena in arenas
            ],
            "consoles": [
                {
                    "id": console.id,
                    "arena_id": console.arena_id,
                    "arena_name": next(
                        (arena.name for arena in arenas if arena.id == console.arena_id), "—"
                    ),
                    "name": console.name,
                    "type": console.type,
                    "status": console.status,
                }
                for console in consoles
            ],
            "bookings": [
                booking_dict(booking, arena_name, console_name, player_name=player_name)
                for booking, player_name, arena_name, console_name in booking_rows
            ],
        }

    @app.post("/api/owner/consoles")
    def add_console(
        payload: ConsoleCreate,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        arena = owned_arena(db, owner)
        console = Console(
            id=str(uuid.uuid4()),
            arena_id=arena.id,
            name=payload.name,
            type=payload.type,
            status="active",
        )
        db.add(console)
        db.commit()
        return console

    @app.patch("/api/owner/consoles/{console_id}")
    def update_console(
        console_id: str,
        payload: ConsoleUpdate,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        arena = owned_arena(db, owner)
        console = db.scalar(
            select(Console).where(Console.id == console_id, Console.arena_id == arena.id)
        )
        if not console:
            raise HTTPException(status_code=404, detail="Console not found.")
        if payload.status == "maintenance":
            upcoming_bookings = db.scalars(
                select(Booking).where(
                    Booking.console_id == console_id,
                    Booking.status == "confirmed",
                    Booking.booking_date >= datetime.now().astimezone().date(),
                )
            )
            count = sum(
                not is_past_slot(booking.booking_date, booking.hour)
                for booking in upcoming_bookings
            )
            if count:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cancel {count} upcoming booking(s) for this console first.",
                )
        console.status = payload.status
        db.commit()
        return console

    @app.delete("/api/owner/consoles/{console_id}")
    def delete_console(
        console_id: str,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        arena = owned_arena(db, owner)
        console = db.scalar(
            select(Console).where(Console.id == console_id, Console.arena_id == arena.id)
        )
        if not console:
            raise HTTPException(status_code=404, detail="Console not found.")
        upcoming_bookings = db.scalars(
            select(Booking).where(
                Booking.console_id == console_id,
                Booking.status == "confirmed",
                Booking.booking_date >= datetime.now().astimezone().date(),
            )
        )
        count = sum(
            not is_past_slot(booking.booking_date, booking.hour)
            for booking in upcoming_bookings
        )
        if count:
            raise HTTPException(
                status_code=409,
                detail=f"Cancel {count} upcoming booking(s) for this console first.",
            )
        db.delete(console)
        db.commit()
        return {"deleted": True}

    @app.post("/api/owner/bookings/{booking_id}/cancel")
    def cancel_booking_as_owner(
        booking_id: str,
        db: Session = Depends(get_db),
        owner: User = Depends(require_owner),
    ):
        arena = owned_arena(db, owner)
        booking = db.scalar(
            select(Booking).where(Booking.id == booking_id, Booking.arena_id == arena.id)
        )
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found.")
        booking.status = "cancelled"
        booking.active_slot = None
        db.commit()
        return {"status": booking.status}

    @app.get("/")
    def serve_index():
        return FileResponse(PROJECT_DIR / "index.html")

    @app.get("/{asset_path:path}")
    def serve_frontend(asset_path: str):
        if asset_path not in FRONTEND_FILES:
            raise HTTPException(status_code=404, detail="Not found.")
        return FileResponse(PROJECT_DIR / asset_path)

    return app


def booking_dict(
    booking: Booking,
    arena_name: str,
    console_name: str | None,
    *,
    player_name: str | None = None,
) -> dict:
    result = {
        "id": booking.id,
        "user_id": booking.user_id,
        "arena_id": booking.arena_id,
        "console_id": booking.console_id,
        "date": booking.booking_date.isoformat(),
        "hour": booking.hour,
        "status": booking.status,
        "arena_name": arena_name,
        "console_name": console_name or "—",
    }
    if player_name is not None:
        result["player_name"] = player_name
    return result


def migrate_owner_arena_schema(engine) -> None:
    inspector = inspect(engine)
    arena_columns = {column["name"] for column in inspector.get_columns("arenas")}
    if "owner_id" not in arena_columns:
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.execute(
                    text("ALTER TABLE arenas ADD COLUMN owner_id INTEGER REFERENCES users(id)")
                )
            elif engine.dialect.name == "mysql":
                connection.execute(text("ALTER TABLE arenas ADD COLUMN owner_id INTEGER NULL"))
            elif engine.dialect.name == "postgresql":
                connection.execute(
                    text("ALTER TABLE arenas ADD COLUMN owner_id INTEGER REFERENCES users(id)")
                )
            else:
                raise RuntimeError(f"Owner arena migration does not support {engine.dialect.name}.")

    inspector = inspect(engine)
    if engine.dialect.name == "mysql":
        foreign_keys = inspector.get_foreign_keys("arenas")
        if not any(
            item.get("constrained_columns") == ["owner_id"]
            and item.get("referred_table") == "users"
            for item in foreign_keys
        ):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "ALTER TABLE arenas ADD CONSTRAINT fk_arenas_owner_id "
                        "FOREIGN KEY (owner_id) REFERENCES users(id)"
                    )
                )

    unique_constraints = inspector.get_unique_constraints("arenas")
    unique_indexes = inspector.get_indexes("arenas")
    has_unique_owner = any(
        item.get("column_names") == ["owner_id"] for item in unique_constraints
    ) or any(
        item.get("column_names") == ["owner_id"] and item.get("unique")
        for item in unique_indexes
    )
    if not has_unique_owner:
        with engine.begin() as connection:
            connection.execute(
                text("CREATE UNIQUE INDEX uq_arenas_owner_id ON arenas(owner_id)")
            )


def migrate_user_avatar_schema(engine) -> None:
    user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
    if "avatar_data" in user_columns:
        return
    if engine.dialect.name not in {"sqlite", "mysql", "postgresql"}:
        raise RuntimeError(f"User avatar migration does not support {engine.dialect.name}.")
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN avatar_data TEXT NULL"))


def migrate_user_avatar_schema(engine) -> None:
    user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
    if "avatar_data" in user_columns:
        return
    if engine.dialect.name == "sqlite":
        column_definition = "TEXT"
    elif engine.dialect.name in {"mysql", "postgresql"}:
        column_definition = "TEXT NULL"
    else:
        raise RuntimeError(f"User avatar migration does not support {engine.dialect.name}.")
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE users ADD COLUMN avatar_data {column_definition}"))


def migrate_user_token_version_schema(engine) -> None:
    user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
    if "token_version" in user_columns:
        return
    if engine.dialect.name not in {"sqlite", "mysql", "postgresql"}:
        raise RuntimeError(f"User token migration does not support {engine.dialect.name}.")
    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
        )


def migrate_user_phone_schema(engine) -> None:
    if engine.dialect.name not in {"sqlite", "mysql", "postgresql"}:
        raise RuntimeError(f"User phone migration does not support {engine.dialect.name}.")

    tables = {
        "users": {column["name"] for column in inspect(engine).get_columns("users")},
        "otp_challenges": {
            column["name"] for column in inspect(engine).get_columns("otp_challenges")
        },
    }
    with engine.begin() as connection:
        if "phone" not in tables["users"]:
            connection.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(20) NULL"))
        if "phone" not in tables["otp_challenges"]:
            connection.execute(text("ALTER TABLE otp_challenges ADD COLUMN phone VARCHAR(20) NULL"))


def seed_database(session_factory) -> None:
    with session_factory() as db:
        for item in SEED_ARENAS:
            if not db.get(Arena, item["id"]):
                db.add(Arena(**item))
        db.flush()
        for item in SEED_CONSOLES:
            if not db.get(Console, item[0]):
                db.add(
                    Console(
                        id=item[0],
                        arena_id=item[1],
                        name=item[2],
                        type=item[3],
                        status=item[4],
                    )
                )
        db.commit()


app = create_app()
