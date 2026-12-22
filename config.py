"""
Конфигурация проекта.

Все секретные значения (токен бота, строка подключения к БД и т.п.)
хранятся в файле .env, который НЕ должен попадать в git
(он добавлен в .gitignore).

Как пользоваться:
1. Скопируйте .env.example в .env:  cp .env.example .env
2. Впишите в .env свои реальные значения.
3. Больше нигде в коде секреты не хардкодятся — импортируйте их отсюда:
       from config import BOT_TOKEN, DATABASE_URL
"""
import os
from dotenv import load_dotenv

load_dotenv()  # подхватывает переменные из файла .env в переменные окружения


def _get_env(name: str, required: bool = True, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(
            f"Не задана переменная окружения '{name}'. "
            f"Проверьте, что файл .env существует и содержит {name}=..."
        )
    return value


BOT_TOKEN: str = _get_env("BOT_TOKEN")
DATABASE_URL: str = _get_env("DATABASE_URL")
