import asyncio
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from club.config import Settings
from club.db import Database
from club.security import unauthorized
from club.web import ApiError, Page
from pwdlib import PasswordHash
from pydantic import Field, SecretStr, ValidationError
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import Session, User
from auth_service.schemas import AccessToken, Login, Organizer, OrganizerCreate, PasswordChange

_BOOTSTRAP_LOCK = text("SELECT pg_advisory_xact_lock(38107, 1)")


class AuthSettings(Settings):
    demo_username: str = Field(default="", max_length=80)
    demo_password: SecretStr = SecretStr("")
    team_demo: str = Field(default="", validation_alias="STUDENTCLUB_TEAM_DEMO")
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
        async with self.database.sessions.begin() as session:
            await session.execute(_BOOTSTRAP_LOCK)
            manager = await session.scalar(
                select(User.id).where(User.can_manage_organizers).limit(1)
            )
            if manager is not None:
                return
            current = await session.scalar(
                select(User).where(User.username == self.settings.demo_username).with_for_update()
            )
            if current is not None:
                current.can_manage_organizers = True
                return
            if await session.scalar(select(User.id).limit(1)) is not None:
                return
            try:
                example = Login(
                    username=self.settings.demo_username, password=self.settings.demo_password
                )
            except ValidationError:
                raise ValueError("Invalid DEMO_USERNAME or DEMO_PASSWORD") from None
            if len(example.password.get_secret_value()) < 12:
                raise ValueError("DEMO_PASSWORD must contain at least 12 characters")
            session.add(
                User(
                    username=example.username,
                    password_hash=await self._hash(example.password),
                    can_manage_organizers=True,
                )
            )

    async def provision_team_demo(self) -> None:
        if self.settings.team_demo != "1":
            raise ApiError(
                403, "TEAM_DEMO_DISABLED", "Подготовка входа доступна только в командном демо"
            )
        source = self.settings.demo_username
        if not source:
            raise self._organizer_not_found()

        username = "admin"
        password = SecretStr("admin")
        async with self.database.sessions.begin() as session:
            await session.execute(_BOOTSTRAP_LOCK)
            users = await session.scalars(
                select(User)
                .where(User.username.in_((source, username)))
                .order_by(User.id)
                .with_for_update()
            )
            known = {user.username: user for user in users}
            bootstrap = known.get(source)
            if bootstrap is not None and not bootstrap.can_manage_organizers:
                bootstrap = None
            admin = known.get(username)
            if admin is not None and (
                not admin.can_manage_organizers
                or (bootstrap is not None and admin.id != bootstrap.id)
            ):
                raise ApiError(
                    409, "TEAM_DEMO_ADMIN_TAKEN", "Имя admin уже занято другой учётной записью"
                )

            manager = bootstrap or admin
            if manager is None:
                raise self._organizer_not_found()
            if manager.username == username and await self._verify(password, manager.password_hash):
                return
            manager.username = username
            await self._replace_password(session, manager, password)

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
        # Expired-session cleanup must release its locks before login locks the organizer.
        async with self.database.sessions.begin() as session:
            await session.execute(delete(Session).where(Session.expires_at <= func.now()))
        async with self.database.sessions.begin() as session:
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
            return self._public(await self._authenticated_user(session, self.digest(token)))

    async def logout(self, token: str) -> None:
        async with self.database.sessions.begin() as session:
            await session.execute(delete(Session).where(Session.token_hash == self.digest(token)))

    async def list_organizers(self, token: str, limit: int, offset: int) -> Page[Organizer]:
        async with self.database.sessions() as session:
            self._require_manager(await self._authenticated_user(session, self.digest(token)))
            total = await session.scalar(select(func.count()).select_from(User))
            users = await session.scalars(
                select(User).order_by(User.username).limit(limit).offset(offset)
            )
            return Page[Organizer](
                items=[self._public(user) for user in users],
                total=total,
                limit=limit,
                offset=offset,
            )

    async def create_organizer(self, token: str, data: OrganizerCreate) -> Organizer:
        async with self.database.sessions.begin() as session:
            await self._lock_authenticated(session, token, manager=True)
            user = await session.scalar(
                insert(User)
                .values(username=data.username, password_hash=await self._hash(data.password))
                .on_conflict_do_nothing(index_elements=[User.username])
                .returning(User)
            )
            if user is None:
                raise ApiError(409, "ORGANIZER_USERNAME_TAKEN", "Имя пользователя уже занято")
            return self._public(user)

    async def change_password(self, token: str, data: PasswordChange) -> None:
        async with self.database.sessions.begin() as session:
            user, _ = await self._lock_authenticated(session, token)
            if not await self._verify(data.current_password, user.password_hash):
                raise ApiError(400, "INVALID_CURRENT_PASSWORD", "Текущий пароль неверен")
            if data.current_password == data.new_password:
                raise self._password_unchanged()
            await self._replace_password(session, user, data.new_password)

    async def reset_password(self, token: str, target_id: UUID, password: SecretStr) -> None:
        async with self.database.sessions.begin() as session:
            actor, target = await self._lock_authenticated(session, token, target_id, manager=True)
            if actor.id == target_id:
                raise ApiError(
                    400, "SELF_PASSWORD_RESET", "Для своего аккаунта используйте смену пароля"
                )
            if target is None:
                raise self._organizer_not_found()
            await self._reset_and_revoke(session, target, password)

    async def recover_manager(self, username: str, password: SecretStr) -> None:
        async with self.database.sessions.begin() as session:
            user = await session.scalar(
                select(User)
                .where(User.username == username, User.can_manage_organizers)
                .with_for_update()
            )
            if user is None:
                raise self._organizer_not_found()
            await self._reset_and_revoke(session, user, password)

    async def _authenticated_user(self, session: AsyncSession, token_hash: str) -> User:
        user = await session.scalar(
            select(User)
            .join(Session)
            .where(
                Session.token_hash == token_hash, Session.expires_at > func.statement_timestamp()
            )
        )
        if user is None:
            raise unauthorized()
        return user

    async def _lock_authenticated(
        self,
        session: AsyncSession,
        token: str,
        target_id: UUID | None = None,
        *,
        manager: bool = False,
    ) -> tuple[User, User | None]:
        token_hash = self.digest(token)
        actor = await self._authenticated_user(session, token_hash)
        if manager:
            self._require_manager(actor)
        ids = (actor.id,) if target_id is None else (actor.id, target_id)
        # Lock rows in a consistent order and refresh any organizer already read above.
        users = await session.scalars(
            select(User)
            .where(User.id.in_(ids))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        locked = {user.id: user for user in users}
        current = locked.get(actor.id)
        if current is None:
            raise unauthorized()
        # Check again in a new statement after waiting for concurrent password rotation.
        await self._authenticated_user(session, token_hash)
        if manager:
            self._require_manager(current)
        return current, locked.get(target_id) if target_id is not None else None

    async def _reset_and_revoke(
        self, session: AsyncSession, user: User, password: SecretStr
    ) -> None:
        if await self._verify(password, user.password_hash):
            raise self._password_unchanged()
        await self._replace_password(session, user, password)

    async def _replace_password(
        self, session: AsyncSession, user: User, password: SecretStr
    ) -> None:
        user.password_hash = await self._hash(password)
        await session.execute(delete(Session).where(Session.organizer_id == user.id))

    async def _hash(self, password: SecretStr) -> str:
        async with self.password_slots:
            return await asyncio.to_thread(self.password_hash.hash, password.get_secret_value())

    async def _verify(self, password: SecretStr, digest: str) -> bool:
        async with self.password_slots:
            return await asyncio.to_thread(
                self.password_hash.verify, password.get_secret_value(), digest
            )

    @staticmethod
    def _public(user: User) -> Organizer:
        return Organizer(
            id=user.id, username=user.username, can_manage_organizers=user.can_manage_organizers
        )

    @staticmethod
    def _require_manager(user: User) -> None:
        if not user.can_manage_organizers:
            raise ApiError(403, "ORGANIZER_MANAGEMENT_FORBIDDEN", "Недостаточно прав")

    @staticmethod
    def _password_unchanged() -> ApiError:
        return ApiError(409, "PASSWORD_UNCHANGED", "Новый пароль должен отличаться от текущего")

    @staticmethod
    def _organizer_not_found() -> ApiError:
        return ApiError(404, "ORGANIZER_NOT_FOUND", "Организатор не найден")
