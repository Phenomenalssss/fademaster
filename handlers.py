from datetime import datetime, timedelta
from aiogram import F, Router, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
import re
from aiogram import Bot
from keyboards import (
    back_to_menu_kb, get_main_menu_kb, target_kb, get_calendar_dates_kb,
    confirm_cancel_booking_kb, edit_profile_kb, get_profile_edit_menu_kb,
    get_my_bookings_menu_kb, get_my_bookings_page_kb, get_confirm_cancel_client_booking_kb,
    get_rating_kb, get_after_rating_kb, get_barbers_list_kb, back_to_barbers_kb
)
from database import Barber, Booking, BookingStatus, Review, Service, User, UserRole
from states import BookingFSM, ProfileFSM, ReviewFSM
from utils import (
    get_available_slots, get_available_dates, escape_md, escape_md_code, MIN_BOOKING_LEAD,
    get_role_label, get_first_name, get_barber_rating_stats, format_rating_stars,
    get_conflicting_user_booking, get_conflicting_barber_booking, get_barber_lock
)

router = Router()


def is_valid_fio(fio: str) -> bool:
    parts = fio.strip().split()
    if len(parts) != 3:
        return False
    for part in parts:
        if not part.isalpha():
            return False
    return True


def is_valid_phone(phone: str) -> bool:
    phone = phone.strip()
    pattern = r'^077\d{6}$'
    return bool(re.match(pattern, phone))


def is_valid_email(email: str) -> bool:
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None


@router.message(CommandStart())
async def cmd_start(message: types.Message, db_user: User):
    is_admin = db_user.role in [UserRole.ADMIN]
    is_barber = db_user.role in [UserRole.BARBER]

    await message.answer(
        f"🏛 *Добро пожаловать в барбершоп FadeMaster*, {escape_md(message.from_user.first_name)}\!\n\n"
        "Мы создаем стиль, подчеркиваем индивидуальность и заботимся о вашем комфорте\.\n\n"
        f"👇 Выберите нужный раздел в меню ниже:",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data == "menu_main")
async def back_to_main_menu(callback: types.CallbackQuery, state: FSMContext, db_user: User):
    await state.clear()
    is_admin = db_user.role in [UserRole.ADMIN]
    is_barber = db_user.role in [UserRole.BARBER]

    await callback.message.edit_text(
        "🏛 *Главное меню FadeMaster*\n\n"
        "Готовы обновить стиль или проверить свои записи?\n\n"
        "👇 Воспользуйтесь меню ниже:",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


# ======================== АККАУНТ ========================

def render_account_text(db_user: User) -> str:
    phone_display = db_user.phone if db_user.phone else "❌ Не указан"
    email_display = db_user.email if db_user.email else "❌ Не указан"
    role_label = get_role_label(db_user.role)

    return (
        f"👤 *Ваш профиль*\n\n"
        f"📝 *ФИО:* `{escape_md_code(db_user.fio)}`\n"
        f"📞 *Телефон:* `{escape_md_code(phone_display)}`\n"
        f"📧 *Email:* `{escape_md_code(email_display)}`\n"
        f"🔖 *Статус в системе:* `{escape_md_code(role_label)}`"
    )


@router.callback_query(F.data == "menu_account")
async def show_account(callback: types.CallbackQuery, db_user: User):
    await callback.message.edit_text(
        render_account_text(db_user),
        reply_markup=edit_profile_kb,
        parse_mode="MarkdownV2"
    )


PROFILE_FIELDS = {
    "fio": ("📝 ФИО", "Введите новое ФИО \\(три слова: Фамилия Имя Отчество\\):"),
    "phone": ("📞 Телефон", "Введите номер телефона в формате: *077XXXXXX*:"),
    "email": ("📧 Email", "Введите Email адрес:"),
}


@router.callback_query(F.data == "edit_profile")
async def edit_profile_start(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "✏️ *Редактирование профиля*\n\nВыберите, что хотите изменить:",
        reply_markup=get_profile_edit_menu_kb(),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data.startswith("editp_"))
async def edit_profile_field_start(callback: types.CallbackQuery, state: FSMContext, db_user: User):
    field = callback.data.split("_", 1)[1]

    if field not in PROFILE_FIELDS:
        await callback.answer("❌ Неизвестное поле", show_alert=True)
        return

    label, hint = PROFILE_FIELDS[field]
    current_map = {
        "fio": db_user.fio,
        "phone": db_user.phone or "Не указан",
        "email": db_user.email or "Не указан",
    }

    await state.set_state(ProfileFSM.editing_value)
    await state.update_data(edit_field=field)

    keyboard = [[types.InlineKeyboardButton(text="❌ Отмена", callback_data="menu_account")]]

    await callback.message.edit_text(
        f"✏️ *{escape_md(label)}*\n\n"
        f"Текущее значение: `{escape_md_code(current_map[field])}`\n\n"
        f"{hint}",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@router.message(ProfileFSM.editing_value)
async def edit_profile_field_save(message: types.Message, state: FSMContext, session: AsyncSession, db_user: User):
    data = await state.get_data()
    field = data.get("edit_field")
    value = message.text.strip()

    keyboard = [[types.InlineKeyboardButton(text="❌ Отмена", callback_data="menu_account")]]

    if field == "fio":
        if not is_valid_fio(value):
            await message.answer(
                "❌ *Ошибка\!* ФИО должно содержать ровно *три слова* \\(Фамилия Имя Отчество\\)\n\n"
                "Примеры:\n"
                "✅ `Иванов Иван Иванович`\n"
                "✅ `Петрова Мария Сергеевна`\n\n"
                "Пожалуйста, введите ФИО ещё раз:",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
                parse_mode="MarkdownV2"
            )
            return
        db_user.fio = value

    elif field == "phone":
        if not is_valid_phone(value):
            await message.answer(
                "❌ *Ошибка\!* Номер телефона должен быть в формате: *077XXXXXX*\n\n"
                "Первые три цифры всегда должны быть: *077*\n"
                "Потом 6 любых цифр\n\n"
                "Примеры:\n"
                "✅ `077912345`\n"
                "✅ `077654321`\n\n"
                "Пожалуйста, введите номер ещё раз:",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
                parse_mode="MarkdownV2"
            )
            return
        db_user.phone = value

    elif field == "email":
        if not is_valid_email(value):
            await message.answer(
                "❌ Некорректный Email адрес\n"
                "Пример: `your_email@example.com`",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
                parse_mode="MarkdownV2"
            )
            return
        db_user.email = value

    else:
        await state.clear()
        await message.answer("❌ Ошибка редактирования, попробуйте снова", reply_markup=edit_profile_kb,
                             parse_mode="MarkdownV2")
        return

    session.add(db_user)
    await session.commit()
    await session.refresh(db_user)
    await state.clear()

    label = PROFILE_FIELDS[field][0]
    await message.answer(
        f"✅ *{escape_md(label)} успешно обновлено\\!*\n\n" + render_account_text(db_user),
        reply_markup=edit_profile_kb,
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data == "menu_barbers")
async def show_barbers(callback: types.CallbackQuery, session: AsyncSession):
    stmt = select(Barber).options(selectinload(Barber.user)).where(Barber.is_active == True)
    barbers = (await session.execute(stmt)).scalars().all()

    if not barbers:
        text = "На данный момент список мастеров пуст"
        keyboard = back_to_menu_kb
    else:
        text = ("🏛 *Барбершоп FadeMaster*\n\n"
                "💪 Каждый из наших барберов — настоящий профессионал своего дела, готовый воплотить любой образ\.\n\n")
        for b in barbers:
            first_name = get_first_name(b.name)
            spec_str = escape_md(b.specialization) if b.specialization else "Мастер"
            avg_rating, count = await get_barber_rating_stats(session, b.id)
            rating_str = format_rating_stars(avg_rating, count)
            text += f"🔹 *{escape_md(first_name)}* — {spec_str}\n{rating_str}\n\n"
        text += "👇 Чтобы прочитать отзывы о мастере, выберите его в списке ниже:"
        keyboard = get_barbers_list_kb(barbers)

    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


BARBER_REVIEWS_PAGE_SIZE = 5


async def _render_barber_reviews(session: AsyncSession, barber_id: int, page: int = 0):
    barber = await session.get(Barber, barber_id)
    if not barber:
        return None, None, False

    avg_rating, count = await get_barber_rating_stats(session, barber_id)
    rating_str = format_rating_stars(avg_rating, count)
    first_name = get_first_name(barber.name)

    stmt = (
        select(Review)
        .options(selectinload(Review.user))
        .where(Review.barber_id == barber_id)
        .order_by(Review.created_at.desc())
    )
    reviews = (await session.execute(stmt)).scalars().all()

    text = f"💈 *Отзывы о мастере {escape_md(first_name)}*\n{rating_str}\n\n"

    if not reviews:
        text += "Пока нет отзывов об этом мастере"
        return text, back_to_barbers_kb, True

    total = len(reviews)
    total_pages = max(1, (total + BARBER_REVIEWS_PAGE_SIZE - 1) // BARBER_REVIEWS_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start_i = page * BARBER_REVIEWS_PAGE_SIZE
    page_items = reviews[start_i:start_i + BARBER_REVIEWS_PAGE_SIZE]

    for r in page_items:
        reviewer_name = get_first_name(r.user.fio) if r.user else "Клиент"
        stars = "⭐" * r.rating
        text += f"👤 *{escape_md(reviewer_name)}* — {stars}\n"
        if r.comment:
            text += f"💬 {escape_md(r.comment)}\n"
        text += "\n"

    text += f"📄 Страница {page + 1} из {total_pages} \\({total} всего\\)"

    nav_row = []
    if page > 0:
        nav_row.append(types.InlineKeyboardButton(text="⬅️ Назад", callback_data=f"barber_reviews_page_{barber_id}_{page - 1}"))
    if start_i + BARBER_REVIEWS_PAGE_SIZE < total:
        nav_row.append(types.InlineKeyboardButton(text="Вперед ➡️", callback_data=f"barber_reviews_page_{barber_id}_{page + 1}"))

    keyboard_rows = [nav_row] if nav_row else []
    keyboard_rows.append([types.InlineKeyboardButton(text="⬅️ Назад к мастерам", callback_data="menu_barbers")])

    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard_rows), True


# Регистрируем ДО общего "barber_reviews_", т.к. это более узкий префикс
# ("barber_reviews_page_..." тоже начинается с "barber_reviews_") — aiogram
# берёт первый подошедший по порядку регистрации хендлер.
@router.callback_query(F.data.startswith("barber_reviews_page_"))
async def paginate_barber_reviews(callback: types.CallbackQuery, session: AsyncSession):
    parts = callback.data.split("_")
    barber_id, page = int(parts[-2]), int(parts[-1])
    text, keyboard, ok = await _render_barber_reviews(session, barber_id, page=page)
    if not ok:
        await callback.answer("❌ Мастер не найден", show_alert=True)
        return
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")
    await callback.answer()


@router.callback_query(F.data.startswith("barber_reviews_"))
async def show_barber_reviews(callback: types.CallbackQuery, session: AsyncSession):
    barber_id = int(callback.data.split("_")[-1])
    text, keyboard, ok = await _render_barber_reviews(session, barber_id, page=0)
    if not ok:
        await callback.answer("❌ Мастер не найден", show_alert=True)
        return
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


# ======================== РАСПИСАНИЕ БАРБЕРА (для роли barber) ========================

MY_SCHEDULE_PAGE_SIZE = 5


async def _render_my_schedule(session: AsyncSession, telegram_id: int, page: int = 0):
    user_stmt = select(User).where(User.telegram_id == telegram_id)
    user = (await session.execute(user_stmt)).scalar_one_or_none()

    barber_stmt = select(Barber).where(Barber.user_id == user.id) if user else None
    barber = (await session.execute(barber_stmt)).scalar_one_or_none() if barber_stmt is not None else None

    if not user or user.role != UserRole.BARBER or not barber:
        return "❌ У вас нет доступа к этому разделу", None

    stmt = (
        select(Booking)
        .options(selectinload(Booking.service))
        .where(
            Booking.barber_id == barber.id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_time >= datetime.now()
        )
        .order_by(Booking.start_time.asc())
    )
    bookings = (await session.execute(stmt)).scalars().all()

    if not bookings:
        return "🗓 *Моё расписание*\n\n❌ У вас пока нет активных записей клиентов", None

    total = len(bookings)
    total_pages = max(1, (total + MY_SCHEDULE_PAGE_SIZE - 1) // MY_SCHEDULE_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start_i = page * MY_SCHEDULE_PAGE_SIZE
    page_items = bookings[start_i:start_i + MY_SCHEDULE_PAGE_SIZE]

    text = (f"📅 *Ваше рабочее расписание* \\(предстоящих записей: *{total}*\\)\n"
            f"✂️ Отличной и продуктивной работы\!\n"
            f"👇 Ниже представлен список ваших ближайших клиентов:\n\n")
    for i, b in enumerate(page_items, start_i + 1):
        date_str = b.start_time.strftime("%d\\.%m\\.%Y в %H:%M")
        service_name = b.service.name if b.service else "—"
        text += (
            f"📌 *Запись №{b.id}* 📌\n"
            f"📅 Дата и время: `{date_str}`\n"
            f"✂️ Услуга: {escape_md(service_name)}\n"
            f"👤 Клиент: `{escape_md_code(b.client_name)}`\n"
            f"📞 Телефон: `{escape_md_code(b.client_phone)}`\n\n"
        )
    text += f"📄 Страница {page + 1} из {total_pages} \\({total} всего\\)"

    nav_row = []
    if page > 0:
        nav_row.append(types.InlineKeyboardButton(text="⬅️ Назад", callback_data=f"myschedule_page_{page - 1}"))
    if start_i + MY_SCHEDULE_PAGE_SIZE < total:
        nav_row.append(types.InlineKeyboardButton(text="Вперед ➡️", callback_data=f"myschedule_page_{page + 1}"))

    keyboard_rows = [nav_row] if nav_row else []
    keyboard_rows.append([types.InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")])

    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard_rows)


@router.callback_query(F.data == "menu_my_schedule")
async def show_my_schedule(callback: types.CallbackQuery, session: AsyncSession):
    text, keyboard = await _render_my_schedule(session, callback.from_user.id, page=0)
    await callback.message.edit_text(
        text,
        reply_markup=keyboard or back_to_menu_kb,
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data.startswith("myschedule_page_"))
async def paginate_my_schedule(callback: types.CallbackQuery, session: AsyncSession):
    page = int(callback.data.split("_")[2])
    text, keyboard = await _render_my_schedule(session, callback.from_user.id, page=page)
    await callback.message.edit_text(
        text,
        reply_markup=keyboard or back_to_menu_kb,
        parse_mode="MarkdownV2"
    )


MY_BOOKINGS_PAGE_SIZE = 5

_MY_BOOKINGS_CATEGORIES = {
    "cur": {
        "title": "🟢 *Текущие записи* 🟢",
        "empty": "❌ У вас нет предстоящих записей",
    },
    "past": {
        "title": "🟠 *Прошлые записи* 🟠",
        "empty": "❌ У вас нет прошлых записей",
    },
    "canc": {
        "title": "🔴 *Отменённые записи* 🔴",
        "empty": "❌ У вас нет отменённых записей",
    },
}


def _render_client_booking(b: Booking) -> str:
    date_str = b.start_time.strftime("%d\\.%m\\.%Y в %H:%M")
    barber_name = b.barber.name if b.barber else "—"
    barber_first_name = get_first_name(barber_name)
    spec_str = b.barber.specialization if b.barber.specialization else "Мастер"
    barber_text = f"{barber_first_name} — {spec_str}"

    service_name = b.service.name if b.service else "—"

    status_labels = {
        BookingStatus.CONFIRMED: "🟢 Подтверждена",
        BookingStatus.COMPLETED: "✅ Завершена",
        BookingStatus.CANCELED: "❌ Отменена",
    }
    status_str = status_labels.get(b.status, escape_md(str(b.status)))

    return (
        f"📌 *Запись №{b.id}* 📌\n"
        f"📅 Дата и время: `{date_str}`\n"
        f"💈 Мастер: `{escape_md(barber_text)}`\n"
        f"✂️ Услуга: `{escape_md(service_name)}`\n"
        f"👤 Клиент: `{escape_md_code(b.client_name)}` \\(`{escape_md_code(b.client_phone)}`\\)\n"
        f"ℹ️ Статус: `{status_str}`\n\n"
    )


async def _get_user_bookings_by_category(session: AsyncSession, telegram_id: int) -> dict:
    """Возвращает записи пользователя, разложенные по трём категориям:
    'cur' — текущие (подтверждённые и ещё не прошедшие, по возрастанию даты),
    'past' — прошлые (завершённые, сначала самые недавние),
    'canc' — отменённые (сначала самые недавние)."""
    user_stmt = select(User).where(User.telegram_id == telegram_id)
    user = (await session.execute(user_stmt)).scalar_one_or_none()
    if not user:
        return {"cur": [], "past": [], "canc": []}

    now = datetime.now()
    stmt = (
        select(Booking)
        .options(selectinload(Booking.barber), selectinload(Booking.service))
        .where(Booking.user_id == user.id)
        .order_by(Booking.start_time.asc())
    )
    all_bookings = (await session.execute(stmt)).scalars().all()

    current = [b for b in all_bookings if b.status == BookingStatus.CONFIRMED and b.start_time >= now]
    past = [b for b in all_bookings if b.status == BookingStatus.COMPLETED]
    canceled = [b for b in all_bookings if b.status == BookingStatus.CANCELED]
    past.sort(key=lambda b: b.start_time, reverse=True)
    canceled.sort(key=lambda b: b.start_time, reverse=True)

    return {"cur": current, "past": past, "canc": canceled}


async def _render_my_bookings_menu(session: AsyncSession, telegram_id: int):
    """Экран выбора раздела: Текущие / Прошлые / Отменённые (с количеством в скобках)."""
    categories = await _get_user_bookings_by_category(session, telegram_id)

    if not any(categories.values()):
        return "У вас пока нет записей ✂️", back_to_menu_kb

    text = "📋 *Мои записи* 📋\n\n👇 Выберите раздел, чтобы посмотреть записи:"
    keyboard = get_my_bookings_menu_kb(
        len(categories["cur"]), len(categories["past"]), len(categories["canc"])
    )
    return text, keyboard


async def _render_my_bookings_page(session: AsyncSession, telegram_id: int, category: str, page: int = 0):
    """Одна страница (до 5 записей) внутри выбранной категории, с навигацией вперёд/назад."""
    if category not in _MY_BOOKINGS_CATEGORIES:
        category = "cur"
    info = _MY_BOOKINGS_CATEGORIES[category]

    categories = await _get_user_bookings_by_category(session, telegram_id)
    bookings = categories[category]
    total = len(bookings)
    total_pages = max(1, (total + MY_BOOKINGS_PAGE_SIZE - 1) // MY_BOOKINGS_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * MY_BOOKINGS_PAGE_SIZE
    page_items = bookings[start:start + MY_BOOKINGS_PAGE_SIZE]

    text = f"📋 {info['title']}\n\n"
    if not page_items:
        text += info["empty"]
    else:
        for b in page_items:
            text += _render_client_booking(b)
        text += f"📄 Страница {page + 1} из {total_pages} \\({total} всего\\)"

    has_prev = page > 0
    has_next = start + MY_BOOKINGS_PAGE_SIZE < total
    keyboard = get_my_bookings_page_kb(category, page_items, page, has_prev, has_next)
    return text, keyboard


@router.callback_query(F.data == "menu_my_bookings")
async def show_my_bookings(callback: types.CallbackQuery, session: AsyncSession):
    text, keyboard = await _render_my_bookings_menu(session, callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(F.data.startswith("myb_cat_"))
async def show_my_bookings_category(callback: types.CallbackQuery, session: AsyncSession):
    category = callback.data.split("_", 2)[2]
    text, keyboard = await _render_my_bookings_page(session, callback.from_user.id, category, page=0)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(F.data.startswith("myb_page_"))
async def paginate_my_bookings(callback: types.CallbackQuery, session: AsyncSession):
    _, _, category, page_str = callback.data.split("_", 3)
    text, keyboard = await _render_my_bookings_page(session, callback.from_user.id, category, page=int(page_str))
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")
    await callback.answer()


@router.callback_query(F.data.startswith("cancel_client_booking_"))
async def ask_cancel_client_booking(callback: types.CallbackQuery, session: AsyncSession):
    booking_id = int(callback.data.split("_")[-1])

    user_stmt = select(User).where(User.telegram_id == callback.from_user.id)
    user = (await session.execute(user_stmt)).scalar_one_or_none()
    booking = await session.get(Booking, booking_id)

    if not booking or not user or booking.user_id != user.id:
        await callback.answer("❌ Запись не найдена", show_alert=True)
        return
    if booking.status != BookingStatus.CONFIRMED:
        await callback.answer("❌ Эту запись уже нельзя отменить", show_alert=True)
        return

    await callback.message.edit_text(
        f"⚠️ Вы уверены, что хотите отменить запись №{booking_id}?",
        reply_markup=get_confirm_cancel_client_booking_kb(booking_id),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data.startswith("confirm_cancel_client_booking_"))
async def do_cancel_client_booking(callback: types.CallbackQuery, session: AsyncSession):
    booking_id = int(callback.data.split("_")[-1])

    user_stmt = select(User).where(User.telegram_id == callback.from_user.id)
    user = (await session.execute(user_stmt)).scalar_one_or_none()
    booking = await session.get(Booking, booking_id)

    if not booking or not user or booking.user_id != user.id:
        await callback.answer("❌ Запись не найдена", show_alert=True)
        return
    if booking.status != BookingStatus.CONFIRMED:
        await callback.answer("❌ Эту запись уже нельзя отменить", show_alert=True)
        return

    booking.status = BookingStatus.CANCELED
    session.add(booking)
    await session.commit()
    await callback.answer("✅ Запись отменена")

    text, keyboard = await _render_my_bookings_page(session, callback.from_user.id, "cur", page=0)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


PRICE_LIST_PAGE_SIZE = 5


async def _render_price_list(session: AsyncSession, page: int = 0):
    stmt = select(Service).where(Service.is_active == True)
    services = (await session.execute(stmt)).scalars().all()

    intro = (
        "🏛 *Барбершоп FadeMaster*\n\n"
        "💪 Мы находимся в самом центре стиля\! Качественные стрижки, уход за бородой и отличная атмосфера\.\n"
        "⏱️ Время выполнения указано примерно и может незначительно меняться\.\n\n"
        "💳 *Наши услуги:*\n\n"
    )

    if not services:
        return intro + "❌ Пока нет доступных услуг", back_to_menu_kb

    total = len(services)
    total_pages = max(1, (total + PRICE_LIST_PAGE_SIZE - 1) // PRICE_LIST_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start_i = page * PRICE_LIST_PAGE_SIZE
    page_items = services[start_i:start_i + PRICE_LIST_PAGE_SIZE]

    text = intro
    for s in page_items:
        text += (f" ✂️ *{escape_md(s.name)}* ✂️ \n"
                 f"{escape_md(s.price)} руб\. — {s.duration_minutes} мин\.\n"
                 f"{escape_md(s.description)}\n\n")
    text += f"📄 Страница {page + 1} из {total_pages} \\({total} всего\\)"

    nav_row = []
    if page > 0:
        nav_row.append(types.InlineKeyboardButton(text="⬅️ Назад", callback_data=f"price_page_{page - 1}"))
    if start_i + PRICE_LIST_PAGE_SIZE < total:
        nav_row.append(types.InlineKeyboardButton(text="Вперед ➡️", callback_data=f"price_page_{page + 1}"))

    keyboard_rows = [nav_row] if nav_row else []
    keyboard_rows.append([types.InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")])

    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard_rows)


@router.callback_query(F.data == "menu_price")
async def show_services_and_about(callback: types.CallbackQuery, session: AsyncSession):
    text, keyboard = await _render_price_list(session, page=0)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(F.data.startswith("price_page_"))
async def paginate_price_list(callback: types.CallbackQuery, session: AsyncSession):
    page = int(callback.data.split("_")[-1])
    text, keyboard = await _render_price_list(session, page=page)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")
    await callback.answer()


# ======================== ШАГИ ЗАПИСИ (общие рендеры для прямого хода и «Продолжить» после отмены) ========================

async def render_step_service(session: AsyncSession) -> tuple[str, types.InlineKeyboardMarkup]:
    stmt = select(Service).where(Service.is_active == True)
    services = (await session.execute(stmt)).scalars().all()
    keyboard = [
        [types.InlineKeyboardButton(text=f"{s.name} ({s.price} р.)", callback_data=f"srv_{s.id}")]
        for s in services
    ]
    keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")])
    return "✂️ Онлайн-запись | Шаг 1 из 5\n\n👇 Выберите услугу, которую хотите получить:", types.InlineKeyboardMarkup(inline_keyboard=keyboard)


async def render_step_barber(session: AsyncSession, service_id) -> tuple[str, types.InlineKeyboardMarkup, bool]:
    if not service_id:
        keyboard = [[types.InlineKeyboardButton(text="⬅️ В начало", callback_data="menu_booking")]]
        return "❌ Услуга не выбрана, начните запись заново", types.InlineKeyboardMarkup(inline_keyboard=keyboard), False
    stmt = (
        select(Barber)
        .join(Barber.services)
        .where(Barber.is_active == True, Service.id == service_id)
    )
    barbers = (await session.execute(stmt)).scalars().all()

    if not barbers:
        keyboard = [[types.InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_booking")]]
        return "❌ К сожалению, сейчас нет доступных мастеров для этой услуги", types.InlineKeyboardMarkup(inline_keyboard=keyboard), False

    keyboard = []
    text = ""
    for b in barbers:
        text = ""
        first_name = get_first_name(b.name)
        spec_str = b.specialization if b.specialization else "Мастер"
        avg_rating, count = await get_barber_rating_stats(session, b.id)
        full = max(0, min(5, round(avg_rating)))
        stars = "⭐" * full + "☆" * (5 - full)
        text += f"{first_name} — {spec_str} {stars}"
        #rating_str = format_rating_stars(avg_rating, count)
        #text += f"{first_name} — {spec_str} {rating_str}"
        button = types.InlineKeyboardButton(text=text, callback_data=f"barb_{b.id}")
        keyboard.append([button])
    keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_service")])
    keyboard.append([types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])
    return f"👤 Онлайн-запись | Шаг 2 из 5\n\n👇 Выберите мастера, к которому хотите записаться:", types.InlineKeyboardMarkup(inline_keyboard=keyboard), True


def render_step_target() -> tuple[str, types.InlineKeyboardMarkup]:
    return "👤 Онлайн-запись | Шаг 3 из 5\n\n👇 Выберете кому оформляем запись:", target_kb


def render_step_name() -> tuple[str, types.InlineKeyboardMarkup]:
    keyboard = [
        [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_target")],
        [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]
    text = (
        "📝 Введите ФИО человека \\(обязательно три слова: Фамилия Имя Отчество\\):\n\n"
        "Примеры:\n"
        "✅ `Иванов Иван Иванович`\n"
        "✅ `Петрова Мария Сергеевна`"
    )
    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard)


def render_step_phone() -> tuple[str, types.InlineKeyboardMarkup]:
    keyboard = [
        [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_name")],
        [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]
    text = (
        "📞 Введите номер телефона в формате: *077XXXXXX*\n\n"
        "Примеры:\n"
        "✅ `077912345`\n"
        "✅ `077654321`"
    )
    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard)


def render_step_email() -> tuple[str, types.InlineKeyboardMarkup]:
    keyboard = [
        [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_phone")],
        [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]
    return "📧 Введите Email адрес для получения чека:", types.InlineKeyboardMarkup(inline_keyboard=keyboard)


async def render_step_date(
    session: AsyncSession, state: FSMContext, page: int = 0
) -> tuple[str, types.InlineKeyboardMarkup, bool]:
    """Строит клавиатуру выбора дня, показывая только даты, которые
    входят в график мастера и на которые есть хоть один свободный слот.

    Список доступных дат считается один раз и кешируется в FSM-состоянии
    (ключ 'available_dates'), чтобы при листании страниц календаря не
    делать повторные запросы к БД."""
    data = await state.get_data()
    barber_id = data.get("barber_id")
    service_id = data.get("service_id")
    user_id = data.get("client_user_id")

    if not (barber_id and service_id):
        keyboard = [[types.InlineKeyboardButton(text="⬅️ В начало", callback_data="menu_booking")]]
        return "❌ Мастер или услуга не выбраны, начните запись заново", types.InlineKeyboardMarkup(inline_keyboard=keyboard), False

    available_dates = data.get("available_dates")
    if available_dates is None:
        dates = await get_available_dates(session, barber_id, service_id, user_id=user_id)
        available_dates = [d.strftime("%Y-%m-%d") for d in dates]
        await state.update_data(available_dates=available_dates)

    if not available_dates:
        keyboard = [[types.InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_booking")]]
        return (
            "❌ К сожалению, у мастера сейчас нет свободных дат для записи на эту услугу",
            types.InlineKeyboardMarkup(inline_keyboard=keyboard),
            False,
        )

    dates_as_date = [datetime.strptime(d, "%Y-%m-%d").date() for d in available_dates]
    # "Для себя" пропускает шаги ФИО/телефон/email — предыдущий шаг тогда
    # выбор получателя записи; иначе предыдущий шаг — ввод email.
    back_callback = "step_back_target" if data.get("is_for_self") else "step_back_email"
    keyboard = get_calendar_dates_kb(dates_as_date, page=page, back_callback=back_callback)
    text = "📅 Онлайн-запись | Шаг 4 из 5\n\n👇 Выберите удобный день для визита:"
    return text, keyboard, True


async def render_step_time(session: AsyncSession, data: dict) -> tuple[str, types.InlineKeyboardMarkup, bool]:
    barber_id = data.get("barber_id")
    service_id = data.get("service_id")
    work_date_str = data.get("work_date")

    if not (barber_id and service_id and work_date_str):
        keyboard = [[types.InlineKeyboardButton(text="⬅️ В начало", callback_data="menu_booking")]]
        return "❌ Дата не выбрана, начните запись заново", types.InlineKeyboardMarkup(inline_keyboard=keyboard), False

    selected_date = datetime.strptime(work_date_str, "%Y-%m-%d").date()
    free_slots = await get_available_slots(session, barber_id, service_id, selected_date, user_id=data.get("client_user_id"))

    if not free_slots:
        keyboard = [[types.InlineKeyboardButton(text="⬅️ Выбрать другую дату", callback_data="cal_page_0")]]
        return "❌ К сожалению, у мастера нет свободных слотов на эту дату", types.InlineKeyboardMarkup(inline_keyboard=keyboard), False

    keyboard = []
    row = []
    for time_slot in free_slots:
        row.append(types.InlineKeyboardButton(text=time_slot, callback_data=f"time_{time_slot}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
    keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_date")])
    keyboard.append([types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])

    text = f"📅 Онлайн-запись | Шаг 5 из 5\n\n👇 Выберите свободное время для записи на {selected_date.strftime('%d.%m.%Y')}:"
    return text, types.InlineKeyboardMarkup(inline_keyboard=keyboard), True


@router.callback_query(F.data == "menu_booking")
async def start_booking(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User):
    # Запоминаем, кто именно записывается (сам аккаунт в Telegram), чтобы на
    # шагах даты/времени исключать слоты, пересекающиеся с уже существующими
    # записями этого клиента — даже если они к другому мастеру.
    await state.update_data(client_user_id=db_user.id)
    text, keyboard = await render_step_service(session)
    await state.set_state(BookingFSM.choosing_service)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(F.data == "cancel_booking")
async def confirm_cancel_booking(callback: types.CallbackQuery, state: FSMContext):
    current_state = await state.get_state()
    await state.update_data(_resume_state=current_state)

    await callback.message.edit_text(
        "⚠️ *Вы уверены, что хотите отменить запись?*",
        reply_markup=confirm_cancel_booking_kb,
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data == "confirm_cancel_booking")
async def execute_cancel_booking(callback: types.CallbackQuery, state: FSMContext, db_user: User):
    await state.clear()
    is_admin = db_user.role in [UserRole.ADMIN]
    is_barber = db_user.role in [UserRole.BARBER]  # ✅ ДОБАВЛЕНО

    await callback.message.edit_text(
        "❌ Запись отменена",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data == "continue_booking")
async def continue_booking(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    await callback.answer()
    data = await state.get_data()
    resume_state = data.get("_resume_state")
    await state.update_data(_resume_state=None)

    if not resume_state:
        text, keyboard = await render_step_service(session)
        await state.set_state(BookingFSM.choosing_service)
        await callback.message.edit_text(text, reply_markup=keyboard)
        return

    if resume_state == BookingFSM.choosing_service.state:
        text, keyboard = await render_step_service(session)
        await state.set_state(BookingFSM.choosing_service)
        await callback.message.edit_text(text, reply_markup=keyboard)

    elif resume_state == BookingFSM.choosing_barber.state:
        text, keyboard, ok = await render_step_barber(session, data.get("service_id"))
        if ok:
            await state.set_state(BookingFSM.choosing_barber)
        await callback.message.edit_text(text, reply_markup=keyboard)

    elif resume_state == BookingFSM.choosing_target.state:
        text, keyboard = render_step_target()
        await state.set_state(BookingFSM.choosing_target)
        await callback.message.edit_text(text, reply_markup=keyboard)

    elif resume_state == BookingFSM.entering_name.state:
        text, keyboard = render_step_name()
        await state.set_state(BookingFSM.entering_name)
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")

    elif resume_state == BookingFSM.entering_phone.state:
        text, keyboard = render_step_phone()
        await state.set_state(BookingFSM.entering_phone)
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")

    elif resume_state == BookingFSM.entering_email.state:
        text, keyboard = render_step_email()
        await state.set_state(BookingFSM.entering_email)
        await callback.message.edit_text(text, reply_markup=keyboard)

    elif resume_state == BookingFSM.choosing_date.state:
        text, keyboard, _ = await render_step_date(session, state, page=0)
        await state.set_state(BookingFSM.choosing_date)
        await callback.message.edit_text(text, reply_markup=keyboard)

    elif resume_state == BookingFSM.choosing_time.state:
        text, keyboard, ok = await render_step_time(session, data)
        if ok:
            await state.set_state(BookingFSM.choosing_time)
        else:
            await state.set_state(BookingFSM.choosing_date)
        await callback.message.edit_text(text, reply_markup=keyboard)

    else:
        text, keyboard = await render_step_service(session)
        await state.set_state(BookingFSM.choosing_service)
        await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_service, F.data.startswith("srv_"))
async def service_chosen(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    service_id = int(callback.data.split("_")[1])
    await state.update_data(service_id=service_id)

    text, keyboard, ok = await render_step_barber(session, service_id)
    if not ok:
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")
        return

    await state.set_state(BookingFSM.choosing_barber)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_barber, F.data.startswith("barb_"))
async def barber_chosen(callback: types.CallbackQuery, state: FSMContext):
    barber_id = int(callback.data.split("_")[1])
    await state.update_data(barber_id=barber_id)
    await state.set_state(BookingFSM.choosing_target)

    text, keyboard = render_step_target()
    await callback.message.edit_text(text, reply_markup=keyboard)


# ======================== КНОПКИ «НАЗАД» МЕЖДУ ШАГАМИ ЗАПИСИ ========================

@router.callback_query(BookingFSM.choosing_barber, F.data == "step_back_service")
async def back_to_service_step(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    text, keyboard = await render_step_service(session)
    await state.set_state(BookingFSM.choosing_service)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_target, F.data == "step_back_barber")
async def back_to_barber_step(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    text, keyboard, ok = await render_step_barber(session, data.get("service_id"))
    if ok:
        await state.set_state(BookingFSM.choosing_barber)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=None if ok else "MarkdownV2")


@router.callback_query(BookingFSM.entering_name, F.data == "step_back_target")
async def back_to_target_step_from_name(callback: types.CallbackQuery, state: FSMContext):
    text, keyboard = render_step_target()
    await state.set_state(BookingFSM.choosing_target)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_date, F.data == "step_back_target")
async def back_to_target_step_from_date(callback: types.CallbackQuery, state: FSMContext):
    text, keyboard = render_step_target()
    await state.set_state(BookingFSM.choosing_target)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.entering_phone, F.data == "step_back_name")
async def back_to_name_step(callback: types.CallbackQuery, state: FSMContext):
    text, keyboard = render_step_name()
    await state.set_state(BookingFSM.entering_name)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(BookingFSM.entering_email, F.data == "step_back_phone")
async def back_to_phone_step(callback: types.CallbackQuery, state: FSMContext):
    text, keyboard = render_step_phone()
    await state.set_state(BookingFSM.entering_phone)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(BookingFSM.choosing_date, F.data == "step_back_email")
async def back_to_email_step(callback: types.CallbackQuery, state: FSMContext):
    text, keyboard = render_step_email()
    await state.set_state(BookingFSM.entering_email)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_time, F.data == "step_back_date")
async def back_to_date_step(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    text, keyboard, ok = await render_step_date(session, state, page=0)
    await state.set_state(BookingFSM.choosing_date)
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(BookingFSM.choosing_target, F.data == "target_self")
async def target_self(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User):

    if not db_user.phone or not db_user.email:
        await callback.answer("❌ Сначала заполните профиль в разделе 👤 Мой аккаунт", show_alert=True)
        return

    await state.update_data(
        client_name=db_user.fio,
        client_phone=db_user.phone,
        client_email=db_user.email,
        is_for_self=True
    )
    await state.set_state(BookingFSM.choosing_date)

    _, date_keyboard, ok = await render_step_date(session, state, page=0)
    if ok:
        text = (
            f"✅ *Данные загружены из профиля:*\n\n"
            f"📝 *ФИО:* `{escape_md_code(db_user.fio)}`\n"
            f"📞 *Телефон:* `{escape_md_code(db_user.phone)}`\n"
            f"📧 *Email:* `{escape_md_code(db_user.email)}`\n\n"
            f"📅 Онлайн\-запись \| Шаг 4 из 5\n\n👇 Выберите удобный день для визита:"
        )
    else:
        text = "❌ К сожалению, у мастера сейчас нет свободных дат для записи на эту услугу"

    await callback.message.edit_text(text, reply_markup=date_keyboard, parse_mode="MarkdownV2")


@router.callback_query(BookingFSM.choosing_target, F.data == "target_other")
async def target_other(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(BookingFSM.entering_name)
    await state.update_data(is_for_self=False)

    text, keyboard = render_step_name()
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.message(BookingFSM.entering_name)
async def process_name(message: types.Message, state: FSMContext):
    if not is_valid_fio(message.text):
        error_keyboard = [
            [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_target")],
            [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
        ]
        await message.answer(
            "❌ *Ошибка\!* ФИО должно содержать ровно *три слова* \\(Фамилия Имя Отчество\\)\n\n"
            "Примеры:\n"
            "✅ `Иванов Иван Иванович`\n"
            "✅ `Петрова Мария Сергеевна`\n"
            "❌ `ПётровПётр`\n\n"
            "📝 Пожалуйста, введите ФИО ещё раз:",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=error_keyboard),
            parse_mode="MarkdownV2"
        )
        return

    await state.update_data(client_name=message.text)
    await state.set_state(BookingFSM.entering_phone)

    keyboard = [
        [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_name")],
        [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]

    await message.answer(
        "📞 Введите номер телефона в формате: *077XXXXXX*\n\n"
        "Примеры:\n"
        "✅ `077912345`\n"
        "✅ `077654321`",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@router.message(BookingFSM.entering_phone)
async def process_phone(message: types.Message, state: FSMContext):
    if not is_valid_phone(message.text):
        error_keyboard = [
            [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_name")],
            [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
        ]
        await message.answer(
            "❌ *Ошибка\!* Номер телефона должен быть в формате: *077XXXXXX*\n\n"
            "Первые три цифры всегда должны быть *077*, потом 6 любых цифр\n\n"
            "Примеры:\n"
            "✅ `077912345`\n"
            "✅ `077654321`\n"
            "❌ `89991234567`\n\n"
            "📞 Пожалуйста, введите номер телефона ещё раз:",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=error_keyboard),
            parse_mode="MarkdownV2"
        )
        return

    await state.update_data(client_phone=message.text)
    await state.set_state(BookingFSM.entering_email)

    keyboard = [
        [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_phone")],
        [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]

    await message.answer(
        "📧 Введите Email адрес для получения чека в формате: `your_email@example\.com`\n\n",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@router.message(BookingFSM.entering_email)
async def process_email(message: types.Message, state: FSMContext, session: AsyncSession):
    email = message.text.strip()

    if not is_valid_email(email):
        error_keyboard = [
            [types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_phone")],
            [types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
        ]
        await message.answer(
            "❌ *Ошибка\!* Email должен быть в формате: `your_email@example\.com`\n\n"
            "Примеры:\n"
            "✅ `your_email@example\.com`\n"
            "✅ `myemail@mail\.ru`\n"
            "❌ `myemail@mailru`\n"
            "❌ `your_emailexample\.com`\n\n"
            "📧 Пожалуйста, введите Email ещё раз:",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=error_keyboard),
            parse_mode="MarkdownV2"
        )
        return

    await state.update_data(client_email=email)
    await state.set_state(BookingFSM.choosing_date)
    text, keyboard, ok = await render_step_date(session, state, page=0)
    if ok:
        text = "📅 Онлайн\-запись \| Шаг 4 из 5\n\n👇 Выберите удобный день для визита:"
    await message.answer(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@router.callback_query(BookingFSM.choosing_date, F.data.startswith("cal_page_"))
async def process_calendar_page(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    page = int(callback.data.split("_")[2])
    text, keyboard, ok = await render_step_date(session, state, page=page)
    if ok:
        await callback.message.edit_reply_markup(reply_markup=keyboard)
    else:
        await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(BookingFSM.choosing_date, F.data.startswith("date_"))
async def process_date_and_show_times(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    selected_date_str = callback.data.split("_")[1]
    selected_date = datetime.strptime(selected_date_str, "%Y-%m-%d").date()
    await state.update_data(work_date=selected_date_str)

    user_data = await state.get_data()
    free_slots = await get_available_slots(
        session, user_data["barber_id"], user_data["service_id"], selected_date,
        user_id=user_data.get("client_user_id")
    )

    if not free_slots:
        keyboard = [[types.InlineKeyboardButton(text="⬅️ Выбрать другую дату", callback_data="cal_page_0")]]
        await callback.message.edit_text(
            "❌ К сожалению, у мастера нет свободных слотов на эту дату",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
            parse_mode="MarkdownV2"
        )
        return

    keyboard = []
    row = []
    for time_slot in free_slots:
        row.append(types.InlineKeyboardButton(text=time_slot, callback_data=f"time_{time_slot}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)

    keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_date")])
    keyboard.append([types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])
    await state.set_state(BookingFSM.choosing_time)
    await callback.message.edit_text(
        f"📅 Онлайн\-запись \| Шаг 5 из 5\n\n👇 Выберите свободное время для записи на *{selected_date.strftime('%d\\.%m\\.%Y')}*:",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@router.callback_query(BookingFSM.choosing_time, F.data.startswith("time_"))
async def process_final_booking(callback: types.CallbackQuery, state: FSMContext, session: AsyncSession):
    selected_time_str = callback.data.split("_")[1]
    user_data = await state.get_data()
    selected_date_str = user_data["work_date"]

    start_time = datetime.strptime(f"{selected_date_str} {selected_time_str}", "%Y-%m-%d %H:%M")
    if start_time < datetime.now() + MIN_BOOKING_LEAD:
        await callback.answer("❌ Это время уже прошло\n\n👇 Выберите другое время:", show_alert=True)
        free_slots = await get_available_slots(
            session, user_data["barber_id"], user_data["service_id"], start_time.date(),
            user_id=user_data.get("client_user_id")
        )

        if not free_slots:
            await state.set_state(BookingFSM.choosing_date)
            _, cal_keyboard, _ = await render_step_date(session, state, page=0)
            await callback.message.edit_text(
                "⌛ На эту дату свободного времени больше нет\n\n👇 Выберите другую дату:",
                reply_markup=cal_keyboard,
                parse_mode="MarkdownV2"
            )
            return

        keyboard = []
        row = []
        for slot in free_slots:
            row.append(types.InlineKeyboardButton(text=slot, callback_data=f"time_{slot}"))
            if len(row) == 3:
                keyboard.append(row)
                row = []
        if row:
            keyboard.append(row)
        keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_date")])
        keyboard.append([types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])

        await callback.message.edit_text(
            "⌛ Это время уже прошло\n\n👇 Выберите другое время:",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
            parse_mode="MarkdownV2"
        )
        return

    service = await session.get(Service, user_data["service_id"])
    duration_min: int = getattr(service, "duration_minutes", 45)
    end_time = start_time + timedelta(minutes=duration_min)

    user_stmt = select(User).where(User.telegram_id == callback.from_user.id)
    user = (await session.execute(user_stmt)).scalar_one()

    # Всё, что касается проверки конфликтов и создания записи, выполняется
    # под per-barber локом (см. utils.get_barber_lock). Это гарантирует, что
    # если два разных клиента одновременно жмут "Записаться" на один и тот же
    # (последний) слот к одному мастеру, их запросы обрабатываются строго по
    # очереди — а не параллельно, когда оба могли бы пройти проверку "слот
    # свободен" до того, как кто-либо из них успел его забронировать.
    barber_lock = get_barber_lock(user_data["barber_id"])
    async with barber_lock:
        # Финальная проверка прямо перед записью: нельзя иметь две пересекающиеся
        # по времени записи (даже к разным мастерам). Слоты уже отфильтрованы на
        # предыдущих шагах, но эта проверка страхует от гонки состояний, если
        # клиент успел создать другую запись, пока проходил текущий шаг.
        conflict = await get_conflicting_user_booking(session, user.id, start_time, end_time)
        if conflict:
            conflict_end_str = conflict.end_time.strftime("%H:%M")
            await callback.answer(
                f"❌ У вас уже есть запись на это время\n\n"
                f"👇 Запись возможна не раньше {conflict_end_str}",
                show_alert=True
            )
            await state.set_state(BookingFSM.choosing_date)
            await state.update_data(available_dates=None)
            _, cal_keyboard, _ = await render_step_date(session, state, page=0)
            await callback.message.edit_text(
                f"⚠️ У вас уже есть запись, пересекающаяся по времени с *{start_time.strftime('%d\\.%m\\.%Y в %H:%M')}*\n\n"
                f"Запись возможна не раньше *{escape_md(conflict_end_str)}*\n\n"
                f"👇 Выберите другую дату:",
                reply_markup=cal_keyboard,
                parse_mode="MarkdownV2"
            )
            return

        # Ещё одна финальная проверка — теперь по мастеру. Список слотов на
        # предыдущих шагах мог быть построен ДО этого момента, поэтому сам
        # факт присутствия слота в клавиатуре не гарантирует, что он всё ещё
        # свободен: пока текущий клиент проходил шаги записи, кто-то другой
        # мог успеть забронировать этот же (последний) слот к тому же мастеру.
        barber_conflict = await get_conflicting_barber_booking(
            session, user_data["barber_id"], start_time, end_time
        )
        if barber_conflict:
            await callback.answer(
                "❌ Это время только что заняли\n\n👇 Выберите другое время",
                show_alert=True
            )
            free_slots = await get_available_slots(
                session, user_data["barber_id"], user_data["service_id"], start_time.date(),
                user_id=user_data.get("client_user_id")
            )

            if not free_slots:
                await state.set_state(BookingFSM.choosing_date)
                await state.update_data(available_dates=None)
                _, cal_keyboard, _ = await render_step_date(session, state, page=0)
                await callback.message.edit_text(
                    "⌛ На эту дату свободного времени больше нет\n\n👇 Выберите другую дату:",
                    reply_markup=cal_keyboard,
                    parse_mode="MarkdownV2"
                )
                return

            keyboard = []
            row = []
            for slot in free_slots:
                row.append(types.InlineKeyboardButton(text=slot, callback_data=f"time_{slot}"))
                if len(row) == 3:
                    keyboard.append(row)
                    row = []
            if row:
                keyboard.append(row)
            keyboard.append([types.InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_date")])
            keyboard.append([types.InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])

            await callback.message.edit_text(
                "⌛ Это время только что заняли\n\n👇 Выберите другое время:",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=keyboard),
                parse_mode="MarkdownV2"
            )
            return

        new_booking = Booking(
            user_id=user.id,
            barber_id=user_data["barber_id"],
            service_id=user_data["service_id"],
            client_name=user_data["client_name"],
            client_phone=user_data["client_phone"],
            client_email=user_data.get("client_email"),
            start_time=start_time,
            end_time=end_time,
            status=BookingStatus.CONFIRMED
        )
        session.add(new_booking)
        await session.commit()
        await session.refresh(new_booking)

    await state.clear()

    is_admin = user.role in [UserRole.ADMIN]
    is_barber = user.role in [UserRole.BARBER]

    service = await session.get(Service, new_booking.service_id)
    service_name = service.name if service else "—"
    price = service.price if service else "—"

    barber = await session.get(Barber, new_booking.barber_id)
    barber_name = barber.name if barber else "—"
    barber_first_name = get_first_name(barber_name)
    spec_str = barber.specialization if barber.specialization else "Мастер"
    barber_text = f"{barber_first_name} — {spec_str}"

    await callback.message.edit_text(
        f" 🎉 *Запись №{new_booking.id} успешно создана 🎉 *\n\n"
        f"👤 *Клиент:* `{escape_md_code(new_booking.client_name)}`\n"
        f"📞 *Телефон:* `{escape_md_code(new_booking.client_phone)}`\n"
        f"📧 *Email:* `{escape_md_code(new_booking.client_email)}`\n"
        f"📅 *Дата:* `{start_time.strftime('%d\\.%m\\.%Y в %H:%M')}`\n"
        f"👤 *Мастер:* `{escape_md_code(barber_text)}`\n"
        f"✂️ *Услуга:* `{escape_md_code(service_name)}`\n"
        f"💵 *Стоимость:* `{escape_md_code(price)}` руб\.\n\n"
        f"📍 Просим приходить за 5\-10 минут до назначенного времени\. Если у вас меняются планы \- отмените запись заранее\.\n"
        f"🔥 Ждем вас в FadeMaster\! Отличного дня и крутого стиля\!\n",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


# ======================== ОЦЕНКА МАСТЕРА ========================

REVIEW_COMMENT_MAX_LEN = 300


@router.callback_query(F.data.startswith("rate_"))
async def process_rating(callback: types.CallbackQuery, session: AsyncSession):
    parts = callback.data.split("_")
    booking_id, stars = int(parts[1]), int(parts[2])

    user_stmt = select(User).where(User.telegram_id == callback.from_user.id)
    user = (await session.execute(user_stmt)).scalar_one_or_none()

    stmt = select(Booking).options(selectinload(Booking.review)).where(Booking.id == booking_id)
    booking = (await session.execute(stmt)).scalar_one_or_none()

    if not booking or not user or booking.user_id != user.id:
        await callback.answer("❌ Запись не найдена", show_alert=True)
        return

    if booking.review:
        booking.review.rating = stars
    else:
        review = Review(booking_id=booking.id, barber_id=booking.barber_id, user_id=user.id, rating=stars)
        session.add(review)
    await session.commit()

    await callback.message.edit_text(
        f"Спасибо\! Вы поставили оценку: {'⭐' * stars}\n\n"
        f"Хотите добавить комментарий к отзыву?",
        reply_markup=get_after_rating_kb(booking.id),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data.startswith("review_comment_"))
async def start_review_comment(callback: types.CallbackQuery, state: FSMContext):
    booking_id = int(callback.data.split("_")[-1])
    await state.set_state(ReviewFSM.waiting_comment)
    await state.update_data(review_booking_id=booking_id)

    await callback.message.edit_text(
        f"💬 Напишите ваш комментарий к отзыву \\(не более {REVIEW_COMMENT_MAX_LEN} символов\\):",
        parse_mode="MarkdownV2"
    )


@router.message(ReviewFSM.waiting_comment)
async def save_review_comment(message: types.Message, state: FSMContext, session: AsyncSession, db_user: User):
    comment = (message.text or "").strip()

    if len(comment) > REVIEW_COMMENT_MAX_LEN:
        await message.answer(
            f"❌ *Слишком длинный комментарий\!*\n\n"
            f"Максимум *{REVIEW_COMMENT_MAX_LEN}* символов, у вас *{len(comment)}*\n\n"
            f"💬 Пожалуйста, сократите текст и отправьте ещё раз:",
            parse_mode="MarkdownV2"
        )
        return

    data = await state.get_data()
    booking_id = data.get("review_booking_id")

    stmt = select(Review).where(Review.booking_id == booking_id)
    review = (await session.execute(stmt)).scalar_one_or_none()
    if review:
        review.comment = comment
        await session.commit()

    await state.clear()

    is_admin = db_user.role in [UserRole.ADMIN]
    is_barber = db_user.role in [UserRole.BARBER]
    await message.answer(
        "✅ Спасибо за ваш отзыв\!",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


@router.callback_query(F.data.startswith("review_done_"))
async def finish_review_without_comment(callback: types.CallbackQuery, db_user: User):
    is_admin = db_user.role in [UserRole.ADMIN]
    is_barber = db_user.role in [UserRole.BARBER]
    await callback.message.edit_text(
        "✅ Спасибо за вашу оценку\!",
        reply_markup=get_main_menu_kb(is_admin=is_admin, is_barber=is_barber),
        parse_mode="MarkdownV2"
    )


async def send_review_request(bot: Bot, session: AsyncSession, booking: Booking) -> None:
    try:
        barber_name = booking.barber.name if booking.barber else "—"
        barber_first_name = get_first_name(barber_name)
        service_name = booking.service.name if booking.service else "—"
        price = booking.service.price if booking.service else "—"
        date_str = booking.start_time.strftime('%d.%m.%Y')
        time_str = booking.start_time.strftime('%H:%M')

        await bot.send_message(
            chat_id=booking.user.telegram_id,
            text=(
                f"✂️ *Запись №{booking.id} завершена\!*\n\n"
                f"📅 *Дата:* `{escape_md_code(date_str)}`\n"
                f"🕐 *Время:* `{escape_md_code(time_str)}`\n"
                f"👤 *Мастер:* `{escape_md_code(barber_first_name)}`\n"
                f"💈 *Услуга:* `{escape_md_code(service_name)}`\n"
                f"💵 *Стоимость:* `{escape_md_code(price)}` руб\.\n\n"
                f"Пожалуйста, оцените качество работы мастера:"
            ),
            reply_markup=get_rating_kb(booking.id),
            parse_mode="MarkdownV2"
        )
    except Exception:
        pass
    finally:
        booking.review_requested = True
        session.add(booking)
        await session.commit()


@router.message()
async def unhandled_message_handler(message: types.Message):
    await message.answer("👋 Упс, я пока не умею отвечать на подобные сообщения\!\n\n❗️ Все необходимые функции \- /start\n\n", parse_mode="MarkdownV2")