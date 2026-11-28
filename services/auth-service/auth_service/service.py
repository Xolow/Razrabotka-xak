import asyncio
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from club.config import Settings
from club.db import Database
from club.security import unauthorized
from pwdlib import PasswordHash
from pydantic import Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from auth_service.models import Session, User
from auth_service.schemas import AccessToken, Login, Organizer


class AuthSettings(Settings):
    demo_username: str = Field(default="", max_length=80)
    demo_password: SecretStr = SecretStr("")
    session_seconds: int = Field(default=28_800, ge=60, le=604_800)


class AuthService:
    def __init__(self, database: Database, settings: AuthSettings):
        self.database = database
        self.settings = settings
        self.password_hash = PasswordHash.recommended()
        self.password_slots = asyncio.Semaphore(4)
        self.dummy_hash: str = ""

    async def initialize(self):
        if len(self.settings.auth_secret) < 32:
            raise ValueError("AUTH_SECRET must contain at least 32 characters")
        self.dummy_hash = await asyncio.to_thread(
            self.password_hash.hash, secrets.token_urlsafe(24)
        )
        if not self.settings.demo_username:
            return
        example = Login(username=self.settings.demo_username, password=self.settings.demo_password)
        password = example.password.get_secret_value()
        if len(password) < 12:
            raise ValueError("DEMO_PASSWORD must contain at least 12 characters")
        async with self.database.sessions.begin() as session:
            current = await session.scalar(select(User.id).where(User.username == example.username))
            if current is None:
                digest = await asyncio.to_thread(self.password_hash.hash, password)
                await session.execute(
                    insert(User)
                    .values(username=example.username, password_hash=digest)
                    .on_conflict_do_nothing(index_elements=[User.username])
                )

    def digest(self, token: str) -> str:
        return hmac.digest(self.settings.auth_secret.encode(), token.encode(), "sha256").hex()

    async def login(self, data: Login) -> AccessToken:
        async with self.database.sessions() as session:
            user = await session.scalar(select(User).where(User.username == data.username))
        async with self.password_slots:
            verified, updated = await asyncio.to_thread(
                self.password_hash.verify_and_update,
                data.password.get_secret_value(),
                user.password_hash if user else self.dummy_hash,
            )
        if user is None or not verified:
            raise unauthorized()
        token = secrets.token_urlsafe(32)
        async with self.database.sessions.begin() as session:
            await session.execute(delete(Session).where(Session.expires_at <= func.now()))
            current = await session.get(User, user.id, with_for_update=True)
            if current is None or current.password_hash != user.password_hash:
                raise unauthorized()
            if updated:
                current.password_hash = updated
            session.add(
                Session(
                    token_hash=self.digest(token),
                    organizer_id=user.id,
                    expires_at=datetime.now(UTC) + timedelta(seconds=self.settings.session_seconds),
                )
            )
        return AccessToken(access_token=token, expires_in=self.settings.session_seconds)

    async def identify(self, token: str) -> Organizer:
        async with self.database.sessions() as session:
            user = await session.scalar(
                select(User)
                .join(Session)
                .where(
                    Session.token_hash == self.digest(token),
                    Session.expires_at > func.now(),
                )
            )
        if user is None:
            raise unauthorized()
        return Organizer(id=user.id, username=user.username)

    async def logout(self, token: str) -> None:
        async with self.database.sessions.begin() as session:
            await session.execute(delete(Session).where(Session.token_hash == self.digest(token)))
