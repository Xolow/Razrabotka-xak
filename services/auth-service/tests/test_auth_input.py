import sys
import warnings
from uuid import uuid4

import httpx
import pytest
from auth_service import recover_password
from auth_service.main import app, service, settings
from auth_service.schemas import Login, Organizer, OrganizerCreate, PasswordChange, PasswordReset
from pydantic import ValidationError


def test_login_schema_masks_password_and_limits_input():
    data = Login(username="organizer", password="local-password")
    assert "local-password" not in repr(data)
    assert data.password.get_secret_value() == "local-password"
    with pytest.raises(ValidationError):
        Login(username="name with whitespace", password="secret")
    with pytest.raises(ValidationError):
        Login(username="organizer", password="x" * 257)


def test_password_management_preserves_legacy_verification_and_requires_stronger_replacements():
    password = "новый пароль для клуба"
    change = PasswordChange(current_password="legacy", new_password=password)
    assert change.current_password.get_secret_value() == "legacy"
    assert change.new_password.get_secret_value() == password
    assert password not in repr(change)
    assert "legacy" not in change.model_dump_json()
    with pytest.raises(ValidationError):
        PasswordReset(new_password="a" * 14)
    with pytest.raises(ValidationError):
        PasswordReset(new_password="a" * 257)
    with pytest.raises(ValidationError):
        PasswordReset(new_password="a" * 15 + "\ud800")
    with pytest.raises(ValidationError):
        OrganizerCreate(username="another", password=password, can_manage_organizers=True)


async def test_account_management_routes_require_a_session():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://auth"
    ) as client:
        responses = [
            await client.get("/api/v1/auth/organizers"),
            await client.post(
                "/api/v1/auth/organizers",
                json={"username": "another", "password": "replacement-password"},
            ),
            await client.patch(
                "/api/v1/auth/password",
                json={"current_password": "legacy", "new_password": "replacement-password"},
            ),
            await client.post(
                f"/api/v1/auth/organizers/{uuid4()}/reset-password",
                json={"new_password": "replacement-password"},
            ),
        ]
    assert [response.status_code for response in responses] == [401, 401, 401, 401]


async def test_invalid_password_input_is_redacted_from_api_errors():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://auth"
    ) as client:
        response = await client.patch(
            "/api/v1/auth/password",
            headers={"Authorization": f"Bearer {'a' * 43}"},
            json={"current_password": "private-original", "new_password": "too-short"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["location"] == ["body", "new_password"]
    assert "private-original" not in response.text
    assert "too-short" not in response.text


async def test_management_capability_extends_me_and_preserves_internal_identity(monkeypatch):
    organizer = Organizer(id=uuid4(), username="organizer", can_manage_organizers=True)

    async def identify(token: str) -> Organizer:
        return organizer

    monkeypatch.setattr(service, "identify", identify)
    monkeypatch.setattr(settings, "internal_token", "unit-test-internal-token")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://auth",
        headers={"Authorization": f"Bearer {'a' * 43}"},
    ) as client:
        identity = (await client.get("/api/v1/auth/me")).raise_for_status().json()
        internal_identity = (
            (
                await client.get(
                    "/internal/auth/session", headers={"X-Internal-Token": settings.internal_token}
                )
            )
            .raise_for_status()
            .json()
        )
    assert identity.pop("can_manage_organizers") is True
    assert (
        identity
        == internal_identity
        == {
            "id": str(organizer.id),
            "username": organizer.username,
            "role": "organizer",
        }
    )


def test_recovery_cli_rejects_prompt_with_echo(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["recover_password", "organizer"])

    def echoing_prompt(prompt: str) -> str:
        warnings.warn("echoing terminal", recover_password.getpass.GetPassWarning, stacklevel=2)
        pytest.fail("Recovery must abort before reading an echoing prompt")

    monkeypatch.setattr(recover_password.getpass, "getpass", echoing_prompt)
    assert recover_password.main() == 1
    stdout, stderr = capsys.readouterr()
    assert not stdout
    assert "без отображения пароля" in stderr
