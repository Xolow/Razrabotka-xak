from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    password: SecretStr = Field(min_length=1, max_length=256)


class AccessToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class Organizer(BaseModel):
    id: UUID
    username: str
    role: Literal["organizer"] = "organizer"
