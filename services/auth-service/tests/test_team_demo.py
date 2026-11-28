from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from auth_service.models import Session, User
from auth_service.service import AuthService, AuthSettings
from club.web import ApiError
from pydantic import SecretStr
from sqlalchemy import Delete


@pytest.fixture
def transaction():
    database = MagicMock()
    session = AsyncMock()
    database.sessions.begin.return_value.__aenter__.return_value = session
    return database, session


def organizer(username: str, manager: bool) -> User:
    return User(
        id=uuid4(), username=username, password_hash="untouched", can_manage_organizers=manager
    )


@pytest.mark.parametrize("flag", ["", "0", "true"])
async def test_demo_provisioning_requires_explicit_opt_in(transaction, flag):
    database, _ = transaction
    settings = AuthSettings(service="auth", demo_username="organizer", STUDENTCLUB_TEAM_DEMO=flag)

    with pytest.raises(ApiError) as rejected:
        await AuthService(database, settings).provision_team_demo()

    assert rejected.value.code == "TEAM_DEMO_DISABLED"
    database.sessions.begin.assert_not_called()


async def test_demo_migrates_manager_id_and_revokes_sessions_only_on_change(transaction):
    database, session = transaction
    settings = AuthSettings(service="auth", demo_username="organizer", STUDENTCLUB_TEAM_DEMO="1")
    service = AuthService(database, settings)
    manager = organizer("organizer", manager=True)
    original_id = manager.id
    session.scalars.return_value = [manager]

    await service.provision_team_demo()

    assert manager.username == "admin"
    assert manager.id == original_id and manager.can_manage_organizers is True
    digest = manager.password_hash
    assert digest.startswith("$argon2id$")
    assert await service._verify(SecretStr("admin"), digest)
    assert session.execute.await_count == 2
    revoke = session.execute.await_args.args[0]
    assert isinstance(revoke, Delete)
    assert revoke.table.name == Session.__tablename__
    assert original_id in revoke.compile().params.values()

    await service.provision_team_demo()

    assert manager.password_hash == digest
    assert (
        session.execute.await_count == 3
    )  # The retry acquires the lock without deleting sessions.


@pytest.mark.parametrize("is_manager", [False, True])
async def test_demo_does_not_overwrite_another_account_named_admin(transaction, is_manager):
    database, session = transaction
    settings = AuthSettings(service="auth", demo_username="organizer", STUDENTCLUB_TEAM_DEMO="1")
    manager = organizer("organizer", manager=True)
    other = organizer("admin", manager=is_manager)
    session.scalars.return_value = [manager, other]

    with pytest.raises(ApiError) as rejected:
        await AuthService(database, settings).provision_team_demo()

    assert rejected.value.code == "TEAM_DEMO_ADMIN_TAKEN"
    assert manager.username == "organizer" and other.password_hash == "untouched"
    session.execute.assert_awaited_once()


async def test_demo_does_not_create_manager_when_bootstrap_is_missing(transaction):
    database, session = transaction
    settings = AuthSettings(service="auth", demo_username="organizer", STUDENTCLUB_TEAM_DEMO="1")
    session.scalars.return_value = [organizer("organizer", manager=False)]

    with pytest.raises(ApiError) as rejected:
        await AuthService(database, settings).provision_team_demo()

    assert rejected.value.code == "ORGANIZER_NOT_FOUND"
    session.execute.assert_awaited_once()
    session.add.assert_not_called()
