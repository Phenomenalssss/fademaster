"""
Единая точка настройки консольного логирования для бота FadeMaster.

Подход (как это обычно делают в production-сервисах):

  1. Один root-логгер с единым хендлером (RichHandler), который красиво
     форматирует уровни, время и трейсбеки исключений.
  2. "Шумные" логгеры библиотек (aiogram, SQLAlchemy и т.п.) приглушаются
     до WARNING — их DEBUG/INFO-сообщения ("Update id=... handled",
     эхо SQL-запросов и т.д.) в консоль не попадают. Любые WARNING/ERROR
     из этих же логгеров по-прежнему показываются — ничего не прячем,
     если что-то действительно пошло не так.
  3. Действия пользователей (нажатия кнопок, сообщения) — это не логи
     уровня "разработчика", а бизнес-события. Для них отдельная функция
     log_user_action() с собственным, компактным и цветным форматом,
     не зависящим от стандартного logging.Formatter.

Использование в main.py:

    from console_logger import setup_logging, ActionLoggingMiddleware

    setup_logging()                                  # один раз при старте
    dp.update.outer_middleware(ActionLoggingMiddleware())
"""
from __future__ import annotations

import logging
from typing import Optional

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from aiogram.types import User as TgUser
from rich.console import Console
from rich.logging import RichHandler
from rich.text import Text
from rich.theme import Theme

from database import UserRole

# ──────────────────────────────────────────────────────────────────────
#  Цветовая тема и общая консоль
# ──────────────────────────────────────────────────────────────────────

THEME = Theme(
    {
        # Роли пользователей
        "role.admin": "bold red",
        "role.barber": "bold magenta",
        "role.client": "bold cyan",
        "role.unknown": "bold white",
        # Элементы строки события
        "meta": "dim white",
        "username": "bold blue",
        "arrow": "bold white",
        "action.message": "bold green",
        "action.callback": "bold yellow",
        "payload": "italic white",
        # Уровни стандартных логов
        "logging.level.warning": "bold yellow",
        "logging.level.error": "bold white on red",
        "logging.level.critical": "bold white on dark_red",
    }
)

console = Console(theme=THEME, log_path=False)

# icon, стиль имени — на каждую роль своя визуальная подпись
_ROLE_VISUALS: dict[Optional[UserRole], tuple[str, str]] = {
    UserRole.ADMIN: ("⚙️", "role.admin"),
    UserRole.BARBER: ("💈", "role.barber"),
    UserRole.CLIENT: ("👤", "role.client"),
    None: ("👤", "role.unknown"),
}

# Логгеры библиотек, чей DEBUG/INFO-шум не нужен в консоли.
# WARNING и выше из них всё равно долетят до пользователя.
_NOISY_LOGGERS = (
    "aiogram.event",       # "Update id=... is handled. Duration ..."
    "aiogram.dispatcher",
    "aiogram.webhook",
    "sqlalchemy.engine.Engine",   # эхо SQL-запросов
    "sqlalchemy.pool.impl",
    "sqlalchemy.orm",
)


def setup_logging(debug: bool = False) -> None:
    """Настраивает root-логгер один раз при старте приложения.

    debug=True — показывать ещё и DEBUG-сообщения самого бота
    (шум сторонних библиотек всё равно останется приглушённым).
    """
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(
                console=console,
                show_path=False,
                markup=True,
                rich_tracebacks=True,
                tracebacks_show_locals=False,
            )
        ],
        force=True,
    )
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _resolve_button_label(callback: CallbackQuery) -> str:
    """Достаёт РЕАЛЬНЫЙ видимый текст кнопки (например, "👤 Мой аккаунт") из
    клавиатуры, которая была показана пользователю, а не служебный
    callback_data вроде "menu_account".

    Источник истины — сама разметка сообщения (callback.message.reply_markup):
    мы просто ищем в ней кнопку с совпадающим callback_data. Так текст в
    логах ВСЕГДА совпадает с тем, что реально видел и нажал пользователь,
    и не требует отдельно поддерживаемого словаря "callback_data -> текст",
    который неизбежно расходится с keyboards.py при любой правке кнопок.

    Если разметку найти не удалось (например, сообщение стало недоступным
    после перезапуска бота) — просто возвращаем исходный callback_data.
    """
    message = callback.message
    markup = getattr(message, "reply_markup", None) if message else None
    if markup is not None:
        for row in markup.inline_keyboard:
            for button in row:
                if button.callback_data == callback.data:
                    return button.text
    return callback.data or "<без данных>"


def log_user_action(event: Message | CallbackQuery, role: Optional[UserRole] = None) -> None:
    """Печатает одну строку про действие пользователя: сообщение или нажатие кнопки.

    [14:20:05] 👤 Иван Иванов (ID: 123456789, @vanya_dev) ➡️ нажал: '👤 Мой аккаунт'
    """
    if isinstance(event, Message):
        action_label, action_style = "написал", "action.message"
        payload = event.text or event.caption or f"<{event.content_type}>"
    elif isinstance(event, CallbackQuery):
        action_label, action_style = "нажал", "action.callback"
        payload = _resolve_button_label(event)
    else:
        return

    tg_user: Optional[TgUser] = event.from_user
    if tg_user is None:
        return

    icon, name_style = _ROLE_VISUALS.get(role, _ROLE_VISUALS[None])

    # no_wrap=True: без этого Rich иногда неверно считает ширину составных
    # emoji (например 🙋‍♂️, склеенного из нескольких кодпоинтов через ZWJ)
    # и переносит строку посреди слова, добивая остаток пробелами.
    line = Text(no_wrap=True)
    line.append(f"{icon} ", style="bold")
    line.append(tg_user.full_name, style=name_style)
    line.append(" (ID: ", style="meta")
    line.append(str(tg_user.id), style="meta")
    if tg_user.username:
        line.append(", ", style="meta")
        line.append(f"@{tg_user.username}", style="username")
    line.append(") ", style="meta")
    line.append("➡️  ", style="arrow")
    line.append(f"{action_label}: ", style=action_style)
    line.append(f"'{payload}'", style="payload")

    console.log(line)


class ActionLoggingMiddleware(BaseMiddleware):
    """Outer-middleware: логирует каждое входящее сообщение/callback красивой строкой.

    Регистрировать ПОСЛЕ RoleMiddleware — тогда в data уже будет "user_role"
    и имя пользователя можно подсветить по роли (админ/барбер/клиент).
    Любые прочие типы апдейтов (служебные — smart_chat_member, poll_answer
    и т.п.) молча пропускаются и в консоль не попадают.
    """

    async def __call__(self, handler, event: TelegramObject, data: dict):
        real_event = getattr(event, "message", None) or getattr(event, "callback_query", None)
        if real_event is not None:
            log_user_action(real_event, role=data.get("user_role"))
        return await handler(event, data)