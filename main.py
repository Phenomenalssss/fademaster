import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, TelegramObject
from database import async_session, init_db
from role import RoleMiddleware
from console_logger import ActionLoggingMiddleware, console, setup_logging
from errors import register_error_handlers
from admin_handlers import admin_router
from handlers import router, send_review_request
from utils import update_finished_bookings, get_bookings_pending_review
from config import BOT_TOKEN

BOOKING_STATUS_CHECK_INTERVAL = 60  # секунд

# Единая настройка логирования: см. console_logger.py.
# Системный шум (aiogram/SQLAlchemy) приглушён, ошибки — всегда видны,
# действия пользователей выводятся отдельной цветной строкой.
setup_logging()
logger = logging.getLogger("fademaster")

async def db_session_middleware(
    handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
    event: TelegramObject,
    data: Dict[str, Any]
) -> Any:
    async with async_session() as session:
        data["session"] = session
        return await handler(event, data)


async def booking_status_worker(bot: Bot):
    """Периодически завершает просроченные записи и запрашивает у клиентов оценку мастера."""
    while True:
        try:
            async with async_session() as session:
                await update_finished_bookings(session)
                pending = await get_bookings_pending_review(session)
                for booking in pending:
                    await send_review_request(bot, session, booking)
        except Exception:
            logger.exception("Ошибка в фоновой задаче обновления статусов записей")
        await asyncio.sleep(BOOKING_STATUS_CHECK_INTERVAL)


async def main():
    logger.info("Инициализация базы данных...")
    await init_db()
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    register_error_handlers(dp)
    dp.update.outer_middleware(db_session_middleware)
    role_middleware = RoleMiddleware()
    dp.update.outer_middleware(role_middleware)
    # Регистрируем ПОСЛЕ RoleMiddleware, чтобы в логах действий была роль пользователя
    dp.update.outer_middleware(ActionLoggingMiddleware())
    dp.include_router(admin_router)
    dp.include_router(router)
    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню FadeMaster")
    ])
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(booking_status_worker(bot))
    me = await bot.get_me()
    console.rule(f"[bold green]🚀 FadeMaster запущен[/] — @{me.username}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        console.rule("[bold red]⏹ Бот FadeMaster остановлен[/]")