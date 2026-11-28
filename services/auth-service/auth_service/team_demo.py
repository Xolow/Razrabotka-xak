import asyncio
import sys

from club.db import Database
from club.web import ApiError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from auth_service.service import AuthService, AuthSettings


async def provision() -> None:
    settings = AuthSettings(service="auth")
    database = Database(settings.database_url)
    try:
        await AuthService(database, settings).provision_team_demo()
    finally:
        await database.engine.dispose()


def main() -> int:
    try:
        asyncio.run(provision())
    except ApiError as error:
        print(error.message, file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError, ValidationError):
        print("Проверьте подключение к базе данных auth и выполнение миграций.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
