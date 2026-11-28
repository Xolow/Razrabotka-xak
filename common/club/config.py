from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    service: str
    database_url: str = "postgresql+asyncpg://studentclub:studentclub@localhost/studentclub"
    auth_url: str = "http://auth:8000"
    student_url: str = "http://student:8000"
    event_url: str = "http://event:8000"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672//"
    redis_url: str = "redis://localhost:6379/0"
    auth_secret: str = ""
    internal_token: str = ""
    club_timezone: str = "Europe/Moscow"
    request_timeout: float = Field(default=5, gt=0)
