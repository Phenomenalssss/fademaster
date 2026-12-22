from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from database import User, UserRole


class RoleMiddleware(BaseMiddleware):
    async def __call__(
            self,
            handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
            event: TelegramObject,
            data: Dict[str, Any]
    ) -> Any:
        session: AsyncSession = data.get("session")
        event_user: TgUser = data.get("event_from_user")
        if not event_user or not session:
            return await handler(event, data)
        result = await session.execute(select(User).where(User.telegram_id == event_user.id))
        db_user = result.scalars().first()
        if not db_user:
            db_user = User(
                telegram_id=event_user.id,
                fio=event_user.full_name,
                role=UserRole.CLIENT
            )
            session.add(db_user)
            await session.commit()
            await session.refresh(db_user)
        else:
            await session.refresh(db_user)
        data["db_user"] = db_user
        data["user_role"] = db_user.role
        return await handler(event, data)