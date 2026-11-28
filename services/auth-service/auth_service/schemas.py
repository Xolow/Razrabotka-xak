from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr


def validate_password_encoding(value: SecretStr) -> SecretStr:
    try:
        value.get_secret_value().encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Пароль содержит недопустимые символы") from None
    return value


Username = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")]
ExistingPassword = Annotated[
    SecretStr, Field(min_length=1, max_length=256), AfterValidator(validate_password_encoding)
]
NewPassword = Annotated[
    SecretStr, Field(min_length=15, max_length=256), AfterValidator(validate_password_encoding)
]


class Login(BaseModel):
    username: Username
    password: ExistingPassword


class OrganizerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Username
    password: NewPassword


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: NewPassword


class PasswordChange(PasswordReset):
    current_password: ExistingPassword


class AccessToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class OrganizerIdentity(BaseModel):
    id: UUID
    username: str
    role: Literal["organizer"] = "organizer"


class Organizer(OrganizerIdentity):
    can_manage_organizers: bool
