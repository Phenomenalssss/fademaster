import asyncio
import re
from typing import Optional
from datetime import date, datetime, timedelta, time
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from database import Schedule, Booking, BookingStatus, Service, UserRole, Review, Barber

WEEKDAYS_RU = {0: "Пн", 1: "Вт", 2: "Ср", 3: "Чт", 4: "Пт", 5: "Сб", 6: "Вс"}
ROLE_LABELS = {
    UserRole.ADMIN: "Администратор",
    UserRole.BARBER: "Барбер",
    UserRole.CLIENT: "Клиент",
}


def get_role_label(role) -> str:
    if isinstance(role, UserRole):
        return ROLE_LABELS.get(role, str(role.value))
    try:
        return ROLE_LABELS.get(UserRole(role), str(role))
    except ValueError:
        return str(role)

def get_first_name(fio: str) -> str:
    parts = (fio or "").strip().split()
    if len(parts) >= 3:
        return parts[1]
    return fio or "Мастер"


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(n) % 100
    n1 = n_abs % 10
    if 10 < n_abs < 20:
        return many
    if n1 == 1:
        return one
    if 2 <= n1 <= 4:
        return few
    return many


# ──────────────────────────────────────────────────────────────────────
#  Защита от гонки при бронировании: два клиента не должны одновременно
#  занять один и тот же (последний) свободный слот к одному мастеру.
#
#  Бот работает как один процесс (long polling, единый event loop), поэтому
#  для сериализации создания записей внутри процесса достаточно обычного
#  asyncio.Lock на barber_id — не нужна отдельная миграция БД. Каждый барбер
#  получает свой лок, поэтому запись к разным мастерам по-прежнему
#  обрабатывается параллельно, а к одному и тому же — строго по очереди.
# ──────────────────────────────────────────────────────────────────────
_barber_booking_locks: dict[int, asyncio.Lock] = {}


def get_barber_lock(barber_id: int) -> asyncio.Lock:
    """Возвращает (создавая при необходимости) asyncio.Lock для конкретного
    мастера. Между чтением словаря и записью в него нет ни одного await,
    поэтому создание лока атомарно в рамках event loop и не может привести
    к тому, что два клиента получат разные объекты лока для одного мастера."""
    lock = _barber_booking_locks.get(barber_id)
    if lock is None:
        lock = asyncio.Lock()
        _barber_booking_locks[barber_id] = lock
    return lock


MIN_BOOKING_LEAD = timedelta(minutes=60)
_MDV2_SPECIAL_CHARS = r'_*[]()~`>#+-=|{}.!'


def escape_md(text) -> str:
    text = str(text)
    return re.sub(f'([{re.escape(_MDV2_SPECIAL_CHARS)}])', r'\\\1', text)


def escape_md_code(text) -> str:
    text = str(text)
    return text.replace('\\', '\\\\').replace('`', '\\`')


async def get_available_slots(
    session: AsyncSession, barber_id: int, service_id: int, target_date: date, user_id: Optional[int] = None
) -> list[str]:
    service = await session.get(Service, service_id)
    if not service:
        return []
    duration_min: int = getattr(service, "duration_minutes", 45)
    duration = timedelta(minutes=duration_min)
    stmt_sched = select(Schedule).where(and_(Schedule.barber_id == barber_id, Schedule.work_date == target_date, Schedule.is_working == True))
    schedule = (await session.execute(stmt_sched)).scalar_one_or_none()
    if not schedule:
        return []
    start_day = datetime.combine(target_date, time.min)
    end_day = datetime.combine(target_date, time.max)
    stmt_bookings = select(Booking).where(and_(Booking.barber_id == barber_id, Booking.status == BookingStatus.CONFIRMED, Booking.start_time >= start_day, Booking.start_time <= end_day))
    existing_bookings = list((await session.execute(stmt_bookings)).scalars().all())

    # Клиент не может иметь две пересекающиеся по времени записи в один день,
    # даже к разным мастерам: например, если он уже записан на 21.09 в 16:00
    # на услугу длительностью 45 минут, слоты до 16:45 в этот день должны
    # быть недоступны для новой записи (следующий слот — не раньше окончания
    # текущей записи, start_time + длительность услуги).
    if user_id is not None:
        stmt_user_bookings = select(Booking).where(
            and_(
                Booking.user_id == user_id,
                Booking.status == BookingStatus.CONFIRMED,
                Booking.start_time >= start_day,
                Booking.start_time <= end_day,
            )
        )
        user_bookings = (await session.execute(stmt_user_bookings)).scalars().all()
        already_counted_ids = {b.id for b in existing_bookings}
        for b in user_bookings:
            if b.id not in already_counted_ids:
                existing_bookings.append(b)

    available_slots = []
    now = datetime.now()
    earliest_start = now + MIN_BOOKING_LEAD
    current_time = datetime.combine(target_date, schedule.start_time)
    work_end_time = datetime.combine(target_date, schedule.end_time)
    while current_time + duration <= work_end_time:
        slot_start = current_time
        slot_end = current_time + duration
        if slot_start < earliest_start:
            current_time += timedelta(minutes=30)
            continue
        is_free = True
        for b in existing_bookings:
            if max(slot_start, b.start_time) < min(slot_end, b.end_time):
                is_free = False
                break
        if is_free:
            available_slots.append(slot_start.strftime("%H:%M"))
        current_time += timedelta(minutes=30)
    return available_slots


async def get_available_dates(
    session: AsyncSession, barber_id: int, service_id: int, days_ahead: int = 60, user_id: Optional[int] = None
) -> list[date]:
    """Возвращает даты в пределах ближайших `days_ahead` дней, на которые:
      1) у мастера есть рабочий график (Schedule.is_working == True), и
      2) на эту дату есть хотя бы один свободный слот для данной услуги.

    Используется при онлайн-записи, чтобы клиент не мог выбрать день,
    когда мастер не работает или уже полностью занят.
    """
    today = date.today()
    horizon = today + timedelta(days=days_ahead)

    stmt = (
        select(Schedule.work_date)
        .where(
            Schedule.barber_id == barber_id,
            Schedule.is_working == True,
            Schedule.work_date >= today,
            Schedule.work_date <= horizon,
        )
        .order_by(Schedule.work_date)
    )
    candidate_dates = [row[0] for row in (await session.execute(stmt)).all()]

    available_dates = []
    for work_date in candidate_dates:
        slots = await get_available_slots(session, barber_id, service_id, work_date, user_id=user_id)
        if slots:
            available_dates.append(work_date)
    return available_dates


async def get_conflicting_user_booking(
    session: AsyncSession, user_id: int, start_time: datetime, end_time: datetime
) -> Optional[Booking]:
    """Возвращает запись клиента, которая пересекается по времени с
    [start_time, end_time), если такая есть. Используется как финальная
    проверка прямо перед созданием новой записи (защита от гонки состояний,
    когда два шага бронирования выполняются почти одновременно)."""
    stmt = select(Booking).where(
        and_(
            Booking.user_id == user_id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_time < end_time,
            Booking.end_time > start_time,
        )
    )
    return (await session.execute(stmt)).scalars().first()


async def get_conflicting_barber_booking(
    session: AsyncSession, barber_id: int, start_time: datetime, end_time: datetime
) -> Optional[Booking]:
    """Возвращает уже существующую подтверждённую запись К ЭТОМУ МАСТЕРУ,
    которая пересекается по времени с [start_time, end_time), если такая
    есть. Используется как финальная проверка прямо перед созданием новой
    записи — уже ВНУТРИ per-barber лока (см. get_barber_lock) — чтобы
    исключить гонку, когда два разных клиента одновременно пытаются занять
    один и тот же (последний) свободный слот к одному мастеру."""
    stmt = select(Booking).where(
        and_(
            Booking.barber_id == barber_id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_time < end_time,
            Booking.end_time > start_time,
        )
    )
    return (await session.execute(stmt)).scalars().first()


async def get_barber_rating_stats(session: AsyncSession, barber_id: int) -> tuple[float, int]:
    stmt = select(func.avg(Review.rating), func.count(Review.id)).where(Review.barber_id == barber_id)
    avg_rating, count = (await session.execute(stmt)).first()
    return (float(avg_rating) if avg_rating is not None else 0.0), (count or 0)


def format_rating_stars(avg_rating: float, count: int) -> str:
    if not count:
        return "☆ Нет отзывов"
    full = max(0, min(5, round(avg_rating)))
    stars = "⭐" * full + "☆" * (5 - full)
    avg_str = escape_md(f"{avg_rating:.1f}")
    word = plural_ru(count, "отзыв", "отзыва", "отзывов")
    return f"{stars} {avg_str} \\({count} {word}\\)"


async def update_finished_bookings(session: AsyncSession) -> list[Booking]:
    """Переводит просроченные подтверждённые записи в статус 'Завершена'.
    Возвращает список записей, которые были только что завершены."""
    now = datetime.now()
    stmt = select(Booking).where(
        Booking.status == BookingStatus.CONFIRMED,
        Booking.end_time <= now
    )
    finished = (await session.execute(stmt)).scalars().all()
    if finished:
        for b in finished:
            b.status = BookingStatus.COMPLETED
        await session.commit()
    return finished


async def get_bookings_pending_review(session: AsyncSession) -> list[Booking]:
    """Возвращает завершённые записи, по которым ещё не запрашивалась оценка мастера."""
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.user),
            selectinload(Booking.barber),
            selectinload(Booking.service),
        )
        .where(
            Booking.status == BookingStatus.COMPLETED,
            Booking.review_requested == False
        )
    )
    return list((await session.execute(stmt)).scalars().all())