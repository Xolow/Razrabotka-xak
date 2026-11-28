import pytest
from auth_service.schemas import Login
from pydantic import ValidationError


def test_login_schema_masks_password_and_limits_input():
    data = Login(username="organizer", password="local-password")
    assert "local-password" not in repr(data)
    assert data.password.get_secret_value() == "local-password"
    with pytest.raises(ValidationError):
        Login(username="name with whitespace", password="secret")
    with pytest.raises(ValidationError):
        Login(username="organizer", password="x" * 257)
