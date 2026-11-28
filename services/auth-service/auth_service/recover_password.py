import argparse
import asyncio
import getpass
import sys
import warnings

from club.db import Database
from club.web import ApiError
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from auth_service.schemas import PasswordReset, Username
from auth_service.service import AuthService, AuthSettings


async def recover(username: str, data: PasswordReset) -> None:
    settings = AuthSettings(service="auth")
    database = Database(settings.database_url)
    try:
        await AuthService(database, settings).recover_manager(username, data.new_password)
    finally:
        await database.engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Восстановление доступа организатора с правами управления"
    )
    parser.add_argument("username", help="имя существующего организатора с правами управления")
    arguments, unexpected = parser.parse_known_args()
    if unexpected:
        parser.error("Ожидается только имя пользователя")

    try:
        username = TypeAdapter(Username).validate_python(arguments.username)
    except ValidationError:
        parser.error("Недопустимое имя пользователя")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Новый пароль: ")
            confirmation = getpass.getpass("Повторите новый пароль: ")
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print(
            "Для восстановления нужен интерактивный терминал без отображения пароля.",
            file=sys.stderr,
        )
        return 1

    if password != confirmation:
        print("Пароли не совпадают.", file=sys.stderr)
        return 1
    try:
        data = PasswordReset(new_password=password)
    except ValidationError:
        print("Используйте пароль длиной 15–256 символов в кодировке UTF-8.", file=sys.stderr)
        return 1

    try:
        asyncio.run(recover(username, data))
    except ApiError as error:
        print(error.message, file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError, ValidationError):
        print("Проверьте подключение к базе данных auth и выполнение миграций.", file=sys.stderr)
        return 1
    print("Пароль обновлён. Все сеансы этого организатора завершены.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
