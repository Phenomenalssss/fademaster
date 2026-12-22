"""
Централизованная обработка исключений диспетчера.

Часть ошибок Telegram Bot API — это не баги бота, а ожидаемая реакция
сервера на действия пользователя. Самый частый случай — повторное
нажатие той же кнопки пагинации/фильтра: контент сообщения не меняется,
и Telegram отвечает "message is not modified". Раньше такая ошибка
падала необработанным исключением и выводила полный трейсбек в консоль,
хотя по сути это не более чем "ничего не произошло".

Здесь мы гасим именно такие безобидные случаи (тихо, с DEBUG-логом и
закрытием "часиков" на кнопке через callback.answer()), а всё остальное —
показываем как настоящую ошибку, с полным трейсбеком, как и раньше.
"""
import logging
from contextlib import suppress

from aiogram import Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import ErrorEvent

logger = logging.getLogger("fademaster.errors")

# Подстроки ошибок Telegram API, которые не являются багом бота
_BENIGN_BAD_REQUESTS = (
    "message is not modified",
    "message to edit not found",
    "query is too old",
    "message can't be edited",
)


def register_error_handlers(dp: Dispatcher) -> None:
    """Регистрирует единый обработчик ошибок на весь диспетчер.
    Вызывать один раз при старте, сразу после создания Dispatcher."""

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        exc = event.exception

        if isinstance(exc, TelegramBadRequest) and any(
            marker in (exc.message or "") for marker in _BENIGN_BAD_REQUESTS
        ):
            callback = event.update.callback_query
            if callback is not None:
                with suppress(Exception):
                    await callback.answer()
            logger.debug("Проигнорирована безобидная ошибка Telegram API: %s", exc.message)
            return True

        logger.error("Необработанное исключение при обработке апдейта", exc_info=exc)
        return True